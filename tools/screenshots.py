#!/usr/bin/env python3
"""Capture real screenshots of the AngelOS! live ISO in QEMU.

The script boots the same test ESP as the QEMU smoke test, logs in on the
serial console and drives the live desktop session to capture scenes:
boot display, desktop, shell, control center, launcher, Angel Player,
AngelVD TUI and Yazi.

Usage:
    python3 tools/screenshots.py --iso out/angelos-*.iso --out screenshots-out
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
