import struct

import pytest

from z8cfg import crc
from z8cfg.layout import EXPECTED_LAYOUT, Header, layout_problems, regions
from z8cfg.model import Z8File

from conftest import all_sample_bins


def test_crc16_xmodem_check_value():
    # standard check value of CRC-16/XMODEM
    assert crc.crc16_xmodem(b"123456789") == 0x31C3
    assert crc.crc16_xmodem(b"") == 0


def test_with_crc_roundtrip():
    body = bytes(range(50)) + b"\0\0"
    out = crc.with_crc(body)
    assert crc.crc_ok(out)
    assert out[:-2] == body[:-2]


@pytest.mark.parametrize("path", all_sample_bins())
def test_sample_crc_matches(path):
    z = Z8File.load(path)
    assert z.crc_ok, f"{path}: stored {z.crc_stored:04X} computed {z.crc_computed:04X}"


def test_user_file_header(user_bin):
    z = Z8File.load(user_bin)
    h = z.header
    assert h.firmware == "03.10"
    assert h.format_version == 4
    assert h.file_size == 340346 == len(z.data)
    assert h.layout_dict() == EXPECTED_LAYOUT
    assert z.crc_stored == 0xABFE
    assert layout_problems(h, len(z.data)) == []
    assert z.bank_names() == ["Son", "Product Tripod", "Product Handheld", "General"]


@pytest.mark.parametrize("path", all_sample_bins())
def test_header_roundtrip_and_regions(path):
    z = Z8File.load(path)
    assert z.header.to_bytes() == bytes(z.data[:104])
    regs = regions(z.header)
    assert regs[0].start == 104
    assert regs[-1].end == len(z.data) - 2
    for a, b in zip(regs, regs[1:]):
        assert a.end == b.start


def test_bad_magic_rejected():
    data = bytearray(340346)
    data[:16] = b"CANON\0\0\0Z 8\0\0\0\0\0"
    with pytest.raises(ValueError):
        Header.parse(bytes(data))


def test_layout_problems_detects_changes(user_bin):
    z = Z8File.load(user_bin)
    h = z.header
    h.photo_bank_size += 4
    probs = layout_problems(h)
    assert any("photo_bank_size" in p for p in probs)
    h.photo_bank_size -= 4
    struct.pack_into("<I", z.data, 16, 1234)
    z2 = Z8File(bytes(z.data))
    assert any("file size" in p for p in z2.problems())
