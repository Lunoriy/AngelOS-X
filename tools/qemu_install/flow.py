"""Live-install and target-boot QEMU flow for the QEMU install test."""
from __future__ import annotations

import argparse
import base64
import re
import shlex
import shutil
import time
from pathlib import Path

from qemu_smoke.iso import build_esp, extract_iso_files, kvm_usable, qemu_data_dir
from qemu_smoke.result import Result, extract_key_lines
from qemu_smoke.vm import Guest, QemuVm

from .checks import run_target_checks
from .preflight import LUKS_KEY_PATH, _installer_config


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
        "qemu-system-x86_64", "-machine", "q35",
    ]
    data_dir = qemu_data_dir()
    if data_dir:
        cmd += ["-L", data_dir]
    cmd += [
        "-m", str(mem_mb),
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
               luks_pass: str, result: Result, args: argparse.Namespace) -> Path:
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
        encrypted = settings.get("encrypt") == "yes"
        if encrypted:
            _write_guest_file(guest, LUKS_KEY_PATH, luks_pass + "\n")
            result.add("PASS", "install/luks-key",
                       f"wrote mode-0600 passphrase file {LUKS_KEY_PATH} in the live guest")
        _write_guest_file(guest, config_path,
                          _installer_config(settings, target_dev, user_pass, root_pass,
                                            LUKS_KEY_PATH))
        result.add("PASS", "install/config", f"wrote {config_path} for {target_dev}")

        # A dry run first proves the plan renders on the live system without
        # touching the disk; a failure here is reported separately.
        _status, dry_out = guest.run(
            f"sudo -n /usr/local/bin/angelos-install --unattended --config {config_path} --dry-run",
            min(args.install_timeout, 300))
        if "Dry run finished" in dry_out and "AngelOS! is installed." not in dry_out:
            result.add("PASS", "install/dry-run", "dry run finished without changing the disk")
        else:
            result.add("WARN", "install/dry-run",
                       "dry run output unexpected: " + " | ".join(dry_out.splitlines()[-4:])[:300])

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
            f"lsblk -no NAME,FSTYPE,LABEL,UUID {shlex.quote(target_dev)} 2>&1", 60)
        result.findings["Target disk layout (live)"] = parts.splitlines()
        esp_line = next((ln for ln in parts.splitlines() if "ANGELOS-ESP" in ln), "")
        root_line = next((ln for ln in parts.splitlines()
                          if re.search(r"\bANGELOS\b", ln) and "ANGELOS-ESP" not in ln), "")
        if encrypted:
            luks_ok = "crypto_LUKS" in parts
            mapper_ok = "cryptroot" in parts and ("ext4" in parts or "btrfs" in parts)
            if esp_line and "vfat" in esp_line and luks_ok and mapper_ok:
                result.add("PASS", "install/partitions",
                           "ESP (vfat, ANGELOS-ESP), LUKS2 root (crypto_LUKS) and cryptroot filesystem written")
            else:
                result.fail("install/partitions", f"unexpected encrypted target layout: {parts[:300]}")
            if re.search(r"ANGELOS-ESP\s+\S+\s+[0-9A-Fa-f-]{36}", parts) and \
                    re.search(r"crypto_LUKS.*[0-9A-Fa-f-]{36}", parts):
                result.add("PASS", "install/uuids",
                           "ESP and LUKS2 root carry UUIDs")
            else:
                result.fail("install/uuids", f"missing UUIDs: {parts[:300]}")
        elif esp_line and "vfat" in esp_line and root_line and (
                "ext4" in root_line or "btrfs" in root_line):
            result.add("PASS", "install/partitions", "ESP (vfat, ANGELOS-ESP) and root (ANGELOS) written")
        else:
            result.fail("install/partitions", f"unexpected target layout: {parts[:300]}")
        if not encrypted:
            if re.search(r"ANGELOS-ESP\s+\S+\s+[0-9A-Fa-f-]{36}", parts) and \
                    re.search(r"\bANGELOS\s+\S+\s+[0-9A-Fa-f-]{36}", parts):
                result.add("PASS", "install/uuids", "ESP and root carry filesystem UUIDs")
            else:
                result.fail("install/uuids", f"missing filesystem UUIDs: {parts[:300]}")

        _status, install_log = guest.run(
            "sudo -n tail -n 80 /var/log/angelos-install.log 2>&1", 60)
        result.findings["Installer log (tail)"] = install_log.splitlines()[-80:]
        if "ERROR:" in install_log or "Unexpected failure" in install_log:
            result.fail("install/log", "installer log contains error lines")
        else:
            result.add("PASS", "install/log", "no error lines in /var/log/angelos-install.log")
        if encrypted:
            if luks_pass and (luks_pass in install_out or luks_pass in install_log):
                result.fail("install/passphrase-hidden",
                            "the LUKS passphrase appeared in installer output or log")
            else:
                result.add("PASS", "install/passphrase-hidden",
                           "the LUKS passphrase is not in installer output or log")

        vm.screenshot("live-install-finished", result)
        _poweroff_live(vm, result)
        return esp
    finally:
        if vm is not None:
            vm.stop()


def _boot_target(iso: Path, esp: Path, out: Path, work: Path, target_raw: Path,
                 settings: dict[str, str], user_pass: str, luks_pass: str,
                 result: Result, args: argparse.Namespace) -> None:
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

        if settings.get("encrypt") == "yes":
            prompt = vm.wait_for(r"(?i)enter passphrase|passphrase for",
                                 min(args.boot_timeout, 600))
            if not prompt:
                result.fail("target/luks-prompt",
                            "no initramfs passphrase prompt from the encrypt hook")
                vm.screenshot("target-no-luks-prompt", result)
                result.findings["Target serial tail"] = extract_key_lines(vm.text(), r".", 40)
                raise RuntimeError("encrypted root did not ask for the passphrase")
            vm.send(luks_pass + "\n")
            result.add("PASS", "target/luks-prompt",
                       "passphrase sent to the initramfs encrypt hook prompt")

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

        run_target_checks(guest, vm, result, settings, user_password=user_pass)
        vm.screenshot("target-final", result)
        result.findings["Target serial excerpt"] = extract_key_lines(
            vm.text(), r"Linux version|AngelOS|systemd\[1\]:|login:|angel", 40)
    finally:
        if vm is not None:
            vm.stop()
