import hashlib
import os

import pytest

from z8cfg.cli import main
from z8cfg.model import Z8File


def test_info(user_bin, capsys):
    assert main(["info", user_bin]) == 0
    out = capsys.readouterr().out
    assert "firmware:        03.10" in out and "0xABFE" in out and "'Son'" in out and "matches the known" in out


def test_dump_build_cli_roundtrip(user_bin, tmp_path, capsys):
    yml = tmp_path / "dump.yaml"
    out = tmp_path / "out" / "NCSET012.BIN"
    assert main(["dump", user_bin, str(yml)]) == 0
    assert main(["build", str(yml), str(out)]) == 0
    assert hashlib.sha256(out.read_bytes()).hexdigest() == Z8File.load(user_bin).sha256()


def test_set_and_diff_cli(user_bin, tmp_path, capsys):
    out = tmp_path / "t" / "NCSET012.BIN"
    assert main(["set", user_bin, "--out", str(out), "custom:C.self_timer_delay=5s"]) == 0
    capsys.readouterr()
    rc = main(["diff", user_bin, str(out)])
    text = capsys.readouterr().out
    assert rc == 1
    assert "self_timer_delay" in text and "'2 s' -> '5 s'" in text
    assert "1 difference(s): 1 in known fields, 0 in unknown slots" in text
    assert main(["diff", user_bin, user_bin]) == 0


def test_refuses_writing_into_originals(user_bin, tmp_path):
    target = tmp_path / "originals" / "NCSET012.BIN"
    with pytest.raises(SystemExit):
        main(["set", user_bin, "--out", str(target), "custom:C.self_timer_delay=5s"])
    assert not target.exists()


def test_fields_listing(capsys):
    assert main(["fields", "custom"]) == 0
    out = capsys.readouterr().out
    assert "self_timer_delay" in out and "[verified]" in out


def test_verify_cli_with_json(user_bin, exif_json, capsys):
    assert main(["verify", user_bin, "--exif-json", exif_json]) == 0
    out = capsys.readouterr().out
    assert "0 mismatches" in out
