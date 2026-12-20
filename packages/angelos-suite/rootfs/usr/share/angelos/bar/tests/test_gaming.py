#!/usr/bin/env python3
"""Tests for the bar Gaming section backend (no GTK, no pacman, no Steam)."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path
from unittest import mock

BAR_DIR = Path(__file__).resolve().parent.parent
if str(BAR_DIR) not in sys.path:
    sys.path.insert(0, str(BAR_DIR))

import bar_gaming as gaming  # noqa: E402


def status_json(**overrides):
    data = {
        "driver": "amdgpu (AMD)",
        "vulkan_ok": True,
        "vulkan": "Radeon RX 7800 [radv]",
        "steam": True,
        "proton": ["Proton 9.0-4", "GE-Proton9-20"],
        "gamemode": True,
        "mangohud": True,
        "multilib": True,
        "missing_packages": [],
    }
    data.update(overrides)
    return data


class MonitorTests(unittest.TestCase):
    def make_monitor(self, runner, *, have=None, euid=None):
        env = {"HOME": "/tmp/home"}
        with mock.patch("os.geteuid", return_value=0 if euid is None else euid):
            return gaming.GamingMonitor(env=env, runner=runner, have=have,
                                        angel_bin="/usr/bin/angel")

    def test_refresh_parses_status(self):
        calls = []

        def runner(args, timeout, env):
            calls.append(list(args))
            return 0, json.dumps(status_json()), ""

        monitor = self.make_monitor(runner)
        snap = monitor.refresh()
        self.assertEqual(calls, [["/usr/bin/angel", "game", "status", "--json"]])
        self.assertEqual(snap.state, "ok")
        self.assertTrue(snap.steam and snap.vulkan_ok and snap.multilib)
        self.assertEqual(snap.proton, ["Proton 9.0-4", "GE-Proton9-20"])
        self.assertIn("Steam and Vulkan are ready.", gaming.headline(snap))
        text = gaming.detail_lines(snap)
        self.assertIn("GPU driver: amdgpu (AMD)", text)
        self.assertIn("Multilib: enabled", text)

    def test_refresh_without_steam(self):
        def runner(args, timeout, env):
            return 0, json.dumps(status_json(steam=False, vulkan_ok=False,
                                             vulkan="unavailable",
                                             missing_packages=["steam", "mangohud"])), ""

        snap = self.make_monitor(runner).refresh()
        self.assertEqual(gaming.headline(snap), "Gaming tools are not installed.")
        self.assertIn("2 gaming package(s) missing", gaming.detail_lines(snap))

    def test_refresh_error_line_is_english(self):
        def runner(args, timeout, env):
            return 2, "", "Error: unknown game action: status\n"

        snap = self.make_monitor(runner).refresh()
        self.assertEqual(snap.state, "error")
        self.assertEqual(snap.error, "unknown game action: status")
        self.assertEqual(gaming.headline(snap), "Gaming status failed.")

    def test_setup_command_uses_pkexec_for_users(self):
        monitor = self.make_monitor(lambda a, t, e: (0, "", ""),
                                    have=lambda name: "/usr/bin/pkexec" if name == "pkexec" else None)
        with mock.patch("os.geteuid", return_value=1000):
            command, error = monitor.setup_command()
        self.assertEqual(error, "")
        self.assertEqual(command, ["/usr/bin/pkexec", "/usr/bin/angel", "game", "setup", "--yes"])

    def test_setup_command_without_pkexec_fails_clearly(self):
        monitor = self.make_monitor(lambda a, t, e: (0, "", ""),
                                    have=lambda name: None)
        with mock.patch("os.geteuid", return_value=1000):
            command, error = monitor.setup_command()
        self.assertIsNone(command)
        self.assertIn("pkexec is missing", error)

    def test_setup_as_root_runs_angel_directly(self):
        calls = []

        def runner(args, timeout, env):
            calls.append(list(args))
            return 0, "Gaming setup complete.\n", ""

        monitor = self.make_monitor(runner)
        with mock.patch("os.geteuid", return_value=0):
            ok, message = monitor.start_setup()
        self.assertTrue(ok)
        self.assertEqual(calls, [["/usr/bin/angel", "game", "setup", "--yes"]])
        self.assertIn("Gaming packages installed", message)

    def test_setup_failure_reports_english_error(self):
        def runner(args, timeout, env):
            return 1, "", "Error: package installation failed (exit code 1).\n"

        monitor = self.make_monitor(runner)
        with mock.patch("os.geteuid", return_value=0):
            ok, message = monitor.start_setup()
        self.assertFalse(ok)
        self.assertIn("Gaming setup failed: package installation failed", message)

    def test_launch_command_flags(self):
        monitor = self.make_monitor(lambda a, t, e: (0, "", ""))
        self.assertEqual(monitor.launch_command("570", True, True),
                         ["/usr/bin/angel", "game", "launch", "570"])
        self.assertEqual(monitor.launch_command("570", False, True),
                         ["/usr/bin/angel", "game", "launch", "570", "--no-gamemode"])
        self.assertEqual(monitor.launch_command("570", True, False),
                         ["/usr/bin/angel", "game", "launch", "570", "--no-mangohud"])
        self.assertEqual(monitor.launch_command("570", False, False),
                         ["/usr/bin/angel", "game", "launch", "570",
                          "--no-gamemode", "--no-mangohud"])

    def test_launch_success_message(self):
        calls = []

        def runner(args, timeout, env):
            calls.append(list(args))
            return 0, "Launching App 570\n", ""

        ok, message = self.make_monitor(runner).start_launch("570", True, True)
        self.assertTrue(ok)
        self.assertEqual(calls[0], ["/usr/bin/angel", "game", "launch", "570"])
        self.assertEqual(message, "Started App 570 with gamemode and mangohud.")

    def test_launch_rejects_bad_appid_without_spawning(self):
        def runner(args, timeout, env):
            raise AssertionError("must not run")

        ok, message = self.make_monitor(runner).start_launch("abc")
        self.assertFalse(ok)
        self.assertIn("numeric Steam App ID", message)

    def test_launch_failure_shows_protondb_hint(self):
        def runner(args, timeout, env):
            return 3, "", ("Error: the launch command failed (exit code 3).\n"
                           "https://www.protondb.com/app/570\n")

        ok, message = self.make_monitor(runner).start_launch("570", True, True)
        self.assertFalse(ok)
        self.assertIn("Launch failed", message)
        self.assertIn("protondb.com/app/570", message)


if __name__ == "__main__":
    unittest.main(verbosity=2)
