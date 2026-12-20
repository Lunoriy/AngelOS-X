#!/usr/bin/env python3
"""Tests for the bar update indicator, state file and background install.

Fake package data, a fake `angel update check` runner and a fake installer
process are injected; no network, pacman, polkit or GTK is needed.
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

BAR_DIR = Path(__file__).resolve().parent.parent
if str(BAR_DIR) not in sys.path:
    sys.path.insert(0, str(BAR_DIR))

import bar_model as model  # noqa: E402
import bar_update as update  # noqa: E402

ROOT = BAR_DIR.parents[6]
NOW = 1_800_000_000.0


def state_data(updates=None, *, status="ok", channel="stable", checked_at=NOW,
               error="", needs_reboot=False):
    entries = list(updates or [])
    return {
        "version": 1,
        "status": status,
        "channel": channel,
        "checked_at": checked_at,
        "error": error,
        "updates": entries,
        "count": len(entries),
        "needs_reboot": needs_reboot,
    }


def pkg(name="foo", current="1.0-1", available="1.1-1", size=None, is_new=False):
    return {"name": name, "current": current, "available": available,
            "size": size, "is_new": is_new}


class FakeStdin:
    def __init__(self):
        self.data = ""
        self.closed = False

    def write(self, text):
        self.data += text

    def flush(self):
        pass

    def close(self):
        self.closed = True


class FakeProc:
    def __init__(self, lines, rc=0):
        self.stdin = FakeStdin()
        self.stdout = iter(lines)
        self._rc = rc
        self.killed = False

    def wait(self):
        return self._rc

    def kill(self):
        self.killed = True


class MonitorBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="bar-update-test-")
        self.root = Path(self.tmp.name)
        self.writes: list[str] = []

        def write_state(data, path=None):
            target = Path(path) if path else self.system_state
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(json.dumps(data), encoding="utf-8")
            self.writes.append(str(target))

        self.write_state = write_state
        self.system_state = self.root / "var" / "angelos" / "update-state.json"
        self.user_state = self.root / "state" / "angelos" / "update-check.json"
        self.log_file = self.root / "state" / "angelos" / "updates.log"
        etc = self.root / "etc" / "angelos"
        etc.mkdir(parents=True)
        (etc / "channel").write_text("stable\n", encoding="utf-8")
        self.env = {
            "HOME": str(self.root),
            "XDG_STATE_HOME": str(self.root / "state"),
            "ANGELOS_ETC": str(etc),
            "ANGELOS_ANGEL_BIN": "/usr/bin/angel",
        }

    def tearDown(self):
        self.tmp.cleanup()

    def make_monitor(self, *, runner=None, popen=None, have=None, clock=None,
                     interval=update.CHECK_INTERVAL):
        def unused_runner(args, timeout, env):
            raise AssertionError(f"unexpected check call: {args}")

        return update.UpdateMonitor(
            env=self.env,
            runner=runner or unused_runner,
            popen=popen,
            have=have or (lambda name: "/usr/bin/pkexec" if name == "pkexec" else None),
            clock=clock or (lambda: NOW),
            state_path=self.system_state,
            user_state_path=self.user_state,
            log_path=self.log_file,
            interval=interval,
        )


class StateFileTests(MonitorBase):
    def test_no_updates_from_timer_state(self):
        self.write_state(state_data([]))
        monitor = self.make_monitor()
        snap = monitor.refresh()
        self.assertEqual(snap.state, "ok")
        self.assertEqual(snap.count, 0)
        self.assertEqual(snap.channel, "stable")
        self.assertEqual(snap.source, "timer")
        self.assertFalse(snap.checking)
        self.assertIsNone(monitor._check_thread)  # fresh state: no check started
        item = update.bar_item(snap)
        self.assertEqual(item.id, "update")
        self.assertEqual(item.text, "Up to date")
        self.assertEqual(item.icon, update.UPDATE_ICONS["ok"])
        self.assertEqual(item.level, "normal")

    def test_updates_available_with_sizes_and_kernel(self):
        self.write_state(state_data([
            pkg("foo", "1.0-1", "1.1-1", 12 * 1024 * 1024),
            pkg("linux-angel", "7.3.5-1", "7.3.6-1", 512 * 1024),
            pkg("bar-tool", "", "2.0-1", None, True),
        ], needs_reboot=False))
        monitor = self.make_monitor()
        snap = monitor.refresh()
        self.assertEqual(snap.count, 3)
        self.assertTrue(snap.needs_reboot)  # derived from the kernel package
        labels = [entry.label() for entry in snap.updates]
        self.assertIn("foo  1.0-1 \u2192 1.1-1  \u00b7  12.0 MiB", labels[0])
        self.assertIn("linux-angel  7.3.5-1 \u2192 7.3.6-1  \u00b7  512.0 KiB", labels[1])
        self.assertEqual(labels[2], "bar-tool  2.0-1 (new)")
        item = update.bar_item(snap)
        self.assertEqual(item.text, "3 updates")
        self.assertEqual(item.level, "alert")
        self.assertIn("3 updates available on channel stable", item.tooltip)
        self.assertIn("restart required", item.tooltip)

    def test_check_error_state(self):
        self.write_state(state_data(status="error",
                                    error="Update channel unavailable: cannot reach server"))
        monitor = self.make_monitor()
        snap = monitor.refresh()
        self.assertEqual(snap.state, "error")
        self.assertIn("Update channel unavailable", snap.error)
        self.assertEqual(snap.updates, [])
        item = update.bar_item(snap)
        self.assertEqual(item.text, "Update error")
        self.assertEqual(item.level, "critical")
        self.assertIn("Update channel unavailable", item.tooltip)

    def test_invalid_state_file_is_ignored(self):
        self.system_state.parent.mkdir(parents=True)
        self.system_state.write_text("{not json", encoding="utf-8")
        self.assertIsNone(update.read_state_file(self.system_state))
        self.assertIsNone(update.status_from_state({"version": 99}))
        self.assertIsNone(update.status_from_state({"version": 1, "status": "weird"}))


class CheckTests(MonitorBase):
    def test_missing_state_runs_check_off_thread_and_uses_json(self):
        calls: list[list[str]] = []

        def runner(args, timeout, env):
            calls.append(list(args))
            self.assertEqual(env["ANGELOS_UPDATE_STATE"], str(self.user_state))
            self.write_state(state_data([
                pkg("foo", "1.0-1", "1.1-1", 4096),
            ], checked_at=time.time()), env["ANGELOS_UPDATE_STATE"])
            return 0, "Channel: stable\n  foo 1.0-1 -> 1.1-1 (update)\nUpdates available: 1\n", ""

        monitor = self.make_monitor(runner=runner)
        first = monitor.refresh()
        self.assertTrue(first.checking)
        self.assertTrue(monitor.wait_for_check(5))
        snap = monitor.snapshot()
        self.assertEqual(calls, [["/usr/bin/angel", "update", "check"]])
        self.assertEqual(snap.state, "ok")
        self.assertEqual(snap.count, 1)
        self.assertEqual(snap.updates[0].size, 4096)
        self.assertEqual(snap.source, "bar")
        self.assertFalse(snap.checking)
        # A second refresh within the interval must not call the check again.
        monitor.refresh()
        monitor.wait_for_check(5)
        self.assertEqual(len(calls), 1)

    def test_check_output_is_parsed_when_no_state_file_is_written(self):
        output = (
            "Channel: preview\n"
            "Packages in channel: 2\n"
            "  foo 1.0-1 -> 1.1-1 (update)\n"
            "  bar 3.0-1 (new)\n"
            "  linux-angel 7.3.5-1 -> 7.3.6-1 (update)\n"
            "Updates available: 3\n"
        )

        def runner(args, timeout, env):
            return 0, output, ""

        monitor = self.make_monitor(runner=runner)
        monitor.refresh()
        self.assertTrue(monitor.wait_for_check(5))
        snap = monitor.snapshot()
        self.assertEqual(snap.state, "ok")
        self.assertEqual(snap.channel, "preview")
        self.assertEqual(snap.count, 3)
        self.assertEqual(snap.updates[1].name, "bar")
        self.assertTrue(snap.updates[1].is_new)
        self.assertTrue(snap.needs_reboot)

    def test_check_failure_shows_clear_error(self):
        def runner(args, timeout, env):
            return 2, "Channel: stable\n", "ERROR: Update channel unavailable: cannot reach https://example.test/repo\n"

        monitor = self.make_monitor(runner=runner)
        monitor.refresh()
        self.assertTrue(monitor.wait_for_check(5))
        snap = monitor.snapshot()
        self.assertEqual(snap.state, "error")
        self.assertEqual(snap.error,
                         "Update channel unavailable: cannot reach https://example.test/repo")
        self.assertFalse(snap.checking)
        self.assertEqual(update.bar_item(snap).text, "Update error")

    def test_running_check_is_not_started_twice(self):
        gate = threading.Event()
        started = threading.Event()
        calls: list[list[str]] = []
        lock = threading.Lock()

        def runner(args, timeout, env):
            with lock:
                calls.append(list(args))
            started.set()
            gate.wait(5)
            return 0, "Channel: stable\nSystem is up to date.\n", ""

        monitor = self.make_monitor(runner=runner)
        monitor.refresh()
        self.assertTrue(started.wait(5))
        monitor.refresh()
        monitor.refresh()
        snap = monitor.snapshot()
        self.assertTrue(snap.checking)
        self.assertEqual(update.bar_item(snap).text, "Checking")
        self.assertEqual(len(calls), 1)
        gate.set()
        self.assertTrue(monitor.wait_for_check(5))
        self.assertFalse(monitor.snapshot().checking)
        self.assertEqual(len(calls), 1)

    def test_parse_check_output_error_line(self):
        status = update.parse_check_output(
            "Channel: stable\nERROR: Repository database signature rejected: invalid signature.\n",
            checked_at=NOW)
        self.assertEqual(status.state, "error")
        self.assertEqual(status.error,
                         "Repository database signature rejected: invalid signature.")
        empty = update.parse_check_output("something unexpected", checked_at=NOW)
        self.assertEqual(empty.state, "error")


class InstallTests(MonitorBase):
    def _monitor_with_state(self, popen, updates=None):
        self.write_state(state_data(updates or [
            pkg("foo", "1.0-1", "1.1-1", 2048),
            pkg("linux-angel", "7.3.5-1", "7.3.6-1", 4096),
        ]))
        return self.make_monitor(popen=popen)

    def test_install_ok_logs_progress_and_result(self):
        seen: list[update.UpdateStatus] = []
        captured: dict[str, object] = {}

        def popen(cmd, env):
            captured["cmd"] = list(cmd)
            captured["env"] = dict(env)

            def lines():
                yield "(1/2) upgrading foo\n"
                seen.append(monitor.snapshot())
                yield "(2/2) upgrading linux-angel\n"
                seen.append(monitor.snapshot())
                yield "Update complete.\n"

            return FakeProc(lines(), 0)

        monitor = self._monitor_with_state(popen)
        monitor.refresh()
        with mock.patch("os.geteuid", return_value=1000):
            self.assertTrue(monitor.start_install())
        self.assertTrue(monitor.wait_for_install(5))
        snap = monitor.snapshot()

        cmd = captured["cmd"]
        self.assertEqual(cmd[0], "/usr/bin/pkexec")
        self.assertEqual(cmd[1:], ["/usr/bin/angel", "update", "apply"])
        self.assertNotIn("--noconfirm", cmd)
        self.assertFalse(any("noconfirm" in str(part) for part in cmd))
        self.assertFalse(any("password" in str(part).lower() for part in cmd))

        self.assertEqual(snap.install_state, "ok")
        self.assertEqual(snap.updates, [])
        self.assertEqual(snap.count, 0)
        self.assertEqual(snap.state, "ok")
        self.assertTrue(snap.needs_reboot)
        self.assertEqual(snap.install_log, str(self.log_file))
        self.assertTrue(self.log_file.is_file())
        log = self.log_file.read_text(encoding="utf-8")
        self.assertIn("angel update apply (channel stable)", log)
        self.assertIn("upgrading foo", log)
        self.assertIn("\u2713 Installed", log)
        self.assertIn("restart required", log)

        # Progress snapshots show Wingline data while the install runs.
        self.assertEqual(seen[0].install_state, "running")
        self.assertEqual(seen[0].install_phase, "Installing")
        self.assertEqual(seen[0].install_subject, "foo")
        self.assertEqual((seen[0].install_done, seen[0].install_total), (1, 2))
        line = update.wingline_progress_line(seen[0].install_phase, seen[0].install_subject,
                                             seen[0].install_done, seen[0].install_total)
        self.assertTrue(line.startswith("\u25cf Installing"))
        self.assertIn("foo", line)
        self.assertIn("50%", line)
        self.assertTrue(update.wingline_progress_line("Installing", "x", 0, 0).endswith("--%"))
        item = update.bar_item(snap)
        self.assertEqual(item.text, "Up to date")
        self.assertIn("restart required", item.tooltip)

    def test_install_confirmation_is_written_to_pacman_stdin(self):
        procs: list[FakeProc] = []

        def popen(cmd, env):
            proc = FakeProc(["(1/1) upgrading foo\n"], 0)
            procs.append(proc)
            return proc

        monitor = self._monitor_with_state(popen, [pkg("foo")])
        monitor.refresh()
        self.assertTrue(monitor.start_install())
        self.assertTrue(monitor.wait_for_install(5))
        self.assertEqual(len(procs), 1)
        self.assertTrue(procs[0].stdin.data.startswith("y\n"))
        self.assertTrue(procs[0].stdin.closed)
        self.assertNotIn("--noconfirm", procs[0].stdin.data)

    def test_install_failed_reports_error_and_log(self):
        def popen(cmd, env):
            def lines():
                yield "error: failed to commit transaction (conflicting files)\n"
                yield "Errors occurred, no packages were upgraded.\n"

            return FakeProc(lines(), 1)

        monitor = self._monitor_with_state(popen)
        monitor.refresh()
        with mock.patch("os.geteuid", return_value=1000):
            self.assertTrue(monitor.start_install())
        self.assertTrue(monitor.wait_for_install(5))
        snap = monitor.snapshot()
        self.assertEqual(snap.install_state, "failed")
        self.assertEqual(snap.install_error,
                         "failed to commit transaction (conflicting files)")
        self.assertEqual(snap.count, 2)  # check result stays visible for a retry
        self.assertEqual(snap.install_log, str(self.log_file))
        log = self.log_file.read_text(encoding="utf-8")
        self.assertIn("\u2717 Failed", log)
        self.assertIn("conflicting files", log)
        item = update.bar_item(snap)
        self.assertEqual(item.text, "Update failed")
        self.assertEqual(item.level, "critical")
        self.assertIn("failed to commit transaction", item.tooltip)

    def test_install_failed_without_output_uses_exit_code(self):
        monitor = self._monitor_with_state(lambda cmd, env: FakeProc([], 7), [pkg("foo")])
        monitor.refresh()
        self.assertTrue(monitor.start_install())
        self.assertTrue(monitor.wait_for_install(5))
        snap = monitor.snapshot()
        self.assertEqual(snap.install_state, "failed")
        self.assertEqual(snap.install_error, "Update failed (exit code 7).")

    def test_install_not_started_twice_while_running(self):
        gate = threading.Event()
        calls: list[list[str]] = []
        lock = threading.Lock()

        class BlockingProc(FakeProc):
            def wait(self):
                gate.wait(5)
                return 0

        def popen(cmd, env):
            with lock:
                calls.append(list(cmd))
            return BlockingProc(["(1/1) upgrading foo\n"], 0)

        monitor = self._monitor_with_state(popen, [pkg("foo")])
        monitor.refresh()
        self.assertTrue(monitor.start_install())
        deadline = time.time() + 2
        while not calls and time.time() < deadline:
            time.sleep(0.01)
        self.assertFalse(monitor.start_install())
        running = monitor.snapshot()
        self.assertEqual(running.install_state, "running")
        self.assertEqual(update.bar_item(running).text, "Updating")
        gate.set()
        self.assertTrue(monitor.wait_for_install(5))
        self.assertEqual(len(calls), 1)

    def test_install_without_pkexec_fails_clearly(self):
        monitor = self.make_monitor(
            have=lambda name: None,
            popen=lambda cmd, env: (_ for _ in ()).throw(AssertionError("never spawned")),
        )
        monitor.refresh()
        with mock.patch("os.geteuid", return_value=1000):
            self.assertFalse(monitor.start_install())
        snap = monitor.snapshot()
        self.assertEqual(snap.install_state, "failed")
        self.assertIn("pkexec is missing", snap.install_error)
        self.assertEqual(update.bar_item(snap).text, "Update failed")

    def test_install_command_without_pkexec_has_no_password(self):
        monitor = self.make_monitor(have=lambda name: None)
        with mock.patch("os.geteuid", return_value=1000):
            command, error = monitor.install_command()
        self.assertIsNone(command)
        self.assertIn("pkexec", error)
        with mock.patch("os.geteuid", return_value=0):
            command, error = monitor.install_command()
        self.assertEqual(command, ["/usr/bin/angel", "update", "apply"])
        self.assertEqual(error, "")


class AngelUpdateStateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.script = (ROOT / "packages" / "angelos-suite" / "rootfs" / "usr" / "share"
                      / "angelos" / "tools" / "angel-update.py")
        spec = importlib.util.spec_from_file_location("angel_update_under_test", cls.script)
        cls.module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.module)

    def test_report_updates_collects_details_without_changing_output(self):
        packages = [
            {"NAME": "foo", "VERSION": "1.1-1", "CSIZE": "4096"},
            {"NAME": "bar", "VERSION": "2.0-1", "CSIZE": "not-a-number"},
            {"NAME": "linux-angel", "VERSION": "7.3.6-1", "CSIZE": "8192"},
            {"NAME": "same", "VERSION": "1.0-1", "CSIZE": "1"},
        ]
        installed = {"foo": "1.0-1", "same": "1.0-1"}
        details: list[dict[str, object]] = []
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            count = self.module.report_updates(packages, installed, details)
        self.assertEqual(count, 3)
        output = buffer.getvalue()
        self.assertIn("  foo 1.0-1 -> 1.1-1 (update)", output)
        self.assertIn("Updates available: 3", output)
        self.assertEqual(details[0], {"name": "foo", "current": "1.0-1",
                                      "available": "1.1-1", "size": 4096, "is_new": False})
        self.assertEqual(details[1]["size"], None)
        self.assertTrue(details[1]["is_new"])
        self.assertTrue(self.module.is_kernel_package("linux-angel"))
        self.assertFalse(self.module.is_kernel_package("linux-firmware"))

    def test_state_file_is_written_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "state" / "update-state.json"
            details = [{"name": "foo", "current": "1.0-1", "available": "1.1-1",
                        "size": 4096, "is_new": False},
                       {"name": "linux-angel", "current": "7.3.5-1",
                        "available": "7.3.6-1", "size": 8192, "is_new": False}]
            state = self.module.make_state(
                "ok", "stable", details,
                needs_reboot=any(self.module.is_kernel_package(e["name"]) for e in details))
            with mock.patch.dict(os.environ, {"ANGELOS_UPDATE_STATE": str(path)}):
                self.module.write_state(state)
            self.assertTrue(path.is_file())
            data = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(data["version"], 1)
            self.assertEqual(data["status"], "ok")
            self.assertEqual(data["channel"], "stable")
            self.assertEqual(data["count"], 2)
            self.assertTrue(data["needs_reboot"])
            self.assertEqual(data["updates"][0]["size"], 4096)
            if os.geteuid() != 0:
                self.assertEqual(path.stat().st_mode & 0o777, 0o644)
            status = update.status_from_state(data)
            self.assertIsNotNone(status)
            self.assertEqual(status.state, "ok")
            self.assertEqual(status.count, 2)
            self.assertTrue(status.needs_reboot)

    def test_write_state_is_best_effort(self):
        with tempfile.TemporaryDirectory() as tmp:
            blocker = Path(tmp) / "file"
            blocker.write_text("x", encoding="utf-8")
            target = blocker / "state.json"  # parent is a file, mkdir fails
            with mock.patch.dict(os.environ, {"ANGELOS_UPDATE_STATE": str(target)}):
                self.module.write_state(self.module.make_state("error", "stable", error="x"))
            self.assertFalse(target.exists())

    def test_timer_service_declares_state_directory(self):
        service = (ROOT / "packages" / "angelos-suite" / "rootfs" / "etc" / "systemd"
                   / "system" / "angelos-update-check.service").read_text(encoding="utf-8")
        self.assertIn("StateDirectory=angelos", service)
        self.assertIn("ExecStart=/usr/local/bin/angel update check", service)
        self.assertNotIn("--noconfirm", service)


if __name__ == "__main__":
    unittest.main(verbosity=2)
