import pytest

from z8cfg.model import Z8File
from z8cfg.ops import Assignment, apply_assignments, diff


def test_parse_assignment_forms():
    a = Assignment.parse("custom:C.self_timer_delay=5s")
    assert (a.block, a.banks, a.field, a.index, a.value) == ("custom", ["C"], "self_timer_delay", None, "5s")
    a = Assignment.parse("photo:*.nef_compression='Lossless'")
    assert a.banks == ["A", "B", "C", "D"] and a.value == "Lossless"
    a = Assignment.parse("custom:a.imenu_photo[3]=Image size")
    assert a.banks == ["A"] and a.index == 3 and a.value == "Image size"
    a = Assignment.parse("name:B=Birds")
    assert a.block == "name" and a.banks == ["B"] and a.value == "Birds"
    a = Assignment.parse("global.file_naming_photo=ABC")
    assert a.block == "global" and a.banks == [None]
    with pytest.raises(ValueError):
        Assignment.parse("custom.self_timer_delay=5s")  # missing bank
    with pytest.raises(ValueError):
        Assignment.parse("nonsense")


def test_set_self_timer_single_change(user_bin):
    z = Z8File.load(user_bin)
    edited = z.copy()
    log = apply_assignments(edited, ["custom:C.self_timer_delay=5s"])
    assert log == ["custom:C.self_timer_delay: '2 s' -> '5 s'"]
    edited.update_crc()
    changes = diff(z, edited)
    assert [(c.where, c.what, c.a, c.b) for c in changes if c.what != "crc16"] == [("custom:C", "self_timer_delay", "2 s", "5 s")]
    assert changes[-1].what == "crc16"
    assert edited.crc_ok


@pytest.mark.parametrize("value", ["5 s", "5s", "1", 1])
def test_set_accepts_label_and_code(user_bin, value):
    z = Z8File.load(user_bin)
    z.set("custom", "C", "self_timer_delay", value)
    assert z.field_raw("custom", "C", __import__("z8cfg.fieldmap", fromlist=["x"]).field_by_name("custom", "self_timer_delay")) == 1


def test_set_rejects_unknown_label(user_bin):
    z = Z8File.load(user_bin)
    with pytest.raises(ValueError):
        z.set("custom", "C", "self_timer_delay", "7 s")
    with pytest.raises(KeyError):
        z.set("custom", "C", "no_such_field", 1)


def test_set_shutter_and_fps_and_buttons(user_bin):
    z = Z8File.load(user_bin)
    apply_assignments(z, ["photo:B.iso_auto_min_shutter=1/250 s", "custom:D.cl_fps=4 fps", "custom:A.fn2=Image Area",
                          "custom:A.max_continuous_release=No Limit", "custom:B.imenu_photo[1]=Image quality", "name:D=Birds"])
    assert z.get("photo", "B", "iso_auto_min_shutter") == "1/250 s"
    assert z.get("custom", "D", "cl_fps") == "4 fps"
    assert z.get("custom", "A", "fn2") == "Image Area"
    assert z.get("custom", "A", "max_continuous_release") == "No Limit"
    assert z.get("custom", "B", "imenu_photo")[1] == "Image quality"
    assert z.bank_names() == ["Son", "Product Tripod", "Product Handheld", "Birds"]
    assert z.bank_names(2)[3] == "Birds"


def test_diff_reports_unknown_slots(user_bin):
    z = Z8File.load(user_bin)
    other = z.copy()
    off = other.block_base("photo", "B") + 1000  # an unmapped slot
    other.write_i32(off, 77)
    other.update_crc()
    changes = [c for c in diff(z, other) if c.what != "crc16"]
    assert len(changes) == 1
    assert changes[0].where == "photo:B" and not changes[0].known and "0x003E8" in changes[0].what


def test_diff_between_users_files():
    import glob
    import os

    others = sorted(glob.glob(os.path.join(os.path.dirname(__file__), "..", "samples", "others", "*.BIN")))
    if not others:
        pytest.skip("no other users' files")
    a = Z8File.load(os.path.join(os.path.dirname(__file__), "..", "samples", "NCSET012.BIN"))
    b = Z8File.load(others[0])
    changes = diff(a, b)
    assert any(c.where == "bank_names" for c in changes)
    assert any(c.known for c in changes) and any(not c.known for c in changes)
