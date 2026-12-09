"""File header and region layout of NCSET012.BIN (Nikon Z8, firmware 3.x).

Everything here is driven by the offset table stored in the header; the constants
are only the *expected* values used to refuse files of an unknown layout.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field

HEADER_SIZE = 104
MAGIC = b"NIKON\0\0\0Z 8\0\0\0\0\0"
MODEL = "Z 8"

# Offsets that are not present in the header table but have been observed to be
# identical in every firmware 3.00/3.10 sample analysed so far.
BANK_NAMES_OFFSET = 4556        # 4 names x 24 bytes (20 ASCII + 4 zero)
BANK_NAMES_2_OFFSET = 104344    # second copy of the names
BANK_NAME_STRIDE = 24
BANK_NAME_LEN = 20
PC_STORE_OFFSET = 85440         # Picture Control store (custom controls, two tables)
CRC_SIZE = 2

BANK_LETTERS = "ABCD"


@dataclass
class Header:
    file_size: int
    format_version: int
    firmware: str                       # e.g. "03.10"
    table_offset: int                   # @32: 104-byte table right before the photo banks
    area0_offset: int                   # @36: start of the first settings area (104)
    photo_bank_size: int                # @40
    photo_banks: list[int]              # @44..@56
    descriptor_size: int                # @60
    descriptors: list[int]              # @64..@80 (5 entries)
    custom_bank_size: int               # @84
    custom_banks: list[int]             # @88..@100
    magic: bytes = field(default=MAGIC, repr=False)
    firmware_raw: bytes = field(default=b"", repr=False)

    @classmethod
    def parse(cls, data: bytes) -> "Header":
        if len(data) < HEADER_SIZE:
            raise ValueError("file too short for a NCSET header")
        if data[:16] != MAGIC:
            raise ValueError(f"bad magic {data[:16]!r}; expected {MAGIC!r}")
        u = struct.unpack_from("<2I", data, 16)
        fw_raw = data[24:32]
        t = struct.unpack_from("<18I", data, 32)
        return cls(
            file_size=u[0],
            format_version=u[1],
            firmware=fw_raw.decode("ascii", "replace").strip(),
            table_offset=t[0],
            area0_offset=t[1],
            photo_bank_size=t[2],
            photo_banks=list(t[3:7]),
            descriptor_size=t[7],
            descriptors=list(t[8:13]),
            custom_bank_size=t[13],
            custom_banks=list(t[14:18]),
            magic=data[:16],
            firmware_raw=fw_raw,
        )

    def to_bytes(self) -> bytes:
        fw = self.firmware_raw or self.firmware.encode("ascii").ljust(8, b" ")
        if len(fw) != 8:
            raise ValueError("firmware string must be 8 bytes")
        return (
            self.magic
            + struct.pack("<2I", self.file_size, self.format_version)
            + fw
            + struct.pack(
                "<18I",
                self.table_offset,
                self.area0_offset,
                self.photo_bank_size,
                *self.photo_banks,
                self.descriptor_size,
                *self.descriptors,
                self.custom_bank_size,
                *self.custom_banks,
            )
        )

    def layout_dict(self) -> dict:
        return {
            "table_offset": self.table_offset,
            "area0_offset": self.area0_offset,
            "photo_bank_size": self.photo_bank_size,
            "photo_banks": list(self.photo_banks),
            "descriptor_size": self.descriptor_size,
            "descriptors": list(self.descriptors),
            "custom_bank_size": self.custom_bank_size,
            "custom_banks": list(self.custom_banks),
        }

    @classmethod
    def from_layout_dict(cls, d: dict, file_size: int, format_version: int, firmware: str) -> "Header":
        return cls(
            file_size=file_size,
            format_version=format_version,
            firmware=firmware,
            table_offset=d["table_offset"],
            area0_offset=d["area0_offset"],
            photo_bank_size=d["photo_bank_size"],
            photo_banks=list(d["photo_banks"]),
            descriptor_size=d["descriptor_size"],
            descriptors=list(d["descriptors"]),
            custom_bank_size=d["custom_bank_size"],
            custom_banks=list(d["custom_banks"]),
            firmware_raw=firmware.encode("ascii").ljust(8, b" "),
        )


# Layout observed on firmware 3.00 and 3.10 (identical).
EXPECTED_FILE_SIZE = 340346
EXPECTED_FORMAT_VERSION = 4
EXPECTED_LAYOUT = {
    "table_offset": 250180,
    "area0_offset": 104,
    "photo_bank_size": 19992,
    "photo_banks": [250284, 270276, 290268, 310260],
    "descriptor_size": 44,
    "descriptors": [330252, 330296, 330340, 330384, 330428],
    "custom_bank_size": 2468,
    "custom_banks": [330472, 332940, 335408, 337876],
}
SUPPORTED_FIRMWARE_PREFIX = "03."


def layout_problems(header: Header, actual_size: int | None = None) -> list[str]:
    """Return a list of human-readable deviations from the expected FW 3.x layout."""
    problems = []
    if header.format_version != EXPECTED_FORMAT_VERSION:
        problems.append(f"format version {header.format_version} != {EXPECTED_FORMAT_VERSION}")
    if header.file_size != EXPECTED_FILE_SIZE:
        problems.append(f"header file size {header.file_size} != {EXPECTED_FILE_SIZE}")
    if actual_size is not None and actual_size != header.file_size:
        problems.append(f"actual size {actual_size} != header file size {header.file_size}")
    for key, expected in EXPECTED_LAYOUT.items():
        got = getattr(header, key)
        if list(got) != list(expected) if isinstance(expected, list) else got != expected:
            problems.append(f"{key}: {got} != {expected}")
    if not header.firmware.startswith(SUPPORTED_FIRMWARE_PREFIX):
        problems.append(f"firmware {header.firmware!r} is not 3.x")
    return problems


@dataclass(frozen=True)
class Region:
    """A named byte range of the file."""

    name: str
    start: int
    end: int

    @property
    def size(self) -> int:
        return self.end - self.start


def regions(header: Header) -> list[Region]:
    """Partition the whole file (except header and CRC) into named regions.

    Banks and descriptors come from the header; the remaining gaps are emitted as
    raw regions so that a dump covers every byte and can be rebuilt exactly.
    """
    regs: list[Region] = []
    pb = header.photo_banks
    cb = header.custom_banks
    regs.append(Region("area0", header.area0_offset, BANK_NAMES_OFFSET))
    regs.append(Region("bank_names", BANK_NAMES_OFFSET, BANK_NAMES_OFFSET + 4 * BANK_NAME_STRIDE))
    regs.append(Region("area0_tail", BANK_NAMES_OFFSET + 4 * BANK_NAME_STRIDE, PC_STORE_OFFSET))
    regs.append(Region("pc_store", PC_STORE_OFFSET, BANK_NAMES_2_OFFSET))
    regs.append(Region("bank_names_2", BANK_NAMES_2_OFFSET, BANK_NAMES_2_OFFSET + 4 * BANK_NAME_STRIDE))
    regs.append(Region("gap", BANK_NAMES_2_OFFSET + 4 * BANK_NAME_STRIDE, header.table_offset))
    regs.append(Region("table", header.table_offset, pb[0]))
    for i, off in enumerate(pb):
        regs.append(Region(f"photo_bank_{BANK_LETTERS[i]}", off, off + header.photo_bank_size))
    for i, off in enumerate(header.descriptors):
        regs.append(Region(f"descriptor_{i}", off, off + header.descriptor_size))
    for i, off in enumerate(cb):
        regs.append(Region(f"custom_bank_{BANK_LETTERS[i]}", off, off + header.custom_bank_size))
    regs.sort(key=lambda r: r.start)
    # sanity: contiguous coverage from area0 to the CRC
    end = header.file_size - CRC_SIZE
    cur = header.area0_offset
    for r in regs:
        if r.start != cur:
            raise ValueError(f"layout gap/overlap before region {r.name}: {cur} vs {r.start}")
        cur = r.end
    if cur != end:
        regs.append(Region("trailer", cur, end))
    return regs
