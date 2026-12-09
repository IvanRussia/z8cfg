"""Field map: what is known about the contents of each block of NCSET012.BIN.

Confidence levels
-----------------
* ``verified`` - value in the file matched EXIF of control frames shot with the
  same camera for every bank, or the encoding was proven byte-for-byte.
* ``likely``   - strong circumstantial evidence (neighbouring verified fields,
  value matches a constant EXIF tag, same pattern in other users' files).
* ``unknown``  - placeholder / hypothesis only.

Offsets are relative to the start of the block. Blocks:

* ``photo``    - a photo shooting menu bank (header @40 bytes long, 4 banks)
* ``custom``   - a custom settings bank (header @84 bytes long, 4 banks)
* ``exposure`` - exposure of a photo shooting bank: descriptors 0-3 (header @64..@76)
* ``global``   - area0, the first settings area (header @36 .. 4556)

The global area holds the camera's *current* settings: a copy of the active
photo bank, of the active custom bank and of the active bank's exposure. They
are exposed as the pseudo-blocks ``active_photo``, ``active_custom`` and
``active_exposure`` and reuse the bank field maps. On loading a file the camera
takes the current settings from these copies and writes them back into the
active banks, so an edit of an active bank must be made in its copy as well.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Callable

from . import codecs as C

VERIFIED = "verified"
LIKELY = "likely"
UNKNOWN = "unknown"


@dataclass(frozen=True)
class Field:
    name: str
    offset: int
    codec: C.Codec
    size: int = 4
    count: int = 1                    # >1 for arrays of consecutive slots
    exif: str | None = None           # ExifTool tag (group1:Name) holding the same setting
    exif_conv: Callable[[Any], Any] | None = None  # EXIF (-n) value -> stored value
    confidence: str = VERIFIED
    menu: str = ""                    # camera menu item
    note: str = ""
    mirrors: tuple[tuple[int, int], ...] = ()  # (offset, factor): slots that always hold factor x raw
    exif_when: Callable[[dict], bool] | None = None  # verify only frames for which this is true

    @property
    def end(self) -> int:
        return self.offset + self.size * self.count

    def exif_to_raw(self, value: Any) -> Any:
        return self.exif_conv(value) if self.exif_conv else value


# ---------------------------------------------------------------------------
# codecs built from ExifTool tables
# ---------------------------------------------------------------------------

def _pc(tag: str, table: str = "NikonCustom_SettingsZ8", **kw) -> C.EnumCodec:
    return C.enum_from_printconv(table, tag, **kw)


def _menu(tag: str, **kw) -> C.EnumCodec:
    return C.enum_from_printconv("Nikon_MenuSettingsZ8", tag, **kw)


def _lex(name: str, **kw) -> C.EnumCodec:
    return C.enum_from_lexical(name, **kw)


INT = C.IntCodec()
OFF_ON = C.BoolCodec()
BUTTONS = _pc("Func1Button")
SHUTTER = C.Shutter24Codec()
FPS = C.FpsCodec()
MONITOR_OFF = _pc("PlaybackMonitorOffTime")

# i-menu tile codes. Not in ExifTool; the codes below were taken from the user's
# own i-menu layout cross-checked with the menu as displayed on the camera (the
# default photo i-menu of the Z8) and the public Z5/Z6/Z7 tile table that uses the
# same numbering. Anything else is shown as a number.
IMENU_TILES = {
    1: "AF-area mode",
    8: "Microphone sensitivity",
    10: "Wind noise reduction",
    15: "Focus mode",
    21: "Image quality",
    22: "Image size",
    28: "Image area",
    31: "Set Picture Control",
    35: "Vibration reduction",
    36: "White balance",
    39: "Memory card info",
    45: "Headphone volume",
    51: "Metering",
    56: "Release mode",
    63: "Frame size/frame rate",
    66: "Shooting mode",
    70: "Photo shooting menu bank",
}
IMENU = C.enum_literal(IMENU_TILES, "i-menu tiles (z8cfg, likely)")

# NEF compression codes as stored in the file differ from ExifTool's NEFCompression
# tag codes; only the two values seen in control frames are known for sure.
NEF_COMPRESSION = C.enum_literal({1: "Lossless", 3: "High Efficiency*"}, "file codes, verified")
HF_FLICKER = C.enum_literal({0: "Off", 2: "On"}, "file codes, verified")
PICTURE_CONTROL = C.enum_literal({0: "Auto", 1: "Neutral"}, "file codes, verified (partial)")


def _minus1(v):
    return int(v) - 1


def _times8(v):
    return int(v) * 8


def _nolimit(v):
    return -1 if str(v).strip().lower() in ("no limit", "-1") else int(v)


# ---------------------------------------------------------------------------
# custom settings bank (2468 bytes = 617 int32 slots)
# ---------------------------------------------------------------------------

CUSTOM_FIELDS: list[Field] = [
    Field("af_c_priority", 0, _pc("AF-CPrioritySelection"), exif="NikonCustom:AF-CPrioritySelection", menu="a1 AF-C priority selection"),
    Field("af_s_priority", 4, _pc("AF-SPrioritySelection"), exif="NikonCustom:AF-SPrioritySelection", menu="a2 AF-S priority selection"),
    Field("blocked_shot_af_response", 8, _pc("BlockShotAFResponse"), exif="NikonCustom:BlockShotAFResponse", menu="a3 Blocked shot AF response"),
    Field("af_activation", 20, _pc("AFActivation"), exif="NikonCustom:AFActivation", menu="a6 AF activation"),
    Field("self_timer_delay", 268, _pc("SelfTimerTime"), exif="NikonCustom:SelfTimerTime", menu="c2 Self-timer: delay"),
    Field("self_timer_shots", 272, INT, exif="NikonCustom:SelfTimerShotCount", menu="c2 Self-timer: number of shots"),
    Field("self_timer_interval", 276, _pc("SelfTimerShotInterval"), exif="NikonCustom:SelfTimerShotInterval", menu="c2 Self-timer: interval between shots"),
    Field("monitor_off_playback", 280, MONITOR_OFF, exif="NikonCustom:PlaybackMonitorOffTime", menu="c3 Power off delay: Playback"),
    Field("monitor_off_menus", 284, MONITOR_OFF, exif="NikonCustom:MenuMonitorOffTime", menu="c3 Power off delay: Menus"),
    Field("monitor_off_picture_review", 288, MONITOR_OFF, exif="NikonCustom:ShootingInfoMonitorOffTime", menu="c3 Power off delay: Picture review", note="camera screen calls this slot Picture review (verified on camera 2026-11-03)"),
    Field("monitor_off_standby_timer", 292, MONITOR_OFF, exif="NikonCustom:ImageReviewMonitorOffTime", menu="c3 Power off delay: Standby timer", note="camera screen calls this slot Standby timer (verified on camera 2026-11-03)"),
    Field("ch_fps", 296, FPS, exif="NikonCustom:CHModeShootingSpeed", exif_conv=_minus1, menu="d1 Continuous shooting speed: CH"),
    Field("cl_fps", 300, FPS, exif="NikonCustom:CLModeShootingSpeed", exif_conv=_minus1, menu="d1 Continuous shooting speed: CL"),
    Field("exposure_delay_ms", 1892, INT, confidence=LIKELY, menu="d5 Exposure delay mode, milliseconds (0 = Off; 1000 = 1 s seen on camera)"),
    Field("cycle_af_area_set", 2272, INT, confidence=LIKELY, menu="f2 Cycle AF-area mode: bitmask of selectable modes (bit1 Single, bit9 3D, bit11 Auto; 3071 = all)"),
    Field("max_continuous_release", 304, C.NoLimitIntCodec(), exif="NikonCustom:MaxContinuousRelease", exif_conv=_nolimit, menu="d2 Maximum shots per burst"),
    Field("imenu_photo", 360, IMENU, count=12, confidence=LIKELY, menu="f1 Customize i menu (photo)", note="12 tiles, left-to-right, top row first"),
    Field("fn1", 408, BUTTONS, exif="NikonCustom:Func1Button", menu="f2 Custom controls (shooting): Fn1 button"),
    Field("fn2", 432, BUTTONS, exif="NikonCustom:Func2Button", menu="f2 Custom controls (shooting): Fn2 button"),
    Field("af_on", 456, BUTTONS, exif="NikonCustom:AFOnButton", menu="f2 Custom controls (shooting): AF-ON button"),
    Field("sub_selector_center", 468, BUTTONS, confidence=LIKELY, menu="f2 Custom controls (shooting): sub-selector center",
          note="follows AF-ON like ExifTool's SubSelector; default AE/AF lock (4); other users: Starlight view, Select center focus point"),
    Field("video_record_button", 488, BUTTONS, confidence=LIKELY, menu="f2 Custom controls (shooting): video record button",
          note="default 'Live view info display off' = code 78 found here; ExifTool AssignMovieRecordButton position"),
    Field("lens_fn1", 496, BUTTONS, exif="NikonCustom:LensFunc1Button", confidence=LIKELY, menu="f2 Custom controls (shooting): lens Fn button",
          note="constant across banks; matches EXIF value and ExifTool order (LensFunc1Button after AssignMovieRecordButton)"),
    Field("lens_fn2", 512, BUTTONS, exif="NikonCustom:LensFunc2Button", confidence=LIKELY, menu="f2 Custom controls (shooting): lens Fn2 button",
          note="unique slot with the EXIF value in its window; other user: 'AF-area mode + AF-ON'"),
    Field("lens_control_ring", 532, _pc("LensControlRing"), exif="NikonCustom:LensControlRing", confidence=LIKELY, menu="f2 Custom controls (shooting): lens control ring"),
    Field("fn3", 536, BUTTONS, exif="NikonCustom:Func3Button", menu="f2 Custom controls (shooting): Fn3 button"),
    Field("multi_selector_center", 552, BUTTONS, exif="NikonCustom:MultiSelectorShootMode", menu="f2 Custom controls (shooting): multi selector center"),
    Field("multi_selector_center_playback", 560, BUTTONS, exif="NikonCustom:MultiSelectorPlaybackMode", menu="f3 Custom controls (playback): multi selector center"),
    Field("imenu_video", 760, IMENU, count=12, confidence=LIKELY, menu="g1 Customize i menu (video)"),
    Field("video_fn1", 808, BUTTONS, exif="NikonCustom:MovieFunc1Button", menu="g2 Custom controls (video): Fn1 button"),
    Field("video_fn2", 820, BUTTONS, exif="NikonCustom:MovieFunc2Button", menu="g2 Custom controls (video): Fn2 button"),
    Field("video_af_on", 832, BUTTONS, exif="NikonCustom:MovieAF-OnButton", confidence=LIKELY, menu="g2 Custom controls (video): AF-ON button",
          note="same distance after video Fn2 as AF-ON after Fn2 in photo mode; other user: AF lock only"),
    Field("video_multi_selector_center", 868, BUTTONS, confidence=LIKELY, menu="g2 Custom controls (video): multi selector center",
          note="mirrors photo offset 552 in every sample (42/42/25)"),
    Field("video_fn3", 876, BUTTONS, confidence=LIKELY, menu="g2 Custom controls (video): Fn3 button",
          note="mirrors photo Fn3 (536) in the other users' files; user has Picture Control here vs Grid display in photo mode"),
    Field("disp_button", 1772, BUTTONS, exif="NikonCustom:DispButton", menu="f2 Custom controls: DISP button"),
    Field("video_disp_button", 1868, BUTTONS, confidence=LIKELY, menu="g2 Custom controls (video): DISP button"),
]

# ---------------------------------------------------------------------------
# photo shooting menu bank (19992 bytes: 1328 bytes of int32 slots + two
# Picture Control tables of 276-byte records)
# ---------------------------------------------------------------------------

PHOTO_SLOTS_END = 1328
PC_RECORD_SIZE = 276
PC_NAME_SIZE = 20
# record start offsets of the two Picture Control tables inside a photo bank
PC_TABLE_1 = [1328 + PC_RECORD_SIZE * k for k in range(28)] + [9120 + PC_RECORD_SIZE * k for k in range(4)] + [10328 + PC_RECORD_SIZE * k for k in range(3)]
PC_TABLE_2 = [11160 + PC_RECORD_SIZE * k for k in range(32)]

APERTURE = C.Aperture24Codec()
VIDEO_FRAME_RATE = _menu("MovieFrameRate")

PHOTO_FIELDS: list[Field] = [
    # 40 and 52 look like an aperture and a shutter speed (24 units/stop) but are not
    # the bank exposure: the camera overwrote values written there (v1 -> camera save,
    # 2026-11-03). The bank exposure lives in the descriptors (EXPOSURE_FIELDS).
    Field("nef_compression", 36, NEF_COMPRESSION, exif="Nikon:NEFCompression", exif_conv=lambda v: {3: 1, 14: 3, 13: 2}.get(int(v), int(v)), menu="NEF (RAW) recording: compression"),
    Field("auto_iso", 48, OFF_ON, exif="Nikon:AutoISO", menu="ISO sensitivity settings: Auto ISO sensitivity control"),
    Field("iso_auto_min_shutter", 72, SHUTTER, exif="Nikon:ISOAutoShutterTime", exif_conv=_times8, menu="ISO sensitivity settings: Minimum shutter speed"),
    Field("white_balance_code", 76, INT, confidence=LIKELY, menu="White balance (mode)",
          note="0 with EXIF Auto in all control frames; 8 in bank B after PRE d-1 was set on the camera; 9 in another user's file. Code meanings unconfirmed"),
    Field("wb_auto_variant", 80, C.enum_literal({0: "Auto0", 1: "Auto1"}, "file codes, likely"), confidence=LIKELY, menu="White balance: Auto (A0 keep white / A1 keep atmosphere)",
          note="0 with EXIF AUTO0 in all control frames; 1 in banks A, C, D after Auto1 was set on the camera"),
    Field("high_frequency_flicker_reduction", 216, HF_FLICKER, exif="Nikon:HighFrequencyFlickerReduction", exif_conv=lambda v: 2 if int(v) == 1 else 0, menu="High-frequency flicker reduction"),
    Field("flicker_reduction", 248, OFF_ON, exif="Nikon:FlickerReductionShooting", menu="Photo flicker reduction"),
    Field("focus_mode", 536, _lex("Nikon::focusModeZ7"), exif="Nikon:FocusMode", exif_conv=lambda v: {"Manual": 0, "AF-S": 1, "AF-C": 2, "AF-F": 4}.get(str(v).strip(), v), menu="Focus mode"),
    Field("af_area_mode", 540, _lex("Nikon::aFAreaModeZ9"), exif="Nikon:AFAreaMode", exif_conv=lambda v: _af_area_from_exif(v), menu="AF-area mode", note="EXIF uses the phase-detect numbering (192+code; Auto = 207)"),
    Field("dynamic_af_area_size", 544, _menu("DynamicAFAreaSize"), confidence=LIKELY, menu="AF-area mode: Dynamic-area size (S/M/L)",
          note="became 2 in bank A when Dynamic-area AF was chosen on the camera; ExifTool DynamicAFAreaSize follows AFAreaMode the same way"),
    Field("subject_detection", 556, _lex("Nikon::subjectDetectionZ9"), exif="Nikon:SubjectDetection", menu="AF subject detection options"),
    Field("vr", 560, OFF_ON, exif="Nikon:VibrationReduction", exif_conv=lambda v: 1 if int(v) in (1, 3) else 0, menu="Vibration reduction: On/Off"),
    Field("vr_mode", 564, _lex("Nikon::vRModeZ9"), confidence=LIKELY, menu="Vibration reduction: mode (Normal/Sport)", note="EXIF VRMode reports Off when VR is off; stored mode persists"),
    Field("picture_control", 624, PICTURE_CONTROL, exif="Nikon:PictureControlName", exif_conv=lambda v: {"auto": 0, "neutral": 1}.get(str(v).strip().lower(), v), menu="Set Picture Control", note="only codes 0 and 1 confirmed"),
    Field("video_shutter_speed", 964, SHUTTER, confidence=UNKNOWN, menu="Video: shutter speed? (unconfirmed)",
          note="shutter-like values (1/4000, 1/8000, 1/2000); the similar-looking slots 40/52 proved not to be the bank exposure, so treat as unknown"),
    Field("video_aperture", 972, APERTURE, confidence=UNKNOWN, menu="Video: aperture? (unconfirmed)",
          note="aperture-like values (f/5.6, f/16); see video_shutter_speed"),
    Field("video_af_area_mode", 1128, _lex("Nikon::aFAreaModeZ9"), exif="Nikon:MovieAFAreaMode", menu="Video: AF-area mode", note="EXIF MovieAFAreaMode uses the same numbering as the file"),
    Field("video_frame_rate", 1224, VIDEO_FRAME_RATE, confidence=LIKELY, menu="Video: frame size/frame rate - frame rate",
          note="2/4/6 = 60p/30p/24p across banks and users, matching ExifTool MovieFrameRate codes"),
    Field("file_naming_photo", 1324, C.AsciiCodec(4, pad=b"\0"), confidence=LIKELY, menu="File naming (photo)", note="3-letter prefix, e.g. DSC"),
    Field("file_naming_video", 11156, C.AsciiCodec(4, pad=b"\0"), confidence=LIKELY, menu="File naming (video)", note="3-letter prefix, e.g. DSC"),
]


# ---------------------------------------------------------------------------
# exposure of a photo shooting bank: descriptor k (44 bytes = 11 int32) belongs to
# bank k; descriptor 4 is a spare with the same layout. Verified against EXIF of
# the control frames (S 1/500, M 1/32 f/8, A f/13, A f/4) and against values set
# on the camera (M 1/500 f/2.2, M 1/60 f/8, A f/5.6, A f/2.8).
# Slot 6 always holds 4 x slot 0 and slot 7 holds 4 x slot 2 in every sample.
# ---------------------------------------------------------------------------

EXPOSURE_MODE = C.enum_literal({1: "S", 2: "A", 3: "M"}, "file codes, verified (P not seen)")
_EXIF_PROGRAM_TO_MODE = {1: 3, 3: 2, 4: 1}   # EXIF ExposureProgram: 1 Manual, 3 Aperture, 4 Shutter


def _program(frame: dict) -> int | None:
    v = frame.get("ExifIFD:ExposureProgram")
    return int(v) if v is not None and str(v).lstrip("-").isdigit() else None


def _third_stop(units: float) -> int:
    """Round a 24-units/stop value to the nearest 1/3 stop (8 units)."""
    return round(units / 8) * 8


def _exif_shutter(v) -> int:
    return _third_stop(24 * math.log2(1 / float(v)))


def _exif_aperture(v) -> int:
    return _third_stop(48 * math.log2(float(v)))


EXPOSURE_FIELDS: list[Field] = [
    Field("shutter", 0, SHUTTER, exif="ExifIFD:ExposureTime", exif_conv=_exif_shutter, mirrors=((24, 4),),
          exif_when=lambda fr: _program(fr) in (1, 4), menu="Shutter speed of the bank (used in S and M)"),
    Field("aperture", 4, APERTURE, exif="ExifIFD:FNumber", exif_conv=_exif_aperture,
          exif_when=lambda fr: _program(fr) in (1, 3), menu="Aperture of the bank (used in A and M)"),
    Field("exposure_mode", 32, EXPOSURE_MODE, exif="ExifIFD:ExposureProgram", exif_conv=lambda v: _EXIF_PROGRAM_TO_MODE.get(int(v), int(v)),
          menu="Exposure mode of the bank (Extended menu banks)"),
]


# ExifTool reports Nikon:AFAreaMode of Z-series NEFs with the phase-detect table
# (%aFAreaModePD: 192 Pinpoint, 193 Single, 194 Dynamic, 195 Wide (S), 196 Wide (L),
# 197 Auto, 207 3D-tracking) while the file uses the menu table (%aFAreaModeZ9:
# 0 Pinpoint .. 5 3D, 6 Auto). Codes 193/195/197/207 were confirmed on the frames.
_AF_AREA_PD_TO_Z9 = {192: 0, 193: 1, 194: 2, 195: 3, 196: 4, 197: 6, 199: 6, 207: 5}


def _af_area_from_exif(v):
    """Translate an EXIF AFAreaMode value (-n code or label) to the %aFAreaModeZ9 code."""
    from . import tables

    if str(v).strip().lstrip("-").isdigit():
        code = int(v)
        return _AF_AREA_PD_TO_Z9.get(code, code)
    z9 = tables.lexical("Nikon::aFAreaModeZ9")
    alias = {"wides": "wide(s)", "widel": "wide(l)", "3dtracking": "3d", "singlepoint": "single"}
    n = C.norm(str(v))
    n = alias.get(n, n)
    for code, lab in z9.items():
        if C.norm(lab) == n:
            return code
    return str(v)


# ---------------------------------------------------------------------------
# global area (area0: 104 .. 4556). Offsets relative to area0 start (104).
# ---------------------------------------------------------------------------

# Copies of the current settings. The photo copy uses the bank layout with 72
# extra bytes inside: bank offsets below 160 sit at +116, offsets 216..1312 at
# +188 (160..216 is zero in every sample and unmapped). The custom copy follows
# the bank layout at +1500, the exposure copy the descriptor layout at +4316.
# Checked on four camera-saved files: every known field of the active bank equals
# its copy. Evidence that the camera restores the active bank from the copy: v1
# changed NEF compression, AF-area mode and subject detection of photo bank B (the
# active one) but not its copy, and the camera saved B with the old values again.
CURRENT_PHOTO_SEGMENTS = ((0, 160, 116), (216, 1312, 188))   # (bank start, bank end, shift)
CURRENT_CUSTOM_OFFSET = 1604 - 104
CURRENT_EXPOSURE_OFFSET = 4420 - 104
CURRENT_EXPOSURE_FIELDS = ("shutter", "aperture", "exposure_mode")  # other slots of that copy carry extra state


def current_photo_offset(off: int) -> int | None:
    """Offset (relative to area0) of photo-bank offset *off* inside the current-settings copy."""
    for start, end, shift in CURRENT_PHOTO_SEGMENTS:
        if start <= off < end:
            return off + shift
    return None

GLOBAL_FIELDS: list[Field] = [
    Field("active_custom_bank", 1600 - 104, C.enum_literal({0: "A", 1: "B", 2: "C", 3: "D"}, "bank index"), confidence=LIKELY,
          menu="Custom settings bank currently selected",
          note="1 (B) in the user's file whose active copy equals bank B; 0/1 in the other files consistent with their copies"),
    Field("file_naming_photo", 4652 - 104, C.AsciiCodec(4, pad=b"\0"), confidence=LIKELY, menu="File naming (current)", note="same 'DSC' prefix as in the banks"),
]

BLOCK_FIELDS: dict[str, list[Field]] = {
    "photo": PHOTO_FIELDS,
    "custom": CUSTOM_FIELDS,
    "exposure": EXPOSURE_FIELDS,
    "global": GLOBAL_FIELDS,
    "active_photo": PHOTO_FIELDS,
    "active_custom": CUSTOM_FIELDS,
    "active_exposure": EXPOSURE_FIELDS,
}

BLOCK_SIZES: dict[str, int] = {
    "photo": 19992,
    "custom": 2468,
    "exposure": 44,
    "global": 4556 - 104,
    "active_custom": 2468,
    "active_exposure": 44,
}

# bank block -> pseudo-block holding its current-settings copy
CURRENT_COPY_OF = {"photo": "active_photo", "custom": "active_custom", "exposure": "active_exposure"}


def fields_of(block: str) -> list[Field]:
    fields = BLOCK_FIELDS[block]
    if block == "active_photo":
        fields = [f for f in fields if current_photo_offset(f.offset) is not None and current_photo_offset(f.end - 1) is not None]
    elif block == "active_exposure":
        fields = [f for f in fields if f.name in CURRENT_EXPOSURE_FIELDS]
    return fields


def field_by_name(block: str, name: str) -> Field:
    for f in fields_of(block):
        if f.name == name:
            return f
    raise KeyError(f"no field {name!r} in block {block!r}; known: {', '.join(f.name for f in fields_of(block))}")


def _check_overlaps() -> None:
    for block, fields in BLOCK_FIELDS.items():
        spans = sorted((f.offset, f.end, f.name) for f in fields)
        for (s1, e1, n1), (s2, e2, n2) in zip(spans, spans[1:]):
            if s2 < e1:
                raise AssertionError(f"{block}: fields {n1} and {n2} overlap")


_check_overlaps()
