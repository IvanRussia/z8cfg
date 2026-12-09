"""Cross-check bank contents against EXIF of frames shot with the camera.

ExifTool is run as ``exiftool -j -n -G1 -a -s FILES``; each frame tells which photo
shooting bank and custom settings bank were active, and every field that carries an
``exif`` tag is compared with the stored value of that bank.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from dataclasses import dataclass, field
from typing import Any

from . import fieldmap as fm
from .layout import BANK_LETTERS
from .model import Z8File

PHOTO_BANK_TAG = "Nikon:PhotoShootingMenuBank"
CUSTOM_BANK_TAG = "NikonCustom:CustomSettingsBank"


def find_exiftool(explicit: str | None = None) -> str:
    cand = explicit or os.environ.get("EXIFTOOL") or shutil.which("exiftool")
    if not cand:
        raise FileNotFoundError("exiftool not found; install it (brew install exiftool) or pass --exiftool")
    return cand


def exiftool_version(exe: str) -> str:
    return subprocess.run([exe, "-ver"], check=True, capture_output=True, text=True).stdout.strip()


def read_exif(files: list[str], exiftool: str | None = None) -> list[dict]:
    """Numeric (-n) EXIF of *files* grouped by family-1 group names."""
    exe = find_exiftool(exiftool)
    args = [exe, "-j", "-n", "-G1", "-a", "-s", "-q", *files]
    res = subprocess.run(args, capture_output=True, text=True)
    if res.returncode not in (0, 1):  # 1 = minor warnings
        raise RuntimeError(f"exiftool failed ({res.returncode}): {res.stderr.strip()}")
    return json.loads(res.stdout) if res.stdout.strip() else []


def load_exif_json(path: str) -> list[dict]:
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


@dataclass
class Check:
    frame: str
    block: str
    bank: str
    field: str
    exif_tag: str
    exif_value: Any
    expected_raw: Any
    stored_raw: Any
    stored_value: Any
    ok: bool


@dataclass
class VerifyResult:
    checks: list[Check] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)   # frames without bank tags

    @property
    def ok(self) -> bool:
        return all(c.ok for c in self.checks) and bool(self.checks)

    def summary(self) -> str:
        n_ok = sum(c.ok for c in self.checks)
        n_bad = len(self.checks) - n_ok
        photo_banks = sorted({c.bank for c in self.checks if c.block == "photo"})
        custom_banks = sorted({c.bank for c in self.checks if c.block == "custom"})
        frames = len({c.frame for c in self.checks})
        return (f"{n_ok} checks OK, {n_bad} mismatches over {frames} frames "
                f"(photo banks {''.join(photo_banks) or '-'}, custom banks {''.join(custom_banks) or '-'}), "
                f"{len(self.skipped)} frames skipped")


def _bank_letter(v: Any) -> str | None:
    if v is None:
        return None
    s = str(v).strip()
    if s in BANK_LETTERS:
        return s
    if s.isdigit() and 0 <= int(s) < 4:
        return BANK_LETTERS[int(s)]
    return None


def verify(z: Z8File, frames: list[dict]) -> VerifyResult:
    result = VerifyResult()
    for frame in frames:
        name = os.path.basename(frame.get("SourceFile", "?"))
        pb = _bank_letter(frame.get(PHOTO_BANK_TAG))
        cb = _bank_letter(frame.get(CUSTOM_BANK_TAG))
        if pb is None and cb is None:
            result.skipped.append(name)
            continue
        for block, bank in (("photo", pb), ("exposure", pb), ("custom", cb)):
            if bank is None:
                continue
            for f in fm.fields_of(block):
                if not f.exif or f.exif not in frame:
                    continue
                if f.exif_when is not None and not f.exif_when(frame):
                    continue
                exif_value = frame[f.exif]
                try:
                    expected = f.exif_to_raw(exif_value)
                except Exception:  # noqa: BLE001 - keep going, report as mismatch
                    expected = exif_value
                stored_raw = z.field_raw(block, bank, f)
                ok = stored_raw == expected
                if not ok and isinstance(expected, str):
                    # label-level comparison for EXIF tags that have no numeric code
                    ok = str(f.codec.decode(stored_raw)).strip().lower() == expected.strip().lower()
                result.checks.append(Check(name, block, bank, f.name, f.exif, exif_value, expected, stored_raw, f.codec.decode(stored_raw), ok))
    return result


def format_report(z: Z8File, result: VerifyResult, verbose: bool = False) -> str:
    lines = []
    by_frame: dict[str, list[Check]] = {}
    for c in result.checks:
        by_frame.setdefault(c.frame, []).append(c)
    for frame, checks in by_frame.items():
        pb = next((c.bank for c in checks if c.block == "photo"), "-")
        cb = next((c.bank for c in checks if c.block == "custom"), "-")
        bad = [c for c in checks if not c.ok]
        status = "OK " if not bad else "BAD"
        lines.append(f"{status} {frame}: photo bank {pb}, custom bank {cb}: {len(checks) - len(bad)}/{len(checks)} fields match")
        for c in checks if verbose else bad:
            mark = "   ok " if c.ok else "   !! "
            lines.append(f"{mark}{c.block}:{c.bank}.{c.field} file={c.stored_value!r} (raw {c.stored_raw}) exif {c.exif_tag}={c.exif_value!r} (expects raw {c.expected_raw!r})")
    for s in result.skipped:
        lines.append(f"--  {s}: no bank tags in EXIF, skipped")
    lines.append(result.summary())
    return "\n".join(lines)
