"""Value codecs: translate between raw stored values and human-readable values.

Every codec is total and exact in both directions for the values it understands.
``decode`` returns the raw value itself (int / hex string) whenever it cannot
produce a label, so that ``encode(decode(x)) == x`` always holds, which is what
makes ``dump`` -> ``build`` byte-exact.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import Any

from . import tables


def norm(s: str) -> str:
    """Loose label normalisation used when matching user input against enum labels."""
    return re.sub(r"[\s_\-]+", "", str(s).lower())


class Codec:
    """Base class. Subclasses operate either on ints (4-byte slots) or on bytes."""

    kind = "i32"  # or "bytes"

    def decode(self, raw: Any) -> Any:
        return raw

    def encode(self, value: Any) -> Any:
        return value

    def describe(self) -> str:
        return self.__class__.__name__


def _parse_int(value: Any) -> int | None:
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        s = value.strip()
        try:
            return int(s, 0)
        except ValueError:
            return None
    return None


class IntCodec(Codec):
    def encode(self, value: Any) -> int:
        v = _parse_int(value)
        if v is None:
            raise ValueError(f"expected an integer, got {value!r}")
        return v

    def describe(self) -> str:
        return "int32"


@dataclass
class EnumCodec(Codec):
    """Integer code <-> label from an ExifTool table."""

    mapping: dict[int, str]
    source: str = ""
    aliases: dict[str, int] = field(default_factory=dict)

    def decode(self, raw: int) -> Any:
        return self.mapping.get(raw, raw)

    def encode(self, value: Any) -> int:
        if isinstance(value, str):
            n = norm(value)
            for code, label in self.mapping.items():
                if norm(label) == n:
                    return code
            for alias, code in self.aliases.items():
                if norm(alias) == n:
                    return code
        v = _parse_int(value)
        if v is None:
            opts = ", ".join(f"{c}={l}" for c, l in sorted(self.mapping.items()))
            raise ValueError(f"unknown value {value!r}; known: {opts}")
        return v

    def describe(self) -> str:
        return f"enum({self.source})" if self.source else "enum"


class BoolCodec(EnumCodec):
    def __init__(self, off: str = "Off", on: str = "On"):
        super().__init__({0: off, 1: on}, "off/on", {"false": 0, "true": 1, "no": 0, "yes": 1})


class Shutter24Codec(Codec):
    """Shutter speed stored as 24 units per stop, 0 = 1 s, positive = faster.

    ExifTool's ISOAutoShutterTime table (1/3-stop codes) supplies the labels, so a
    stored value is a label only if it is a multiple of 8 that ExifTool knows.
    Encoding accepts a known label ("1/4000 s", "1/4000", "4000"), a plain integer,
    or a shutter time that is converted with round(24*log2(1/t)).
    """

    def __init__(self):
        self.table = tables.lexical("Nikon::iSOAutoShutterTimeZ9")
        self.by_label = {norm(v): k for k, v in self.table.items()}

    def decode(self, raw: int) -> Any:
        if raw % 8 == 0 and raw // 8 in self.table:
            return self.table[raw // 8]
        return raw

    def encode(self, value: Any) -> int:
        if isinstance(value, str):
            s = value.strip()
            n = norm(s)
            if n in self.by_label:
                return self.by_label[n] * 8
            if not n.endswith("s"):
                n2 = n + "s"
                if n2 in self.by_label:
                    return self.by_label[n2] * 8
            if n.startswith("1/"):
                n2 = "1/" + n[2:].rstrip("s") + "s"
                if n2 in self.by_label:
                    return self.by_label[n2] * 8
            m = re.fullmatch(r"1/(\d+(?:\.\d+)?)\s*s?", s)
            if m:
                return round(24 * math.log2(float(m.group(1))))
            m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*s", s)
            if m:
                return -round(24 * math.log2(float(m.group(1))))
        v = _parse_int(value)
        if v is None:
            raise ValueError(f"cannot interpret shutter speed {value!r}")
        return v

    def describe(self) -> str:
        return "shutter24 (24 units/stop, 0 = 1 s)"


_APERTURES = [1.0, 1.1, 1.2, 1.4, 1.6, 1.8, 2.0, 2.2, 2.5, 2.8, 3.2, 3.5, 4.0, 4.5, 5.0, 5.6, 6.3, 7.1, 8.0, 9.0, 10, 11, 13, 14,
              16, 18, 20, 22, 25, 29, 32, 36, 40, 45, 51, 57, 64, 72, 81, 90]


class Aperture24Codec(Codec):
    """f-number stored as 24 units per stop, f/1.0 = 0 (8 units per 1/3 stop).

    Labels use Nikon's displayed 1/3-stop series (f/1.8, f/4.5, f/5.6, f/6.3 ...).
    """

    def decode(self, raw: int) -> Any:
        if raw % 8 == 0 and 0 <= raw // 8 < len(_APERTURES):
            n = _APERTURES[raw // 8]
            return f"f/{n:g}"
        return raw

    def encode(self, value: Any) -> int:
        if isinstance(value, str):
            m = re.fullmatch(r"\s*f?/?\s*(\d+(?:\.\d+)?)\s*", value, re.I)
            if m:
                n = float(m.group(1))
                for i, a in enumerate(_APERTURES):
                    if abs(a - n) < 1e-6:
                        return i * 8
                return round(48 * math.log2(n))
        v = _parse_int(value)
        if v is None:
            raise ValueError(f"cannot interpret aperture {value!r}")
        return v

    def describe(self) -> str:
        return "aperture24 (24 units/stop, f/1.0 = 0)"


class FpsCodec(Codec):
    """Frames per second stored as fps - 1."""

    def decode(self, raw: int) -> Any:
        return f"{raw + 1} fps" if raw >= 0 else raw

    def encode(self, value: Any) -> int:
        if isinstance(value, str):
            m = re.fullmatch(r"\s*(\d+)\s*(fps)?\s*", value)
            if m:
                return int(m.group(1)) - 1
            v = _parse_int(value)
            if v is not None:
                return v
            raise ValueError(f"cannot interpret fps {value!r}")
        v = _parse_int(value)
        if v is None:
            raise ValueError(f"cannot interpret fps {value!r}")
        return v - 1 if v > 0 else v

    def describe(self) -> str:
        return "fps-1"


class NoLimitIntCodec(Codec):
    """Plain count where -1 means 'No Limit'."""

    def decode(self, raw: int) -> Any:
        return "No Limit" if raw == -1 else raw

    def encode(self, value: Any) -> int:
        if isinstance(value, str) and norm(value) in ("nolimit", "unlimited"):
            return -1
        v = _parse_int(value)
        if v is None:
            raise ValueError(f"expected an integer or 'No Limit', got {value!r}")
        return v

    def describe(self) -> str:
        return "int32, -1 = No Limit"


class AsciiCodec(Codec):
    """Fixed-size ASCII field padded with *pad* (space or NUL)."""

    kind = "bytes"

    def __init__(self, size: int, pad: bytes = b" ", tail: bytes = b""):
        self.size = size
        self.pad = pad
        self.tail = tail  # fixed bytes after the padded text (e.g. 4 zero bytes)

    def decode(self, raw: bytes) -> Any:
        text_len = self.size - len(self.tail)
        text = raw[:text_len]
        if raw[text_len:] != self.tail:
            return raw.hex()
        try:
            s = text.rstrip(self.pad).decode("ascii")
        except UnicodeDecodeError:
            return raw.hex()
        if not s.isprintable() or self.encode(s) != raw:
            return raw.hex()
        return s

    def encode(self, value: Any) -> bytes:
        if isinstance(value, str):
            text_len = self.size - len(self.tail)
            if len(value) == 2 * self.size and re.fullmatch(r"[0-9a-fA-F]+", value):
                try:
                    b = bytes.fromhex(value)
                    # A hex string of exactly the right size is taken literally only
                    # if it does not decode cleanly as text (otherwise it is text).
                    if not all(32 <= c < 127 for c in b[:text_len]):
                        return b
                except ValueError:
                    pass
            b = value.encode("ascii")
            if len(b) > text_len:
                raise ValueError(f"text {value!r} longer than {text_len} bytes")
            return b.ljust(text_len, self.pad) + self.tail
        raise ValueError(f"expected text, got {value!r}")

    def describe(self) -> str:
        return f"ascii[{self.size}]"


class HexCodec(Codec):
    kind = "bytes"

    def __init__(self, size: int):
        self.size = size

    def decode(self, raw: bytes) -> str:
        return raw.hex()

    def encode(self, value: Any) -> bytes:
        if isinstance(value, (bytes, bytearray)):
            b = bytes(value)
        else:
            b = bytes.fromhex(str(value).replace(" ", ""))
        if len(b) != self.size:
            raise ValueError(f"expected {self.size} bytes, got {len(b)}")
        return b

    def describe(self) -> str:
        return f"hex[{self.size}]"


# --- codec registry -------------------------------------------------------------


def enum_from_printconv(table: str, tag: str, aliases: dict | None = None) -> EnumCodec:
    return EnumCodec(tables.printconv(table, tag), f"ExifTool {table}:{tag}", aliases or {})


def enum_from_lexical(name: str, aliases: dict | None = None) -> EnumCodec:
    return EnumCodec(tables.lexical(name), f"ExifTool {name}", aliases or {})


def enum_literal(mapping: dict[int, str], source: str) -> EnumCodec:
    return EnumCodec(dict(mapping), source)
