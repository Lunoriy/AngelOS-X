#!/usr/bin/env python3
"""Capture real screenshots of the AngelOS! live ISO in QEMU.

The script boots the live ISO in QEMU, logs in on the serial console and
drives the live Hyprland session to capture real scenes: boot display,
desktop, shell, glass terminal, control center, launcher, Angel Player,
AngelOS VLC, AngelVD TUI, Yazi and the installer boot.

Output: `out/screenshots/<scene>.png` and `out/screenshots/manifest.json`.
Each scene has its own timeout; a failing scene is reported as FAIL and the
run continues with the remaining scenes.

Usage:
    python3 tools/screenshots.py --iso out/angelos-*.iso --out out/screenshots
    python3 tools/screenshots.py --dry-run

Exit codes: 0 = PASS, PARTIAL or SKIP (dry run); 1 = FAIL.
Python 3 standard library plus Pillow for PPM -> PNG conversion.
Host tools: qemu-system-x86_64, xorriso, mkfs.vfat/mmd/mcopy
(dosfstools, mtools), ovmf, python3-pil. See tools/README-screenshots.md.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from screenshots.main import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
