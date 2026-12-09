"""Command line interface: z8cfg info | dump | build | set | diff | verify | fields."""

from __future__ import annotations

import argparse
import glob
import os
import sys

from . import __version__, fieldmap as fm, yamlio
from .layout import BANK_LETTERS, SUPPORTED_FIRMWARE_PREFIX
from .model import BuildError, Z8File
from .ops import apply_assignments, diff
from .verify import exiftool_version, find_exiftool, format_report, load_exif_json, read_exif, verify


def _load(path: str) -> Z8File:
    try:
        return Z8File.load(path)
    except (OSError, ValueError) as e:
        sys.exit(f"error: cannot read {path}: {e}")


def _refuse_originals(path: str) -> None:
    parts = os.path.normpath(os.path.abspath(path)).split(os.sep)
    if "originals" in parts:
        sys.exit("error: refusing to write inside an 'originals' directory")


def cmd_info(args) -> int:
    z = _load(args.file)
    h = z.header
    model = h.magic[8:16].rstrip(b"\0").decode("ascii", "replace")
    print(f"file:            {args.file} ({len(z.data)} bytes)")
    print(f"model:           {model}")
    print(f"firmware:        {h.firmware}")
    print(f"format version:  {h.format_version}")
    print(f"crc16/xmodem:    stored 0x{z.crc_stored:04X}, computed 0x{z.crc_computed:04X} -> {'ok' if z.crc_ok else 'BAD'}")
    print(f"sha256:          {z.sha256()}")
    print(f"photo banks:     {h.photo_banks} x {h.photo_bank_size} bytes")
    print(f"custom banks:    {h.custom_banks} x {h.custom_bank_size} bytes")
    print(f"descriptors:     {h.descriptors} x {h.descriptor_size} bytes")
    names = z.bank_names(1)
    names2 = z.bank_names(2)
    for i, b in enumerate(BANK_LETTERS):
        extra = "" if names2[i] == names[i] else f"   (second copy: {names2[i]!r})"
        print(f"bank {b} name:     {names[i]!r}{extra}")
    probs = z.problems()
    print("layout:          " + ("matches the known FW 3.1x layout" if not probs else "DIFFERS: " + "; ".join(probs)))
    if not probs:
        print(f"active banks:    photo {z.active_bank('photo') or '?'}, custom {z.active_bank('custom') or '?'} (from the current-settings copy)")
        _print_conflicts(z)
    return 0 if z.crc_ok and not probs else 1


def _print_conflicts(z: Z8File) -> None:
    conflicts = z.current_conflicts()
    if not conflicts:
        print("current copy:    in sync with the active banks")
        return
    print("current copy:    DIFFERS from the active banks; the camera would restore these on load:")
    for block, bank, name, value, copy_value in conflicts:
        print(f"                 {block}:{bank}.{name}: bank {value!r}, copy {copy_value!r}")
    print("                 fix with: z8cfg sync FILE --out OUT.BIN")


def cmd_dump(args) -> int:
    z = _load(args.file)
    d = z.to_dict()
    if args.out == "-":
        sys.stdout.write(yamlio.dumps(d))
    else:
        _refuse_originals(args.out)
        os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
        yamlio.dump_file(d, args.out)
        print(f"wrote {args.out}")
    return 0


def _firmware_warning(firmware: str, label: str) -> None:
    if not str(firmware).startswith("03.1"):
        print(f"warning: {label} comes from firmware {firmware!r}, not 3.1x; the camera may reject or misread it", file=sys.stderr)


def cmd_build(args) -> int:
    d = yamlio.load_file(args.yaml)
    try:
        z = Z8File.from_dict(d, force=args.force)
    except (BuildError, KeyError, ValueError) as e:
        sys.exit(f"error: {e}")
    _firmware_warning(d.get("source", {}).get("firmware", z.header.firmware), "the YAML source")
    if args.sync_current:
        for block, bank, name, value, copy_value in z.sync_current():
            print(f"current copy: {block}:{bank}.{name}: {copy_value!r} -> {value!r}")
    elif z.current_conflicts():
        print("warning: an active bank differs from the current-settings copy; rebuild with --sync-current", file=sys.stderr)
    _refuse_originals(args.out)
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    z.save(args.out)
    print(f"wrote {args.out}: {len(z.data)} bytes, crc16 0x{z.crc_stored:04X}, sha256 {z.sha256()}")
    return 0


def cmd_sync(args) -> int:
    z = _load(args.file)
    probs = z.problems()
    if probs:
        sys.exit("error: refusing to edit a file whose layout differs from FW 3.1x:\n  " + "\n  ".join(probs))
    fixed = z.sync_current()
    for block, bank, name, value, copy_value in fixed:
        print(f"current copy: {block}:{bank}.{name}: {copy_value!r} -> {value!r}")
    if not fixed:
        print("current copy already in sync with the active banks")
    _refuse_originals(args.out)
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    z.save(args.out)
    print(f"wrote {args.out}: crc16 0x{z.crc_stored:04X}, sha256 {z.sha256()}")
    return 0


def cmd_set(args) -> int:
    z = _load(args.file)
    src_fw = z.header.firmware
    if not args.force:
        probs = z.problems()
        if probs:
            sys.exit("error: refusing to edit a file whose layout differs from FW 3.1x:\n  " + "\n  ".join(probs))
    try:
        log = apply_assignments(z, args.assignments)
    except (ValueError, KeyError) as e:
        sys.exit(f"error: {e}")
    for line in log:
        print(line)
    _print_conflicts(z)
    _firmware_warning(src_fw, "the source file")
    _refuse_originals(args.out)
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    z.save(args.out)
    print(f"wrote {args.out}: crc16 0x{z.crc_stored:04X}, sha256 {z.sha256()}")
    return 0


def cmd_diff(args) -> int:
    za, zb = _load(args.a), _load(args.b)
    changes = diff(za, zb)
    if not args.all:
        changes = [c for c in changes if c.what != "crc16"]
    for c in changes:
        print(c)
    n_known = sum(c.known for c in changes)
    print(f"{len(changes)} difference(s): {n_known} in known fields, {len(changes) - n_known} in unknown slots")
    return 0 if not changes else 1


def _expand(patterns: list[str]) -> list[str]:
    files: list[str] = []
    for p in patterns:
        hits = sorted(glob.glob(p))
        files.extend(hits if hits else [p])
    return files


def cmd_verify(args) -> int:
    z = _load(args.file)
    if args.exif_json:
        frames = load_exif_json(args.exif_json)
    else:
        if not args.nef:
            sys.exit("error: give --nef FILES... or --exif-json FILE")
        files = _expand(args.nef)
        try:
            exe = find_exiftool(args.exiftool)
            ver = exiftool_version(exe)
        except (FileNotFoundError, OSError) as e:
            sys.exit(f"error: {e}")
        if float(ver.split(".")[0]) < 13:
            print(f"warning: exiftool {ver} is older than 13; Z8 firmware 3.x tags may be missing", file=sys.stderr)
        frames = read_exif(files, exe)
    result = verify(z, frames)
    print(format_report(z, result, verbose=args.verbose))
    return 0 if result.ok else 1


def cmd_fields(args) -> int:
    blocks = [args.block] if args.block else ["photo", "exposure", "custom", "global"]
    for block in blocks:
        print(f"## {block}")
        for f in fm.fields_of(block):
            extra = f" x{f.count}" if f.count > 1 else ""
            exif = f"  exif={f.exif}" if f.exif else ""
            print(f"  {f.offset:>6}  {f.name:<34} {f.codec.describe():<44}{extra:<4} [{f.confidence}]{exif}  {f.menu}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="z8cfg", description="Nikon Z8 NCSET012.BIN settings file tool")
    p.add_argument("--version", action="version", version=f"z8cfg {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("info", help="header, firmware, CRC and bank names")
    s.add_argument("file")
    s.set_defaults(func=cmd_info)

    s = sub.add_parser("dump", help="full reversible dump to YAML")
    s.add_argument("file")
    s.add_argument("out", help="output .yaml ('-' for stdout)")
    s.set_defaults(func=cmd_dump)

    s = sub.add_parser("build", help="rebuild a .BIN from a YAML dump (recomputes CRC)")
    s.add_argument("yaml")
    s.add_argument("out")
    s.add_argument("--force", action="store_true", help="build even if the layout differs from FW 3.1x")
    s.add_argument("--sync-current", action="store_true", help="copy known fields of the active banks into the current-settings copy")
    s.set_defaults(func=cmd_build)

    s = sub.add_parser("sync", help="make the current-settings copy match the active banks")
    s.add_argument("file")
    s.add_argument("--out", required=True)
    s.set_defaults(func=cmd_sync)

    s = sub.add_parser("set", help="change fields by name: custom:C.self_timer_delay=5s ...")
    s.add_argument("file")
    s.add_argument("--out", required=True)
    s.add_argument("--force", action="store_true")
    s.add_argument("assignments", nargs="+", metavar="BLOCK:BANK.field=value")
    s.set_defaults(func=cmd_set)

    s = sub.add_parser("diff", help="differences between two files")
    s.add_argument("a")
    s.add_argument("b")
    s.add_argument("--all", action="store_true", help="also report the CRC trailer")
    s.set_defaults(func=cmd_diff)

    s = sub.add_parser("verify", help="compare bank contents with EXIF of frames")
    s.add_argument("file")
    s.add_argument("--nef", nargs="*", help="NEF/JPG files or globs")
    s.add_argument("--exif-json", help="use a saved 'exiftool -j -n -G1 -a -s' dump instead of running exiftool")
    s.add_argument("--exiftool", help="path to the exiftool binary")
    s.add_argument("-v", "--verbose", action="store_true")
    s.set_defaults(func=cmd_verify)

    s = sub.add_parser("fields", help="list known fields")
    s.add_argument("block", nargs="?", choices=["photo", "exposure", "custom", "global"])
    s.set_defaults(func=cmd_fields)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except BrokenPipeError:  # e.g. `z8cfg dump FILE - | head`
        return 0


if __name__ == "__main__":
    sys.exit(main())
