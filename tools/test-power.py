#!/usr/bin/env python3
"""Offline tests for `angel power`, the idle daemon and the Energy settings model.

Fake powerprofilesctl, systemctl, loginctl, hypridle and hyprlock binaries are
placed first in PATH; sysfs/proc probes, the logind drop-in, the user settings
file and the event log are redirected to a temporary directory through the
ANGEL_POWER_* environment variables. No battery, systemd or display is needed.

Run: python3 tools/test-power.py
"""

from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SUITE = ROOT / "packages/angelos-suite/rootfs"
POWER = SUITE / "usr/share/angelos/tools/angel-power.py"
CORE = SUITE / "usr/share/angelos/tools/angel-core"
TUI_DIR = SUITE / "usr/share/angelos/tui"
SETTINGS_DIR = SUITE / "usr/share/angelos/settings"
BAR_DIR = SUITE / "usr/share/angelos/bar"
for path in (str(TUI_DIR), str(SETTINGS_DIR), str(BAR_DIR)):
    if path not in sys.path:
        sys.path.insert(0, path)

import bar_model  # noqa: E402
import bar_system  # noqa: E402
import settings_controller as controller_module  # noqa: E402
import settings_core as settings_module  # noqa: E402
import settings_ui as settings_ui_module  # noqa: E402

FAKE_POWERPROFILESCTL = """#!/bin/sh
printf 'powerprofilesctl %s\\n' "$*" >> "$CALL_LOG"
case "$1" in
  get)
    if [ -f "$FAKE_PPD_PROFILE" ]; then cat "$FAKE_PPD_PROFILE"; else echo balanced; fi
    ;;
  set)
    printf '%s\\n' "$2" > "$FAKE_PPD_PROFILE"
    ;;
  list)
    printf '* balanced:\\n\\tDriver:\\tintel_pstate\\n  performance:\\n  power-saver:\\n'
    ;;
  *)
    exit 1
    ;;
esac
"""

FAKE_SYSTEMCTL = """#!/bin/sh
printf 'systemctl %s\\n' "$*" >> "$CALL_LOG"
case " $* " in
  *" show -p Version --value "*)
    if [ "${FAKE_SYSTEMD:-running}" = "running" ]; then
      echo "256"
      exit 0
    fi
    echo "Failed to connect to bus: No such file or directory" >&2
    exit 1
    ;;
  *" is-active power-profiles-daemon "*)
    state=$(cat "$FAKE_PPD_STATE" 2>/dev/null || echo active)
    echo "$state"
    [ "$state" = "active" ] && exit 0
    exit 3
    ;;
  *" is-active "*)
    echo inactive
    exit 3
    ;;
  *" suspend "* | *" hibernate "*)
    if [ "${FAKE_SLEEP_FAIL:-0}" = "1" ]; then
      echo "Sleep operation failed" >&2
      exit 1
    fi
    exit 0
    ;;
esac
exit 0
"""

FAKE_LOGINCTL = """#!/bin/sh
printf 'loginctl %s\\n' "$*" >> "$CALL_LOG"
if [ "${FAKE_LOGINCTL_FAIL:-0}" = "1" ]; then
  echo "Failed to lock session" >&2
  exit 1
fi
exit 0
"""

FAKE_HYPRIDLE = """#!/bin/sh
printf 'hypridle %s\\n' "$*" >> "$CALL_LOG"
echo $$ > "$FAKE_HYPRIDLE_PID"
trap 'exit 0' TERM INT
while true; do sleep 1; done
"""

FAKE_HYPRLOCK = """#!/bin/sh
printf 'hyprlock %s\\n' "$*" >> "$CALL_LOG"
exit 0
"""


def write_exec(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IEXEC)


class PowerTestCase(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory(prefix="angel-power-test-")
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.bin = self.base / "bin"
        self.bin.mkdir()
        for name, text in (
            ("powerprofilesctl", FAKE_POWERPROFILESCTL),
            ("systemctl", FAKE_SYSTEMCTL),
            ("loginctl", FAKE_LOGINCTL),
            ("hypridle", FAKE_HYPRIDLE),
            ("hyprlock", FAKE_HYPRLOCK),
        ):
            write_exec(self.bin / name, text)
        self.conf = self.base / "settings.conf"
        self.conf.write_text("# AngelOS! - user settings\nTHEME=preset\n", encoding="utf-8")
        self.dropin = self.base / "logind" / "angelos-power.conf"
        self.power_state = self.base / "sysfs" / "power_state"
        self.power_state.parent.mkdir(parents=True, exist_ok=True)
        self.power_state.write_text("freeze mem disk\n", encoding="utf-8")
        self.swaps = self.base / "sysfs" / "swaps"
        self.swaps.write_text(
            "Filename\tType\tSize\tUsed\tPriority\n"
            "/swapfile\tfile\t8388608\t0\t-2\n", encoding="utf-8")
        self.power_supply = self.base / "sysfs" / "power_supply"
        self.set_battery(True)
        self.lid_state = self.base / "sysfs" / "lid" / "LID0" / "state"
        self.lid_state.parent.mkdir(parents=True, exist_ok=True)
        self.lid_state.write_text("state:      open\n", encoding="utf-8")
        self.events = self.base / "power.log"
        self.runtime = self.base / "run"
        self.calls = self.base / "calls.log"
        self.calls.write_text("", encoding="utf-8")
        self.ppd_profile = self.base / "ppd-profile"
        self.ppd_profile.write_text("balanced\n", encoding="utf-8")
        self.ppd_state = self.base / "ppd-state"
        self.ppd_state.write_text("active\n", encoding="utf-8")
        self.hypridle_pid = self.base / "hypridle.pid"
        self.children: list[subprocess.Popen] = []

    def tearDown(self) -> None:
        for child in self.children:
            if child.poll() is None:
                child.terminate()
                try:
                    child.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait(timeout=5)

    def set_battery(self, present: bool) -> None:
        bat = self.power_supply / "BAT0"
        if present:
            bat.mkdir(parents=True, exist_ok=True)
            (bat / "type").write_text("Battery\n", encoding="utf-8")
            (bat / "capacity").write_text("80\n", encoding="utf-8")
        elif bat.exists():
            for child in bat.iterdir():
                child.unlink()
            bat.rmdir()

    def env(self, extra: dict[str, str] | None = None) -> dict[str, str]:
        env = dict(os.environ)
        env.update({
            "PATH": f"{self.bin}:{os.environ.get('PATH', '/usr/bin:/bin')}",
            "NO_COLOR": "1",
            "TERM": "dumb",
            "LC_ALL": "C",
            "CALL_LOG": str(self.calls),
            "FAKE_PPD_PROFILE": str(self.ppd_profile),
            "FAKE_PPD_STATE": str(self.ppd_state),
            "FAKE_HYPRIDLE_PID": str(self.hypridle_pid),
            "ANGEL_POWER_USER_CONF": str(self.conf),
            "ANGEL_POWER_LOGIND_DROPIN": str(self.dropin),
            "ANGEL_POWER_SYS_POWER_STATE": str(self.power_state),
            "ANGEL_POWER_PROC_SWAPS": str(self.swaps),
            "ANGEL_POWER_POWER_SUPPLY_GLOB": str(self.power_supply / "BAT*"),
            "ANGEL_POWER_LID_STATE_GLOB": str(self.base / "sysfs" / "lid" / "*" / "state"),
            "ANGEL_POWER_EVENTS_LOG": str(self.events),
            "ANGEL_POWER_RUNTIME_DIR": str(self.runtime),
            "ANGEL_POWER_IDLE_POLL": "0.05",
            "ANGEL_POWER_LOCK_DELAY": "0",
        })
        if extra:
            env.update(extra)
        return env

    def run_power(self, *args: str, extra: dict[str, str] | None = None,
                  timeout: float = 15) -> subprocess.CompletedProcess[str]:
        return subprocess.run([sys.executable, str(POWER), *args], env=self.env(extra),
                              capture_output=True, text=True, timeout=timeout)

    def run_status_json(self, extra: dict[str, str] | None = None) -> dict:
        result = self.run_power("status", "--json", extra=extra)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def calls_text(self) -> str:
        return self.calls.read_text(encoding="utf-8")

    def settings(self) -> dict[str, str]:
        values = {}
        for line in self.conf.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.startswith("#"):
                key, value = line.split("=", 1)
                values[key] = value
        return values


class PowerStatusTests(PowerTestCase):
    def test_status_with_battery(self) -> None:
        result = self.run_power("status")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Power status", result.stdout)
        self.assertIn("balanced", result.stdout)
        self.assertIn("battery present", result.stdout)
        self.assertIn("suspend:    available", result.stdout)
        self.assertIn("hibernate:  available", result.stdout)
        data = self.run_status_json()
        self.assertTrue(data["profile"]["available"])
        self.assertTrue(data["profile"]["daemon_running"])
        self.assertEqual(data["profile"]["active"], "balanced")
        self.assertTrue(data["lid"]["battery"])
        self.assertEqual(data["lid"]["state"], "open")
        self.assertEqual(data["lid"]["mode"], "suspend")
        self.assertEqual(data["idle"]["minutes"], 15)
        self.assertTrue(data["idle"]["enabled"])
        self.assertTrue(data["suspend"]["available"])
        self.assertTrue(data["hibernate"]["available"])

    def test_status_without_battery(self) -> None:
        self.set_battery(False)
        data = self.run_status_json()
        self.assertFalse(data["lid"]["battery"])
        self.assertIsNone(data["lid"]["battery_percent"])
        # Without a setting or drop-in, a desktop without battery defaults to ignore.
        self.assertEqual(data["lid"]["mode"], "ignore")
        self.assertTrue(data["idle"]["daemon_guard"])
        result = self.run_power("status")
        self.assertIn("no battery", result.stdout)
        self.assertIn("idle daemon: stopped", result.stdout)

    def test_status_with_closed_lid(self) -> None:
        self.lid_state.write_text("state:      closed\n", encoding="utf-8")
        self.assertEqual(self.run_status_json()["lid"]["state"], "closed")

    def test_status_without_power_profiles_daemon(self) -> None:
        self.ppd_state.write_text("inactive\n", encoding="utf-8")
        data = self.run_status_json()
        self.assertFalse(data["profile"]["available"])
        self.assertFalse(data["profile"]["daemon_running"])
        result = self.run_power("status")
        self.assertIn("power-profiles-daemon is not running", result.stdout)

    def test_status_invalid_profile_is_unavailable(self) -> None:
        self.ppd_profile.write_text("turbo\n", encoding="utf-8")
        data = self.run_status_json()
        self.assertFalse(data["profile"]["available"])
        self.assertEqual(data["profile"]["active"], "")

    def test_events_are_logged_and_listed(self) -> None:
        self.assertEqual(self.run_power("profile", "performance").returncode, 0)
        result = self.run_power("status")
        self.assertIn("profile performance", result.stdout)
        data = self.run_status_json()
        self.assertTrue(any("profile performance" in line for line in data["events"]))


class PowerProfileTests(PowerTestCase):
    def test_invalid_profile_is_rejected(self) -> None:
        result = self.run_power("profile", "turbo")
        self.assertEqual(result.returncode, 1)
        self.assertIn("Invalid power profile: turbo", result.stderr)
        self.assertNotIn("powerprofilesctl set", self.calls_text())

    def test_profile_set_calls_powerprofilesctl(self) -> None:
        result = self.run_power("profile", "performance")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Power profile: performance", result.stdout)
        self.assertIn("powerprofilesctl set performance", self.calls_text())
        self.assertEqual(self.run_status_json()["profile"]["active"], "performance")

    def test_profile_refused_when_daemon_not_running(self) -> None:
        self.ppd_state.write_text("inactive\n", encoding="utf-8")
        result = self.run_power("profile", "balanced")
        self.assertEqual(result.returncode, 1)
        self.assertIn("power-profiles-daemon is not running", result.stderr)
        self.assertNotIn("powerprofilesctl set", self.calls_text())

    def test_profile_refused_without_powerprofilesctl(self) -> None:
        (self.bin / "powerprofilesctl").unlink()
        result = self.run_power("profile", "balanced")
        self.assertEqual(result.returncode, 1)
        self.assertIn("powerprofilesctl is not installed", result.stderr)

    def test_profile_without_argument_shows_active(self) -> None:
        result = self.run_power("profile")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "Power profile: balanced")


class PowerSleepTests(PowerTestCase):
    def test_suspend_available(self) -> None:
        result = self.run_power("suspend")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("systemctl suspend", self.calls_text())
        self.assertIn("suspend requested", self.events.read_text(encoding="utf-8"))

    def test_suspend_refused_when_kernel_has_no_mem_state(self) -> None:
        self.power_state.write_text("freeze disk\n", encoding="utf-8")
        result = self.run_power("suspend")
        self.assertEqual(result.returncode, 1)
        self.assertIn("Suspend is not available on this system", result.stderr)
        self.assertNotIn("systemctl suspend", self.calls_text())

    def test_suspend_refused_when_systemd_is_not_running(self) -> None:
        result = self.run_power("suspend", extra={"FAKE_SYSTEMD": "down"})
        self.assertEqual(result.returncode, 1)
        self.assertIn("systemd is not running", result.stderr)
        self.assertNotIn("systemctl suspend", self.calls_text())

    def test_hibernate_available(self) -> None:
        result = self.run_power("hibernate")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("systemctl hibernate", self.calls_text())

    def test_hibernate_unavailable_without_swap(self) -> None:
        self.swaps.write_text("Filename\tType\tSize\tUsed\tPriority\n", encoding="utf-8")
        result = self.run_power("hibernate")
        self.assertEqual(result.returncode, 1)
        self.assertIn("Hibernation is not available on this system", result.stderr)
        self.assertIn("no active swap space", result.stderr)
        self.assertNotIn("systemctl hibernate", self.calls_text())
        data = self.run_status_json()
        self.assertFalse(data["hibernate"]["available"])
        self.assertIn("no active swap space", data["hibernate"]["reason"])

    def test_hibernate_unavailable_without_disk_state(self) -> None:
        self.power_state.write_text("freeze mem\n", encoding="utf-8")
        result = self.run_power("hibernate")
        self.assertEqual(result.returncode, 1)
        self.assertIn("disk sleep state", result.stderr)
        self.assertNotIn("systemctl hibernate", self.calls_text())

    def test_hibernate_failure_is_reported(self) -> None:
        result = self.run_power("hibernate", extra={"FAKE_SLEEP_FAIL": "1"})
        self.assertEqual(result.returncode, 1)
        self.assertIn("Hibernation failed: Sleep operation failed", result.stderr)

    def test_suspend_failure_is_reported(self) -> None:
        result = self.run_power("suspend", extra={"FAKE_SLEEP_FAIL": "1"})
        self.assertEqual(result.returncode, 1)
        self.assertIn("Suspend failed: Sleep operation failed", result.stderr)


class PowerLidTests(PowerTestCase):
    def test_lid_modes_write_correct_dropin(self) -> None:
        expected = {
            "ignore": ("ignore", "ignore", "ignore"),
            "suspend": ("suspend", "suspend", "ignore"),
            "hibernate": ("hibernate", "hibernate", "ignore"),
        }
        for mode, (lid, external, docked) in expected.items():
            with self.subTest(mode=mode):
                result = self.run_power("lid", mode)
                self.assertEqual(result.returncode, 0, result.stderr)
                text = self.dropin.read_text(encoding="utf-8")
                self.assertIn("[Login]", text)
                self.assertIn(f"HandleLidSwitch={lid}\n", text)
                self.assertIn(f"HandleLidSwitchExternalPower={external}\n", text)
                self.assertIn(f"HandleLidSwitchDocked={docked}\n", text)
                self.assertEqual(self.settings()["LID_MODE"], mode)
                data = self.run_status_json()
                self.assertEqual(data["lid"]["mode"], mode)
                self.assertTrue(data["lid"]["dropin_present"])
                self.assertEqual(result.stdout.count("Logind drop-in written"), 1)

    def test_lid_reloads_logind_best_effort(self) -> None:
        self.run_power("lid", "ignore")
        self.assertIn("systemctl kill -s HUP systemd-logind", self.calls_text())

    def test_invalid_lid_mode_is_rejected(self) -> None:
        result = self.run_power("lid", "explode")
        self.assertEqual(result.returncode, 1)
        self.assertIn("Invalid lid mode: explode", result.stderr)
        self.assertFalse(self.dropin.exists())

    def test_lid_reports_unwritable_dropin(self) -> None:
        blocked = self.base / "blocked"
        blocked.write_text("not a directory\n", encoding="utf-8")
        result = self.run_power("lid", "suspend",
                                extra={"ANGEL_POWER_LOGIND_DROPIN": str(blocked / "dropin.conf")})
        self.assertEqual(result.returncode, 1)
        self.assertIn("Cannot write logind drop-in", result.stderr)
        self.assertIn("sudo angel power lid suspend", result.stderr)
        self.assertNotIn("LID_MODE", self.settings())


class PowerIdleTests(PowerTestCase):
    def test_idle_minutes_and_off_are_saved(self) -> None:
        result = self.run_power("idle", "30")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Idle suspend: 30 min", result.stdout)
        self.assertEqual(self.settings()["IDLE_TIMEOUT"], "30")
        data = self.run_status_json()
        self.assertEqual(data["idle"]["minutes"], 30)
        self.assertTrue(data["idle"]["enabled"])

        result = self.run_power("idle", "off")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.settings()["IDLE_TIMEOUT"], "off")
        result = self.run_power("idle", "0")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.settings()["IDLE_TIMEOUT"], "off")
        data = self.run_status_json()
        self.assertEqual(data["idle"]["minutes"], 0)
        self.assertFalse(data["idle"]["enabled"])

    def test_idle_boundaries_are_accepted(self) -> None:
        self.assertEqual(self.run_power("idle", "1").returncode, 0)
        self.assertEqual(self.settings()["IDLE_TIMEOUT"], "1")
        self.assertEqual(self.run_power("idle", "720").returncode, 0)
        self.assertEqual(self.settings()["IDLE_TIMEOUT"], "720")

    def test_invalid_idle_values_are_rejected(self) -> None:
        before = self.conf.read_text(encoding="utf-8")
        for value in ("abc", "-5", "1.5", "721", "0x10", "10000"):
            with self.subTest(value=value):
                result = self.run_power("idle", value)
                self.assertEqual(result.returncode, 1, value)
                self.assertIn("Usage: angel power idle <minutes>|off", result.stderr)
                self.assertEqual(self.conf.read_text(encoding="utf-8"), before)

    def test_idle_without_argument_is_rejected(self) -> None:
        result = self.run_power("idle")
        self.assertEqual(result.returncode, 1)
        self.assertIn("Usage: angel power idle <minutes>|off", result.stderr)


class IdleDaemonTests(PowerTestCase):
    def wait_for(self, predicate, timeout: float = 6.0) -> bool:
        deadline = time.time() + timeout
        while time.time() < deadline:
            if predicate():
                return True
            time.sleep(0.05)
        return predicate()

    def test_idle_daemon_stays_off_without_battery_and_lid_ignore(self) -> None:
        self.set_battery(False)
        self.run_power("lid", "ignore")
        self.calls.write_text("", encoding="utf-8")
        result = self.run_power("idle-daemon")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("disabled (no battery and LID_MODE=ignore)", result.stdout)
        self.assertNotIn("hypridle", self.calls_text())
        self.assertFalse((self.runtime / "hypridle.conf").exists())
        self.assertIn("idle daemon disabled", self.events.read_text(encoding="utf-8"))

    def start_daemon(self, *args: str, extra: dict[str, str] | None = None) -> subprocess.Popen:
        child = subprocess.Popen([sys.executable, str(POWER), "idle-daemon", *args],
                                 env=self.env(extra), stdout=subprocess.PIPE,
                                 stderr=subprocess.PIPE, text=True)
        self.children.append(child)
        return child

    def test_idle_daemon_starts_hypridle_with_configured_timeout(self) -> None:
        self.run_power("idle", "10")
        child = self.start_daemon()
        config = self.runtime / "hypridle.conf"
        self.assertTrue(self.wait_for(lambda: config.is_file() and "hypridle -c" in self.calls_text()))
        text = config.read_text(encoding="utf-8")
        self.assertIn("lock_cmd = pidof hyprlock >/dev/null || hyprlock", text)
        self.assertIn("before_sleep_cmd = loginctl lock-session", text)
        self.assertIn("timeout = 600", text)
        self.assertIn("on-timeout = angel power idle-action", text)
        self.assertIn(f"hypridle -c {config}", self.calls_text())
        child.terminate()
        self.assertEqual(child.wait(timeout=10), 0)

    def test_idle_daemon_off_writes_no_listener(self) -> None:
        self.run_power("idle", "off")
        child = self.start_daemon()
        config = self.runtime / "hypridle.conf"
        self.assertTrue(self.wait_for(lambda: config.is_file() and "hypridle -c" in self.calls_text()))
        self.assertNotIn("listener", config.read_text(encoding="utf-8"))
        child.terminate()
        self.assertEqual(child.wait(timeout=10), 0)

    def test_idle_action_locks_then_suspends(self) -> None:
        result = self.run_power("idle-action")
        self.assertEqual(result.returncode, 0, result.stderr)
        calls = self.calls_text().splitlines()
        self.assertIn("loginctl lock-session", calls)
        self.assertIn("systemctl suspend", calls)
        self.assertLess(calls.index("loginctl lock-session"), calls.index("systemctl suspend"))
        events = self.events.read_text(encoding="utf-8")
        self.assertIn("idle lock requested", events)
        self.assertIn("idle suspend requested", events)

    def test_idle_action_skips_without_battery_and_lid_ignore(self) -> None:
        self.set_battery(False)
        self.run_power("lid", "ignore")
        self.calls.write_text("", encoding="utf-8")
        result = self.run_power("idle-action")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("skipped", result.stdout)
        self.assertNotIn("loginctl lock-session", self.calls_text())
        self.assertNotIn("systemctl suspend", self.calls_text())

    def test_idle_action_skips_suspend_when_unavailable(self) -> None:
        self.power_state.write_text("freeze disk\n", encoding="utf-8")
        result = self.run_power("idle-action")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("loginctl lock-session", self.calls_text())
        self.assertNotIn("systemctl suspend", self.calls_text())
        self.assertIn("Idle suspend skipped", result.stderr)

    def test_idle_action_falls_back_to_hyprlock(self) -> None:
        (self.bin / "loginctl").unlink()
        result = self.run_power("idle-action")
        self.assertEqual(result.returncode, 0, result.stderr)
        calls = self.calls_text().splitlines()
        self.assertTrue(any(line.startswith("hyprlock") for line in calls), calls)
        self.assertIn("systemctl suspend", calls)


FAKE_ANGEL = """#!/bin/sh
echo "angel $*" >> "$CALL_LOG"
case "$1 $2" in
  "power status")
    cat "$FAKE_POWER_JSON"
    ;;
  "power profile")
    printf '%s\\n' "power profile $3" >> "$CALL_LOG.set"
    ;;
  "power lid")
    printf '%s\\n' "power lid $3" >> "$CALL_LOG.set"
    ;;
  "power idle")
    printf '%s\\n' "power idle $3" >> "$CALL_LOG.set"
    ;;
esac
exit 0
"""


class FakeSettingsUI:
    """Stand-in for ui.Screen; answers choose/prompt/confirm from lists."""

    def __init__(self, choices=None, prompts=None, confirms=None):
        self.choices = list(choices or [])
        self.prompts = list(prompts or [])
        self.confirms = list(confirms or [])
        self.messages: list[tuple[str, str, str]] = []

    def choose(self, title, items, current=0, descriptions=None):
        return self.choices.pop(0) if self.choices else None

    def prompt(self, title, initial="", secret=False, hint=""):
        return self.prompts.pop(0) if self.prompts else None

    def confirm(self, question, danger=False, yes="Yes", no="No"):
        return self.confirms.pop(0) if self.confirms else False

    def message(self, title, text, kind="info", wait=True):
        self.messages.append((title, str(text), kind))


class SettingsPowerSectionTests(PowerTestCase):
    """Energy section of the Settings app (settings_core / controller / ui)."""

    def sample_status(self, active="balanced", minutes=15, available=True):
        return {
            "profile": {"available": available and bool(active), "daemon_running": available,
                        "active": active, "choices": ["performance", "balanced", "power-saver"]},
            "lid": {"mode": "suspend", "state": "open", "battery": True, "battery_percent": 80,
                    "dropin": "/etc/systemd/logind.conf.d/angelos-power.conf", "dropin_present": True},
            "idle": {"minutes": minutes, "enabled": minutes > 0, "daemon_guard": False},
            "suspend": {"available": True, "reason": ""},
            "hibernate": {"available": False, "reason": "no active swap space"},
            "events": ["2026-12-20 10:00:00 profile balanced"],
        }

    def make_state(self, status=None):
        write_exec(self.bin / "angel", FAKE_ANGEL)
        self.power_json = self.base / "power-status.json"
        self.power_json.write_text(json.dumps(status or self.sample_status()), encoding="utf-8")
        self.set_log = self.base / "calls.log.set"
        if self.set_log.exists():
            self.set_log.unlink()
        env = self.env({
            "ANGELOS_CLI": str(self.bin / "angel"),
            "ANGELOS_SETTINGS_ROOT": str(self.base / "sysroot"),
            "ANGELOS_SETTINGS_HOME": str(self.base / "home"),
            "FAKE_POWER_JSON": str(self.power_json),
            "CALL_LOG": str(self.calls),
        })
        return settings_module.SystemState(env=env)

    def set_calls(self):
        if not self.set_log.exists():
            return []
        return self.set_log.read_text(encoding="utf-8").splitlines()

    def test_parse_power_status_model(self):
        overview = settings_module.parse_power_status(self.sample_status())
        self.assertEqual(overview.profile, "balanced")
        self.assertTrue(overview.profile_available)
        self.assertEqual(overview.lid_mode, "suspend")
        self.assertEqual(overview.idle_minutes, 15)
        self.assertEqual(overview.idle_label, "15 min")
        self.assertTrue(overview.suspend_available)
        self.assertFalse(overview.hibernate_available)
        self.assertEqual(overview.events, ("2026-12-20 10:00:00 profile balanced",))

        overview = settings_module.parse_power_status(self.sample_status(active="", minutes=0))
        self.assertEqual(overview.profile, "unavailable")
        self.assertFalse(overview.profile_available)
        self.assertEqual(overview.idle_label, "off")

    def test_state_reads_status_from_angel_power_json(self):
        state = self.make_state()
        overview = state.power_overview()
        self.assertEqual(overview.profile, "balanced")
        self.assertEqual(overview.lid_mode, "suspend")
        self.assertIn("angel power status --json", self.calls_text())

        bad = self.make_state_after(self.power_json, "{not json")
        with self.assertRaises(settings_module.SettingsError):
            bad.power_overview()

    def make_state_after(self, path: Path, text: str):
        path.write_text(text, encoding="utf-8")
        env = self.env({
            "ANGELOS_CLI": str(self.bin / "angel"),
            "ANGELOS_SETTINGS_ROOT": str(self.base / "sysroot"),
            "ANGELOS_SETTINGS_HOME": str(self.base / "home"),
            "FAKE_POWER_JSON": str(path),
            "CALL_LOG": str(self.calls),
        })
        return settings_module.SystemState(env=env)

    def test_ui_energy_section_rows(self):
        state = self.make_state()
        app = settings_ui_module.SettingsApp(screen=object(), state=state)
        self.assertIn(("energy", "Energy"), app.sections)
        app.section = "energy"
        app.refresh()
        rows = {row.key: row.value for row in app._rows}
        self.assertEqual(rows, {"power_profile": "balanced", "lid_mode": "suspend",
                                "idle_time": "15 min"})

        state_off = self.make_state(self.sample_status(active="", minutes=0))
        app = settings_ui_module.SettingsApp(screen=object(), state=state_off)
        app.section = "energy"
        app.refresh()
        rows = {row.key: row.value for row in app._rows}
        self.assertEqual(rows["power_profile"], "unavailable")
        self.assertEqual(rows["idle_time"], "off")

    def test_controller_profile_change_uses_angel_power(self):
        state = self.make_state()
        ui = FakeSettingsUI(choices=[2], confirms=[True])
        changed = controller_module.SettingsController(state, ui).edit_power_profile()
        self.assertTrue(changed)
        self.assertEqual(self.set_calls(), ["power profile performance"])
        self.assertEqual(ui.messages[-1][2], "ok")

    def test_controller_profile_unavailable_reports_error(self):
        state = self.make_state(self.sample_status(active="", available=False))
        ui = FakeSettingsUI()
        changed = controller_module.SettingsController(state, ui).edit_power_profile()
        self.assertFalse(changed)
        self.assertEqual(self.set_calls(), [])
        self.assertEqual(ui.messages[-1][2], "error")
        self.assertIn("power-profiles-daemon is not running", ui.messages[-1][1])

    def test_controller_lid_change_uses_root_angel_power(self):
        state = self.make_state()
        ui = FakeSettingsUI(choices=[0], confirms=[True])
        changed = controller_module.SettingsController(state, ui).edit_lid_mode()
        self.assertTrue(changed)
        self.assertEqual(self.set_calls(), ["power lid ignore"])

        ui = FakeSettingsUI(choices=[2], confirms=[False])
        changed = controller_module.SettingsController(state, ui).edit_lid_mode()
        self.assertFalse(changed)
        self.assertEqual(self.set_calls(), ["power lid ignore"])

    def test_controller_idle_time_validates_input(self):
        state = self.make_state()
        ui = FakeSettingsUI(prompts=["25"], confirms=[True])
        changed = controller_module.SettingsController(state, ui).edit_idle_time()
        self.assertTrue(changed)
        self.assertEqual(self.set_calls(), ["power idle 25"])

        ui = FakeSettingsUI(prompts=["off"], confirms=[True])
        changed = controller_module.SettingsController(state, ui).edit_idle_time()
        self.assertTrue(changed)
        self.assertEqual(self.set_calls(), ["power idle 25", "power idle off"])

        ui = FakeSettingsUI(prompts=["999"])
        changed = controller_module.SettingsController(state, ui).edit_idle_time()
        self.assertFalse(changed)
        self.assertEqual(ui.messages[-1][2], "error")
        self.assertIn("1-720", ui.messages[-1][1])
        self.assertEqual(self.set_calls(), ["power idle 25", "power idle off"])

    def test_state_rejects_invalid_values(self):
        state = self.make_state()
        with self.assertRaises(settings_module.SettingsError):
            state.apply_power_profile("turbo")
        with self.assertRaises(settings_module.SettingsError):
            state.apply_idle_minutes("721")
        with self.assertRaises(settings_module.SettingsError):
            state.apply_idle_minutes("-5")
        with self.assertRaises(settings_module.SettingsError):
            state.apply_system("power_lid", "explode")
        self.assertEqual(self.set_calls(), [])

    def test_state_valid_writes_go_through_cli(self):
        state = self.make_state()
        self.assertEqual(state.apply_power_profile("power-saver"), "power-saver")
        self.assertEqual(state.apply_idle_minutes("30"), "30")
        self.assertEqual(state.apply_idle_minutes("off"), "off")
        self.assertEqual(state.apply_system("power_lid", "hibernate"), "hibernate")
        self.assertEqual(self.set_calls(), [
            "power profile power-saver", "power idle 30", "power idle off", "power lid hibernate",
        ])


class BarPowerProfileTests(unittest.TestCase):
    class Runner:
        def __init__(self, responses):
            self.responses = responses

        def __call__(self, args, timeout=3.0):
            return self.responses.get(tuple(args), (0, "", ""))

    def test_profile_available_when_daemon_runs(self):
        runner = self.Runner({
            ("systemctl", "is-active", "power-profiles-daemon"): (0, "active\n", ""),
            ("powerprofilesctl", "list"): (
                0, "* balanced:\n  performance:\n  power-saver:\n", ""),
            ("powerprofilesctl", "get"): (0, "balanced\n", ""),
        })
        probe = bar_system.SystemProbe(runner=runner, have=lambda name: True)
        state = probe.probe_power_profile()
        self.assertTrue(state.available)
        self.assertEqual(state.active, "balanced")
        self.assertEqual(state.choices, ("power-saver", "balanced", "performance"))

    def test_profile_hidden_when_daemon_is_not_running(self):
        runner = self.Runner({
            ("systemctl", "is-active", "power-profiles-daemon"): (3, "inactive\n", ""),
            ("powerprofilesctl", "list"): (
                0, "* balanced:\n  performance:\n  power-saver:\n", ""),
            ("powerprofilesctl", "get"): (0, "balanced\n", ""),
        })
        probe = bar_system.SystemProbe(runner=runner, have=lambda name: True)
        state = probe.probe_power_profile()
        self.assertEqual(state, bar_model.PowerProfileState())
        self.assertFalse(state.available)

    def test_profile_unavailable_without_powerprofilesctl(self):
        probe = bar_system.SystemProbe(runner=self.Runner({}),
                                       have=lambda name: name != "powerprofilesctl")
        self.assertFalse(probe.probe_power_profile().available)

    def test_profile_mixin_hides_section_without_daemon(self):
        events = []

        class FakeBox:
            def __init__(self, *args, **kwargs):
                pass

            def set_no_show_all(self, value):
                pass

            def pack_start(self, *args):
                pass

            def show_all(self):
                events.append("show_all")

            def hide(self):
                events.append("hide")

        class FakeContext:
            def add_class(self, name):
                pass

            def remove_class(self, name):
                pass

        class FakeButton:
            def __init__(self, label=None):
                self.tips = []

            def set_relief(self, value):
                pass

            def set_sensitive(self, value):
                pass

            def set_tooltip_text(self, tip):
                self.tips.append(tip)

            def connect(self, *args):
                pass

            def get_style_context(self):
                return FakeContext()

        class FakeGtk:
            Orientation = type("O", (), {"VERTICAL": 1, "HORIZONTAL": 0})
            ReliefStyle = type("R", (), {"NONE": 0})
            Box = FakeBox
            Button = FakeButton

        import bar_power

        class Harness(bar_power.PowerProfilePanelMixin):
            def __init__(self):
                self.Gtk = FakeGtk
                self._init_power_profile()

            def _section_title(self, text):
                return FakeBox()

            def _css_class(self, widget, *names):
                return widget

            def _set_message(self, *args):
                pass

        harness = Harness()
        harness._build_power_profile_section(FakeBox())
        harness.power_profile = bar_model.PowerProfileState()
        harness._render_profile()
        self.assertEqual(events[-1], "hide")
        self.assertTrue(all("not running" in tip for button in harness.profile_buttons.values()
                            for tip in button.tips[-1:]))
        events.clear()
        harness.power_profile = bar_model.PowerProfileState(
            available=True, active="balanced",
            choices=("power-saver", "balanced", "performance"))
        harness._render_profile()
        self.assertEqual(events[-1], "show_all")
        self.assertTrue(any("Power profile: Balanced" in tip
                            for tip in harness.profile_buttons["balanced"].tips))


class CliDispatchTests(PowerTestCase):
    def test_angel_core_dispatches_power(self) -> None:
        result = subprocess.run(["bash", str(CORE), "power", "status"],
                                env=self.env(), capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Power status", result.stdout)

    def test_help_lists_power(self) -> None:
        result = subprocess.run(["bash", str(CORE), "help"],
                                env=self.env(), capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("angel power [status|profile|suspend|hibernate|lid|idle]", result.stdout)

    def test_invalid_subcommand_shows_usage(self) -> None:
        result = self.run_power("bogus")
        self.assertEqual(result.returncode, 1)
        self.assertIn("Unknown power command: bogus", result.stderr)
        self.assertIn("Usage: angel power <command>", result.stderr)


if __name__ == "__main__":
    unittest.main(verbosity=2)
