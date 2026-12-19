"""Entry point for the QEMU unattended install test (see tools/README-qemu-install-test.md).

Flow:
  1. Boot the live ISO (test ESP, angelos.boot=installer) with a second qcow2
     disk attached.
  2. Run ``angelos-install --unattended --config ...`` on that disk via the
     serial shell.
  3. Power off the live system cleanly, check the qcow2 image, convert it to a
     sparse raw disk, and add the serial console to the test copy of its ESP
     entries (test instrumentation only).
  4. Boot the installed disk through OVMF/systemd-boot and check the installed
     system via the serial console, then write a PASS/FAIL summary.
"""
from __future__ import annotations

import argparse
import base64
import re
import shlex
import shutil
import subprocess
import sys
import time
import traceback
from datetime import datetime, timezone
from pathlib import Path

from qemu_smoke.iso import (build_esp, extract_iso_files, find_ovmf, kvm_usable,
                            run as run_cmd)
from qemu_smoke.result import Result, extract_key_lines
from qemu_smoke.vm import Guest, QemuVm

from .checks import run_target_checks
from .esp import patch_target_esp

HEADING = "QEMU install test"
DEFAULT_SETTINGS = {
    "hostname": "angelos-test",
    "user": "angel",
    "timezone": "Europe/Berlin",
    "locale": "de_DE.UTF-8",
    "keymap": "de",
    "filesystem": "ext4",
    "bootloader": "systemd-boot",
}


def _write_summary(out: Path, result: Result, title: str, verdict: str) -> int:
    for name in ("target/serial.log", "live/serial.log", "serial.log"):
        serial_log = out / name
        if serial_log.is_file() and serial_log.stat().st_size:
            result.excerpt = "\n".join(
                serial_log.read_text(errors="replace").replace("\r", "").splitlines()[-90:])
            break
    summary = result.summary(title, verdict, heading=HEADING)
    (out / "summary.md").write_text(summary)
    print(summary, flush=True)
    return 0 if verdict in ("PASS", "SKIP") else 1


def _policy_ok(password: str, user: str) -> bool:
    if not (12 <= len(password) <= 128):
        return False
    if any(ch.isspace() for ch in password):
        return False
    groups = sum(bool(re.search(p, password)) for p in
                 (r"[a-z]", r"[A-Z]", r"[0-9]", r"[^A-Za-z0-9]"))
    if groups < 3:
        return False
    if re.search(r"(.)\1{3,}", password):
        return False

    def char_class(ch: str) -> str:
        if "a" <= ch <= "z":
            return "lower"
        if "A" <= ch <= "Z":
            return "upper"
        if "0" <= ch <= "9":
            return "digit"
        return "other"

    run = 1
    for prev, cur in zip(password, password[1:]):
        run = run + 1 if char_class(prev) == char_class(cur) else 1
        if run > 4:
            return False
    seq = 1
    direction = 0
    for prev, cur in zip(password, password[1:]):
        diff = ord(cur) - ord(prev)
        if diff in (-1, 1):
            if direction == diff:
                seq += 1
            else:
                direction = diff
                seq = 2
            if seq > 4:
                return False
        else:
            seq = 1
            direction = 0
    lowered = password.lower()
    if user.lower() in lowered:
        return False
    if any(word in lowered for word in ("passwort", "password", "angelos", "auriel")):
        return False
    return True


def generate_password(user: str) -> str:
    """Create a random password that passes the AngelOS! password policy."""
    import secrets

    lower = "abcdefghijkmnpqrstuvwxyz"
    upper = "ABCDEFGHJKLMNPQRSTUVWXYZ"
    digits = "23456789"
    special = "!@#$%^&*?-+=_"
    alphabet = lower + upper + digits
    while True:
        chars = [
            secrets.choice(lower), secrets.choice(upper),
            secrets.choice(digits), secrets.choice(special),
        ]
        chars += [secrets.choice(alphabet) for _ in range(10)]
        chars += [secrets.choice(special), secrets.choice(upper),
                  secrets.choice(digits), secrets.choice(lower)]
        secrets.SystemRandom().shuffle(chars)
        candidate = "".join(chars)
        if _policy_ok(candidate, user):
            return candidate


def _write_guest_file(guest: Guest, path: str, content: str) -> None:
    encoded = base64.b64encode(content.encode()).decode()
    status, output = guest.run(
        f"printf '%s' {shlex.quote(encoded)} | base64 -d | "
        f"sudo -n tee {shlex.quote(path)} >/dev/null && "
        f"sudo -n chmod 600 {shlex.quote(path)}", 60)
    if status != 0:
        raise RuntimeError(f"could not write {path} in the guest: {output[:300]}")


def _plan_cmd(*, work: Path, iso: Path, esp: Path, target_disk: Path,
              target_format: str, boot_from_target: bool, mem_mb: int,
              cpus: int) -> str:
    accel = ["-enable-kvm", "-cpu", "host"] if kvm_usable() else \
            ["-accel", "tcg,thread=multi", "-cpu", "max"]
    cmd = [
        "qemu-system-x86_64", "-machine", "q35", "-m", str(mem_mb),
        "-smp", str(cpus), *accel,
        "-drive", "if=pflash,format=raw,readonly=on,file=<OVMF_CODE>",
        "-drive", f"if=pflash,format=raw,file={work / 'OVMF_VARS.fd'}",
    ]
    if boot_from_target:
        cmd += [
            "-drive", f"file={target_disk},format={target_format},if=none,id=target0",
            "-device", "virtio-blk-pci,drive=target0,bootindex=1",
        ]
    else:
        cmd += [
            "-drive", f"file={esp},format=raw,if=none,id=esp0",
            "-device", "virtio-blk-pci,drive=esp0,bootindex=1",
            "-drive", f"file={target_disk},format={target_format},if=none,id=target0",
            "-device", "virtio-blk-pci,drive=target0,bootindex=3",
            "-drive", f"file={iso},media=cdrom,readonly=on,if=none,id=cd0",
            "-device", "virtio-scsi-pci,id=scsi0",
            "-device", "scsi-cd,drive=cd0,bootindex=2",
        ]
    cmd += [
        "-device", "virtio-vga", "-device", "virtio-rng-pci",
        "-netdev", "user,id=n0", "-device", "virtio-net-pci,netdev=n0",
        "-device", "qemu-xhci", "-device", "usb-tablet",
        "-display", "none", "-no-reboot",
        "-chardev", f"socket,id=ser0,path={work / 'serial.sock'},server=on,wait=on",
        "-serial", "chardev:ser0",
        "-monitor", f"unix:{work / 'monitor.sock'},server=on,wait=off",
    ]
    return " ".join(cmd)


def _installer_config(settings: dict[str, str], disk: str, user_pass: str,
                      root_pass: str) -> str:
    return "\n".join([
        "# AngelOS! X unattended install test configuration",
        f"DISK={disk}",
        f"HOSTNAME={settings['hostname']}",
        f"USER={settings['user']}",
        f"FILESYSTEM={settings['filesystem']}",
        "ENCRYPT=0",
        f"TIMEZONE={settings['timezone']}",
        f"LOCALE={settings['locale']}",
        f"KEYMAP={settings['keymap']}",
        f"BOOTLOADER={settings['bootloader']}",
        "NO_EXTRAS=1",
        f"PASSWORD={user_pass}",
        f"ROOT_PASSWORD={root_pass}",
    ]) + "\n"


def _wait_for_vm_exit(vm: QemuVm, timeout: float) -> int | None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if vm.proc is not None and vm.proc.poll() is not None:
            return vm.proc.returncode
        time.sleep(0.5)
    return None


def _poweroff_live(vm: QemuVm, result: Result) -> None:
    mark = len(vm.text())
    vm.send("sync\n")
    time.sleep(1.5)
    vm.send("sudo -n systemctl poweroff\n")
    status = _wait_for_vm_exit(vm, 180)
    tail = vm.text()[mark:]
    if status is None:
        result.fail("live/poweroff", "guest did not power off within 180 s after systemctl poweroff")
        return
    evidence = re.search(r"reboot: Power down|Reached target.*Power-Off|System is powering down", tail)
    if status == 0:
        result.add("PASS", "live/poweroff",
                   "systemctl poweroff shut down QEMU cleanly"
                   + (" (Power down seen on serial)" if evidence else ""))
    else:
        result.fail("live/poweroff", f"QEMU exited with status {status} after poweroff")


def _boot_live(iso: Path, out: Path, work: Path, target_qcow2: Path,
               settings: dict[str, str], user_pass: str, root_pass: str,
               result: Result, args: argparse.Namespace) -> Path:
    live_out = out / "live"
    live_work = work / "live"
    live_out.mkdir(parents=True, exist_ok=True)
    live_work.mkdir(parents=True, exist_ok=True)

    vm: QemuVm | None = None
    try:
        extract_dir = live_work / "extract"
        shutil.rmtree(extract_dir, ignore_errors=True)
        extract_iso_files(str(iso), extract_dir)
        esp = live_work / "esp.img"
        info = build_esp(str(iso), extract_dir, esp, "installer")
        result.add("PASS", "live/esp", f"entry {info['entry']} selected (angelos.boot=installer)")

        vm = QemuVm(iso=iso, esp=esp, work=live_work, out=live_out,
                    mem_mb=args.mem, cpus=args.cpus, target_disk=target_qcow2,
                    target_format="qcow2", name="angelos-install-live")
        vm.start()
        result.meta["Acceleration (live)"] = "kvm" if vm.kvm else "tcg"
        result.add("PASS", "live/qemu", "started (" + ("KVM" if vm.kvm else "TCG") + ")")

        if not vm.wait_for(r"Linux version \d", min(args.boot_timeout, 420)):
            result.fail("live/boot-kernel", "no 'Linux version' line on the serial console")
            vm.screenshot("live-no-kernel", result)
            raise RuntimeError("live ISO kernel did not boot")
        line = extract_key_lines(vm.text(), r"Linux version \d", 1)
        result.add("PASS", "live/boot-kernel", line[0][:200] if line else "Linux started")

        if vm.wait_for(
            r"Startup finished in|Reached target (Multi-User|Graphical|Basic) System|"
            r"login: |angelos\.boot", min(args.boot_timeout, 900)):
            result.add("PASS", "live/boot-userspace", "systemd reached userspace")
        else:
            result.add("WARN", "live/boot-userspace",
                       "no userspace marker seen (continuing to look for login)")

        guest = Guest(vm, result)
        if not guest.login():
            result.fail("live/serial-login", "could not log in as angel on ttyS0")
            vm.screenshot("live-no-login", result)
            result.findings["Live serial tail"] = extract_key_lines(vm.text(), r".", 30)
            raise RuntimeError("serial login to live system failed")
        result.add("PASS", "live/serial-login", "logged in as angel on ttyS0 (empty password)")

        _status, mode_out = guest.run(
            "cat /run/angelos/mode 2>/dev/null || true; "
            "command -v angelos-install || true", 30)
        result.findings["Live boot mode and installer"] = mode_out.splitlines()
        if "installer" in mode_out:
            result.add("PASS", "live/boot-mode", "angelos.boot=installer active")
        else:
            result.add("WARN", "live/boot-mode", f"unexpected boot mode output: {mode_out[:120]}")
        if "/angelos-install" in mode_out:
            result.add("PASS", "live/installer-present", "angelos-install is in PATH")
        else:
            result.fail("live/installer-present", "angelos-install not found on the live system")
            raise RuntimeError("installer not available in live system")

        _status, disk_out = guest.run(
            "for d in /dev/vd? /dev/sd?; do [ -b \"$d\" ] || continue; "
            "size=$(lsblk -bno SIZE \"$d\" 2>/dev/null || echo 0); "
            "if [ \"$size\" -ge 20000000000 ]; then echo \"$d $size\"; fi; done | head -n1",
            60)
        disk_line = next((ln.strip() for ln in disk_out.splitlines() if ln.strip()), "")
        if not disk_line:
            result.fail("live/target-disk", "no >=20 GiB target block device found in guest")
            raise RuntimeError("target disk not found in live guest")
        target_dev = disk_line.split()[0]
        result.add("PASS", "live/target-disk", f"{target_dev} ({disk_line.split()[1]} bytes)")

        config_path = "/tmp/angelos-unattended.conf"
        _write_guest_file(guest, config_path,
                          _installer_config(settings, target_dev, user_pass, root_pass))
        result.add("PASS", "install/config", f"wrote {config_path} for {target_dev}")

        result.add("PASS", "install/started",
                   "running angelos-install --unattended --config " + config_path)
        status, install_out = guest.run(
            f"sudo -n /usr/local/bin/angelos-install --unattended --config {config_path}",
            args.install_timeout)
        tail = "\n".join(install_out.splitlines()[-80:])
        result.findings["Installer output (tail)"] = tail.splitlines()[-80:]
        if status != 0 or "AngelOS! is installed." not in install_out:
            result.fail("install/unattended",
                        f"installer failed (status {status}): {tail[-500:]}")
            vm.screenshot("live-install-failed", result)
            raise RuntimeError("unattended installer failed")
        result.add("PASS", "install/unattended",
                   "angelos-install exited 0 and reported 'AngelOS! is installed.'")

        _status, parts = guest.run(
            f"lsblk -no NAME,FSTYPE,LABEL {shlex.quote(target_dev)} 2>&1", 60)
        result.findings["Target disk layout (live)"] = parts.splitlines()
        if "ANGELOS-ESP" in parts and "vfat" in parts and "ANGELOS" in parts:
            result.add("PASS", "install/partitions", "ESP (vfat, ANGELOS-ESP) and root (ANGELOS) written")
        else:
            result.fail("install/partitions", f"unexpected target layout: {parts[:300]}")

        _status, install_log = guest.run(
            "sudo -n tail -n 80 /var/log/angelos-install.log 2>&1", 60)
        result.findings["Installer log (tail)"] = install_log.splitlines()[-80:]
        if "ERROR:" in install_log:
            result.fail("install/log", "installer log contains ERROR lines")
        else:
            result.add("PASS", "install/log", "no ERROR lines in /var/log/angelos-install.log")

        vm.screenshot("live-install-finished", result)
        _poweroff_live(vm, result)
        return esp
    finally:
        if vm is not None:
            vm.stop()


def _boot_target(iso: Path, esp: Path, out: Path, work: Path, target_raw: Path,
                 settings: dict[str, str], user_pass: str, result: Result,
                 args: argparse.Namespace) -> None:
    target_out = out / "target"
    target_work = work / "target"
    target_out.mkdir(parents=True, exist_ok=True)
    target_work.mkdir(parents=True, exist_ok=True)

    vm: QemuVm | None = None
    try:
        vm = QemuVm(iso=iso, esp=esp, work=target_work, out=target_out,
                    mem_mb=args.mem, cpus=args.cpus, target_disk=target_raw,
                    target_format="raw", boot_from_target=True,
                    name="angelos-install-target")
        vm.start()
        result.meta["Acceleration (target)"] = "kvm" if vm.kvm else "tcg"
        result.add("PASS", "target/qemu", "started target disk boot (" +
                   ("KVM" if vm.kvm else "TCG") + ")")

        if not vm.wait_for(r"Linux version \d", min(args.boot_timeout, 600)):
            result.fail("target/boot-kernel", "no 'Linux version' line from the target disk")
            vm.screenshot("target-no-kernel", result)
            result.findings["Target serial tail"] = extract_key_lines(vm.text(), r".", 40)
            raise RuntimeError("installed system kernel did not boot")
        lines = extract_key_lines(vm.text(), r"Linux version \d", 1)
        result.add("PASS", "target/boot-kernel", lines[0][:200] if lines else "Linux started")
        vm.screenshot("target-kernel", result)

        if vm.wait_for(
            r"Reached target (Multi-User|Graphical|Basic) System|Startup finished in",
            min(args.target_timeout, 900),
        ):
            result.add("PASS", "target/boot-userspace", "systemd reached multi-user/graphical target")
        else:
            result.add("WARN", "target/boot-userspace",
                       "no userspace target marker seen before timeout")

        if not vm.wait_for(r"login: ", args.target_timeout):
            result.fail("target/login-prompt", "no login prompt on the target serial console")
            vm.screenshot("target-no-login", result)
            result.findings["Target serial tail"] = extract_key_lines(vm.text(), r".", 40)
            raise RuntimeError("installed system did not reach a login prompt")
        result.add("PASS", "target/login-prompt", "login prompt seen on serial console (ttyS0)")
        vm.screenshot("target-login-prompt", result)

        guest = Guest(vm, result)
        if not guest.login(settings["user"], password=user_pass):
            result.fail("target/serial-login",
                        f"could not log in as {settings['user']} on ttyS0")
            vm.screenshot("target-login-failed", result)
            result.findings["Target serial tail"] = extract_key_lines(vm.text(), r".", 40)
            raise RuntimeError("serial login to installed system failed")
        result.add("PASS", "target/serial-login",
                   f"logged in as {settings['user']} on ttyS0 with the installer password")

        run_target_checks(guest, vm, result, settings)
        vm.screenshot("target-final", result)
        result.findings["Target serial excerpt"] = extract_key_lines(
            vm.text(), r"Linux version|AngelOS|systemd\[1\]:|login:|angel", 40)
    finally:
        if vm is not None:
            vm.stop()


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Install AngelOS! X unattended on a QEMU disk and boot the result.")
    parser.add_argument("--iso", help="path to the AngelOS! X live ISO")
    parser.add_argument("--out", default="qemu-install-out", help="output directory")
    parser.add_argument("--boot-timeout", type=int, default=1500,
                        help="live/target boot timeout in seconds (default: 1500)")
    parser.add_argument("--install-timeout", type=int, default=3600,
                        help="unattended install timeout in seconds (default: 3600)")
    parser.add_argument("--target-timeout", type=int, default=1200,
                        help="installed system boot timeout in seconds (default: 1200)")
    parser.add_argument("--mem", type=int, default=6144, help="guest RAM in MiB")
    parser.add_argument("--cpus", type=int, default=2)
    parser.add_argument("--disk-size", default="24G",
                        help="virtual size of the target disk (default: 24G)")
    parser.add_argument("--hostname", default=DEFAULT_SETTINGS["hostname"])
    parser.add_argument("--user", default=DEFAULT_SETTINGS["user"])
    parser.add_argument("--timezone", default=DEFAULT_SETTINGS["timezone"])
    parser.add_argument("--locale", default=DEFAULT_SETTINGS["locale"])
    parser.add_argument("--keymap", default=DEFAULT_SETTINGS["keymap"])
    parser.add_argument("--filesystem", choices=["ext4", "btrfs"],
                        default=DEFAULT_SETTINGS["filesystem"])
    parser.add_argument("--bootloader", choices=["systemd-boot"],
                        default=DEFAULT_SETTINGS["bootloader"])
    parser.add_argument("--dry-run", action="store_true",
                        help="do not start QEMU; print the plan and write a SKIP summary")
    args = parser.parse_args()

    out = Path(args.out).resolve()
    work = out / "work"
    out.mkdir(parents=True, exist_ok=True)
    result = Result()
    settings = {
        "hostname": args.hostname,
        "user": args.user,
        "timezone": args.timezone,
        "locale": args.locale,
        "keymap": args.keymap,
        "filesystem": args.filesystem,
        "bootloader": args.bootloader,
    }
    result.meta["Timestamp (UTC)"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    result.meta["Target disk"] = f"{args.disk_size} qcow2 -> raw"
    result.meta["Install settings"] = (
        f"hostname={settings['hostname']}, user={settings['user']}, "
        f"locale={settings['locale']}, keymap={settings['keymap']}, "
        f"timezone={settings['timezone']}, fs={settings['filesystem']}, "
        f"bootloader={settings['bootloader']}"
    )
    result.meta["Timeouts"] = (
        f"boot={args.boot_timeout}s, install={args.install_timeout}s, "
        f"target={args.target_timeout}s"
    )

    iso = Path(args.iso).resolve() if args.iso else None

    # ---------------- dry run -------------------------------------------------
    if args.dry_run:
        result.meta["ISO"] = str(iso) if iso else "(not provided)"
        target_qcow2 = work / "target.qcow2"
        esp = work / "live" / "esp.img"
        result.add("SKIP", "live boot + unattended install",
                   "dry run; not started")
        result.add("SKIP", "live clean poweroff", "dry run; not started")
        result.add("SKIP", "target boot from installed disk", "dry run; not started")
        result.add("SKIP", "installed system checks", "dry run; not started")
        if iso and iso.is_file():
            result.add("SKIP", "qemu", f"dry run; ISO present ({iso.stat().st_size} bytes)")
            result.findings["Planned live QEMU command (dry run)"] = [
                _plan_cmd(work=work / "live", iso=iso, esp=esp, target_disk=target_qcow2,
                          target_format="qcow2", boot_from_target=False,
                          mem_mb=args.mem, cpus=args.cpus)]
            result.findings["Planned target QEMU command (dry run)"] = [
                _plan_cmd(work=work / "target", iso=iso, esp=esp,
                          target_disk=work / "target.raw", target_format="raw",
                          boot_from_target=True, mem_mb=args.mem, cpus=args.cpus)]
        else:
            result.add("SKIP", "qemu", "dry run without ISO file")
        summary = result.summary("dry run - QEMU was not started", "SKIP", heading=HEADING)
        print(summary, flush=True)
        (out / "summary.md").write_text(summary)
        return 0

    if not iso or not iso.is_file():
        result.fail("iso file", f"ISO not found: {iso}")
        return _write_summary(out, result, "No ISO file to boot", "FAIL")
    result.meta["ISO"] = f"{iso.name} ({iso.stat().st_size} bytes)"
    result.meta["KVM"] = "yes" if kvm_usable() else "no (TCG, slow)"

    work.mkdir(parents=True, exist_ok=True)
    target_qcow2 = work / "target.qcow2"
    target_raw = work / "target.raw"
    user_pass = generate_password(settings["user"])
    root_pass = generate_password("root")

    try:
        missing = [tool for tool in
                   ("qemu-system-x86_64", "qemu-img", "xorriso",
                    "mkfs.vfat", "mmd", "mcopy")
                   if not shutil.which(tool)]
        if missing:
            raise RuntimeError(f"Missing host tools: {', '.join(missing)}")
        find_ovmf()

        for path in (target_qcow2, target_raw):
            path.unlink(missing_ok=True)
        run_cmd(["qemu-img", "create", "-f", "qcow2", str(target_qcow2), args.disk_size],
                timeout=120)
        result.add("PASS", "target/qcow2", f"created {args.disk_size} qcow2 disk")

        esp = _boot_live(iso, out, work, target_qcow2, settings,
                         user_pass, root_pass, result, args)

        check = subprocess.run(["qemu-img", "check", str(target_qcow2)],
                               capture_output=True, text=True, timeout=120)
        check_out = (check.stdout + check.stderr).strip()
        result.findings["qemu-img check target.qcow2"] = check_out.splitlines()[-20:]
        if check.returncode == 0:
            result.add("PASS", "target/qcow2-check", "qemu-img check found no errors")
        else:
            result.fail("target/qcow2-check", check_out[-300:] or "qemu-img check failed")

        run_cmd(["qemu-img", "convert", "-f", "qcow2", "-O", "raw", "-S", "4k",
                 str(target_qcow2), str(target_raw)], timeout=600)
        target_qcow2.unlink(missing_ok=True)
        result.add("PASS", "target/raw-convert",
                   f"converted target disk to sparse raw ({target_raw.stat().st_size} bytes)")
        shutil.rmtree(work / "live", ignore_errors=True)

        patch = patch_target_esp(target_raw)
        result.add("PASS", "target/esp-serial",
                   "test-only serial console added to target ESP entries "
                   f"(ESP offset {patch['offset']})")
        entry = patch["entries"]["angelos.conf"]
        result.findings["Target ESP entry before test patch"] = entry["original"].splitlines()
        result.findings["Target ESP entry after test patch"] = entry["patched"].splitlines()

        _boot_target(iso, esp, out, work, target_raw, settings,
                     user_pass, result, args)

        verdict = result.verdict()
        title = ("unattended install succeeded and the installed system booted to login"
                 if verdict == "PASS" else "see failed checks")
        return _write_summary(out, result, title, verdict)

    except Exception as exc:
        result.fail("qemu-install-test", str(exc))
        result.findings["Traceback"] = traceback.format_exc().splitlines()[-20:]
        return _write_summary(out, result, "QEMU install test failed", "FAIL")


if __name__ == "__main__":
    sys.exit(main())
