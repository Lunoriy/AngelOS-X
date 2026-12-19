"""Entry point for the AngelOS! QEMU smoke test (see tools/README-qemu-smoke.md)."""
from __future__ import annotations

import argparse
import shutil
import sys
import time
import traceback
from datetime import datetime, timezone
from pathlib import Path

from .checks import run_checks
from .iso import (build_cmd_preview, build_esp, extract_iso_files, find_ovmf,
                  kvm_usable)
from .result import Result, extract_key_lines
from .vm import Guest, QemuVm


def _write_summary(out: Path, result: Result, title: str, verdict: str) -> int:
    serial_log = out / "serial.log"
    if serial_log.is_file():
        result.excerpt = "\n".join(
            serial_log.read_text(errors="replace").replace("\r", "").splitlines()[-90:])
    summary = result.summary(title, verdict)
    (out / "summary.md").write_text(summary)
    print(summary, flush=True)
    return 0 if verdict in ("PASS", "SKIP") else 1


def main() -> int:
    ap = argparse.ArgumentParser(description="Boot the AngelOS! live ISO in QEMU and smoke-test it.")
    ap.add_argument("--iso", help="path to the AngelOS! ISO file")
    ap.add_argument("--out", default="qemu-smoke-out", help="output directory")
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
    result = Result()
    result.meta["Timestamp (UTC)"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    result.meta["Requested boot mode (angelos.boot)"] = args.mode
    result.meta["Boot timeout"] = f"{args.timeout}s"

    iso = Path(args.iso).resolve() if args.iso else None

    # ---------------- dry run -------------------------------------------------
    if args.dry_run:
        title = "dry run - QEMU was not started"
        result.meta["ISO"] = str(iso) if iso else "(not provided)"
        if iso and iso.is_file():
            result.add("SKIP", "qemu boot", f"dry run; ISO present ({iso.stat().st_size} bytes)")
            plan = build_cmd_preview(iso, work, args.mem, args.cpus)
            result.findings["Planned QEMU command (dry run)"] = [" ".join(plan)]
        else:
            result.add("SKIP", "qemu boot", "dry run without ISO file")
        summary = result.summary(title, "SKIP")
        print(summary, flush=True)
        (out / "summary.md").write_text(summary)
        return 0

    if not iso or not iso.is_file():
        result.fail("iso file", f"ISO not found: {iso}")
        return _write_summary(out, result, "No ISO file to boot", "FAIL")
    result.meta["ISO"] = f"{iso.name} ({iso.stat().st_size} bytes)"
    result.meta["KVM"] = "yes" if kvm_usable() else "no (TCG, slow)"
    result.meta["CPU/RAM"] = f"{args.cpus} vCPU / {args.mem} MiB"

    vm: QemuVm | None = None
    try:
        # ---------------- host tools ------------------------------------------
        missing = [t for t in ("qemu-system-x86_64", "xorriso", "mkfs.vfat", "mmd", "mcopy")
                   if not shutil.which(t)]
        if missing:
            raise RuntimeError(f"Missing host tools: {', '.join(missing)}")
        find_ovmf()

        # ---------------- build test ESP --------------------------------------
        extract_dir = work / "extract"
        shutil.rmtree(extract_dir, ignore_errors=True)
        extract_iso_files(str(iso), extract_dir)
        esp = work / "esp.img"
        info = build_esp(str(iso), extract_dir, esp, args.mode)
        result.add("PASS", "iso/esp", f"entry {info['entry']} selected (angelos.boot={args.mode})")
        result.add("PASS", "iso/loader", "kernel: " + ", ".join(info["files"]))

        # ---------------- start QEMU ------------------------------------------
        vm = QemuVm(iso=iso, esp=esp, work=work, out=out,
                    mem_mb=args.mem, cpus=args.cpus)
        vm.start()
        result.meta["Acceleration"] = "kvm" if vm.kvm else "tcg"
        result.add("PASS", "qemu", "started (" + ("KVM" if vm.kvm else "TCG") + ")")

        # ---------------- wait for kernel -------------------------------------
        if not vm.wait_for(r"Linux version \d", min(args.timeout, 420)):
            result.fail("boot/kernel", "no 'Linux version' line on the serial console")
            vm.screenshot("no-kernel", result)
            raise RuntimeError("kernel did not boot")
        line = extract_key_lines(vm.text(), r"Linux version \d", 1)
        result.add("PASS", "boot/kernel", line[0] if line else "Linux started")
        vm.screenshot("kernel", result)

        # ---------------- wait for userspace ----------------------------------
        userspace = vm.wait_for(
            r"Startup finished in|Reached target (Multi-User|Graphical|Basic) System|"
            r"angelos login:|AngelBoot: mode|angel-session|System is booting up",
            min(args.timeout, 900),
        )
        if userspace:
            result.add("PASS", "boot/userspace", "systemd reached userspace")
        else:
            result.add("WARN", "boot/userspace",
                       "no userspace marker seen (continuing to look for login)")
        vm.screenshot("userspace", result)

        # ---------------- serial login ----------------------------------------
        guest = Guest(vm, result)
        login_ok = guest.login()
        if login_ok:
            result.add("PASS", "serial login", "logged in as angel on ttyS0 (empty password)")
        else:
            result.fail("serial login", "could not log in as angel on ttyS0")
        vm.screenshot("login", result)

        if not login_ok:
            time.sleep(10)
            vm.screenshot("no-login", result)
            result.findings["Serial log tail"] = extract_key_lines(vm.text(), r".", 25)
            return _write_summary(out, result, "Boot did not reach a shell", "FAIL")

        # ---------------- checks inside the guest -----------------------------
        run_checks(guest, vm, result, args.mode)
        result.findings["Serial log excerpt"] = extract_key_lines(
            vm.text(), r"Linux version|AngelBoot|systemd\[1\]:|login:|angel", 25)
        vm.screenshot("final", result)

        verdict = result.verdict()
        title = ("booted to login, shell checks ran" if verdict == "PASS"
                 else "see failed checks")
        return _write_summary(out, result, title, verdict)

    except Exception as exc:
        result.fail("qemu-smoke", f"{exc}")
        result.findings["Traceback"] = traceback.format_exc().splitlines()[-20:]
        if vm is not None:
            try:
                vm.screenshot("error", result)
            except Exception:
                pass
        return _write_summary(out, result, "QEMU smoke test failed", "FAIL")
    finally:
        if vm is not None:
            vm.stop()


if __name__ == "__main__":
    sys.exit(main())
