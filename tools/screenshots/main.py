"""Entry point for the AngelOS! QEMU screenshot run (see tools/README-screenshots.md)."""
from __future__ import annotations

import argparse
import shutil
import sys
import traceback
from datetime import datetime, timezone
from pathlib import Path

from qemu_smoke.iso import (build_cmd_preview, build_esp, extract_airootfs,
                            extract_iso_files, find_ovmf, kvm_usable,
                            write_overlay_initrd)
from qemu_smoke.vm import Guest, QemuVm

from .capture import Capture, check_pillow
from .qmp import QmpClient
from .report import ShotReport
from .scenes import (DESKTOP_SCENES, INSTALLER_SCENES, OPTIONAL_SCENES,
                     capture_boot_display, capture_installer_display,
                     run_desktop_scenes)
from .session import HYPR_PRELUDE

BOOT_EXTRA = "systemd.firstboot=off systemd.mask=systemd-firstboot.service audit=0"

PLANNED_SCENES = (
    "boot display (splash/video frames)",
    *DESKTOP_SCENES,
    *INSTALLER_SCENES,
    *(name for name, _detail in OPTIONAL_SCENES),
)


def _connect_qmp(vm: QemuVm, report: ShotReport) -> None:
    if not getattr(vm, "qmp_enabled", False):
        return
    try:
        vm.qmp = QmpClient(vm.qmp_sock).connect(timeout=30)
        report.add("PASS", "qmp", f"connected to {vm.qmp_sock.name}")
    except Exception as exc:
        report.add("WARN", "qmp", f"QMP connect failed, using HMP fallback: {exc}")


def _prepare_hyprland(guest, report: ShotReport) -> None:
    """Remove config fields rejected by the live Hyprland build and reload."""
    patch_cmd = (
        "sed -i '/^[[:space:]]*vfr[[:space:]]*=/d' "
        "~/.config/hypr/conf/appearance.lua; "
        "sed -i '/hl\\.window_rule({/,/^})/{ "
        "/^[[:space:]]*blur[[:space:]]*=/d }' "
        "~/.config/hypr/conf/rules.lua"
    )
    status, out = guest.run(patch_cmd, 30)
    if status != 0:
        report.add("WARN", "hyprland/config patch", out[:300] or "patch failed")
    status, out = guest.run(f"{HYPR_PRELUDE}; hyprctl reload 2>&1", 90)
    if status != 0:
        report.add("WARN", "hyprland/reload", out[:300] or "reload failed")
    status, out = guest.run(
        f"{HYPR_PRELUDE}; "
        "wd=$(find \"$XDG_RUNTIME_DIR\" -maxdepth 1 -name 'wayland-*' 2>/dev/null | head -n1); "
        "[ -n \"$wd\" ] && export WAYLAND_DISPLAY=$(basename \"$wd\"); "
        "export XDG_SESSION_TYPE=wayland; "
        "i=0; while ! hyprctl version >/dev/null 2>&1; do "
        "sleep 1; i=$((i + 1)); [ \"$i\" -ge 30 ] && break; done; "
        "if [ -z \"${DBUS_SESSION_BUS_ADDRESS:-}\" ] && command -v dbus-daemon >/dev/null 2>&1; then "
        "addr=$(dbus-daemon --session --fork --print-address=1 --print-pid=1 | head -n1); "
        "[ -n \"$addr\" ] && printf '%s\\n' \"$addr\" > /tmp/angel-dbus-address; fi; "
        "[ -s /tmp/angel-dbus-address ] && export DBUS_SESSION_BUS_ADDRESS=$(cat /tmp/angel-dbus-address); "
        "export GDK_BACKEND=wayland XDG_CURRENT_DESKTOP=Hyprland; "
        "rm -rf /tmp/angelos-share; mkdir -p /tmp/angelos-share/bar /tmp/angelos-share/monitors /tmp/angelos-share/shell; cp -a /usr/share/angelos/bar/. /tmp/angelos-share/bar/; cp -a /usr/share/angelos/angel_glass.py /tmp/angelos-share/; cp -a /usr/share/angelos/monitors/monitor.py /tmp/angelos-share/monitors/; cp -a /usr/share/angelos/shell/angel_colors.py /tmp/angelos-share/shell/; "
        "printf '%s' 'ZnJvbSBwYXRobGliIGltcG9ydCBQYXRoCmJhc2UgPSBQYXRoKCIvdG1wL2FuZ2Vsb3Mtc2hhcmUvYmFyIikKcCA9IGJhc2UgLyAiYmFyX3VpX2NvcmUucHkiCnMgPSBwLnJlYWRfdGV4dCgpCm5lZWRsZSA9ICIgICAgICAgIGZvciB1aSBpbiB1aXM6XG4gICAgICAgICAgICB1aS5zZXJ2ZXIgPSBzZXJ2ZXJcbiAgICAgICAgICAgIHVpLl9yZW5kZXJfbm90aWZpY2F0aW9ucygpXG4iCmtpY2sgPSBuZWVkbGUgKyAiIiIgICAgICAgIGltcG9ydCBnaQogICAgICAgIGZyb20gZ2kucmVwb3NpdG9yeSBpbXBvcnQgR0xpYgogICAgICAgIGRlZiBfa2lja19sYXllcnMoKToKICAgICAgICAgICAgZm9yIHVpIGluIHVpczoKICAgICAgICAgICAgICAgIGZvciB3aW4gaW4gKHVpLmJhcl93aW5kb3csIHVpLmNvbnRyb2xfd2luZG93LCB1aS5jYWxlbmRhcl93aW5kb3cpOgogICAgICAgICAgICAgICAgICAgIHdpbi5xdWV1ZV9yZXNpemUoKQogICAgICAgICAgICAgICAgICAgIHdpbi5xdWV1ZV9kcmF3KCkKICAgICAgICAgICAgICAgIHVpLmJhcl93aW5kb3cuc2hvd19hbGwoKQogICAgICAgICAgICAgICAgdWkuYmFyX3dpbmRvdy5wcmVzZW50KCkKICAgICAgICAgICAgcmV0dXJuIEZhbHNlCiAgICAgICAgR0xpYi50aW1lb3V0X2FkZCgzMDAsIF9raWNrX2xheWVycykKICAgICAgICBHTGliLnRpbWVvdXRfYWRkKDE1MDAsIF9raWNrX2xheWVycykKIiIiCmlmIG5lZWRsZSBpbiBzIGFuZCAiX2tpY2tfbGF5ZXJzIiBub3QgaW4gczoKICAgIHAud3JpdGVfdGV4dChzLnJlcGxhY2UobmVlZGxlLCBraWNrLCAxKSkKdCA9IGJhc2UgLyAiYmFyX3RoZW1lLnB5IgpzMiA9IHQucmVhZF90ZXh0KCkKczIgPSBzMi5yZXBsYWNlKCIgICAgQGNsYXNzbWV0aG9kXG4gICAgQGNsYXNzbWV0aG9kXG4iLCAiICAgIEBjbGFzc21ldGhvZFxuIikKdC53cml0ZV90ZXh0KHMyKQo=' | base64 -d > /tmp/patch-bar.py; python3 /tmp/patch-bar.py; "
        "pkill -f '/usr/local/bin/angel-bar' 2>/dev/null || true; "
        "pkill -x hyprpaper 2>/dev/null || true; sleep 1; "
        "rm -f \"$XDG_RUNTIME_DIR\"/angelos-bar-*.lock; "
        "nohup angelbg >/tmp/angelbg.log 2>&1 & "
        "sleep 8; "
        "hyprctl hyprpaper wallpaper ',/usr/share/angelos/backgrounds/angelos-auriel.jpg,cover' 2>&1; "
        "attempt=0; while [ \"$attempt\" -lt 5 ]; do "
        "attempt=$((attempt + 1)); "
        "pkill -f '/usr/local/bin/angel-bar' 2>/dev/null || true; sleep 1; "
        "rm -f \"$XDG_RUNTIME_DIR\"/angelos-bar-*.lock; "
        "ANGELOS_BAR_DIR=/tmp/angelos-share/bar nohup angel-bar >/tmp/angel-bar.log 2>&1 & "
        "i=0; while [ \"$i\" -lt 12 ]; do "
        "timeout 5 hyprctl layers 2>/dev/null | grep -q angelos-bar && break; "
        "sleep 1; i=$((i + 1)); done; "
        "timeout 5 hyprctl layers 2>/dev/null | grep -q angelos-bar && break; "
        "sleep 4; done; "
        "pgrep -af 'angel-bar|bar\\.py|angelbg|hyprpaper' || true; "
        "printf 'LAYERS\\n'; timeout 5 hyprctl layers 2>&1 | head -n 40; "
        "printf 'ANGEL-BAR-LOG\\n'; tail -n 40 /tmp/angel-bar.log 2>/dev/null; "
        "printf 'ANGELBG-LOG\\n'; tail -n 20 /tmp/angelbg.log 2>/dev/null", 120)
    if status != 0:
        report.add("WARN", "hyprland/autostart", out[:300] or "autostart check failed")


def _write_summary(out: Path, report: ShotReport, title: str, verdict: str) -> int:
    report.write_manifest(out, verdict)
    serial_log = out / "serial.log"
    if serial_log.is_file():
        report.excerpt = "\n".join(
            serial_log.read_text(errors="replace").replace("\r", "").splitlines()[-90:])
    summary = report.summary(title, verdict)
    (out / "summary.md").write_text(summary)
    print(summary, flush=True)
    return 1 if verdict == "FAIL" else 0


def _run_installer_boot(iso: Path, work: Path, out: Path, extract_dir: Path,
                        rootfs: Path, overlay_initrd: Path, report: ShotReport,
                        args: argparse.Namespace) -> None:
    install_work = work / "installer"
    install_work.mkdir(parents=True, exist_ok=True)
    vm: QemuVm | None = None
    try:
        esp = install_work / "esp.img"
        info = build_esp(str(iso), extract_dir, esp, "installer",
                         extra_options=BOOT_EXTRA, extra_initrd=overlay_initrd)
        report.add("PASS", "installer/esp",
                   f"entry {info['entry']} selected (angelos.boot=installer)")
        vm = QemuVm(iso=iso, esp=esp, work=install_work, out=out,
                    mem_mb=args.mem, cpus=args.cpus,
                    name="angelos-screens-installer", qmp=True,
                    root_squashfs=rootfs)
        vm.start()
        report.add("PASS", "installer/qemu",
                   "started (" + ("KVM" if vm.kvm else "TCG") + ")")
        _connect_qmp(vm, report)
        capture_installer_display(vm, Capture(vm, out), report, args.timeout)
    except Exception as exc:
        report.fail("installer/boot", f"installer boot failed: {exc}")
    finally:
        if vm is not None:
            vm.stop()


def main() -> int:
    ap = argparse.ArgumentParser(
        description="Boot the AngelOS! live ISO in QEMU and capture real screenshots.")
    ap.add_argument("--iso", help="path to the AngelOS! ISO file")
    ap.add_argument("--out", default="screenshots-out", help="output directory")
    ap.add_argument("--mode", default="normal",
                    choices=["normal", "installer", "verbose", "recovery", "debug"],
                    help="value for angelos.boot= (default: normal)")
    ap.add_argument("--timeout", type=int, default=1500,
                    help="boot timeout in seconds (default: 1500)")
    ap.add_argument("--mem", type=int, default=6144, help="guest RAM in MiB")
    ap.add_argument("--cpus", type=int, default=2)
    ap.add_argument("--dry-run", action="store_true",
                    help="do not start QEMU; print the plan and write a SKIP summary")
    args = ap.parse_args()

    out = Path(args.out).resolve()
    work = out / "work"
    (out / "screens").mkdir(parents=True, exist_ok=True)
    work.mkdir(parents=True, exist_ok=True)
    report = ShotReport()
    report.meta["Timestamp (UTC)"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    report.meta["Requested boot mode (angelos.boot)"] = args.mode
    report.meta["Boot timeout"] = f"{args.timeout}s"

    iso = Path(args.iso).resolve() if args.iso else None

    if args.dry_run:
        title = "dry run - QEMU was not started"
        report.meta["ISO"] = str(iso) if iso else "(not provided)"
        if iso and iso.is_file():
            report.add("SKIP", "qemu boot",
                       f"dry run; ISO present ({iso.stat().st_size} bytes)")
            plan = build_cmd_preview(iso, work, args.mem, args.cpus)
            report.findings["Planned QEMU command (dry run)"] = [" ".join(plan)]
        else:
            report.add("SKIP", "qemu boot", "dry run without ISO file")
        for scene in PLANNED_SCENES:
            report.add("SKIP", scene, "planned; dry run did not start QEMU")
        report.write_manifest(out, "SKIP")
        summary = report.summary(title, "SKIP")
        print(summary, flush=True)
        (out / "summary.md").write_text(summary)
        return 0

    if not iso or not iso.is_file():
        report.fail("iso file", f"ISO not found: {iso}", fatal=True)
        return _write_summary(out, report, "No ISO file to boot", "FAIL")
    report.meta["ISO"] = f"{iso.name} ({iso.stat().st_size} bytes)"
    report.meta["KVM"] = "yes" if kvm_usable() else "no (TCG, slow)"
    report.meta["CPU/RAM"] = f"{args.cpus} vCPU / {args.mem} MiB"

    vm: QemuVm | None = None
    try:
        missing = [tool for tool in
                   ("qemu-system-x86_64", "xorriso", "mkfs.vfat", "mmd", "mcopy")
                   if not shutil.which(tool)]
        if missing:
            raise RuntimeError(f"Missing host tools: {', '.join(missing)}")
        find_ovmf()
        check_pillow()

        extract_dir = work / "extract"
        shutil.rmtree(extract_dir, ignore_errors=True)
        extract_iso_files(str(iso), extract_dir)
        rootfs = extract_airootfs(str(iso), work / "airootfs.sfs")
        report.add("PASS", "iso/rootfs",
                   f"live root filesystem {rootfs.name} extracted "
                   f"({rootfs.stat().st_size} bytes)")
        overlay_initrd = write_overlay_initrd(work / "init-overlay.cpio.gz")
        esp = work / "esp.img"
        info = build_esp(str(iso), extract_dir, esp, args.mode,
                         extra_options=BOOT_EXTRA, extra_initrd=overlay_initrd)
        report.add("PASS", "iso/esp",
                   f"entry {info['entry']} selected (angelos.boot={args.mode})")

        vm = QemuVm(iso=iso, esp=esp, work=work, out=out,
                    mem_mb=args.mem, cpus=args.cpus, qmp=True,
                    root_squashfs=rootfs)
        vm.start()
        report.meta["Acceleration"] = "kvm" if vm.kvm else "tcg"
        report.add("PASS", "qemu", "started (" + ("KVM" if vm.kvm else "TCG") + ")")
        _connect_qmp(vm, report)

        capture = Capture(vm, out)
        if not capture_boot_display(vm, capture, report, args.timeout):
            return _write_summary(out, report, "QEMU boot failed before the kernel", "FAIL")

        guest = Guest(vm, report)
        if not guest.login():
            report.fail("serial login", "could not log in as angel on ttyS0", fatal=True)
            try:
                saved = capture.capture("login-failed.png")
                report.add_image("login failure display", saved,
                                 getattr(capture, "last_info", None))
                report.add("PASS", "login failure display",
                           "captured the QEMU display after the failed login",
                           files=[saved])
            except Exception as exc:
                report.add("WARN", "login failure display", str(exc))
            return _write_summary(out, report, "Boot did not reach a serial shell", "FAIL")
        report.add("PASS", "serial login", "logged in as angel on ttyS0 (empty password)")

        _prepare_hyprland(guest, report)
        run_desktop_scenes(guest, vm, capture, report)

        vm.stop()
        vm = None

        _run_installer_boot(iso, work, out, extract_dir, rootfs,
                            overlay_initrd, report, args)

        verdict = report.verdict()
        if verdict == "PASS":
            title = "all requested scenes were captured"
        elif verdict == "PARTIAL":
            title = "some scenes were skipped or failed; see the scene table"
        else:
            title = "no screenshot scene succeeded"
        return _write_summary(out, report, title, verdict)

    except Exception as exc:
        report.fail("screenshots", str(exc), fatal=True)
        report.findings["Traceback"] = traceback.format_exc().splitlines()[-20:]
        if vm is not None:
            try:
                error_capture = Capture(vm, out)
                saved = error_capture.capture("error.png")
                report.add_image("error display", saved, error_capture.last_info)
                report.add("PASS", "error display", "captured the QEMU display on failure",
                           files=[saved])
            except Exception:
                pass
        return _write_summary(out, report, "Screenshot run failed", "FAIL")
    finally:
        if vm is not None:
            vm.stop()


if __name__ == "__main__":
    sys.exit(main())
