import glob
import os
import shutil

import pytest

from z8cfg.model import Z8File
from z8cfg.verify import exiftool_version, find_exiftool, format_report, load_exif_json, read_exif, verify

from conftest import ROOT


def test_verify_all_known_fields_against_frames(user_bin, exif_json):
    z = Z8File.load(user_bin)
    frames = load_exif_json(exif_json)
    assert len(frames) == 17
    res = verify(z, frames)
    bad = [c for c in res.checks if not c.ok]
    assert not bad, format_report(z, res)
    assert res.ok and not res.skipped
    # every bank of each kind was exercised and every exif-mapped field was checked
    assert {c.bank for c in res.checks if c.block == "photo"} == set("ABCD")
    assert {c.bank for c in res.checks if c.block == "custom"} == set("ABCD")
    combos = {(c.frame) for c in res.checks}
    assert len(combos) == 17
    checked_fields = {(c.block, c.field) for c in res.checks}
    from z8cfg import fieldmap as fm

    for block in ("photo", "exposure", "custom"):
        for f in fm.fields_of(block):
            if f.exif:
                assert (block, f.name) in checked_fields, f"{block}.{f.name} never checked"


def test_verify_detects_a_changed_value(user_bin, exif_json):
    z = Z8File.load(user_bin)
    z.set("custom", "C", "self_timer_delay", "5 s")
    res = verify(z, load_exif_json(exif_json))
    bad = [c for c in res.checks if not c.ok]
    assert bad and all(c.block == "custom" and c.bank == "C" and c.field == "self_timer_delay" for c in bad)
    assert len(bad) == 4  # the four frames shot with custom bank C (photo banks A-D)


@pytest.mark.skipif(shutil.which("exiftool") is None, reason="exiftool not installed")
def test_verify_with_real_exiftool_one_frame(user_bin):
    nefs = sorted(glob.glob(os.path.join(ROOT, "samples", "DSC_*.NEF")))
    if not nefs:
        pytest.skip("no NEF frames")
    exe = find_exiftool()
    assert float(exiftool_version(exe).split(".")[0]) >= 13
    frames = read_exif(nefs[:1], exe)
    res = verify(Z8File.load(user_bin), frames)
    assert res.checks and res.ok, format_report(Z8File.load(user_bin), res)
