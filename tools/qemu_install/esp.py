"""Target disk GPT/ESP helpers for the QEMU install test.

The installer writes systemd-boot entries without a serial console. To get
boot evidence from the installed system, the test converts the target disk to
raw and changes only the test copy of the ESP entries: it adds
``console=tty0 console=ttyS0,115200n8`` and removes ``quiet``. Everything else
in the installed system stays untouched.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from qemu_smoke.iso import SERIAL_CONSOLE

EFI_SYSTEM_PARTITION_GUID = bytes.fromhex("28732ac11ff8d211ba4b00a0c93ec93b")


def find_esp_offset(disk: Path) -> int:
    """Return the byte offset of the EFI System Partition in a raw GPT disk."""
    with open(disk, "rb") as handle:
        mbr = handle.read(512)
        if len(mbr) < 512 or mbr[510:512] != b"\x55\xaa":
            raise RuntimeError("target disk has no protective MBR (not GPT?)")
        for sector_size in (512, 4096):
            handle.seek(sector_size)
            header = handle.read(92)
            if len(header) < 92 or header[:8] != b"EFI PART":
                continue
            part_lba = int.from_bytes(header[72:80], "little")
            count = int.from_bytes(header[80:84], "little")
            entry_size = int.from_bytes(header[84:88], "little")
            if count == 0 or entry_size < 128:
                raise RuntimeError("GPT header has an invalid partition table")
            for index in range(min(count, 128)):
                handle.seek(part_lba * sector_size + index * entry_size)
                entry = handle.read(entry_size)
                if len(entry) < 48:
                    break
                type_guid = entry[0:16]
                first_lba = int.from_bytes(entry[32:40], "little")
                last_lba = int.from_bytes(entry[40:48], "little")
                if first_lba == 0 or last_lba < first_lba:
                    continue
                if type_guid == EFI_SYSTEM_PARTITION_GUID:
                    return first_lba * sector_size
            raise RuntimeError("GPT has no EFI System Partition (ESP)")
    raise RuntimeError("target disk has no GPT header at LBA 1")


def instrument_loader_entry(text: str, serial_console: str = SERIAL_CONSOLE) -> str:
    """Add the serial console to a systemd-boot entry (test instrumentation)."""
    out: list[str] = []
    changed = False
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("options"):
            tokens = [
                token for token in stripped.split()[1:]
                if token != "quiet" and not token.startswith("console=")
            ]
            tokens.extend(serial_console.split())
            out.append("options  " + " ".join(tokens))
            changed = True
        else:
            out.append(line)
    if not changed:
        raise RuntimeError("loader entry has no options line")
    return "\n".join(out) + "\n"


def _mtools_env() -> dict[str, str]:
    return dict(os.environ, MTOOLS_SKIP_CHECK="1")


def _image(disk: Path, offset: int) -> str:
    return f"{disk}@@{offset}"


def _run_mtools(cmd: list[str], timeout: int = 120) -> None:
    result = subprocess.run(cmd, capture_output=True, text=True,
                            env=_mtools_env(), timeout=timeout)
    if result.returncode != 0:
        raise RuntimeError(
            f"mtools command failed ({result.returncode}): {' '.join(cmd[:3])}\n"
            f"{result.stderr.strip()[-800:]}"
        )


def read_esp_file(disk: Path, offset: int, rel_path: str, scratch: Path) -> str:
    dest = scratch / ("read-" + rel_path.replace("/", "_"))
    _run_mtools(["mcopy", "-i", _image(disk, offset), f"::/{rel_path}", str(dest)])
    return dest.read_text(errors="replace")


def write_esp_file(disk: Path, offset: int, rel_path: str, content: str,
                   scratch: Path) -> None:
    src = scratch / ("write-" + rel_path.replace("/", "_"))
    src.write_text(content)
    _run_mtools(["mcopy", "-o", "-i", _image(disk, offset), str(src), f"::/{rel_path}"])


def patch_target_esp(
    disk: Path, entries: tuple[str, ...] = ("angelos.conf", "angelos-fallback.conf")
) -> dict:
    """Patch the installed systemd-boot entries on a raw target disk."""
    scratch = Path(tempfile.mkdtemp(prefix="angelos-esp-"))
    try:
        offset = find_esp_offset(disk)
        info: dict = {"offset": offset, "entries": {}}
        for name in entries:
            rel_path = f"loader/entries/{name}"
            original = read_esp_file(disk, offset, rel_path, scratch)
            patched = instrument_loader_entry(original)
            write_esp_file(disk, offset, rel_path, patched, scratch)
            verify = read_esp_file(disk, offset, rel_path, scratch)
            if verify != patched:
                raise RuntimeError(f"ESP patch verification failed for {rel_path}")
            info["entries"][name] = {"original": original, "patched": patched}
        return info
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
