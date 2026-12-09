import glob
import os

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
USER_BIN = os.path.join(ROOT, "samples", "NCSET012.BIN")
EXIF_JSON = os.path.join(ROOT, "analysis", "exif_raw_all.json")


def all_sample_bins() -> list[str]:
    return sorted(glob.glob(os.path.join(ROOT, "samples", "*.BIN")) + glob.glob(os.path.join(ROOT, "samples", "others", "*.BIN")))


@pytest.fixture
def user_bin() -> str:
    if not os.path.exists(USER_BIN):
        pytest.skip("samples/NCSET012.BIN missing")
    return USER_BIN


@pytest.fixture
def exif_json() -> str:
    if not os.path.exists(EXIF_JSON):
        pytest.skip("analysis/exif_raw_all.json missing")
    return EXIF_JSON
