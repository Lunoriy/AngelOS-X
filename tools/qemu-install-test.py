#!/usr/bin/env python3
"""QEMU unattended install test for AngelOS! X.

Boots the live ISO in QEMU/OVMF, runs ``angelos-install --unattended`` on a
second disk, powers the live system off, then boots the installed disk and
checks the installed system through the serial console.

Usage:
    python3 tools/qemu-install-test.py --iso out/angelos-*.iso --out qemu-install-out
    python3 tools/qemu-install-test.py --dry-run

Exit codes: 0 = PASS or SKIP (dry run), 1 = FAIL.
Python 3 standard library only; host tools: qemu-system-x86_64, qemu-img,
xorriso, mkfs.vfat/mmd/mcopy (dosfstools, mtools), ovmf, netpbm or ImageMagick.
See tools/README-qemu-install-test.md.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from qemu_install.main import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
