"""ISO extraction and test ESP (systemd-boot) handling for the QEMU smoke test."""
from __future__ import annotations

import os
import re
import struct
import subprocess
import uuid
import zlib
from pathlib import Path

SERIAL_CONSOLE = "console=tty0 console=ttyS0,115200n8"


def substitute_tokens(text: str, install_dir: str, iso_uuid: str) -> str:
    text = text.replace("%INSTALL_DIR%", install_dir)
    text = text.replace("%ARCHISO_UUID%", iso_uuid)
    text = text.replace("%KERNEL_PARAMS%", "loglevel=6")
    return text


def rewrite_entry(
    text: str,
    *,
    install_dir: str,
    iso_uuid: str,
    force_mode: str | None = None,
) -> str:
    """Add the serial console and optionally force angelos.boot=<mode>."""
    out: list[str] = []
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith(("linux", "initrd")):
            parts = stripped.split(None, 1)
            if len(parts) == 2:
                path = substitute_tokens(parts[1].strip(), install_dir, iso_uuid)
                line = f"{parts[0]:<8} {path}"
        elif stripped.startswith("options"):
            tokens: list[str] = []
            for tok in stripped.split()[1:]:
                tok = substitute_tokens(tok, install_dir, iso_uuid)
                if tok.startswith("console="):
                    continue
                if force_mode and tok.startswith("angelos.boot="):
                    continue
                tokens.append(tok)
            if force_mode and not any(t.startswith("angelos.boot=") for t in tokens):
                tokens.append(f"angelos.boot={force_mode}")
            tokens.extend(SERIAL_CONSOLE.split())
            line = "options  " + " ".join(tokens)
        out.append(line)
    return "\n".join(out) + "\n"


def rewrite_loader_conf(text: str, default_entry: str, menu_timeout: int = 0) -> str:
    lines = []
    for line in text.splitlines():
        key = line.strip().split(None, 1)[0] if line.strip() else ""
        if key in ("default", "timeout", "editor"):
            continue
        lines.append(line)
    return "\n".join([f"default {default_entry}", f"timeout {menu_timeout}", "editor no", *lines]) + "\n"


def pick_entry(
    entries: dict[str, str], mode: str
) -> tuple[str, str]:
    """Return (filename, content) of the entry for the requested mode."""
    for name in sorted(entries):
        m = re.search(r"angelos\.boot=([A-Za-z0-9_-]+)", entries[name])
        if m and m.group(1) == mode:
            return name, entries[name]
    for name in sorted(entries):
        if mode in name:
            return name, entries[name]
    raise RuntimeError(
        f"No systemd-boot entry found for angelos.boot={mode} "
        f"(entries: {', '.join(sorted(entries)) or 'none'})"
    )


def entry_paths(text: str) -> tuple[list[str], list[str]]:
    linux = []
    initrd = []
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("linux "):
            linux.append(s.split(None, 1)[1].strip())
        elif s.startswith("initrd "):
            initrd.append(s.split(None, 1)[1].strip())
    return linux, initrd


def probe_iso_uuid(iso: str) -> str:
    for cmd in (["blkid", "-p", "-s", "UUID", "-o", "value", iso],
                ["sudo", "-n", "blkid", "-p", "-s", "UUID", "-o", "value", iso]):
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
            if r.returncode == 0 and r.stdout.strip():
                return r.stdout.strip()
        except (OSError, subprocess.SubprocessError):
            continue
    return ""


def run(cmd: list[str], *, env: dict | None = None, check: bool = True,
        timeout: int = 900) -> subprocess.CompletedProcess:
    r = subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=timeout)
    if check and r.returncode != 0:
        raise RuntimeError(
            f"command failed ({r.returncode}): {' '.join(cmd[:6])}...\n"
            f"{r.stderr.strip()[-1200:]}"
        )
    return r


def chmod_writable(root: Path) -> None:
    for dirpath, _dirnames, filenames in os.walk(root):
        try:
            os.chmod(dirpath, 0o755)
        except OSError:
            pass
        for name in filenames:
            try:
                os.chmod(os.path.join(dirpath, name), 0o644)
            except OSError:
                pass


def extract_iso_files(iso: str, extract_dir: Path) -> None:
    extract_dir.mkdir(parents=True, exist_ok=True)
    # Extracting /arch would copy the multi-GB airootfs; only boot files are needed.
    cmd = ["xorriso", "-osirrox", "on", "-indev", iso,
           "-extract", "/EFI", str(extract_dir / "EFI"),
           "-extract", "/loader", str(extract_dir / "loader"),
           "-extract", "/arch/boot", str(extract_dir / "arch" / "boot")]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=900)
    if not (extract_dir / "EFI").is_dir() or not (extract_dir / "loader").is_dir():
        raise RuntimeError(
            "ISO has no /EFI or /loader directory (not an AngelOS!/archiso ISO?).\n"
            f"xorriso: {r.stderr.strip()[-800:]}"
        )
    chmod_writable(extract_dir)


def _write_gpt_esp(esp: Path, part: Path, total_bytes: int,
                   part_start_lba: int = 2048, label: str = "ANGELTEST") -> None:
    """Write a GPT disk with one EFI system partition from a FAT image."""
    sector = 512
    total_sectors = total_bytes // sector
    part_end_lba = total_sectors - 34
    part_bytes = (part_end_lba - part_start_lba + 1) * sector
    if part.stat().st_size != part_bytes:
        raise RuntimeError(
            f"ESP partition image has {part.stat().st_size} bytes, expected {part_bytes}")

    entries = bytearray(128 * 128)
    entry = bytearray(128)
    entry[0:16] = bytes.fromhex("28732ac11ff8d211ba4b00a0c93ec93b")
    entry[16:32] = uuid.uuid4().bytes_le
    struct.pack_into("<Q", entry, 32, part_start_lba)
    struct.pack_into("<Q", entry, 40, part_end_lba)
    name = label.encode("utf-16le")[:72]
    entry[56:56 + len(name)] = name
    entries[0:128] = entry
    array_crc = zlib.crc32(entries) & 0xFFFFFFFF
    disk_guid = uuid.uuid4().bytes_le

    def header(current_lba: int, backup_lba: int, entry_lba: int) -> bytearray:
        hdr = bytearray(92)
        hdr[0:8] = b"EFI PART"
        struct.pack_into("<I", hdr, 8, 0x00010000)
        struct.pack_into("<I", hdr, 12, 92)
        struct.pack_into("<Q", hdr, 24, current_lba)
        struct.pack_into("<Q", hdr, 32, backup_lba)
        struct.pack_into("<Q", hdr, 40, 34)
        struct.pack_into("<Q", hdr, 48, part_end_lba)
        hdr[56:72] = disk_guid
        struct.pack_into("<Q", hdr, 72, entry_lba)
        struct.pack_into("<I", hdr, 80, 128)
        struct.pack_into("<I", hdr, 84, 128)
        struct.pack_into("<I", hdr, 88, array_crc)
        struct.pack_into("<I", hdr, 16, zlib.crc32(bytes(hdr)) & 0xFFFFFFFF)
        return hdr

    mbr = bytearray(512)
    mbr[446:462] = (bytes([0x00, 0x00, 0x02, 0x00, 0xEE, 0xFF, 0xFF, 0xFF])
                    + struct.pack("<II", 1, min(total_sectors - 1, 0xFFFFFFFF)))
    mbr[510:512] = b"\x55\xaa"
    backup_entries_lba = total_sectors - 33
    with open(esp, "wb") as out, open(part, "rb") as src:
        out.truncate(total_bytes)
        out.seek(0)
        out.write(mbr)
        out.write(header(1, total_sectors - 1, 2))
        out.write(entries)
        out.seek(part_start_lba * sector)
        while True:
            chunk = src.read(4 * 1024 * 1024)
            if not chunk:
                break
            out.write(chunk)
        out.seek(backup_entries_lba * sector)
        out.write(entries)
        out.seek((total_sectors - 1) * sector)
        out.write(header(total_sectors - 1, 1, backup_entries_lba))


def build_esp(iso: str, extract_dir: Path, esp: Path, mode: str,
              menu_timeout: int = 0) -> dict:
    """Build a GPT disk with one FAT test ESP from the ISO and return entry info."""
    loader_dir = extract_dir / "loader"
    entries_dir = loader_dir / "entries"
    if not entries_dir.is_dir():
        raise RuntimeError("ISO has /loader but no /loader/entries (systemd-boot entries missing)")
    raw_entries: dict[str, str] = {}
    for p in sorted(entries_dir.glob("*.conf")):
        raw_entries[p.name] = p.read_text(errors="replace")
    if not raw_entries:
        raise RuntimeError("No systemd-boot entry files in /loader/entries")

    target_name, target_text = pick_entry(raw_entries, mode)
    install_dir = "arch"
    iso_uuid = ""
    if any("%ARCHISO_UUID%" in t for t in raw_entries.values()):
        iso_uuid = probe_iso_uuid(iso)
        if not iso_uuid:
            raise RuntimeError(
                "ISO loader entries still contain %ARCHISO_UUID% and the ISO UUID "
                "could not be read with blkid"
            )

    # The files referenced by the chosen entry must exist in the extracted tree.
    linux_paths, initrd_paths = entry_paths(target_text)
    copied: list[str] = []
    for p in linux_paths + initrd_paths:
        rel = substitute_tokens(p, install_dir, iso_uuid).lstrip("/")
        src = extract_dir / rel
        if not src.is_file():
            raise RuntimeError(f"Kernel/initramfs file '{p}' named in {target_name} is missing in the ISO")
        copied.append(rel)

    # Size: everything we copy plus headroom (FAT32 needs >= 33 MiB; use 256 MiB min).
    needed = 256 * 1024 * 1024
    for base in (extract_dir / "EFI", extract_dir / "loader"):
        for f in base.rglob("*"):
            if f.is_file():
                needed += f.stat().st_size
    for rel in copied:
        needed += (extract_dir / rel).stat().st_size
    size_mb = int(needed * 1.6 // (1024 * 1024)) + 64
    total_bytes = size_mb * 1024 * 1024
    part_file = esp.with_name(esp.name + ".part")
    part_bytes = total_bytes - 2081 * 512
    with open(part_file, "wb") as f:
        f.truncate(part_bytes)
    run(["mkfs.vfat", "-F", "32", "-n", "ANGELTEST", str(part_file)])

    mt_env = dict(os.environ, MTOOLS_SKIP_CHECK="1")
    made_dirs: set[str] = set()

    def mmd(rel_dir: str) -> None:
        parts = [p for p in rel_dir.strip("/").split("/") if p]
        cur = ""
        for part in parts:
            cur += "/" + part
            if cur not in made_dirs:
                run(["mmd", "-i", str(part_file), f"::/{cur.lstrip('/')}"], env=mt_env)
                made_dirs.add(cur)

    def mcopy(src: Path, rel_dest: str) -> None:
        parent = rel_dest.rsplit("/", 1)[0] if "/" in rel_dest else ""
        if parent:
            mmd(parent)
        run(["mcopy", "-o", "-i", str(part_file), str(src), f"::/{rel_dest.lstrip('/')}"], env=mt_env)

    # Copy the EFI tree (BOOT/BOOTX64.EFI etc.).
    efi_root = extract_dir / "EFI"
    for f in sorted(efi_root.rglob("*")):
        if f.is_file():
            mcopy(f, str(f.relative_to(extract_dir)))
    if not any(p.name.lower() == "bootx64.efi" for p in efi_root.rglob("*")):
        raise RuntimeError("ISO /EFI does not contain BOOTx64.EFI")

    # Copy loader files; rewrite loader.conf and the entries.
    for f in sorted(loader_dir.rglob("*")):
        if not f.is_file():
            continue
        rel = str(f.relative_to(extract_dir))
        if f.parent == entries_dir:
            continue
        if f == loader_dir / "loader.conf":
            text = rewrite_loader_conf(f.read_text(errors="replace"), target_name,
                                       menu_timeout=menu_timeout)
            tmp = extract_dir / "loader.conf.test"
            tmp.write_text(text)
            mcopy(tmp, rel)
        else:
            mcopy(f, rel)
    for name in sorted(raw_entries):
        force = mode if name == target_name else None
        text = rewrite_entry(raw_entries[name], install_dir=install_dir,
                             iso_uuid=iso_uuid, force_mode=force)
        tmp = extract_dir / f"entry-{name}"
        tmp.write_text(text)
        mcopy(tmp, f"loader/entries/{name}")

    # Kernel and initramfs at the paths used in the entries.
    for rel in copied:
        mcopy(extract_dir / rel, rel)

    _write_gpt_esp(esp, part_file, total_bytes)
    part_file.unlink(missing_ok=True)

    return {"entry": target_name, "mode": mode, "uuid": iso_uuid, "files": copied,
            "gpt": True}


def find_ovmf() -> tuple[str, str]:
    env_code = os.environ.get("ANGELOS_OVMF_CODE", "")
    env_vars = os.environ.get("ANGELOS_OVMF_VARS", "")
    if env_code and env_vars:
        if Path(env_code).is_file() and Path(env_vars).is_file():
            return env_code, env_vars
        raise RuntimeError("ANGELOS_OVMF_CODE/ANGELOS_OVMF_VARS point to missing files")
    pairs = [
        ("/usr/share/OVMF/OVMF_CODE_4M.fd", "/usr/share/OVMF/OVMF_VARS_4M.fd"),
        ("/usr/share/OVMF/OVMF_CODE.fd", "/usr/share/OVMF/OVMF_VARS.fd"),
        ("/usr/share/ovmf/OVMF_CODE.fd", "/usr/share/ovmf/OVMF_VARS.fd"),
        ("/usr/share/edk2-ovmf/x64/OVMF_CODE.fd", "/usr/share/edk2-ovmf/x64/OVMF_VARS.fd"),
        ("/usr/share/edk2/x64/OVMF_CODE.4m.fd", "/usr/share/edk2/x64/OVMF_VARS.4m.fd"),
    ]
    for code, vars_ in pairs:
        if Path(code).is_file() and Path(vars_).is_file():
            return code, vars_
    raise RuntimeError("OVMF firmware not found (install the 'ovmf' package)")


def kvm_usable() -> bool:
    return Path("/dev/kvm").exists() and os.access("/dev/kvm", os.R_OK | os.W_OK)


def qemu_data_dir() -> str | None:
    """Optional QEMU rom/keymap data directory for non-system installs."""
    value = os.environ.get("ANGELOS_QEMU_DATA_DIR", "")
    if value and Path(value).is_dir():
        return value
    return None


def build_cmd_preview(iso: Path, work: Path, mem_mb: int, cpus: int) -> list[str]:
    """QEMU command preview for --dry-run (no firmware lookup needed)."""
    accel = ["-enable-kvm", "-cpu", "host"] if kvm_usable() else \
            ["-accel", "tcg,thread=multi", "-cpu", "max"]
    return [
        "qemu-system-x86_64", "-machine", "q35", "-m", str(mem_mb), "-smp", str(cpus),
        *accel,
        "-drive", "if=pflash,format=raw,readonly=on,file=<OVMF_CODE>",
        "-drive", f"if=pflash,format=raw,file={work / 'OVMF_VARS.fd'}",
        "-drive", f"file={work / 'esp.img'},format=raw,if=none,id=esp0",
        "-device", "virtio-blk-pci,drive=esp0,bootindex=1",
        "-drive", f"file={iso},media=cdrom,readonly=on,if=none,id=cd0",
        "-device", "virtio-scsi-pci,id=scsi0",
        "-device", "scsi-cd,drive=cd0,bootindex=2",
        "-device", "virtio-vga", "-display", "none",
        "-serial", f"chardev socket {work / 'serial.sock'}",
        "-monitor", f"unix:{work / 'monitor.sock'}",
    ]
