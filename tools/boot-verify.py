#!/usr/bin/env python3
"""Hard boot verification for the AngelOS! live ISO in headless QEMU.

The ISO is booted through OVMF (UEFI) with `-nographic`.  The test builds a
small FAT test ESP from the ISO's own boot files and loader entries, adds the
serial console to the kernel command line, and attaches the original ISO as a
CD-ROM.  Serial output and the virtio-console are captured and checked.

Checks use real markers from the profile, not screenshots:
  * systemd-boot menu line and an AngelOS! entry
  * "Linux version ..." plus "AngelOS! Kernel 1.0 (Fable)" from the kernel patch
  * no kernel panic/Oops/BUG
  * systemd "Reached target Multi-User System" or "Graphical Interface"
  * "AngelBoot: mode normal" and "AngelBoot: [n/5]" from /usr/local/bin/angelboot
  * "AngelBoot: SYSTEM READY" from angel-session -> angelboot ready
`angel-bar` and `angel-launcher` are graphical programs and write no serial
or kernel-log marker, so they are not checked here.

Usage:
    python3 tools/boot-verify.py --iso out/angelos-*.iso --out boot-verify-out
    python3 tools/boot-verify.py --dry-run

Exit codes: 0 = PASS (or dry-run), 1 = FAIL.
Python 3 standard library only.  Host tools for a real run: qemu-system-x86_64,
xorriso, mkfs.vfat/mmd/mcopy (dosfstools, mtools), OVMF and blkid.
"""
from __future__ import annotations

import argparse
import os
import re
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

TOOLS_DIR = Path(__file__).resolve().parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

from qemu_smoke.iso import (build_esp, extract_iso_files, find_ovmf,  # noqa: E402
                            kvm_usable)

REQUIRED_HOST_TOOLS = (
    "qemu-system-x86_64", "xorriso", "mkfs.vfat", "mmd", "mcopy",
)
EXPECTED_MODE = "normal"
MENU_TIMEOUT_SECONDS = 2

ANSI_RE = re.compile(
    r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b[()][A-Za-z0-9]|\x1b[=>]"
)
BOOTLOADER_RE = re.compile(r"\bsystemd-boot\b|\bboot menu\b|\bboot loader\b", re.I)
ANGEL_ISO_RE = re.compile(
    r"AngelOS!\s+1\.\d|AngelOS!\s+Kernel|linux-angel|vmlinuz-linux-angel", re.I
)
KERNEL_LINE_RE = re.compile(r"Linux version\s+\d+\.\d+\.\d+")
ANGEL_KERNEL_RE = re.compile(r"AngelOS!\s+Kernel\s+\d+\.\d+(?:\.\d+)?", re.I)
PANIC_RE = re.compile(
    r"Kernel panic\b|Oops\s*[:(\[]|Internal error:\s*Oops|"
    r"Unable to handle kernel|general protection fault|"
    r"BUG:\s*(?:unable to handle|kernel NULL pointer|soft lockup|"
    r"sleeping function|kernel BUG)",
    re.I,
)
SYSTEMD_TARGET_RE = re.compile(
    r"Reached target\s+(?:Multi-User System|Graphical Interface|"
    r"multi-user\.target|graphical\.target)\b",
    re.I,
)
ANGELBOOT_MODE_RE = re.compile(
    r"AngelBoot:\s+mode\s+(normal|verbose|recovery|debug|installer)\b"
)
ANGELBOOT_PHASE_RE = re.compile(r"AngelBoot:\s+\[\d/5\]")
ANGELBOOT_READY_RE = re.compile(r"AngelBoot:\s+SYSTEM READY")


@dataclass
class Check:
    name: str
    status: str
    detail: str


def normalize_log(text: str) -> str:
    """Remove CR, NUL and ANSI terminal escapes from a boot log."""
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\x00", "")
    return ANSI_RE.sub("", text)


def read_logs(paths: list[Path]) -> str:
    chunks: list[str] = []
    for path in paths:
        try:
            chunks.append(path.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            continue
    return normalize_log("\n".join(chunks))


def _first_line(text: str, pattern: re.Pattern[str]) -> str | None:
    for line in text.splitlines():
        if pattern.search(line):
            return line.strip()
    return None


def find_bootloader_menu(text: str) -> str | None:
    """Return the systemd-boot menu line, but only for an AngelOS! boot."""
    banner = _first_line(text, BOOTLOADER_RE)
    if banner and ANGEL_ISO_RE.search(text):
        return banner
    return None


def find_kernel_line(text: str) -> str | None:
    return _first_line(text, KERNEL_LINE_RE)


def find_angel_kernel_marker(text: str) -> str | None:
    return _first_line(text, ANGEL_KERNEL_RE)


def find_panic(text: str) -> str | None:
    return _first_line(text, PANIC_RE)


def find_systemd_target(text: str) -> str | None:
    return _first_line(text, SYSTEMD_TARGET_RE)


def find_angelboot_mode(text: str) -> str | None:
    match = ANGELBOOT_MODE_RE.search(text)
    return match.group(1) if match else None


def find_angelboot_phase(text: str) -> str | None:
    return _first_line(text, ANGELBOOT_PHASE_RE)


def find_angelboot_ready(text: str) -> str | None:
    return _first_line(text, ANGELBOOT_READY_RE)


def _short(value: str | None, limit: int = 200) -> str:
    return " ".join((value or "").split())[:limit]


def evaluate_boot_log(text: str, *, timed_out: bool = False,
                      timeout_secs: int | None = None) -> list[Check]:
    """Turn a captured boot log into named PASS/FAIL checks."""
    text = normalize_log(text)
    checks: list[Check] = []
    if timed_out:
        checks.append(Check(
            "boot-timeout", "FAIL",
            "boot did not complete within "
            f"{timeout_secs if timeout_secs is not None else '?'}s",
        ))

    menu = find_bootloader_menu(text)
    checks.append(Check(
        "bootloader-menu", "PASS" if menu else "FAIL",
        _short(menu) if menu else
        "no systemd-boot/boot menu line with an AngelOS! entry in the boot log",
    ))

    kernel_line = find_kernel_line(text)
    kernel_marker = find_angel_kernel_marker(text)
    kernel_ok = bool(
        kernel_line and (
            kernel_marker or "angel" in kernel_line.lower()
            or "vmlinuz-linux-angel" in text.lower()
        )
    )
    if kernel_line and kernel_ok:
        detail = _short(kernel_line, 160)
        if kernel_marker:
            detail += " | " + _short(kernel_marker, 80)
        checks.append(Check("kernel-linux-angel", "PASS", detail))
    elif kernel_line:
        checks.append(Check(
            "kernel-linux-angel", "FAIL",
            "Linux line does not identify linux-angel: " + _short(kernel_line),
        ))
    else:
        checks.append(Check(
            "kernel-linux-angel", "FAIL",
            "no 'Linux version <major>.<minor>.<patch>' line in the boot log",
        ))

    checks.append(Check(
        "angelos-kernel-marker", "PASS" if kernel_marker else "FAIL",
        _short(kernel_marker) if kernel_marker else
        "no 'AngelOS! Kernel <version>' line in the boot log",
    ))

    panic = find_panic(text)
    checks.append(Check(
        "no-kernel-panic", "FAIL" if panic else "PASS",
        "kernel panic/Oops/BUG: " + _short(panic) if panic else
        "no Kernel panic, Oops or BUG line in the boot log",
    ))

    target = find_systemd_target(text)
    checks.append(Check(
        "systemd-target", "PASS" if target else "FAIL",
        _short(target) if target else
        "no 'Reached target Multi-User System/Graphical Interface' line",
    ))

    mode = find_angelboot_mode(text)
    if mode == EXPECTED_MODE:
        checks.append(Check(
            "angelboot-mode", "PASS", f"AngelBoot: mode {mode}"
        ))
    elif mode is None:
        checks.append(Check(
            "angelboot-mode", "FAIL",
            f"no 'AngelBoot: mode {EXPECTED_MODE}' line in the boot log",
        ))
    else:
        checks.append(Check(
            "angelboot-mode", "FAIL",
            f"AngelBoot: mode {mode} (expected {EXPECTED_MODE})",
        ))

    phase = find_angelboot_phase(text)
    checks.append(Check(
        "angelboot-phase", "PASS" if phase else "FAIL",
        _short(phase) if phase else "no 'AngelBoot: [n/5]' phase line",
    ))

    ready = find_angelboot_ready(text)
    checks.append(Check(
        "angelboot-ready", "PASS" if ready else "FAIL",
        _short(ready) if ready else
        "no 'AngelBoot: SYSTEM READY' line (session did not start)",
    ))
    return checks


def boot_complete(text: str) -> bool:
    """True when enough serial markers prove the boot reached the session."""
    text = normalize_log(text)
    return bool(
        find_kernel_line(text)
        and find_angel_kernel_marker(text)
        and find_systemd_target(text)
        and find_angelboot_mode(text) == EXPECTED_MODE
        and find_angelboot_phase(text)
        and find_angelboot_ready(text)
    )


def monitor_boot(log_paths: list[Path], proc, timeout: float,
                 poll_interval: float = 0.25) -> str:
    """Wait for a log condition; return complete/panic/exited/timeout."""
    deadline = time.monotonic() + timeout
    last_heartbeat = time.monotonic()
    while True:
        text = read_logs(log_paths)
        if find_panic(text):
            return "panic"
        if boot_complete(text):
            return "complete"
        if proc.poll() is not None:
            return "exited"
        now = time.monotonic()
        if now >= deadline:
            return "timeout"
        if now - last_heartbeat >= 30:
            tail = " ".join(text.split()[-12:])
            print(f"... still booting, {int(max(0, deadline - now))}s left; "
                  f"tail: {tail!r}", flush=True)
            last_heartbeat = now
        time.sleep(min(poll_interval, max(0.0, deadline - now)))


def validate_iso_file(iso: Path | None) -> Check:
    if iso is None:
        return Check("iso-file", "FAIL", "no ISO given (use --iso <file>)")
    if not iso.exists():
        return Check("iso-file", "FAIL", f"ISO not found: {iso}")
    if not iso.is_file():
        return Check("iso-file", "FAIL", f"ISO is not a regular file: {iso}")
    size = iso.stat().st_size
    if size < 32774:
        return Check(
            "iso-file", "FAIL",
            f"ISO too small ({size} bytes); not an ISO 9660 image: {iso}",
        )
    try:
        with open(iso, "rb") as handle:
            handle.seek(32769)
            signature = handle.read(5)
    except OSError as exc:
        return Check("iso-file", "FAIL", f"cannot read ISO {iso}: {exc}")
    if signature != b"CD001":
        return Check(
            "iso-file", "FAIL",
            f"not an ISO 9660 image (missing CD001 signature): {iso}",
        )
    return Check("iso-file", "PASS", f"{iso.name} ({size} bytes, ISO 9660)")


def validate_iso_tree(extract_dir: Path) -> Check:
    """Reject a wrong ISO after /EFI, /loader and /arch/boot were extracted."""
    kernel = extract_dir / "arch" / "boot" / "x86_64" / "vmlinuz-linux-angel"
    if not kernel.is_file():
        return Check(
            "iso-structure", "FAIL",
            "wrong ISO: /arch/boot/x86_64/vmlinuz-linux-angel is missing",
        )
    entries_dir = extract_dir / "loader" / "entries"
    entries = sorted(entries_dir.glob("*.conf")) if entries_dir.is_dir() else []
    if not entries:
        return Check(
            "iso-structure", "FAIL",
            "wrong ISO: /loader/entries has no systemd-boot entries",
        )
    combined = ""
    for entry in entries:
        try:
            combined += entry.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
    if "linux-angel" not in combined and not re.search(r"AngelOS!", combined):
        return Check(
            "iso-structure", "FAIL",
            "wrong ISO: systemd-boot entries do not reference AngelOS!/linux-angel",
        )
    return Check(
        "iso-structure", "PASS",
        f"linux-angel kernel and {len(entries)} systemd-boot entries present",
    )


def check_host_tools() -> Check:
    missing = [tool for tool in REQUIRED_HOST_TOOLS if not shutil.which(tool)]
    if missing:
        return Check(
            "host-tools", "FAIL",
            "Missing host tools: " + ", ".join(missing),
        )
    return Check(
        "host-tools", "PASS",
        "qemu-system-x86_64, xorriso, mkfs.vfat, mmd, mcopy",
    )


def build_qemu_command(
    *, iso: Path, esp: Path, ovmf_code: str, vars_copy: Path,
    serial_log: Path, virtio_log: Path, mon_sock: Path,
    mem_mb: int, cpus: int, kvm: bool,
) -> list[str]:
    accel = (["-enable-kvm", "-cpu", "host"] if kvm else
             ["-accel", "tcg,thread=multi", "-cpu", "max"])
    return [
        "qemu-system-x86_64",
        "-name", "angelos-boot-verify",
        "-machine", "q35",
        "-m", str(mem_mb),
        "-smp", str(cpus),
        *accel,
        "-drive", f"if=pflash,format=raw,readonly=on,file={ovmf_code}",
        "-drive", f"if=pflash,format=raw,file={vars_copy}",
        "-drive", f"file={esp},format=raw,if=none,id=esp0",
        "-device", "virtio-blk-pci,drive=esp0,bootindex=1",
        "-drive", f"file={iso},media=cdrom,readonly=on,if=none,id=cd0",
        "-device", "virtio-scsi-pci,id=scsi0",
        "-device", "scsi-cd,drive=cd0,bootindex=2",
        "-device", "virtio-vga",
        "-device", "virtio-rng-pci",
        "-netdev", "user,id=n0",
        "-device", "virtio-net-pci,netdev=n0",
        "-device", "qemu-xhci",
        "-device", "usb-tablet",
        "-nographic",
        "-no-reboot",
        "-monitor", f"unix:{mon_sock},server=on,wait=off",
        "-serial", f"file:{serial_log}",
        "-chardev", f"file,id=vcon,path={virtio_log}",
        "-device", "virtio-serial-pci",
        "-device", "virtconsole,chardev=vcon",
    ]


def stop_qemu(proc, mon_sock: Path) -> str:
    """Quit QEMU through the monitor socket, then fall back to signals."""
    if proc is None:
        return "QEMU was not started"
    clean = False
    if proc.poll() is None:
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
                sock.settimeout(3)
                sock.connect(str(mon_sock))
                buf = b""
                try:
                    while b"(qemu) " not in buf:
                        chunk = sock.recv(4096)
                        if not chunk:
                            break
                        buf += chunk
                except socket.timeout:
                    pass
                sock.sendall(b"quit\n")
            try:
                proc.wait(timeout=10)
                clean = True
            except subprocess.TimeoutExpired:
                pass
        except OSError:
            pass
    if proc.poll() is None:
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
        except OSError:
            pass
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
            except OSError:
                pass
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                pass
    if clean:
        return "stopped cleanly via QEMU monitor quit"
    return f"stopped with status {proc.returncode}"


def _tail(path: Path, lines: int = 20) -> str:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    return "\n".join(text.splitlines()[-lines:])


def _tail_text(text: str, lines: int = 40) -> str:
    return "\n".join(text.splitlines()[-lines:])


def render_summary(
    checks: list[Check], *, title: str, meta: dict[str, str],
    excerpt: str = "", excerpt_title: str = "Boot log excerpt",
) -> tuple[str, str]:
    if any(c.status == "FAIL" for c in checks):
        verdict = "FAIL"
    elif any(c.status == "PASS" for c in checks):
        verdict = "PASS"
    else:
        verdict = "SKIP"
    passed = sum(1 for c in checks if c.status == "PASS")
    failed = sum(1 for c in checks if c.status == "FAIL")
    skipped = sum(1 for c in checks if c.status == "SKIP")
    lines = [
        f"## Boot verification - {verdict}",
        "",
        f"**{title}**",
        "",
        f"- Result: **{verdict}** ({passed} passed, {failed} failed, {skipped} skipped)",
    ]
    for key, value in meta.items():
        lines.append(f"- {key}: {value}")
    lines += ["", "| Check | Status | Detail |", "| --- | --- | --- |"]
    for check in checks:
        detail = " ".join(check.detail.split()).replace("|", "\\|")
        lines.append(f"| {check.name} | {check.status} | {detail[:400]} |")
    if excerpt:
        lines += ["", f"### {excerpt_title}", "", "```text", excerpt, "```"]
    return verdict, "\n".join(lines) + "\n"


def _finish(out: Path, checks: list[Check], *, title: str,
            meta: dict[str, str], excerpt: str = "",
            excerpt_title: str = "Boot log excerpt") -> int:
    verdict, summary = render_summary(
        checks, title=title, meta=meta, excerpt=excerpt,
        excerpt_title=excerpt_title,
    )
    out.mkdir(parents=True, exist_ok=True)
    (out / "summary.md").write_text(summary, encoding="utf-8")
    print(summary, flush=True)
    step_summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if step_summary:
        try:
            with open(step_summary, "a", encoding="utf-8") as handle:
                handle.write(summary)
        except OSError:
            pass
    return 0 if verdict in ("PASS", "SKIP") else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Boot the AngelOS! ISO headless in QEMU and verify the log."
    )
    parser.add_argument("--iso", help="path to the AngelOS! ISO file")
    parser.add_argument("--out", default="boot-verify-out", help="output directory")
    parser.add_argument("--timeout", type=int, default=900,
                        help="boot timeout in seconds (default: 900)")
    parser.add_argument("--mem", type=int, default=6144, help="guest RAM in MiB")
    parser.add_argument("--cpus", type=int, default=2)
    parser.add_argument("--dry-run", action="store_true",
                        help="do not start QEMU; print the plan and write a SKIP summary")
    args = parser.parse_args(argv)

    out = Path(args.out).resolve()
    work = out / "work"
    serial_log = out / "serial.log"
    virtio_log = out / "virtio-console.log"
    mon_sock = work / "monitor.sock"
    iso = Path(args.iso).resolve() if args.iso else None
    meta = {
        "Timestamp (UTC)": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "Boot timeout": f"{args.timeout}s",
    }

    if args.dry_run:
        cmd = build_qemu_command(
            iso=iso or Path("<ISO>"), esp=work / "esp.img",
            ovmf_code="<OVMF_CODE>", vars_copy=work / "OVMF_VARS.fd",
            serial_log=serial_log, virtio_log=virtio_log, mon_sock=mon_sock,
            mem_mb=args.mem, cpus=args.cpus, kvm=kvm_usable(),
        )
        meta["ISO"] = str(iso) if iso else "(not provided)"
        checks = [Check("dry-run", "SKIP", "QEMU was not started")]
        return _finish(
            out, checks, title="dry run - QEMU was not started", meta=meta,
            excerpt=shlex.join(cmd), excerpt_title="Planned QEMU command",
        )

    checks: list[Check] = []
    iso_check = validate_iso_file(iso)
    checks.append(iso_check)
    if iso_check.status != "PASS":
        return _finish(out, checks, title="Boot verification did not start",
                       meta=meta)
    assert iso is not None
    meta["ISO"] = f"{iso.name} ({iso.stat().st_size} bytes)"

    tools_check = check_host_tools()
    checks.append(tools_check)
    if tools_check.status != "PASS":
        return _finish(out, checks, title="Boot verification did not start",
                       meta=meta)

    try:
        ovmf_code, ovmf_vars = find_ovmf()
        checks.append(Check("ovmf", "PASS", Path(ovmf_code).name))
    except Exception as exc:
        checks.append(Check("ovmf", "FAIL", str(exc)))
        return _finish(out, checks, title="Boot verification did not start",
                       meta=meta)

    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True, exist_ok=True)
    for path in (serial_log, virtio_log, out / "qemu.log",
                 out / "qemu-command.txt"):
        path.unlink(missing_ok=True)
    vars_copy = work / "OVMF_VARS.fd"
    extract_dir = work / "extract"
    esp = work / "esp.img"
    try:
        shutil.copyfile(ovmf_vars, vars_copy)
        extract_iso_files(str(iso), extract_dir)
        tree_check = validate_iso_tree(extract_dir)
        checks.append(tree_check)
        if tree_check.status != "PASS":
            return _finish(out, checks, title="Wrong or incomplete ISO",
                           meta=meta)
        info = build_esp(str(iso), extract_dir, esp, EXPECTED_MODE,
                         menu_timeout=MENU_TIMEOUT_SECONDS)
        checks.append(Check(
            "iso-boot-files", "PASS",
            f"entry {info['entry']} selected; kernel/initrd copied from ISO",
        ))
    except Exception as exc:
        checks.append(Check("iso-extract", "FAIL", str(exc)))
        return _finish(out, checks, title="Could not prepare the ISO boot",
                       meta=meta)

    kvm = kvm_usable()
    meta["Acceleration"] = "kvm" if kvm else "tcg"
    meta["CPU/RAM"] = f"{args.cpus} vCPU / {args.mem} MiB"
    cmd = build_qemu_command(
        iso=iso, esp=esp, ovmf_code=ovmf_code, vars_copy=vars_copy,
        serial_log=serial_log, virtio_log=virtio_log, mon_sock=mon_sock,
        mem_mb=args.mem, cpus=args.cpus, kvm=kvm,
    )
    (out / "qemu-command.txt").write_text(shlex.join(cmd) + "\n", encoding="utf-8")

    proc = None
    reason = "not-started"
    try:
        try:
            with open(out / "qemu.log", "w", encoding="utf-8") as qlog:
                proc = subprocess.Popen(
                    cmd, stdin=subprocess.DEVNULL, stdout=qlog,
                    stderr=subprocess.STDOUT, start_new_session=True,
                )
        except Exception as exc:
            checks.append(Check("qemu-start", "FAIL", f"QEMU could not start: {exc}"))
            return _finish(out, checks, title="QEMU did not start", meta=meta)

        time.sleep(0.3)
        if proc.poll() is not None:
            tail = _tail(out / "qemu.log")
            checks.append(Check(
                "qemu-start", "FAIL",
                f"QEMU exited immediately (status {proc.returncode}): "
                f"{_short(tail, 500)}",
            ))
        else:
            checks.append(Check(
                "qemu-start", "PASS",
                "QEMU started headless (-nographic, serial log captured)",
            ))
            reason = monitor_boot([serial_log, virtio_log], proc, args.timeout)
            time.sleep(0.4)

        text = read_logs([serial_log, virtio_log])
        checks.extend(evaluate_boot_log(
            text, timed_out=(reason == "timeout"), timeout_secs=args.timeout,
        ))
        if reason == "exited" and not boot_complete(text) and not find_panic(text):
            checks.append(Check(
                "qemu-process", "FAIL",
                f"QEMU exited before boot completed (status {proc.returncode}): "
                f"{_short(_tail(out / 'qemu.log'), 400) or 'no qemu.log output'}",
            ))
        if reason == "panic":
            print("Kernel panic detected; stopping QEMU early.", flush=True)
    finally:
        if proc is not None:
            checks.append(Check("qemu-stop", "PASS", stop_qemu(proc, mon_sock)))

    text = read_logs([serial_log, virtio_log])
    verdict = "FAIL" if any(c.status == "FAIL" for c in checks) else "PASS"
    title = ("QEMU boot passed all hard checks" if verdict == "PASS"
             else "QEMU boot verification failed")
    return _finish(
        out, checks, title=title, meta=meta,
        excerpt=_tail_text(text, 40),
    )


if __name__ == "__main__":
    sys.exit(main())
