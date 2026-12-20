#!/usr/bin/env python3
"""Wingline – progress line renderer for AngelOS.

Architecture: job -> model (truth: phase, done, total, unit, step) -> view
(tip eases 220 ms, never ahead, never backwards) -> frame (n cells from
f(tip, state, clock)) -> writer (diff, only changed cells on stderr).

One renderer for native downloads, package/OS updates, Git, installations and
long file copies. stdout stays clean; live output goes to stderr only.
"""

from __future__ import annotations

import argparse
import math
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
import urllib.request
from dataclasses import dataclass, field

try:
    from angel_colors import (ANSI16, ANSI256, Style, hex_to_rgb, mix_linear,
                              normalize_mode, palette, rgb_to_xterm256,
                              supports_unicode)
except ImportError:  # pragma: no cover
    sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
    from angel_colors import (ANSI16, ANSI256, Style, hex_to_rgb, mix_linear,
                              normalize_mode, palette, rgb_to_xterm256,
                              supports_unicode)

# ── timing constants (seconds) ───────────────────────────────────────────────
SHOW_DELAY = 0.30
ENTRANCE = 0.16
TIP_EASE = 0.22
FINISH_FLASH = 0.08
FINISH_SWEEP = 0.20
FINISH_REEL = 0.24
FINISH_TOTAL = FINISH_FLASH + FINISH_SWEEP + FINISH_REEL
PHASE_SWEEP = 0.16
PHASE_REEL = 0.16
PHASE_XFADE = 0.16
PHASE_TOTAL = PHASE_SWEEP + PHASE_REEL + PHASE_XFADE
SHIMMER_PERIOD = 2.4
LENS_PERIOD = 1.4
STALL_AFTER = 2.0
STALL_ETA = 5.0
ERROR_HOLD = 0.24
CANCEL_HOLD = 0.15

VERBS_DONE = {
    "Downloading": "Downloaded", "Verifying": "Verified", "Applying": "Applied",
    "Installing": "Installed", "Updating": "Updated", "Copying": "Copied",
    "Cloning": "Cloned", "Fetching": "Fetched", "Extracting": "Extracted",
    "Building": "Built", "Checking": "Checked", "Syncing": "Synced",
    "Compiling": "Compiled", "Uploading": "Uploaded", "Running": "Finished",
}


def done_verb(phase: str) -> str:
    if phase in VERBS_DONE:
        return VERBS_DONE[phase]
    if phase.endswith("ing") and len(phase) > 5:
        return phase[:-3] + "ed"
    return "Finished"


def ease_out(t: float) -> float:
    t = max(0.0, min(1.0, t))
    return 1 - (1 - t) ** 3


def ease_in_out(t: float) -> float:
    t = max(0.0, min(1.0, t))
    return 0.5 - 0.5 * math.cos(math.pi * t)


def middle_truncate(text: str, width: int) -> str:
    if len(text) <= width:
        return text
    if width <= 1:
        return "…"[:width]
    if "/" in text and width >= 5:
        base = os.path.basename(text)
        head = text[: max(1, width - len(base) - 2)]
        out = head + "…/" + base
        if len(out) <= width:
            return out
    keep = width - 1
    left = (keep + 1) // 2
    return text[:left] + "…" + text[len(text) - (keep - left):]


@dataclass
class Cell:
    glyph: str
    rgb: tuple[float, float, float] | None = None
    idx256: int | None = None
    ansi16: int | None = None
    bold: bool = False

    def key(self):
        return (self.glyph, self.rgb, self.idx256, self.ansi16, self.bold)


@dataclass
class PhaseModel:
    name: str
    subject: str
    done: float = 0.0
    total: float | None = None
    unit: str = ""
    step: str = ""
    started: float = 0.0
    last_progress: float = 0.0
