"""ISO extraction and test ESP (systemd-boot) handling for the QEMU smoke test."""
from __future__ import annotations

import gzip
import os
import re
import subprocess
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
    extra_options: str = "",
    extra_initrd: str = "",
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
            if extra_options:
                tokens.extend(extra_options.split())
            tokens.extend(SERIAL_CONSOLE.split())
            line = "options  " + " ".join(tokens)
        out.append(line)
    if extra_initrd and any(l.strip().startswith("initrd") for l in out):
        idx = max(i for i, l in enumerate(out) if l.strip().startswith("initrd")) + 1
        out.insert(idx, f"initrd   {extra_initrd}")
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


def extract_airootfs(iso: str, dest: Path) -> Path:
    """Extract the live root filesystem image (airootfs.sfs) from the ISO."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    candidates = ["/arch/x86_64/airootfs.sfs"]
    r = subprocess.run(
        ["xorriso", "-indev", iso, "-find", "/", "-name", "airootfs.sfs"],
        capture_output=True, text=True, timeout=120)
    for line in r.stdout.splitlines():
        path = line.strip()
        if path.startswith("/") and path not in candidates:
            candidates.append(path)
    last_err = ""
    for path in candidates:
        if dest.is_file():
            dest.unlink()
        rr = subprocess.run(
            ["xorriso", "-osirrox", "on", "-indev", iso, "-extract", path, str(dest)],
            capture_output=True, text=True, timeout=900)
        if rr.returncode == 0 and dest.is_file() and dest.stat().st_size > 0:
            return dest
        last_err = (rr.stderr or rr.stdout).strip()[-600:]
    raise RuntimeError(
        "ISO has no airootfs.sfs live root filesystem"
        + (f": {last_err}" if last_err else "")
    )


def build_esp(iso: str, extract_dir: Path, esp: Path, mode: str,
              menu_timeout: int = 0, extra_options: str = "",
              extra_initrd: Path | None = None) -> dict:
    """Build a FAT test ESP from the ISO and return info about the entries."""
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
    with open(esp, "wb") as f:
        f.truncate(size_mb * 1024 * 1024)
    run(["mkfs.vfat", "-F", "32", "-n", "ANGELTEST", str(esp)])

    mt_env = dict(os.environ, MTOOLS_SKIP_CHECK="1")
    made_dirs: set[str] = set()

    def mmd(rel_dir: str) -> None:
        parts = [p for p in rel_dir.strip("/").split("/") if p]
        cur = ""
        for part in parts:
            cur += "/" + part
            if cur not in made_dirs:
                run(["mmd", "-i", str(esp), f"::/{cur.lstrip('/')}"], env=mt_env)
                made_dirs.add(cur)

    def mcopy(src: Path, rel_dest: str) -> None:
        parent = rel_dest.rsplit("/", 1)[0] if "/" in rel_dest else ""
        if parent:
            mmd(parent)
        run(["mcopy", "-o", "-i", str(esp), str(src), f"::/{rel_dest.lstrip('/')}"], env=mt_env)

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
                             iso_uuid=iso_uuid, force_mode=force,
                             extra_options=extra_options if name == target_name else "",
                             extra_initrd=("/init-overlay.cpio.gz"
                                           if extra_initrd and name == target_name else ""))
        tmp = extract_dir / f"entry-{name}"
        tmp.write_text(text)
        mcopy(tmp, f"loader/entries/{name}")

    # Kernel and initramfs at the paths used in the entries.
    for rel in copied:
        mcopy(extract_dir / rel, rel)
    if extra_initrd is not None:
        mcopy(extra_initrd, "init-overlay.cpio.gz")

    return {"entry": target_name, "mode": mode, "uuid": iso_uuid, "files": copied}


# Minimal initramfs init script: mounts the live squashfs (airootfs.sfs from the
# ISO) as a read-only lower layer and a tmpfs overlay as the writable root,
# then switches root to the live system's systemd.
OVERLAY_INIT = r"""#!/bin/sh
export PATH=/usr/bin:/usr/sbin:/bin:/sbin
mount -t proc proc /proc 2>/dev/null
mount -t sysfs sysfs /sys 2>/dev/null
mount -t devtmpfs devtmpfs /dev 2>/dev/null
mkdir -p /dev/pts /run /sysroot /squash /overlay/upper /overlay/work
mount -t devpts devpts /dev/pts 2>/dev/null
for m in virtio_pci virtio_blk squashfs overlay; do modprobe "$m" 2>/dev/null; done
i=0
while [ ! -b /dev/vdb ] && [ "$i" -lt 150 ]; do sleep 0.2; i=$((i + 1)); done
if [ ! -b /dev/vdb ]; then echo "ANGEL-INIT: /dev/vdb missing"; exec /bin/sh; fi
if ! mount -t squashfs -o ro /dev/vdb /squash; then
  echo "ANGEL-INIT: squashfs mount failed"; exec /bin/sh
fi
if ! mount -t tmpfs -o mode=0755,size=5G tmpfs /overlay; then
  echo "ANGEL-INIT: tmpfs mount failed"; exec /bin/sh
fi
mkdir -p /overlay/upper /overlay/work
if ! mount -t overlay overlay -o lowerdir=/squash,upperdir=/overlay/upper,workdir=/overlay/work /sysroot; then
  echo "ANGEL-INIT: overlay mount failed"; exec /bin/sh
fi
mkdir -p /sysroot/run/archiso/sfs/airootfs /sysroot/run/archiso/cow /sysroot/dev /sysroot/proc /sysroot/sys
mount --move /squash /sysroot/run/archiso/sfs/airootfs
mount --move /overlay /sysroot/run/archiso/cow
mount --move /dev /sysroot/dev
mount --move /proc /sysroot/proc
mount --move /sys /sysroot/sys
exec switch_root /sysroot /sbin/init
"""


def write_overlay_initrd(dest: Path) -> Path:
    """Write a small gzip cpio archive that overrides /init in the initramfs."""
    data = OVERLAY_INIT.encode("utf-8")
    name = b"init"

    def entry(ino: int, mode: int, body: bytes, entry_name: bytes) -> bytes:
        fields = [ino, mode, 0, 0, 1, 0, len(body), 0, 0, 0, 0,
                  len(entry_name) + 1, 0]
        header = b"070701" + b"".join(f"{v:08x}".encode() for v in fields)
        chunk = header + entry_name + b"\0"
        chunk += b"\0" * ((4 - len(chunk) % 4) % 4)
        chunk += body
        chunk += b"\0" * ((4 - len(body) % 4) % 4)
        return chunk

    archive = entry(1, 0o100755, data, name)
    archive += entry(2, 0, b"", b"TRAILER!!!")
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(gzip.compress(archive, mtime=0))
    return dest


def find_ovmf() -> tuple[str, str]:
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
