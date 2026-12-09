import os

import pytest

from z8cfg import fieldmap as fm
from z8cfg.model import Z8File
from z8cfg.ops import apply_assignments, diff

from conftest import ROOT


def _load(rel: str) -> Z8File:
    path = os.path.join(ROOT, rel)
    if not os.path.exists(path):
        pytest.skip(f"{rel} missing")
    return Z8File.load(path)


@pytest.mark.parametrize("rel, photo, custom", [
    ("samples/NCSET012.BIN", "B", "B"),
    ("samples/NCSET012_v1_camera.BIN", "A", "A"),
    ("samples/others/NCSET012_nossie_github.BIN", "B", "B"),
])
def test_active_banks_and_copy_in_sync(rel, photo, custom):
    z = _load(rel)
    assert z.active_bank("photo") == photo == z.active_bank("exposure")
    assert z.active_bank("custom") == custom
    # in files saved by the camera every known field of the active bank equals its copy
    assert z.current_conflicts() == []


def test_copy_layout_matches_active_bank_fields():
    z = _load("samples/NCSET012_v1_camera.BIN")
    for f in fm.fields_of("active_photo"):
        assert z.get("active_photo", None, f.name) == z.get("photo", "A", f.name), f.name
    assert {"nef_compression", "af_area_mode", "flicker_reduction", "subject_detection", "video_af_area_mode"} <= {f.name for f in fm.fields_of("active_photo")}
    assert z.get("active_exposure", None, "shutter") == "1/500 s"
    assert z.get("active_exposure", None, "exposure_mode") == "M"


def test_v1_conflicts_are_the_values_the_camera_restored():
    v1 = _load("out/v1/NCSET012.BIN")
    cam = _load("samples/NCSET012_v1_camera.BIN")
    photo = {(name, copy_value) for block, bank, name, _, copy_value in v1.current_conflicts() if block == "photo" and bank == "B"}
    assert {name for name, _ in photo} == {"nef_compression", "af_area_mode", "subject_detection"}
    for name, copy_value in photo:
        assert cam.get("photo", "B", name) == copy_value  # what the camera saved after loading v1


def test_set_writes_copy_only_for_the_active_bank():
    z = _load("samples/NCSET012_v1_camera.BIN")
    log = apply_assignments(z, ["photo:A.flicker_reduction=Off", "photo:B.flicker_reduction=Off", "custom:A.cl_fps=12 fps"])
    assert "also written" in log[0] and "also written" not in log[1] and "also written" in log[2]
    assert z.get("active_photo", None, "flicker_reduction") == "Off"
    assert z.get("active_custom", None, "cl_fps") == "12 fps"
    assert z.current_conflicts() == []


def test_plain_set_leaves_a_conflict_and_sync_fixes_it():
    z = _load("samples/NCSET012_v1_camera.BIN")
    z.set("photo", "A", "af_area_mode", "Single")
    assert z.current_conflicts() == [("photo", "A", "af_area_mode", "Single", "Dynamic")]
    before = z.copy()
    fixed = z.sync_current()
    assert len(fixed) == 1 and z.current_conflicts() == []
    changes = [(c.where, c.what, c.a, c.b) for c in diff(before, z)]
    assert changes == [("global.active_photo", "af_area_mode", "Dynamic", "Single")]


def test_exposure_fields_and_mirror_slot():
    z = _load("samples/NCSET012.BIN")
    assert [z.get("exposure", b, "exposure_mode") for b in "ABCD"] == ["S", "M", "A", "A"]
    assert z.get("exposure", "A", "shutter") == "1/500 s"
    assert [z.get("exposure", b, "aperture") for b in "BCD"] == ["f/8", "f/13", "f/4"]
    z.set("exposure", "C", "shutter", "1/60 s")
    base = z.block_base("exposure", "C")
    assert z.read_i32(base) == 144 and z.read_i32(base + 24) == 4 * 144


def test_exposure_edit_of_active_bank_goes_into_copy():
    z = _load("samples/NCSET012_v1_camera.BIN")
    log = apply_assignments(z, ["exposure:A.aperture=f/2.8"])
    assert "also written" in log[0]
    assert z.get("active_exposure", None, "aperture") == "f/2.8"


def test_v3_build():
    v2, v3 = _load("out/v2/NCSET012.BIN"), _load("out/v3/NCSET012.BIN")
    assert v3.crc_ok and not v3.problems() and v3.current_conflicts() == []
    changes = {(c.where, c.what, c.a, c.b) for c in diff(v2, v3) if c.what != "crc16"}
    assert changes == {
        ("global.active_photo", "flicker_reduction", "On", "Off"),
        ("global.active_photo", "af_area_mode", "Dynamic", "Auto"),
        ("photo:A", "flicker_reduction", "On", "Off"),
        ("photo:C", "af_area_mode", "Wide (S)", "Single"),
        ("photo:D", "iso_auto_min_shutter", "1/4000 s", "1/250 s"),
    }
