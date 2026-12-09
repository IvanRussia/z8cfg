# z8cfg — read and edit Nikon Z8 settings files (NCSET012.BIN)

`z8cfg` parses the `NCSET012.BIN` file a Nikon Z8 (firmware 3.1x) writes with
*Setup → Save/load menu settings → Save menu settings*, shows its contents by field name,
changes individual settings, and rebuilds the file with a correct checksum.

This is an independent hobby project. It is not affiliated with or endorsed by Nikon.
**Use at your own risk and always keep a camera-saved backup of your own settings.**

## What is in this repository

| Path | Contents |
|---|---|
| `settings/NCSET012.BIN` | A ready-to-load Z8 configuration: four banks (Kids, Product Tripod, Product Handheld, General) |
| `settings/Nikon-Z8-cheat-sheet.pdf` | Two-page printable guide to that configuration (Letter; `-A4` for A4) |
| `z8cfg/` | The Python package and command-line tool |
| `docs/format.md` | Notes on the file format (currently in Russian) |
| `tests/` | Test suite; tests that need the original sample files skip when those are absent |

## Loading the settings file

1. Back up your own settings: *Setup → Save/load menu settings → Save menu settings*, then copy `NCSET012.BIN` off the card.
2. Copy `settings/NCSET012.BIN` to the top level of a card without renaming it.
3. With that card in the primary slot: *Setup → Save/load menu settings → Load menu settings*.

The file was saved by the camera on firmware C 3.12; only the name of bank A was edited afterwards. It only loads into a Z8.

## Install

Python 3.11 or newer. ExifTool 13 or newer is needed only for `verify`.

```bash
python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'
```

## Use

```bash
z8cfg info settings/NCSET012.BIN            # header, firmware, checksum, bank names
z8cfg dump settings/NCSET012.BIN out.yaml   # full reversible dump
z8cfg fields                                # known fields and how well each is confirmed
z8cfg set in.BIN custom:C.self_timer_delay=5s --out out.BIN
z8cfg diff a.BIN b.BIN
z8cfg build out.yaml new.BIN                # rebuild, recomputing the checksum
z8cfg verify new.BIN --nef 'frames/*.NEF'   # compare with EXIF of frames shot after loading
```

Run `z8cfg <command> -h` for the exact arguments.

## Format in brief

- 340,346 bytes, little-endian; a table near the start gives every section offset.
- Last two bytes: CRC-16/XMODEM (poly 0x1021, init 0) over the rest, big-endian.
- Four photo shooting menu banks (19,992 bytes) and four custom settings banks (2,468 bytes), values as 32-bit integers.
- Per-bank exposure mode, shutter speed and aperture sit in separate 44-byte records.
- A copy of the active settings is stored outside the banks and must be kept in sync.

Fields are graded verified, likely or unknown. Verified fields match the EXIF of test frames shot
in all 16 photo-bank and custom-bank combinations. Unknown slots are preserved untouched.
Not yet located: Auto ISO maximum, the "Auto" minimum shutter value, My Menu, video banks.

## Credits

Field names and value tables are derived from [ExifTool](https://exiftool.org/) by Phil Harvey.
The Z5 notes in [foxox/nzconfigtools](https://github.com/foxox/nzconfigtools) gave the first clues
about the checksum.

## License

MIT, see `LICENSE`.
