"""YAML serialisation of the dump dictionary."""

from __future__ import annotations

import yaml


class _Dumper(yaml.SafeDumper):
    pass


def _repr_str(dumper, data):
    # keep hex blobs and labels on one line; use quotes where YAML would mangle them
    style = None
    if data == "" or data[:1] in "0123456789-+." or data.lower() in ("yes", "no", "on", "off", "true", "false", "null"):
        style = "'"
    return dumper.represent_scalar("tag:yaml.org,2002:str", data, style=style)


_Dumper.add_representer(str, _repr_str)


def _repr_list(dumper, data):
    # short lists of scalars inline
    if len(data) <= 16 and all(isinstance(x, (int, float, str)) and not isinstance(x, bool) for x in data):
        return dumper.represent_sequence("tag:yaml.org,2002:seq", data, flow_style=True)
    return dumper.represent_sequence("tag:yaml.org,2002:seq", data, flow_style=False)


_Dumper.add_representer(list, _repr_list)


def dumps(d: dict) -> str:
    return yaml.dump(d, Dumper=_Dumper, sort_keys=False, allow_unicode=True, width=120)


def loads(text: str) -> dict:
    return yaml.safe_load(text)


def dump_file(d: dict, path: str) -> None:
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(dumps(d))


def load_file(path: str) -> dict:
    with open(path, "r", encoding="utf-8") as fh:
        return loads(fh.read())
