#!/usr/bin/env python3
"""Offline tests for tools/boot-verify.py.

Uses real-looking boot log fixtures and a temporary ISO header.  No QEMU, ISO,
display or root access is needed.
"""
from __future__ import annotations

import contextlib
import importlib.util
import io
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

TOOLS = Path(__file__).resolve().parent
SPEC = importlib.util.spec_from_file_location("boot_verify", TOOLS / "boot-verify.py")
assert SPEC and SPEC.loader
bv = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = bv
SPEC.loader.exec_module(bv)

GOOD_BOOT = """\
Systemd-Boot 257 (257.6-1-arch)
Loading Linux ...
Loading initial ramdisk ...
Boot Menu
AngelOS! 1.0 (Auriel) – Installer · Kernel 1.0 (Fable)
AngelOS! 1.0 (Auriel) – Normal · Kernel 1.0 (Fable)
AngelOS! 1.0 (Auriel) – Recovery · Kernel 1.0 (Fable)
[    0.000000] Linux version 7.3.5-1-angel (angel@angelos) #1 SMP PREEMPT_DYNAMIC
[    0.000000] Command line: archisobasedir=arch archisosearchuuid=2026-12-19-09-00-00-00 archisobasedir=arch loglevel=6 angelos.boot=normal console=tty0 console=ttyS0,115200n8
[    0.000000] AngelOS! Kernel 1.0 (Fable) - terminal-optimiert
[    0.012000] AngelBoot: [1/5] Firmware – 120 ms (+120 ms)
[    0.420000] AngelBoot: mode normal
[    0.510000] systemd[1]: Reached target Basic System.
[    0.520000] AngelBoot: [2/5] Kernel – 220 ms (+100 ms)
[    1.120000] AngelBoot: [3/5] Hardware – 900 ms (+680 ms)
[    2.300000] AngelBoot: [4/5] Filesystem – 1700 ms (+800 ms)
[    2.600000] systemd[1]: Reached target Multi-User System.
[    2.610000] systemd[1]: Reached target Graphical Interface.
[    2.900000] AngelBoot: [5/5] Services – 2650 ms (+250 ms)
[   12.300000] AngelBoot: SYSTEM READY in 12.300s (12300 ms)
"""

PANIC_BOOT = GOOD_BOOT.split("[    0.510000]")[0] + """\
[    0.500000] Kernel panic - not syncing: VFS: Unable to mount root fs on unknown-block(0,0)
[    0.501000] CPU: 0 PID: 1 Comm: swapper/0 Not tainted
"""

PARTIAL_BOOT = """\
Systemd-Boot 257 (257.6-1-arch)
Boot Menu
AngelOS! 1.0 (Auriel) – Normal · Kernel 1.0 (Fable)
[    0.000000] Linux version 7.3.5-1-angel (angel@angelos) #1 SMP
[    0.000000] AngelOS! Kernel 1.0 (Fable) - terminal-optimiert
[    0.420000] AngelBoot: mode normal
"""

MISSING_MARKERS_BOOT = """\
Systemd-Boot 257 (257.6-1-arch)
Boot Menu
AngelOS! 1.0 (Auriel) – Normal · Kernel 1.0 (Fable)
[    0.000000] Linux version 7.3.5-1-angel (angel@angelos) #1 SMP
[    0.000000] AngelOS! Kernel 1.0 (Fable) - terminal-optimiert
[    2.600000] systemd[1]: Reached target Multi-User System.
"""


class DummyProc:
    def __init__(self, rc: int | None = None) -> None:
        self.rc = rc
        self.pid = 999999

    def poll(self):
        return self.rc


class BootVerifyTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.env = mock.patch.dict(os.environ, {"GITHUB_STEP_SUMMARY": ""}, clear=False)
        self.env.start()
        self.addCleanup(self.env.stop)

    def _run_main(self, args: list[str]) -> tuple[int, str]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = bv.main(args)
        return rc, out.getvalue()

    def _fake_iso(self, name: str = "angelos.iso") -> Path:
        iso = self.root / name
        data = bytearray(40000)
        data[32769:32774] = b"CD001"
        iso.write_bytes(data)
        return iso

    def _checks(self, text: str, **kwargs) -> dict[str, bv.Check]:
        return {c.name: c for c in bv.evaluate_boot_log(text, **kwargs)}

    # ---------------- log evaluation -------------------------------------

    def test_good_boot_passes_all_checks(self) -> None:
        checks = self._checks(GOOD_BOOT)
        expected = {
            "bootloader-menu", "kernel-linux-angel", "angelos-kernel-marker",
            "no-kernel-panic", "systemd-target", "angelboot-mode",
            "angelboot-phase", "angelboot-ready",
        }
        self.assertEqual(set(checks), expected)
        for name, check in checks.items():
            self.assertEqual(check.status, "PASS", f"{name}: {check.detail}")
        self.assertTrue(bv.boot_complete(GOOD_BOOT))

    def test_kernel_panic_fails_panic_check(self) -> None:
        checks = self._checks(PANIC_BOOT)
        self.assertEqual(checks["no-kernel-panic"].status, "FAIL")
        self.assertIn("Kernel panic", checks["no-kernel-panic"].detail)
        self.assertIsNotNone(bv.find_panic(PANIC_BOOT))

    def test_timeout_reports_failed_timeout_and_missing_markers(self) -> None:
        checks = self._checks(PARTIAL_BOOT, timed_out=True, timeout_secs=42)
        self.assertEqual(checks["boot-timeout"].status, "FAIL")
        self.assertIn("42s", checks["boot-timeout"].detail)
        self.assertEqual(checks["systemd-target"].status, "FAIL")
        self.assertEqual(checks["angelboot-phase"].status, "FAIL")
        self.assertEqual(checks["angelboot-ready"].status, "FAIL")
        self.assertEqual(checks["kernel-linux-angel"].status, "PASS")
        self.assertFalse(bv.boot_complete(PARTIAL_BOOT))

    def test_missing_angelboot_markers_fail(self) -> None:
        checks = self._checks(MISSING_MARKERS_BOOT)
        self.assertEqual(checks["systemd-target"].status, "PASS")
        self.assertEqual(checks["kernel-linux-angel"].status, "PASS")
        for name in ("angelboot-mode", "angelboot-phase", "angelboot-ready"):
            self.assertEqual(checks[name].status, "FAIL", name)
        _verdict, summary = bv.render_summary(
            list(checks.values()), title="missing markers", meta={},
        )
        self.assertIn("**FAIL**", summary)

    def test_missing_bootloader_menu_fails(self) -> None:
        log = "\n".join(line for line in GOOD_BOOT.splitlines()
                        if "Systemd-Boot" not in line and "Boot Menu" not in line
                        and "AngelOS! 1.0" not in line)
        checks = self._checks(log)
        self.assertEqual(checks["bootloader-menu"].status, "FAIL")

    def test_bootloader_menu_requires_angelos_entry(self) -> None:
        generic = ("Systemd-Boot 257\nBoot Menu\nArch Linux install medium\n"
                   "linux /arch/boot/vmlinuz-linux\n")
        self.assertIsNone(bv.find_bootloader_menu(generic))
        self.assertIsNotNone(bv.find_bootloader_menu(GOOD_BOOT))

    def test_parser_handles_ansi_and_crlf(self) -> None:
        log = ("Systemd-Boot 257\r\nBoot Menu\r\nAngelOS! 1.0 (Auriel) – Normal\r\n"
               "\x1b[32m[ 0.0] Linux version 7.3.5-1-angel\x1b[0m\r\n"
               "AngelOS! Kernel 1.0 (Fable)\r\n"
               "[  OK  ] Reached target Multi-User System.\r\n")
        text = bv.normalize_log(log)
        self.assertNotIn("\x1b", text)
        self.assertNotIn("\r", text)
        self.assertIn("Linux version 7.3.5-1-angel", bv.find_kernel_line(text))
        self.assertIn("Multi-User System", bv.find_systemd_target(text))

    def test_parser_panic_variants(self) -> None:
        for line in (
            "Kernel panic - not syncing: Attempted to kill init!",
            "Oops: 0000 [#1] PREEMPT SMP NOPTI",
            "BUG: unable to handle page fault for address: ffff888000000000",
            "general protection fault, probably for non-canonical address",
            "Internal error: Oops: 0000000096000005 [#1] SMP",
        ):
            with self.subTest(line=line):
                self.assertEqual(bv.find_panic("ok\n" + line + "\n"), line)
        self.assertIsNone(bv.find_panic("Linux version 7.3.5\nno errors here\n"))

    def test_parser_systemd_target_variants(self) -> None:
        for line in (
            "[  OK  ] Reached target Multi-User System.",
            "[  OK  ] Reached target Graphical Interface.",
            "Reached target multi-user.target",
            "Reached target graphical.target",
        ):
            with self.subTest(line=line):
                self.assertIsNotNone(bv.find_systemd_target(line))
        self.assertIsNone(bv.find_systemd_target("Reached target Basic System."))

    def test_parser_angelboot_mode(self) -> None:
        self.assertEqual(bv.find_angelboot_mode("AngelBoot: mode normal"), "normal")
        self.assertEqual(bv.find_angelboot_mode("AngelBoot: mode installer"), "installer")
        self.assertIsNone(bv.find_angelboot_mode("AngelBoot: unknown mode 'x'"))
        checks = self._checks(MISSING_MARKERS_BOOT.replace(
            "Reached target Multi-User System.",
            "Reached target Multi-User System.\nAngelBoot: mode installer",
        ))
        self.assertEqual(checks["angelboot-mode"].status, "FAIL")
        self.assertIn("installer", checks["angelboot-mode"].detail)

    def test_angel_kernel_marker_required(self) -> None:
        log = GOOD_BOOT.replace("AngelOS! Kernel 1.0 (Fable) - terminal-optimiert\n", "")
        checks = self._checks(log)
        self.assertEqual(checks["angelos-kernel-marker"].status, "FAIL")

    # ---------------- runner wait loop -----------------------------------

    def test_monitor_boot_timeout_panic_exit_complete(self) -> None:
        log = self.root / "serial.log"
        log.write_text(PARTIAL_BOOT, encoding="utf-8")
        started = time.monotonic()
        reason = bv.monitor_boot([log], DummyProc(), 0.3, poll_interval=0.05)
        self.assertEqual(reason, "timeout")
        self.assertLess(time.monotonic() - started, 1.5)

        log.write_text(PANIC_BOOT, encoding="utf-8")
        self.assertEqual(bv.monitor_boot([log], DummyProc(), 5, 0.05), "panic")

        log.write_text("", encoding="utf-8")
        self.assertEqual(bv.monitor_boot([log], DummyProc(rc=1), 5, 0.05), "exited")

        log.write_text(GOOD_BOOT, encoding="utf-8")
        self.assertEqual(bv.monitor_boot([log], DummyProc(), 5, 0.05), "complete")

    # ---------------- ISO and preflight errors ---------------------------

    def test_missing_iso_file(self) -> None:
        out = self.root / "out-missing"
        rc, output = self._run_main(
            ["--iso", str(self.root / "does-not-exist.iso"), "--out", str(out)]
        )
        self.assertEqual(rc, 1)
        self.assertIn("ISO not found", output)
        summary = (out / "summary.md").read_text(encoding="utf-8")
        self.assertIn("| iso-file | FAIL |", summary)
        self.assertIn("Boot verification did not start", summary)

    def test_wrong_iso_not_iso9660(self) -> None:
        iso = self.root / "not-an-iso.iso"
        iso.write_bytes(b"\0" * 40000)
        check = bv.validate_iso_file(iso)
        self.assertEqual(check.status, "FAIL")
        self.assertIn("not an ISO 9660", check.detail)

    def test_wrong_iso_missing_linux_angel_kernel(self) -> None:
        extract = self.root / "extract"
        (extract / "EFI" / "BOOT").mkdir(parents=True)
        (extract / "loader" / "entries").mkdir(parents=True)
        (extract / "loader" / "entries" / "00.conf").write_text(
            "title Arch Linux\nlinux /arch/boot/vmlinuz-linux\n", encoding="utf-8")
        check = bv.validate_iso_tree(extract)
        self.assertEqual(check.status, "FAIL")
        self.assertIn("vmlinuz-linux-angel", check.detail)

        kernel = extract / "arch" / "boot" / "x86_64" / "vmlinuz-linux-angel"
        kernel.parent.mkdir(parents=True)
        kernel.write_bytes(b"kernel")
        check = bv.validate_iso_tree(extract)
        self.assertEqual(check.status, "FAIL")
        self.assertIn("do not reference AngelOS!/linux-angel", check.detail)

        (extract / "loader" / "entries" / "00.conf").write_text(
            "title AngelOS! 1.0\nlinux /arch/boot/x86_64/vmlinuz-linux-angel\n",
            encoding="utf-8")
        self.assertEqual(bv.validate_iso_tree(extract).status, "PASS")

    def test_missing_qemu_fails_cleanly(self) -> None:
        iso = self._fake_iso()
        out = self.root / "out-no-qemu"
        which = lambda name: None if name == "qemu-system-x86_64" else "/usr/bin/" + name
        with mock.patch.object(bv.shutil, "which", side_effect=which):
            rc, output = self._run_main(["--iso", str(iso), "--out", str(out)])
        self.assertEqual(rc, 1)
        self.assertIn("Missing host tools: qemu-system-x86_64", output)
        self.assertIn("| host-tools | FAIL |", output)

    def test_dry_run_does_not_start_qemu(self) -> None:
        out = self.root / "out-dry"
        with mock.patch.object(bv.subprocess, "Popen",
                               side_effect=AssertionError("QEMU must not start")):
            rc, output = self._run_main(["--dry-run", "--out", str(out)])
        self.assertEqual(rc, 0)
        self.assertIn("SKIP", output)
        self.assertIn("-nographic", output)
        self.assertIn("Planned QEMU command", output)
        summary = (out / "summary.md").read_text(encoding="utf-8")
        self.assertIn("**SKIP**", summary)
        self.assertIn("-serial file:", summary)

    def test_dry_run_cli_with_empty_path(self) -> None:
        out = self.root / "out-dry-cli"
        env = dict(os.environ, PATH="", GITHUB_STEP_SUMMARY="")
        proc = subprocess.run(
            [sys.executable, str(TOOLS / "boot-verify.py"),
             "--dry-run", "--out", str(out)],
            capture_output=True, text=True, env=env, timeout=30,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("-nographic", proc.stdout)
        self.assertIn("QEMU was not started", proc.stdout)


if __name__ == "__main__":
    unittest.main(verbosity=2)
