"""Access to ExifTool's Nikon Z8 lookup tables shipped as JSON in ``z8cfg/data/exiftool``.

The JSON files are produced by ``tools/dump_exiftool_tables.pl`` (tag tables with
their PrintConv hashes) and ``tools/extract_exiftool_hashes.py`` (file-scoped
``my %name`` hashes). z8cfg never invents value codes: every enum label comes from
these files, and codes that ExifTool does not know are shown as plain integers.
"""

from __future__ import annotations

import json
from functools import lru_cache
from importlib import resources


@lru_cache(maxsize=None)
def _load(name: str):
    with resources.files("z8cfg.data.exiftool").joinpath(name).open("r", encoding="utf-8") as fh:
        return json.load(fh)


def _numeric_keys(d: dict) -> dict[int, str]:
    out: dict[int, str] = {}
    for k, v in d.items():
        try:
            f = float(k)
        except ValueError:
            continue  # OTHER, BITMASK, ...
        if f != int(f):
            continue  # 37.5 => '1/6000 s' and friends have no integer code
        out[int(f)] = str(v)
    return out


@lru_cache(maxsize=None)
def tag_table(table: str) -> list[dict]:
    """Rows of an ExifTool tag table, e.g. ``'NikonCustom_SettingsZ8'``."""
    return _load(f"{table}.json")


@lru_cache(maxsize=None)
def printconv(table: str, tag: str) -> dict[int, str]:
    """PrintConv hash of *tag* in *table* as {code: label}."""
    for row in tag_table(table):
        if row["name"] == tag and isinstance(row.get("PrintConv"), dict):
            return _numeric_keys(row["PrintConv"])
    raise KeyError(f"{table}:{tag} has no PrintConv hash")


@lru_cache(maxsize=None)
def lexical(name: str) -> dict[int, str]:
    """A file-scoped hash from Nikon.pm/NikonCustom.pm, e.g. ``'Nikon::aFAreaModeZ9'``."""
    return _numeric_keys(_load("lexical_hashes.json")[name])


def buttons_z8() -> dict[int, str]:
    """Button-role codes (ExifTool %buttonsZ8, via the Func1Button PrintConv)."""
    return printconv("NikonCustom_SettingsZ8", "Func1Button")


def settings_z8_rows() -> list[dict]:
    return tag_table("NikonCustom_SettingsZ8")


def menu_settings_z8_rows() -> list[dict]:
    return tag_table("Nikon_MenuSettingsZ8") + tag_table("Nikon_MenuSettingsZ8v2")
