"""In-memory model of a NCSET012.BIN file: raw bytes + typed accessors + dump/build."""

from __future__ import annotations

import hashlib
import struct
from typing import Any

from . import crc as crcmod
from . import fieldmap as fm
from .layout import (
    BANK_LETTERS,
    BANK_NAME_LEN,
    BANK_NAME_STRIDE,
    BANK_NAMES_2_OFFSET,
    BANK_NAMES_OFFSET,
    CRC_SIZE,
    EXPECTED_FILE_SIZE,
    HEADER_SIZE,
    Header,
    Region,
    layout_problems,
    regions,
)
from .codecs import AsciiCodec, HexCodec

DUMP_FORMAT = "z8cfg/1"
BANK_NAME_CODEC = AsciiCodec(BANK_NAME_STRIDE, pad=b" ", tail=b"\0" * (BANK_NAME_STRIDE - BANK_NAME_LEN))
PC_NAME_CODEC = AsciiCodec(fm.PC_NAME_SIZE, pad=b"\0")
PC_DATA_CODEC = HexCodec(fm.PC_RECORD_SIZE - fm.PC_NAME_SIZE)
RAW_RUN_MERGE_GAP = 8   # zero bytes needed to split two unknown runs


class BuildError(Exception):
    pass


def _hex_key(off: int) -> str:
    return f"0x{off:05X}"


def _parse_key(key: str) -> int:
    return int(str(key), 0)


class Z8File:
    """A parsed settings file. All offsets handed to the raw accessors are absolute."""

    def __init__(self, data: bytes, path: str | None = None):
        self.data = bytearray(data)
        self.path = path
        self.header = Header.parse(self.data)

    # ---- construction -------------------------------------------------------

    @classmethod
    def load(cls, path: str) -> "Z8File":
        with open(path, "rb") as fh:
            return cls(fh.read(), path)

    def save(self, path: str, update_crc: bool = True) -> None:
        if update_crc:
            self.update_crc()
        with open(path, "wb") as fh:
            fh.write(bytes(self.data))

    def copy(self) -> "Z8File":
        return Z8File(bytes(self.data), self.path)

    # ---- integrity ------------------------------------------------------------

    @property
    def crc_stored(self) -> int:
        return crcmod.stored_crc(self.data)

    @property
    def crc_computed(self) -> int:
        return crcmod.computed_crc(self.data)

    @property
    def crc_ok(self) -> bool:
        return self.crc_stored == self.crc_computed

    def update_crc(self) -> None:
        self.data[-2:] = bytes(self.data[-2:].__class__(crcmod.with_crc(bytes(self.data))[-2:]))

    def sha256(self) -> str:
        return hashlib.sha256(bytes(self.data)).hexdigest()

    def problems(self) -> list[str]:
        return layout_problems(self.header, len(self.data))

    # ---- raw access -----------------------------------------------------------

    def read_i32(self, off: int) -> int:
        return struct.unpack_from("<i", self.data, off)[0]

    def write_i32(self, off: int, value: int) -> None:
        struct.pack_into("<i", self.data, off, int(value))

    def read_bytes(self, off: int, size: int) -> bytes:
        return bytes(self.data[off:off + size])

    def write_bytes(self, off: int, value: bytes) -> None:
        self.data[off:off + len(value)] = value

    # ---- blocks ---------------------------------------------------------------

    def block_base(self, block: str, bank: str | None = None) -> int:
        """Absolute offset of a block. *bank* is 'A'..'D' for photo/custom/exposure."""
        if block in ("photo", "custom", "exposure"):
            if bank is None or bank.upper() not in BANK_LETTERS:
                raise ValueError(f"block {block!r} needs a bank letter A-D")
            idx = BANK_LETTERS.index(bank.upper())
            table = {"photo": self.header.photo_banks, "custom": self.header.custom_banks, "exposure": self.header.descriptors}[block]
            return table[idx]
        if block == "global":
            return self.header.area0_offset
        if block == "active_custom":
            return self.header.area0_offset + fm.CURRENT_CUSTOM_OFFSET
        if block == "active_exposure":
            return self.header.area0_offset + fm.CURRENT_EXPOSURE_OFFSET
        if block == "active_photo":
            raise ValueError("active_photo is not contiguous; use field offsets")
        raise ValueError(f"unknown block {block!r}")

    def block_bytes(self, block: str, bank: str | None = None) -> bytes:
        base = self.block_base(block, bank)
        return self.read_bytes(base, fm.BLOCK_SIZES[block])

    def _abs(self, block: str, bank: str | None, rel: int) -> int:
        """Absolute file offset of block-relative offset *rel*."""
        if block == "active_photo":
            mapped = fm.current_photo_offset(rel)
            if mapped is None:
                raise ValueError(f"photo offset {rel} has no place in the current-settings copy")
            return self.header.area0_offset + mapped
        return self.block_base(block, bank) + rel

    def field_raw(self, block: str, bank: str | None, f: fm.Field, index: int | None = None) -> Any:
        if f.count > 1 and index is None:
            return [self._raw_at(self._abs(block, bank, f.offset + i * f.size), f) for i in range(f.count)]
        return self._raw_at(self._abs(block, bank, f.offset + (index or 0) * f.size), f)

    def _raw_at(self, off: int, f: fm.Field) -> Any:
        if f.codec.kind == "bytes":
            return self.read_bytes(off, f.size)
        return self.read_i32(off)

    def get(self, block: str, bank: str | None, name: str, index: int | None = None) -> Any:
        f = fm.field_by_name(block, name)
        raw = self.field_raw(block, bank, f, index)
        if isinstance(raw, list):
            return [f.codec.decode(r) for r in raw]
        return f.codec.decode(raw)

    def set(self, block: str, bank: str | None, name: str, value: Any, index: int | None = None,
            sync_current: bool = False) -> bool:
        """Write a field. With *sync_current*, an edit of an active bank also goes into
        the current-settings copy (otherwise the camera restores the old value on load).
        Returns True if the copy was written."""
        f = fm.field_by_name(block, name)
        if f.count > 1:
            if index is None:
                if not isinstance(value, (list, tuple)) or len(value) != f.count:
                    raise ValueError(f"{name} needs {f.count} values or an index")
                writes = [(i, f.codec.encode(v)) for i, v in enumerate(value)]
            else:
                if not 0 <= index < f.count:
                    raise ValueError(f"{name} index {index} out of range 0..{f.count - 1}")
                writes = [(index, f.codec.encode(value))]
        else:
            writes = [(0, f.codec.encode(value))]
        targets = [block]
        copy_block = fm.CURRENT_COPY_OF.get(block)
        if sync_current and copy_block and bank is not None and bank.upper() == self.active_bank(block) \
                and any(g.name == name for g in fm.fields_of(copy_block)):
            targets.append(copy_block)
        for target in targets:
            tb = bank if target == block else None
            for i, raw in writes:
                self._write_at(self._abs(target, tb, f.offset + i * f.size), f, raw)
                for moff, factor in f.mirrors:
                    self.write_i32(self._abs(target, tb, moff), raw * factor)
        return len(targets) > 1

    # ---- current settings ------------------------------------------------------

    def _copy_mismatches(self, block: str, bank: str) -> int:
        """Number of int32 slots in which *bank* differs from the current-settings copy."""
        data = self.block_bytes(block, bank)
        if block == "photo":
            offs = [o for start, end, _ in fm.CURRENT_PHOTO_SEGMENTS for o in range(start, end, 4)]
            copy_block = "active_photo"
        elif block == "custom":
            offs, copy_block = range(0, len(data), 4), "active_custom"
        else:
            raise ValueError(block)
        return sum(1 for o in offs if self.read_i32(self._abs(copy_block, None, o)) != struct.unpack_from("<i", data, o)[0])

    def active_bank(self, block: str) -> str | None:
        """Bank letter whose values the current-settings copy holds, or None if unclear.

        Custom: the selected-bank index in the global area, accepted only if that
        bank also matches the copy best. Photo: the single best-matching bank (the
        photo bank index has not been located). Exposure follows the photo bank."""
        if block == "exposure":
            block = "photo"
        scores = {b: self._copy_mismatches(block, b) for b in BANK_LETTERS}
        best = min(scores.values())
        tied = [b for b, s in scores.items() if s == best]
        if block == "custom":
            idx = self.get("global", None, "active_custom_bank")
            return idx if idx in tied else None
        if block == "photo":
            return tied[0] if len(tied) == 1 else None
        return None

    def current_conflicts(self) -> list[tuple[str, str, str, Any, Any]]:
        """Known fields of the active banks whose current-settings copy holds another value.

        Returns (block, bank, field, bank value, copy value) tuples."""
        out = []
        for block, copy_block in fm.CURRENT_COPY_OF.items():
            bank = self.active_bank(block)
            if bank is None:
                continue
            for f in fm.fields_of(copy_block):
                a, b = self.get(block, bank, f.name), self.get(copy_block, None, f.name)
                if a != b:
                    out.append((block, bank, f.name, a, b))
        return out

    def sync_current(self) -> list[tuple[str, str, str, Any, Any]]:
        """Copy every conflicting known field of the active banks into the current copy."""
        conflicts = self.current_conflicts()
        for block, bank, name, value, _ in conflicts:
            raw = self.field_raw(block, bank, fm.field_by_name(block, name))
            f = fm.field_by_name(block, name)
            copy_block = fm.CURRENT_COPY_OF[block]
            rows = raw if isinstance(raw, list) else [raw]
            for i, r in enumerate(rows):
                self._write_at(self._abs(copy_block, None, f.offset + i * f.size), f, r)
                for moff, factor in f.mirrors:
                    self.write_i32(self._abs(copy_block, None, moff), r * factor)
        return conflicts

    def _write_at(self, off: int, f: fm.Field, raw: Any) -> None:
        if f.codec.kind == "bytes":
            if len(raw) != f.size:
                raise ValueError(f"{f.name}: expected {f.size} bytes")
            self.write_bytes(off, raw)
        else:
            self.write_i32(off, raw)

    # ---- bank names -----------------------------------------------------------

    def bank_names(self, copy: int = 1) -> list[Any]:
        base = BANK_NAMES_OFFSET if copy == 1 else BANK_NAMES_2_OFFSET
        return [BANK_NAME_CODEC.decode(self.read_bytes(base + i * BANK_NAME_STRIDE, BANK_NAME_STRIDE)) for i in range(4)]

    def set_bank_name(self, index: int, name: str, both_copies: bool = True) -> None:
        raw = BANK_NAME_CODEC.encode(name)
        self.write_bytes(BANK_NAMES_OFFSET + index * BANK_NAME_STRIDE, raw)
        if both_copies:
            self.write_bytes(BANK_NAMES_2_OFFSET + index * BANK_NAME_STRIDE, raw)

    # ---- picture control tables ----------------------------------------------

    def picture_controls(self, bank: str, table: int) -> list[dict]:
        base = self.block_base("photo", bank)
        out = []
        for rel in (fm.PC_TABLE_1 if table == 1 else fm.PC_TABLE_2):
            rec = self.read_bytes(base + rel, fm.PC_RECORD_SIZE)
            out.append({"name": PC_NAME_CODEC.decode(rec[:fm.PC_NAME_SIZE]), "data": PC_DATA_CODEC.decode(rec[fm.PC_NAME_SIZE:])})
        return out

    def set_picture_controls(self, bank: str, table: int, records: list[dict]) -> None:
        base = self.block_base("photo", bank)
        offsets = fm.PC_TABLE_1 if table == 1 else fm.PC_TABLE_2
        if len(records) != len(offsets):
            raise BuildError(f"picture control table {table} needs {len(offsets)} records, got {len(records)}")
        for rel, rec in zip(offsets, records):
            self.write_bytes(base + rel, PC_NAME_CODEC.encode(rec["name"]))
            self.write_bytes(base + rel + fm.PC_NAME_SIZE, PC_DATA_CODEC.encode(rec["data"]))

    # ---- descriptors ----------------------------------------------------------

    def descriptors(self) -> list[list[int]]:
        n = self.header.descriptor_size // 4
        return [list(struct.unpack_from(f"<{n}i", self.data, off)) for off in self.header.descriptors]

    def set_descriptors(self, values: list[list[int]]) -> None:
        n = self.header.descriptor_size // 4
        for off, vals in zip(self.header.descriptors, values):
            if len(vals) != n:
                raise BuildError(f"descriptor needs {n} values")
            struct.pack_into(f"<{n}i", self.data, off, *[int(v) for v in vals])

    # ---- unknown byte runs ----------------------------------------------------

    def _covered_mask(self, block: str, size: int) -> bytearray:
        """Bytes of a block that are explained by known fields (1) vs unknown (0)."""
        mask = bytearray(size)

        def cover(fields, place=lambda off: off):
            for f in fields:
                for off in list(range(f.offset, f.end, 4 if f.codec.kind != "bytes" else f.size)) + [m for m, _ in f.mirrors]:
                    p = place(off)
                    n = 4 if f.codec.kind != "bytes" else f.size
                    mask[p:p + n] = b"\1" * n

        cover(fm.fields_of(block))
        if block == "photo":
            for rel in fm.PC_TABLE_1 + fm.PC_TABLE_2:
                mask[rel:rel + fm.PC_RECORD_SIZE] = b"\1" * fm.PC_RECORD_SIZE
        if block == "global":
            cover(fm.fields_of("active_photo"), fm.current_photo_offset)
            cover(fm.fields_of("active_custom"), lambda off: fm.CURRENT_CUSTOM_OFFSET + off)
            cover(fm.fields_of("active_exposure"), lambda off: fm.CURRENT_EXPOSURE_OFFSET + off)
        return mask

    @staticmethod
    def unknown_runs(data: bytes, mask: bytes | None = None) -> dict[str, str]:
        """Non-zero byte runs of *data* not covered by *mask*, 4-byte aligned, as {hex offset: hex}."""
        n = len(data)
        runs: list[tuple[int, int]] = []
        i = 0
        while i < n:
            if data[i] and (mask is None or not mask[i]):
                start = i & ~3
                end = i
                zeros = 0
                j = i
                while j < n:
                    if mask is not None and mask[j]:
                        break
                    if data[j]:
                        end = j
                        zeros = 0
                    else:
                        zeros += 1
                        if zeros >= RAW_RUN_MERGE_GAP:
                            break
                    j += 1
                end = min(n, (end + 4) & ~3)
                runs.append((start, end))
                i = j
            else:
                i += 1
        out: dict[str, str] = {}
        for start, end in runs:
            chunk = bytearray(data[start:end])
            if mask is not None:
                for k in range(start, end):
                    if mask[k]:
                        chunk[k - start] = 0  # covered bytes are written by their fields
            out[_hex_key(start)] = chunk.hex()
        return out

    # ---- dump -----------------------------------------------------------------

    def _dump_block(self, block: str, bank: str | None) -> dict:
        d: dict[str, Any] = {}
        fields: dict[str, Any] = {}
        for f in fm.fields_of(block):
            fields[f.name] = self.get(block, bank, f.name)
        d["fields"] = fields
        if block == "photo":
            d["picture_controls"] = {"table_1": self.picture_controls(bank, 1), "table_2": self.picture_controls(bank, 2)}
        if block == "global":
            for pseudo in ("active_photo", "active_custom", "active_exposure"):
                d[pseudo] = {f.name: self.get(pseudo, None, f.name) for f in fm.fields_of(pseudo)}
        if block == "exposure":
            return d  # raw bytes are kept in 'descriptors'
        data = self.block_bytes(block, bank)
        d["unknown"] = self.unknown_runs(data, self._covered_mask(block, len(data)))
        return d

    def to_dict(self) -> dict:
        h = self.header
        d: dict[str, Any] = {
            "format": DUMP_FORMAT,
            "source": {
                "file": self.path,
                "model": h.magic[8:16].rstrip(b"\0").decode("ascii", "replace"),
                "firmware": h.firmware,
                "file_size": len(self.data),
                "sha256": self.sha256(),
                "crc16": f"0x{self.crc_stored:04X}",
                "crc_ok": self.crc_ok,
            },
            "header": {"format_version": h.format_version, "firmware": h.firmware, "layout": h.layout_dict()},
            "bank_names": self.bank_names(1),
            "bank_names_2": self.bank_names(2),
            "global": self._dump_block("global", None),
            "regions": {},
            "photo_banks": {},
            "descriptors": self.descriptors(),
            "exposure": {b: self._dump_block("exposure", b)["fields"] for b in BANK_LETTERS},
            "custom_banks": {},
        }
        for r in regions(h):
            if r.name in ("area0", "bank_names", "bank_names_2") or r.name.startswith(("photo_bank_", "custom_bank_", "descriptor_")):
                continue
            d["regions"][r.name] = {"range": [r.start, r.end], "unknown": self.unknown_runs(self.read_bytes(r.start, r.size))}
        for b in BANK_LETTERS:
            d["photo_banks"][b] = self._dump_block("photo", b)
        for b in BANK_LETTERS:
            d["custom_banks"][b] = self._dump_block("custom", b)
        return d

    # ---- build ----------------------------------------------------------------

    @classmethod
    def from_dict(cls, d: dict, force: bool = False) -> "Z8File":
        if d.get("format") != DUMP_FORMAT:
            raise BuildError(f"unsupported dump format {d.get('format')!r}; expected {DUMP_FORMAT}")
        hd = d["header"]
        size = int(d.get("source", {}).get("file_size", EXPECTED_FILE_SIZE))
        header = Header.from_layout_dict(hd["layout"], size, int(hd["format_version"]), str(hd["firmware"]))
        problems = layout_problems(header)
        if problems and not force:
            raise BuildError("refusing to build: layout differs from the known FW 3.1x layout:\n  " + "\n  ".join(problems))
        buf = bytearray(size)
        buf[:HEADER_SIZE] = header.to_bytes()
        obj = cls(bytes(buf))
        # raw regions first, then structured content on top
        for r in regions(header):
            rd = d.get("regions", {}).get(r.name)
            if rd:
                obj._write_runs(r.start, rd.get("unknown", {}), r.size)
        for i, name in enumerate(d.get("bank_names", [])):
            obj.write_bytes(BANK_NAMES_OFFSET + i * BANK_NAME_STRIDE, BANK_NAME_CODEC.encode(name))
        for i, name in enumerate(d.get("bank_names_2", [])):
            obj.write_bytes(BANK_NAMES_2_OFFSET + i * BANK_NAME_STRIDE, BANK_NAME_CODEC.encode(name))
        obj._load_block("global", None, d["global"])
        for b in BANK_LETTERS:
            obj._load_block("photo", b, d["photo_banks"][b])
        for b in BANK_LETTERS:
            obj._load_block("custom", b, d["custom_banks"][b])
        obj.set_descriptors(d["descriptors"])
        for b, fields in d.get("exposure", {}).items():
            for name, value in fields.items():
                obj.set("exposure", b, name, value)
        obj.update_crc()
        return obj

    def _write_runs(self, base: int, runs: dict, limit: int) -> None:
        for key, hexstr in runs.items():
            off = _parse_key(key)
            chunk = bytes.fromhex(hexstr)
            if off < 0 or off + len(chunk) > limit:
                raise BuildError(f"unknown run {key} does not fit in its region")
            self.write_bytes(base + off, chunk)

    def _load_block(self, block: str, bank: str | None, bd: dict) -> None:
        base = self.block_base(block, bank)
        self._write_runs(base, bd.get("unknown", {}), fm.BLOCK_SIZES[block])
        if block == "photo":
            pcs = bd.get("picture_controls", {})
            if "table_1" in pcs:
                self.set_picture_controls(bank, 1, pcs["table_1"])
            if "table_2" in pcs:
                self.set_picture_controls(bank, 2, pcs["table_2"])
        for name, value in bd.get("fields", {}).items():
            self.set(block, bank, name, value)
        if block == "global":
            for pseudo in ("active_photo", "active_custom", "active_exposure"):
                for name, value in bd.get(pseudo, {}).items():
                    self.set(pseudo, None, name, value)
