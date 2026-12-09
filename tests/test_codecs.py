import pytest

from z8cfg import codecs as C
from z8cfg import fieldmap as fm


def test_shutter24():
    s = C.Shutter24Codec()
    assert s.decode(288) == "1/4000 s"
    assert s.decode(168) == "1/120 s"
    assert s.decode(336) == "1/16000 s"
    assert s.decode(0) == "1 s"
    assert s.decode(-72) == "8 s"
    assert s.decode(7) == 7  # not a 1/3-stop code
    assert s.encode("1/4000 s") == 288 == s.encode("1/4000") == s.encode(288) == s.encode("288")
    assert s.encode("1/250 s") == 192
    assert s.encode("1/3000") == round(24 * 11.55)


def test_aperture24():
    a = C.Aperture24Codec()
    assert a.decode(104) == "f/4.5" and a.decode(120) == "f/5.6" and a.decode(128) == "f/6.3" and a.decode(40) == "f/1.8"
    assert a.encode("f/5.6") == 120 == a.encode("5.6")
    assert a.encode(120) == 120
    assert a.decode(3) == 3


def test_fps_and_nolimit():
    f = C.FpsCodec()
    assert f.decode(19) == "20 fps" and f.encode("20 fps") == 19 == f.encode("20") == f.encode(20)
    n = C.NoLimitIntCodec()
    assert n.decode(-1) == "No Limit" and n.encode("no limit") == -1 and n.encode(200) == 200


def test_enum_from_exiftool_tables():
    assert fm.BUTTONS.decode(70) == "Photo Shooting Bank"
    assert fm.BUTTONS.encode("photo shooting bank") == 70
    assert fm.BUTTONS.encode("AF-On") == 9 == fm.BUTTONS.encode("af on") == fm.BUTTONS.encode("afon")
    assert fm.BUTTONS.decode(9999) == 9999  # unknown code passes through
    with pytest.raises(ValueError):
        fm.BUTTONS.encode("Make Coffee")
    assert fm.MONITOR_OFF.decode(6) == "1 min"
    assert fm.OFF_ON.encode("on") == 1 and fm.OFF_ON.encode("off") == 0


def test_ascii_codec_is_reversible_for_non_text():
    c = C.AsciiCodec(24, pad=b" ", tail=b"\0\0\0\0")
    name = b"Son".ljust(20, b" ") + b"\0\0\0\0"
    assert c.decode(name) == "Son" and c.encode("Son") == name
    zeros = b"\0" * 24
    v = c.decode(zeros)
    assert c.encode(v) == zeros
    with pytest.raises(ValueError):
        c.encode("x" * 21)


def test_no_field_overlaps():
    for block in ("photo", "custom", "global"):
        spans = sorted((f.offset, f.end) for f in fm.fields_of(block))
        for (s1, e1), (s2, e2) in zip(spans, spans[1:]):
            assert s2 >= e1
