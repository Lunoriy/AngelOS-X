#!/usr/bin/env python3
"""QEMU smoke test for the AngelOS! live ISO.

Boot flow of the image (see docs/architecture.md and profile/):
  * UEFI only, systemd-boot, entries in /loader/entries/*.conf
  * kernel parameters: archisobasedir=arch archisosearchuuid=<UUID>
    loglevel=6 angelos.boot=<installer|normal|verbose|recovery|debug>
  * tty1: getty@tty1.service.d/autologin.conf autologins user `angel`
    (created by angelos-user-setup.service with an empty password)
  * /etc/zsh/zprofile starts /usr/local/bin/angel-session on tty1 (XDG_VTNR 1)
  * angel-session writes /run/angelos/boot.timeline and starts Hyprland

To get serial output and a serial login, this test does not touch the ISO.
It copies the ISO's EFI boot files, loader entries, kernel and initramfs
into a small test ESP (FAT image), rewrites the entries to add
`console=tty0 console=ttyS0,115200n8` and selects the requested boot mode,
then boots that ESP with OVMF and attaches the original ISO as CD-ROM
(the initramfs finds it through archisosearchuuid).

Usage:
    python3 tools/qemu-smoke.py --iso out/angelos-*.iso --out qemu-smoke-out
    python3 tools/qemu-smoke.py --dry-run

Exit codes: 0 = PASS or SKIP (dry run), 1 = FAIL.
Python 3 standard library only; host tools: qemu-system-x86_64, xorriso,
mkfs.vfat/mmd/mcopy (dosfstools, mtools), ovmf, netpbm or ImageMagick.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from qemu_smoke.main import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
