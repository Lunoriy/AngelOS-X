#!/usr/bin/env python3
"""Offline tests for AngelOS! printing support.

Covers the CUPS backend of the bar control center (bar_print.py) with fake
lpstat / lpadmin / cancel / systemctl answers: no printer, one printer,
several printers, missing default, cancel job, service off, adding a printer
with a broken address and with a valid ipp:// address. Also guards the
package lists, live service links and installer wiring.
"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BAR_DIR = ROOT / "packages/angelos-suite/rootfs/usr/share/angelos/bar"
if str(BAR_DIR) not in sys.path:
    sys.path.insert(0, str(BAR_DIR))

import bar_print  # noqa: E402
from bar_print import (  # noqa: E402
    PrintBackend, PrintJob, PrintState, Printer, parse_lpstat_jobs,
    parse_lpstat_printers, state_message, suggest_printer_name,
    validate_printer_uri,
)

ONE_PRINTER = (
    "printer HP_LaserJet is idle.  enabled since Sun 20 Dec 2026 01:00:00 AM CET\n"
    "system default destination: HP_LaserJet\n"
)
MULTI_PRINTERS = (
    "printer HP_LaserJet is idle.  enabled since Sun 20 Dec 2026 01:00:00 AM CET\n"
    "printer PDF is idle.  enabled since Sun 20 Dec 2026 01:00:00 AM CET\n"
    "printer Office_Color now printing Office_Color-7.  enabled since "
    "Sun 20 Dec 2026 01:05:00 AM CET\n"
    "printer Broken disabled since Sun 20 Dec 2026 01:00:00 AM CET -\n"
    "\treason unknown\n"
    "system default destination: PDF\n"
)
JOBS = (
    "HP_LaserJet-14 angel 1024 Sun 20 Dec 2026 01:02:03 AM CET\n"
    "PDF-3 angel 512 Sun 20 Dec 2026 01:03:00 AM CET\n"
)


def make_backend(outputs, tools=("lpstat", "lpadmin", "cancel", "systemctl")):
    calls: list[list[str]] = []

    def runner(args, timeout=8.0):
        calls.append(list(args))
        return outputs.get(tuple(args), (0, "", ""))

    backend = PrintBackend(runner=runner, have=lambda name: name in tools)
    return backend, calls


class ParserTests(unittest.TestCase):
    def test_no_printers(self):
        printers, default = parse_lpstat_printers("")
        self.assertEqual((printers, default), ([], ""))

    def test_single_printer_and_default(self):
        printers, default = parse_lpstat_printers(ONE_PRINTER)
        self.assertEqual(default, "HP_LaserJet")
        self.assertEqual(printers, [Printer("HP_LaserJet", "idle", True, True)])

    def test_multiple_printers_states_and_disabled(self):
        printers, default = parse_lpstat_printers(MULTI_PRINTERS)
        self.assertEqual(default, "PDF")
        by_name = {p.name: p for p in printers}
        self.assertEqual(len(printers), 4)
        self.assertEqual(by_name["HP_LaserJet"].state, "idle")
        self.assertTrue(by_name["PDF"].is_default)
        self.assertFalse(by_name["HP_LaserJet"].is_default)
        self.assertEqual(by_name["Office_Color"].state, "printing")
        self.assertFalse(by_name["Broken"].enabled)
        self.assertEqual(by_name["Broken"].state, "disabled")
        self.assertFalse(by_name["Broken"].is_default)

    def test_jobs_parsing(self):
        jobs = parse_lpstat_jobs(JOBS)
        self.assertEqual(len(jobs), 2)
        self.assertEqual(jobs[0], PrintJob("HP_LaserJet-14", "HP_LaserJet", "angel", JOBS.splitlines()[0]))
        self.assertEqual(jobs[1].id, "PDF-3")
        self.assertEqual(jobs[1].printer, "PDF")
        self.assertEqual(parse_lpstat_jobs("garbage\n\n"), [])

    def test_validate_printer_uri(self):
        for good, normalized in (
            ("ipp://printer.local:631/ipp/print", "ipp://printer.local:631/ipp/print"),
            ("ipps://print.example.org/ipp/print", "ipps://print.example.org/ipp/print"),
            ("  ipp://192.168.1.50/ipp/print  ", "ipp://192.168.1.50/ipp/print"),
            ("socket://192.168.1.50:9100", "socket://192.168.1.50:9100"),
        ):
            ok, result = validate_printer_uri(good)
            self.assertTrue(ok, result)
            self.assertEqual(result, normalized)
        for bad in ("", "   ", "printer.local", "ftp://printer.local/ipp",
                    "ipp://", "ipp:///ipp/print", "ipp://bad host/ipp", "http://:631/ipp",
                    "ipp://host:99999/ipp"):
            ok, message = validate_printer_uri(bad)
            self.assertFalse(ok, bad)
            self.assertNotIn("Traceback", message)
            self.assertRegex(message, r"[A-Za-z].*\.")

    def test_suggest_printer_name_is_safe_and_unique(self):
        self.assertEqual(suggest_printer_name("ipp://printer.local:631/ipp/print"), "printer-printer.local")
        self.assertEqual(suggest_printer_name("ipp://HP Printer/ipp"), "printer-HP-Printer")
        self.assertEqual(suggest_printer_name("ipp://printer.local/ipp", ("printer-printer.local",)),
                         "printer-printer.local-2")
        self.assertEqual(suggest_printer_name("usb://HP/Deskjet"), "printer-HP")
        self.assertRegex(suggest_printer_name("ipp://...:/x"), r"^printer-[A-Za-z0-9_.-]+$")


class BackendStateTests(unittest.TestCase):
    def _outputs(self, lpstat_d, jobs="", active=True, extra=None):
        outputs = {
            ("systemctl", "is-active", "cups.service"): (0, "active\n", "") if active else (3, "inactive\n", ""),
            ("systemctl", "is-active", "cups.socket"): (3, "inactive\n", ""),
            ("lpstat", "-p", "-d"): (0, lpstat_d, ""),
            ("lpstat", "-o"): (0, jobs, ""),
        }
        outputs.update(extra or {})
        return outputs

    def test_no_printers(self):
        backend, calls = make_backend({
            **self._outputs("", extra={("lpstat", "-p", "-d"): (0, "", "lpstat: No destinations added.\n")}),
        })
        state = backend.read_state()
        self.assertTrue(state.available)
        self.assertEqual(state.printers, ())
        self.assertEqual(state.default, "")
        self.assertEqual(state.jobs, ())
        self.assertEqual(state_message(state), ("No printers configured.", "warn"))
        self.assertIn(["lpstat", "-p", "-d"], calls)
        self.assertNotIn(["lpadmin", "-d", ""], calls)

    def test_one_printer_with_default(self):
        backend, _ = make_backend(self._outputs(ONE_PRINTER))
        state = backend.read_state()
        self.assertEqual(state.default, "HP_LaserJet")
        self.assertEqual(len(state.printers), 1)
        self.assertTrue(state.printers[0].is_default)
        text, level = state_message(state)
        self.assertEqual(level, "ok")
        self.assertIn("HP_LaserJet", text)

    def test_multiple_printers_and_missing_default(self):
        no_default = "\n".join(line for line in MULTI_PRINTERS.splitlines()
                               if not line.startswith("system default destination:")) + "\n"
        backend, _ = make_backend(self._outputs(no_default))
        state = backend.read_state()
        self.assertEqual(state.default, "")
        self.assertEqual(len(state.printers), 4)
        text, level = state_message(state)
        self.assertEqual(level, "warn")
        self.assertIn("No default printer is set", text)
        self.assertIn("4 printer(s)", text)

    def test_set_default(self):
        outputs = self._outputs(MULTI_PRINTERS)
        outputs[("lpadmin", "-d", "HP_LaserJet")] = (0, "", "")
        backend, calls = make_backend(outputs)
        ok, message = backend.set_default("HP_LaserJet")
        self.assertTrue(ok, message)
        self.assertEqual(message, "Default printer set to HP_LaserJet.")
        self.assertIn(["lpadmin", "-d", "HP_LaserJet"], calls)
        self.assertEqual(backend.read_state().default, "PDF")
        ok, message = backend.set_default("bad name")
        self.assertFalse(ok)
        self.assertEqual(message, "Invalid printer name.")
        outputs[("lpadmin", "-d", "Office_Color")] = (1, "", "lpadmin: Forbidden\n")
        ok, message = backend.set_default("Office_Color")
        self.assertFalse(ok)
        self.assertEqual(message, "Forbidden")

    def test_queue_and_cancel_job(self):
        outputs = self._outputs(ONE_PRINTER, JOBS)
        outputs[("cancel", "HP_LaserJet-14")] = (0, "", "")
        outputs[("cancel", "PDF-3")] = (1, "", "cancel: Forbidden\n")
        backend, calls = make_backend(outputs)
        state = backend.read_state()
        self.assertEqual([job.id for job in state.jobs], ["HP_LaserJet-14", "PDF-3"])
        ok, message = backend.cancel_job("HP_LaserJet-14")
        self.assertTrue(ok, message)
        self.assertIn(["cancel", "HP_LaserJet-14"], calls)
        ok, message = backend.cancel_job("PDF-3")
        self.assertFalse(ok)
        self.assertEqual(message, "Forbidden")
        ok, message = backend.cancel_job("-bad;rm")
        self.assertFalse(ok)
        self.assertEqual(message, "Invalid print job id.")
        self.assertNotIn(["cancel", "-bad;rm"], calls)

    def test_service_off(self):
        outputs = {
            ("systemctl", "is-active", "cups.service"): (3, "inactive\n", ""),
            ("systemctl", "is-active", "cups.socket"): (3, "inactive\n", ""),
            ("lpstat", "-p", "-d"): (1, "", "lpstat: Unable to connect to server\n"),
            ("lpstat", "-o"): (1, "", "lpstat: Unable to connect to server\n"),
        }
        backend, _ = make_backend(outputs)
        state = backend.read_state()
        self.assertTrue(state.available)
        self.assertIs(state.service_active, False)
        self.assertEqual(state.printers, ())
        self.assertEqual(state.error, "CUPS is not running (cups.service / cups.socket).")
        text, level = state_message(state)
        self.assertEqual(level, "error")
        self.assertNotIn("Traceback", text)

    def test_socket_activation_counts_as_running(self):
        outputs = {
            ("systemctl", "is-active", "cups.service"): (3, "inactive\n", ""),
            ("systemctl", "is-active", "cups.socket"): (0, "active\n", ""),
            ("lpstat", "-p", "-d"): (0, ONE_PRINTER, ""),
            ("lpstat", "-o"): (0, "", ""),
        }
        backend, _ = make_backend(outputs)
        state = backend.read_state()
        self.assertIs(state.service_active, True)
        self.assertEqual(state.default, "HP_LaserJet")
        self.assertEqual(state_message(state)[1], "ok")

    def test_lpstat_missing(self):
        backend, calls = make_backend({}, tools=("systemctl",))
        state = backend.read_state()
        self.assertFalse(state.available)
        self.assertIn("lpstat is missing", state.error)
        self.assertEqual(state_message(state)[1], "error")
        self.assertFalse(any(call[0] == "lpstat" for call in calls), calls)

    def test_runner_exception_never_leaks_traceback(self):
        def runner(args, timeout=8.0):
            raise OSError("dbus socket vanished")

        backend = PrintBackend(runner=runner, have=lambda name: name != "systemctl")
        state = backend.read_state()
        self.assertIn("dbus socket vanished", state.error)
        self.assertEqual(state.error, "Could not read printers: dbus socket vanished.")
        self.assertNotIn("Traceback", state.error)
        ok, message = backend.add_printer("ipp://printer.local/ipp/print")
        self.assertFalse(ok)
        self.assertNotIn("Traceback", message)

    def test_add_printer_with_broken_address(self):
        backend, calls = make_backend(self._outputs(ONE_PRINTER))
        for bad in ("", "printer.local:631", "ftp://printer.local/ipp/print",
                    "ipp://", "ipp://bad host/ipp", "ipp://host\nlpadmin -d x"):
            ok, message = backend.add_printer(bad)
            self.assertFalse(ok, bad)
            self.assertTrue(message)
            self.assertNotIn("Traceback", message)
        self.assertEqual(calls, [])

    def test_add_printer_ipp(self):
        outputs = self._outputs(
            ONE_PRINTER,
            extra={
                ("lpadmin", "-p", "printer-printer.local", "-E", "-v",
                 "ipp://printer.local:631/ipp/print", "-m", "everywhere"): (0, "", ""),
            },
        )
        backend, calls = make_backend(outputs)
        ok, message = backend.add_printer("ipp://printer.local:631/ipp/print",
                                          existing=("HP_LaserJet",))
        self.assertTrue(ok, message)
        self.assertEqual(message, "Printer printer-printer.local added.")
        self.assertIn(
            ["lpadmin", "-p", "printer-printer.local", "-E", "-v",
             "ipp://printer.local:631/ipp/print", "-m", "everywhere"], calls)

    def test_add_printer_everywhere_unsupported_falls_back_to_raw(self):
        outputs = self._outputs(
            "",
            extra={
                ("lpadmin", "-p", "printer-kitchen", "-E", "-v",
                 "ipp://kitchen.local/ipp/print", "-m", "everywhere"):
                    (1, "", "lpadmin: Unknown model \"everywhere\".\n"),
                ("lpadmin", "-p", "printer-kitchen", "-E", "-v",
                 "ipp://kitchen.local/ipp/print"): (0, "", ""),
            },
        )
        backend, calls = make_backend(outputs)
        ok, message = backend.add_printer("ipp://kitchen.local/ipp/print", "printer-kitchen")
        self.assertTrue(ok, message)
        self.assertIn(
            ["lpadmin", "-p", "printer-kitchen", "-E", "-v",
             "ipp://kitchen.local/ipp/print"], calls)

    def test_add_printer_error_message(self):
        outputs = self._outputs(
            "",
            extra={
                ("lpadmin", "-p", "printer-locked", "-E", "-v",
                 "ipp://locked.local/ipp/print", "-m", "everywhere"):
                    (1, "", "lpadmin: Forbidden\n"),
            },
        )
        backend, _ = make_backend(outputs)
        ok, message = backend.add_printer("ipp://locked.local/ipp/print", "printer-locked")
        self.assertFalse(ok)
        self.assertEqual(message, "Forbidden")


class FakeCommandTests(unittest.TestCase):
    """Run PrintBackend with real fake lpstat/lpadmin/cancel scripts on PATH."""

    def test_fake_lpstat_and_control_center_flow(self):
        with tempfile.TemporaryDirectory(prefix="angel-print-test-") as tmp:
            bin_dir = Path(tmp) / "bin"
            bin_dir.mkdir()
            log = Path(tmp) / "calls.log"
            lpstat_file = Path(tmp) / "lpstat.txt"
            lpstat_file.write_text(MULTI_PRINTERS, encoding="utf-8")
            jobs_file = Path(tmp) / "jobs.txt"
            jobs_file.write_text(JOBS, encoding="utf-8")

            def script(name: str, body: str) -> None:
                path = bin_dir / name
                path.write_text("#!/bin/sh\n" + body, encoding="utf-8")
                path.chmod(0o755)

            script("systemctl", 'echo active\nexit 0\n')
            script("lpstat", f'''
case "$*" in
  "-p -d") cat "{lpstat_file}" ;;
  "-o") cat "{jobs_file}" ;;
  *) exit 2 ;;
esac
''')
            script("lpadmin", f'echo "$*" >> "{log}"\nexit 0\n')
            script("cancel", f'echo "$*" >> "{log}"\nexit 0\n')

            old_path = os.environ.get("PATH", "")
            os.environ["PATH"] = f"{bin_dir}{os.pathsep}{old_path}"
            try:
                backend = PrintBackend()
                state = backend.read_state()
                self.assertTrue(state.available)
                self.assertEqual(state.default, "PDF")
                self.assertEqual(len(state.printers), 4)
                self.assertEqual([job.id for job in state.jobs],
                                 ["HP_LaserJet-14", "PDF-3"])

                ok, message = backend.set_default("HP_LaserJet")
                self.assertTrue(ok, message)
                ok, message = backend.cancel_job("PDF-3")
                self.assertTrue(ok, message)
                ok, message = backend.add_printer("ipp://front-desk.local:631/ipp/print")
                self.assertTrue(ok, message)
                self.assertEqual(message, "Printer printer-front-desk.local added.")

                # Broken address: nothing reaches lpadmin.
                ok, message = backend.add_printer("ipp://")
                self.assertFalse(ok)
                self.assertIn("host", message)

                written = log.read_text(encoding="utf-8").splitlines()
                self.assertEqual(written, [
                    "-d HP_LaserJet",
                    "PDF-3",
                    "-p printer-front-desk.local -E -v "
                    "ipp://front-desk.local:631/ipp/print -m everywhere",
                ])
            finally:
                os.environ["PATH"] = old_path


class WiringTests(unittest.TestCase):
    """Guard packages, live services and installer wiring in this checkout."""

    def test_package_lists_include_printing(self):
        for rel in ("profile/packages.x86_64",
                    "packages/angelos-suite/rootfs/usr/share/angelos/install/packages"):
            names = []
            for raw in (ROOT / rel).read_text(encoding="utf-8").splitlines():
                line = raw.split("#", 1)[0].strip()
                if line:
                    names.append(line.split()[0])
            for package in ("cups", "cups-pdf", "avahi", "nss-mdns",
                            "gutenprint", "foomatic-db", "foomatic-db-ppds"):
                self.assertIn(package, names, f"{package} missing in {rel}")

    def test_live_iso_enables_printing_services(self):
        base = ROOT / "profile/airootfs/etc/systemd/system"
        links = {
            "multi-user.target.wants/cups.service": "/usr/lib/systemd/system/cups.service",
            "multi-user.target.wants/avahi-daemon.service": "/usr/lib/systemd/system/avahi-daemon.service",
            "sockets.target.wants/cups.socket": "/usr/lib/systemd/system/cups.socket",
        }
        for rel, target in links.items():
            link = base / rel
            self.assertTrue(link.is_symlink(), f"{rel} is not a symlink")
            self.assertEqual(os.readlink(link), target)

    def test_installer_enables_services_and_groups(self):
        steps = (ROOT / "packages/angelos-suite/rootfs/usr/share/angelos/tools/angelos-install-steps.sh"
                 ).read_text(encoding="utf-8")
        self.assertIn("for group in networkmanager bluetooth lp lpadmin; do", steps)
        self.assertIn("cups.service cups.socket avahi-daemon.service", steps)


if __name__ == "__main__":
    unittest.main()
