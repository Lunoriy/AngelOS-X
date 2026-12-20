"""Entry point for the QEMU unattended install test (see tools/README-qemu-install-test.md).

Flow:
  0. Host preflight: QEMU, ISO tools, mtools, OVMF, free disk space and the
     installer settings are checked before QEMU starts.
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
import re
import shutil
import subprocess
import sys
import traceback
from datetime import datetime, timezone
from pathlib import Path

from qemu_smoke.iso import kvm_usable, run as run_cmd
from qemu_smoke.result import Result

from .esp import patch_target_esp
from .flow import _boot_live, _boot_target, _plan_cmd
from .preflight import (DEFAULT_SETTINGS, HEADING, HOST_TOOLS, INSTALLER_STEPS,
                        LUKS_KEY_PATH, _installer_config, _policy_ok,
                        generate_password, missing_host_tools,
                        preflight_problems, validate_disk_size,
                        validate_settings)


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


def _dry_run(out: Path, args: argparse.Namespace, iso: Path | None,
             settings: dict[str, str]) -> int:
    result = Result()
    result.meta["Timestamp (UTC)"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    result.meta["ISO"] = str(iso) if iso else "(not provided)"
    result.meta["Target disk"] = f"{args.disk_size} qcow2 -> raw"

    errors = validate_settings(settings)
    if errors:
        for error in errors:
            result.fail("settings", error)
    else:
        result.add("PASS", "settings",
                   f"hostname={settings['hostname']}, user={settings['user']}, "
                   f"fs={settings['filesystem']}, bootloader={settings['bootloader']}, "
                   f"encrypt={settings.get('encrypt', 'no')}")
    size_error = validate_disk_size(args.disk_size)
    if size_error:
        result.fail("disk size", size_error)
    else:
        result.add("PASS", "disk size", args.disk_size)

    host_gaps = missing_host_tools()
    result.findings["Host tools (dry run)"] = host_gaps or ["all required host tools and OVMF found"]
    result.add("PASS" if not host_gaps else "WARN", "host preflight",
               "ready for a real run" if not host_gaps else
               f"{len(host_gaps)} host problem(s); a real run needs them")

    work = out / "work"
    target_qcow2 = work / "target.qcow2"
    esp = work / "live" / "esp.img"
    result.findings["Planned installer steps (dry run)"] = list(INSTALLER_STEPS)
    result.findings["Planned installer config (dry run)"] = _installer_config(
        settings, "/dev/vdb", "<generated user password>", "<generated root password>").splitlines()
    result.findings["Planned installed-system checks"] = [
        "kernel boot and systemd target reached (login prompt on ttyS0)",
        "serial login with the generated user password",
        "hostname, user in wheel, linux-angel package, root=UUID or cryptdevice cmdline",
        "root and ESP mounts, fstab UUIDs, boot entries and fallback entry",
        "LUKS2 cryptroot, crypttab and encrypt hook when --encrypt is set",
        "systemd state, failed units, enabled AngelOS services and update timer",
        "getty on tty1/ttyS0, autologin removed",
        "AngelOS files, keyring, wrapper, yazi config, permissions (755/644/440)",
        "locale, keymap, timezone, session-user, dmesg and journal errors",
    ]
    result.add("SKIP", "live boot + unattended install", "dry run; not started")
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
    verdict = "FAIL" if result.has_fail() else "SKIP"
    title = ("dry run - QEMU was not started" if verdict == "SKIP"
             else "invalid settings or disk size in dry run")
    summary = result.summary(title, verdict, heading=HEADING)
    print(summary, flush=True)
    (out / "summary.md").write_text(summary)
    return 0 if verdict == "SKIP" else 1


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
    parser.add_argument("--encrypt", action="store_true",
                        help="encrypt the root partition with LUKS2; the passphrase "
                             "goes through a 0600 file in the live guest")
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
        "encrypt": "yes" if args.encrypt else "no",
    }
    iso = Path(args.iso).resolve() if args.iso else None

    # ---------------- dry run -------------------------------------------------
    if args.dry_run:
        return _dry_run(out, args, iso, settings)

    result.meta["Timestamp (UTC)"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    result.meta["Target disk"] = f"{args.disk_size} qcow2 -> raw"
    result.meta["Install settings"] = (
        f"hostname={settings['hostname']}, user={settings['user']}, "
        f"locale={settings['locale']}, keymap={settings['keymap']}, "
        f"timezone={settings['timezone']}, fs={settings['filesystem']}, "
        f"bootloader={settings['bootloader']}, encrypt={settings['encrypt']}"
    )
    result.meta["Timeouts"] = (
        f"boot={args.boot_timeout}s, install={args.install_timeout}s, "
        f"target={args.target_timeout}s"
    )

    if not iso or not iso.is_file():
        result.fail("iso file", f"ISO not found: {iso}")
        return _write_summary(out, result, "No ISO file to boot", "FAIL")
    result.meta["ISO"] = f"{iso.name} ({iso.stat().st_size} bytes)"
    result.meta["KVM"] = "yes" if kvm_usable() else "no (TCG, slow)"

    # ---------------- host preflight -----------------------------------------
    problems = preflight_problems(settings=settings, disk_size=args.disk_size, out=out)
    result.findings["Preflight"] = problems or ["all preflight checks passed"]
    if problems:
        for problem in problems:
            result.fail("preflight", problem)
        return _write_summary(out, result, "host preflight failed; QEMU was not started", "FAIL")

    work.mkdir(parents=True, exist_ok=True)
    target_qcow2 = work / "target.qcow2"
    target_raw = work / "target.raw"
    user_pass = generate_password(settings["user"])
    root_pass = generate_password("root")
    luks_pass = generate_password("luks") if settings["encrypt"] == "yes" else ""

    try:
        for path in (target_qcow2, target_raw):
            path.unlink(missing_ok=True)
        run_cmd(["qemu-img", "create", "-f", "qcow2", str(target_qcow2), args.disk_size],
                timeout=120)
        result.add("PASS", "target/qcow2", f"created {args.disk_size} qcow2 disk")

        esp = _boot_live(iso, out, work, target_qcow2, settings,
                         user_pass, root_pass, luks_pass, result, args)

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
                     user_pass, luks_pass, result, args)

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
