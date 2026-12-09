"""Point edits (``set``) and comparisons (``diff``) on parsed files."""

from __future__ import annotations

import re
import struct
from dataclasses import dataclass
from typing import Any

from . import fieldmap as fm
from .layout import BANK_LETTERS, regions
from .model import Z8File

_ASSIGN_RE = re.compile(
    r"^(?P<block>photo|custom|exposure|global|active_photo|active_custom|active_exposure|name)"
    r"(?::(?P<bank>[A-Da-d]|\*|all))?"
    r"(?:\.(?P<field>[A-Za-z_][A-Za-z0-9_]*))?"
    r"(?:\[(?P<index>\d+)\])?"
    r"=(?P<value>.*)$"
)


@dataclass
class Assignment:
    block: str
    banks: list[str | None]
    field: str
    index: int | None
    value: str

    @classmethod
    def parse(cls, text: str) -> "Assignment":
        m = _ASSIGN_RE.match(text.strip())
        if not m:
            raise ValueError(
                f"cannot parse {text!r}; expected BLOCK:BANK.field=value, e.g. custom:C.self_timer_delay=5s, "
                "photo:A.imenu_photo[3]='Image size', global.file_naming_photo=DSC, name:B='Birds'"
            )
        block, bank, field, index, value = m.group("block", "bank", "field", "index", "value")
        if block == "name":
            if bank is None:
                raise ValueError("bank name assignment needs a bank: name:B=Birds")
            field = field or "name"
        elif block in ("photo", "custom", "exposure"):
            if bank is None:
                raise ValueError(f"block {block!r} needs a bank letter: {block}:A.field=value")
            if field is None:
                raise ValueError("missing field name")
        else:
            if bank is not None:
                raise ValueError(f"block {block!r} takes no bank letter")
            if field is None:
                raise ValueError("missing field name")
        if bank in ("*", "all"):
            banks: list[str | None] = list(BANK_LETTERS)
        else:
            banks = [bank.upper() if bank else None]
        v = value.strip()
        if len(v) >= 2 and v[0] == v[-1] and v[0] in "'\"":
            v = v[1:-1]
        return cls(block, banks, field, int(index) if index else None, v)


def apply_assignments(z: Z8File, assignments: list[str]) -> list[str]:
    """Apply ``BLOCK:BANK.field=value`` strings to *z* in place; return change descriptions."""
    log = []
    for text in assignments:
        a = Assignment.parse(text)
        for bank in a.banks:
            if a.block == "name":
                idx = BANK_LETTERS.index(bank)
                old = z.bank_names()[idx]
                z.set_bank_name(idx, a.value)
                log.append(f"bank name {bank}: {old!r} -> {a.value!r}")
                continue
            old = z.get(a.block, bank, a.field, a.index)
            synced = z.set(a.block, bank, a.field, a.value, a.index, sync_current=True)
            new = z.get(a.block, bank, a.field, a.index)
            where = f"{a.block}:{bank}" if bank else a.block
            suffix = f"[{a.index}]" if a.index is not None else ""
            note = "  (active bank: also written to the current-settings copy)" if synced else ""
            log.append(f"{where}.{a.field}{suffix}: {old!r} -> {new!r}{note}")
    return log


# ---- diff ---------------------------------------------------------------------

@dataclass
class Change:
    where: str          # e.g. "custom:C", "photo:A", "global", "region gap"
    what: str           # field name or "slot 0x010C" / "bytes 0x..."
    a: Any
    b: Any
    known: bool

    def __str__(self) -> str:
        tag = "" if self.known else "  (unknown)"
        return f"{self.where:<14} {self.what:<40} {self.a!r:>22} -> {self.b!r}{tag}"


def _diff_slots(where: str, da: bytes, db: bytes, mask: bytes, out: list[Change]) -> None:
    """Compare unmasked bytes of two equal-sized blocks slot by slot (int32), falling back to bytes."""
    n = len(da)
    i = 0
    while i < n:
        if mask[i] or da[i] == db[i]:
            i += 1
            continue
        slot = i & ~3
        if slot + 4 <= n and not any(mask[slot:slot + 4]):
            va = struct.unpack_from("<i", da, slot)[0]
            vb = struct.unpack_from("<i", db, slot)[0]
            out.append(Change(where, f"slot 0x{slot:05X} ({slot})", va, vb, False))
            i = slot + 4
        else:
            out.append(Change(where, f"byte 0x{i:05X}", da[i], db[i], False))
            i += 1


def _diff_block(where: str, block: str, bank: str | None, za: Z8File, zb: Z8File, out: list[Change]) -> None:
    for f in fm.fields_of(block):
        a, b = za.get(block, bank, f.name), zb.get(block, bank, f.name)
        if a != b:
            if isinstance(a, list):
                for i, (x, y) in enumerate(zip(a, b)):
                    if x != y:
                        out.append(Change(where, f"{f.name}[{i}]", x, y, True))
            else:
                out.append(Change(where, f.name, a, b, True))
    if block == "photo":
        for t in (1, 2):
            for i, (ra, rb) in enumerate(zip(za.picture_controls(bank, t), zb.picture_controls(bank, t))):
                if ra != rb:
                    out.append(Change(where, f"picture_controls.table_{t}[{i}] ({ra['name'] or rb['name']})", ra["name"], rb["name"] if ra["name"] != rb["name"] else "(data differs)", True))
    if block == "global":
        for pseudo in ("active_photo", "active_custom", "active_exposure"):
            _diff_block(f"global.{pseudo}", pseudo, None, za, zb, out)
    if block.startswith("active_"):
        return  # raw bytes of the copies are compared as part of 'global'
    da, db = za.block_bytes(block, bank), zb.block_bytes(block, bank)
    mask = za._covered_mask(block, len(da))
    _diff_slots(where, da, db, mask, out)


def diff(za: Z8File, zb: Z8File) -> list[Change]:
    out: list[Change] = []
    if za.header != zb.header:
        for k, v in za.header.layout_dict().items():
            w = zb.header.layout_dict()[k]
            if v != w:
                out.append(Change("header", k, v, w, True))
        if za.header.firmware != zb.header.firmware:
            out.append(Change("header", "firmware", za.header.firmware, zb.header.firmware, True))
        if za.header.format_version != zb.header.format_version:
            out.append(Change("header", "format_version", za.header.format_version, zb.header.format_version, True))
    if len(za.data) != len(zb.data):
        out.append(Change("file", "size", len(za.data), len(zb.data), True))
        return out
    for copy in (1, 2):
        for i, (a, b) in enumerate(zip(za.bank_names(copy), zb.bank_names(copy))):
            if a != b:
                out.append(Change("bank_names" if copy == 1 else "bank_names_2", BANK_LETTERS[i], a, b, True))
    _diff_block("global", "global", None, za, zb, out)
    for r in regions(za.header):
        if r.name in ("area0", "bank_names", "bank_names_2") or r.name.startswith(("photo_bank_", "custom_bank_", "descriptor_")):
            continue
        da, db = za.read_bytes(r.start, r.size), zb.read_bytes(r.start, r.size)
        if da != db:
            _diff_slots(f"region {r.name}", da, db, bytes(r.size), out)
    for b in BANK_LETTERS:
        _diff_block(f"photo:{b}", "photo", b, za, zb, out)
    for b in BANK_LETTERS:
        _diff_block(f"exposure:{b}", "exposure", b, za, zb, out)
    for i, (a, b) in enumerate(zip(za.descriptors(), zb.descriptors())):
        if i >= len(BANK_LETTERS) and a != b:  # the spare descriptor has no bank
            out.append(Change(f"descriptor_{i}", "values", a, b, False))
    for b in BANK_LETTERS:
        _diff_block(f"custom:{b}", "custom", b, za, zb, out)
    if za.crc_stored != zb.crc_stored:
        out.append(Change("trailer", "crc16", f"0x{za.crc_stored:04X}", f"0x{zb.crc_stored:04X}", True))
    return out
