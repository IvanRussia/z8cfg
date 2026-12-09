"""CRC-16/XMODEM as used by the NCSET012.BIN trailer.

Parameters: poly 0x1021, init 0x0000, no reflection, xorout 0x0000.
The camera stores the CRC of everything except the last two bytes, big-endian,
in those last two bytes.
"""

from __future__ import annotations

_TABLE: list[int] = []


def _build_table() -> list[int]:
    table = []
    for byte in range(256):
        crc = byte << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) & 0xFFFF if crc & 0x8000 else (crc << 1) & 0xFFFF
        table.append(crc)
    return table


def crc16_xmodem(data: bytes, crc: int = 0) -> int:
    """Return CRC-16/XMODEM of *data*, optionally continuing from *crc*."""
    global _TABLE
    if not _TABLE:
        _TABLE = _build_table()
    table = _TABLE
    for b in data:
        crc = ((crc << 8) & 0xFFFF) ^ table[((crc >> 8) ^ b) & 0xFF]
    return crc


def stored_crc(data: bytes) -> int:
    """CRC value recorded in the last two bytes (big-endian)."""
    return (data[-2] << 8) | data[-1]


def computed_crc(data: bytes) -> int:
    """CRC over the whole file minus its two trailer bytes."""
    return crc16_xmodem(data[:-2])


def crc_ok(data: bytes) -> bool:
    return len(data) >= 2 and stored_crc(data) == computed_crc(data)


def with_crc(body: bytes) -> bytes:
    """Return *body* (which must already reserve two trailer bytes) with the CRC written."""
    crc = crc16_xmodem(body[:-2])
    return bytes(body[:-2]) + bytes([crc >> 8, crc & 0xFF])
