#!/usr/bin/env python3
"""Offline tests for multi-monitor and HiDPI handling.

All `hyprctl monitors -j` answers are faked: one monitor, two monitors
(extended / mirrored), unknown or empty output, scale 1 / 1.5 / 2.
Run with:
  PYTHONPATH=profile/airootfs/usr/share/angelos/monitors \
    python3 profile/airootfs/usr/share/angelos/monitors/tests/test_monitors.py -v
"""

from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
MONITORS_DIR = HERE.parent
ANGELOS_DIR = MONITORS_DIR.parent
AIROOTFS_DIR = ANGELOS_DIR.parents[2]
REPO_ROOT = ANGELOS_DIR.parents[4]
BAR_DIR = ANGELOS_DIR / "bar"
LAUNCHER_DIR = ANGELOS_DIR / "launcher"
sys.path.insert(0, str(MONITORS_DIR))
sys.path.insert(0, str(BAR_DIR))
sys.path.insert(0, str(LAUNCHER_DIR))

import monitor as mon  # noqa: E402

ONE_MONITOR = json.dumps([
    {"id": 0, "name": "eDP-1", "width": 1920, "height": 1080, "scale": 1.0,
     "x": 0, "y": 0, "focused": True, "disabled": False},
])

TWO_MONITORS = json.dumps([
    {"id": 0, "name": "eDP-1", "width": 1920, "height": 1080, "scale": 1.5,
     "x": 0, "y": 0, "focused": True, "disabled": False},
    {"id": 1, "name": "HDMI-A-1", "width": 2560, "height": 1440, "scale": 1.0,
     "x": 1280, "y": 0, "focused": False, "disabled": False},
])

TWO_MONITORS_SECOND_FOCUSED = json.dumps([
    {"id": 0, "name": "eDP-1", "width": 1920, "height": 1080, "scale": 1.5,
     "x": 0, "y": 0, "focused": False, "disabled": False},
    {"id": 1, "name": "HDMI-A-1", "width": 2560, "height": 1440, "scale": 2.0,
     "x": 1280, "y": 0, "focused": True, "disabled": False},
])

NO_FOCUS = json.dumps([
    {"id": 2, "name": "DP-1", "width": 2560, "height": 1440, "scale": 1.0,
     "x": 0, "y": 0, "focused": False},
    {"id": 1, "name": "DP-2", "width": 1920, "height": 1080, "scale": 1.0,
     "x": 2560, "y": 0, "focused": False},
])

SCALE_2 = json.dumps([
    {"id": 0, "name": "eDP-1", "width": 3840, "height": 2160, "scale": 2.0,
     "x": 0, "y": 0, "focused": True},
])

DISABLED = json.dumps([
    {"id": 0, "name": "eDP-1", "width": 1920, "height": 1080, "scale": 1.0,
     "x": 0, "y": 0, "focused": False, "disabled": True},
    {"id": 1, "name": "HDMI-A-1", "width": 1920, "height": 1080, "scale": 1.0,
     "x": 0, "y": 0, "focused": True, "disabled": False},
])


class FakeRunner:
    def __init__(self, payload="", rc=0, error=None):
        self.payload = payload
        self.rc = rc
        self.error = error
        self.calls: list[list[str]] = []

    def __call__(self, args, timeout=2.0):
        self.calls.append(list(args))
        if self.error is not None:
            raise self.error
        return self.rc, self.payload, ""


class ParseTests(unittest.TestCase):
    def test_one_monitor(self):
        monitors = mon.parse_monitors(ONE_MONITOR)
        self.assertEqual(len(monitors), 1)
        monitor = monitors[0]
        self.assertEqual(monitor.name, "eDP-1")
        self.assertEqual((monitor.width, monitor.height, monitor.scale), (1920, 1080, 1.0))
        self.assertTrue(monitor.focused)
        self.assertEqual((monitor.logical_width, monitor.logical_height), (1920.0, 1080.0))

    def test_two_monitors_logical_geometry(self):
        monitors = mon.parse_monitors(TWO_MONITORS)
        self.assertEqual([m.name for m in monitors], ["eDP-1", "HDMI-A-1"])
        self.assertEqual((monitors[0].logical_width, monitors[0].logical_height), (1280.0, 720.0))
        self.assertEqual(monitors[0].center(), (640, 360))
        self.assertEqual(monitors[1].center(), (2560, 720))

    def test_unknown_or_bad_output(self):
        for payload in ("", None, "not json", "{}", "[]", "[1, 2]", '[{"id": 0}]'):
            self.assertEqual(mon.parse_monitors(payload), [], payload)

    def test_missing_dimensions_fall_back(self):
        monitors = mon.parse_monitors('[{"name": "HDMI-A-1", "scale": null}]')
        self.assertEqual(len(monitors), 1)
        self.assertEqual((monitors[0].width, monitors[0].height), (1920, 1080))
        self.assertEqual(monitors[0].scale, 1.0)

    def test_clamp_scale(self):
        for bad in (None, 0, -2, "abc", float("nan")):
            self.assertEqual(mon.clamp_scale(bad), 1.0, bad)
        self.assertEqual(mon.clamp_scale(1), 1.0)
        self.assertEqual(mon.clamp_scale("1.5"), 1.5)
        self.assertEqual(mon.clamp_scale(2), 2.0)
        self.assertEqual(mon.clamp_scale(100), mon.MAX_SCALE)


class SelectionTests(unittest.TestCase):
    def test_primary_and_focused_one_monitor(self):
        monitors = mon.parse_monitors(ONE_MONITOR)
        self.assertEqual(mon.primary_monitor(monitors).name, "eDP-1")
        self.assertEqual(mon.focused_monitor(monitors).name, "eDP-1")

    def test_focused_monitor_two_monitors(self):
        monitors = mon.parse_monitors(TWO_MONITORS)
        self.assertEqual(mon.focused_monitor(monitors).name, "eDP-1")
        monitors = mon.parse_monitors(TWO_MONITORS_SECOND_FOCUSED)
        focused = mon.focused_monitor(monitors)
        self.assertEqual(focused.name, "HDMI-A-1")
        self.assertEqual(focused.scale, 2.0)
        self.assertEqual(mon.primary_monitor(monitors).name, "eDP-1")

    def test_no_focused_flag_falls_back_to_primary(self):
        monitors = mon.parse_monitors(NO_FOCUS)
        self.assertEqual(mon.primary_monitor(monitors).name, "DP-2")
        self.assertEqual(mon.focused_monitor(monitors).name, "DP-2")

    def test_no_monitors(self):
        self.assertIsNone(mon.primary_monitor([]))
        self.assertIsNone(mon.focused_monitor([]))
        self.assertEqual(mon.select_bar_monitors([], "all"), [])
        self.assertEqual(mon.select_bar_monitors([], "primary"), [])
        self.assertEqual(mon.select_bar_monitors([], "HDMI-A-1"), [])

    def test_disabled_monitor_is_ignored(self):
        monitors = mon.parse_monitors(DISABLED)
        self.assertEqual(mon.primary_monitor(monitors).name, "HDMI-A-1")
        self.assertEqual([m.name for m in mon.select_bar_monitors(monitors, "all")], ["HDMI-A-1"])

    def test_select_bar_primary_default(self):
        monitors = mon.parse_monitors(TWO_MONITORS_SECOND_FOCUSED)
        for setting in ("primary", "", None, "PRIMARY"):
            self.assertEqual([m.name for m in mon.select_bar_monitors(monitors, setting)], ["eDP-1"])

    def test_select_bar_all(self):
        monitors = mon.parse_monitors(TWO_MONITORS)
        self.assertEqual([m.name for m in mon.select_bar_monitors(monitors, "all")],
                         ["eDP-1", "HDMI-A-1"])
        self.assertEqual(len(mon.select_bar_monitors(monitors, "ALL")), 2)

    def test_select_bar_focused(self):
        monitors = mon.parse_monitors(TWO_MONITORS_SECOND_FOCUSED)
        self.assertEqual([m.name for m in mon.select_bar_monitors(monitors, "focused")],
                         ["HDMI-A-1"])

    def test_select_bar_by_name(self):
        monitors = mon.parse_monitors(TWO_MONITORS)
        self.assertEqual([m.name for m in mon.select_bar_monitors(monitors, "HDMI-A-1")],
                         ["HDMI-A-1"])
        self.assertEqual([m.name for m in mon.select_bar_monitors(monitors, "hdmi-a-1")],
                         ["HDMI-A-1"])

    def test_select_bar_unknown_name_falls_back_to_primary(self):
        monitors = mon.parse_monitors(TWO_MONITORS)
        self.assertEqual([m.name for m in mon.select_bar_monitors(monitors, "DP-9")], ["eDP-1"])


class MetricsTests(unittest.TestCase):
    def test_scale_one_matches_base_constants(self):
        m = mon.bar_metrics(1.0)
        self.assertEqual((m.bar_height, m.margin, m.exclusive_zone), (30, 6, 42))
        self.assertEqual((m.font_size, m.small_font), (13, 11))

    def test_scale_follows_real_factor(self):
        m15 = mon.bar_metrics(1.5)
        self.assertEqual((m15.bar_height, m15.margin, m15.exclusive_zone), (45, 9, 63))
        self.assertEqual((m15.font_size, m15.small_font), (20, 17))
        m2 = mon.bar_metrics(2.0)
        self.assertEqual((m2.bar_height, m2.margin, m2.exclusive_zone), (60, 12, 84))
        self.assertEqual((m2.font_size, m2.small_font), (26, 22))

    def test_invalid_scale_uses_base(self):
        for bad in (0, -1, None, "bad"):
            m = mon.bar_metrics(bad)
            self.assertEqual((m.scale, m.bar_height), (1.0, 30))

    def test_metrics_from_parsed_monitor(self):
        monitor = mon.parse_monitors(SCALE_2)[0]
        m = mon.bar_metrics(monitor.scale)
        self.assertEqual(m.bar_height, 60)

    def test_bar_theme_css_uses_scale(self):
        import bar_theme

        palette = bar_theme.resolve_theme(mode="color", theme_name="preset",
                                          themes_dir="/nonexistent")
        css1 = bar_theme.gtk_css(palette)
        self.assertIn("border-radius: 22px;", css1)
        self.assertIn("font-size: 13px;", css1)
        self.assertIn("rgba(16,19,26,0.600)", css1)
        css2 = bar_theme.gtk_css(palette, scale=2.0)
        self.assertIn("font-size: 26px;", css2)
        self.assertIn("border-radius: 44px;", css2)
        self.assertNotIn("font-size: 13px;", css2)

    def test_launcher_theme_css_uses_scale(self):
        import launcher_theme

        palette = launcher_theme.resolve_theme(mode="color", theme_name="preset",
                                               themes_dir="/nonexistent")
        css1 = launcher_theme.gtk_css(palette)
        self.assertIn("border-radius: 22px;", css1)
        self.assertIn("font-size: 13px;", css1)
        self.assertIn("rgba(16,19,26,0.600)", css1)
        css15 = launcher_theme.gtk_css(palette, scale=1.5)
        self.assertIn("font-size: 20px;", css15)
        self.assertIn("border-radius: 33px;", css15)

    def test_bar_monitor_setting(self):
        import bar_theme

        self.assertEqual(bar_theme.bar_monitor_setting(env={}, settings={}), "primary")
        self.assertEqual(bar_theme.bar_monitor_setting(env={}, settings={"BAR_MONITOR": "all"}), "all")
        self.assertEqual(bar_theme.bar_monitor_setting(env={"ANGELOS_BAR_MONITOR": "focused"},
                                                       settings={"BAR_MONITOR": "all"}), "focused")


class HyprctlProbeTests(unittest.TestCase):
    def test_query_one_and_two_monitors(self):
        runner = FakeRunner(ONE_MONITOR)
        monitors = mon.query_hyprctl_monitors(runner)
        self.assertEqual([m.name for m in monitors], ["eDP-1"])
        self.assertEqual(runner.calls, [["hyprctl", "-j", "monitors"]])
        runner = FakeRunner(TWO_MONITORS)
        self.assertEqual(len(mon.query_hyprctl_monitors(runner)), 2)

    def test_query_unknown_output_or_failure(self):
        for runner in (FakeRunner("", rc=1), FakeRunner("garbage"), FakeRunner("[]"),
                       FakeRunner("", error=OSError("boom"))):
            self.assertEqual(mon.query_hyprctl_monitors(runner), [])

    def test_bar_system_monitors_probe(self):
        import bar_system

        runner = FakeRunner(TWO_MONITORS)
        probe = bar_system.SystemProbe(runner=runner, have=lambda name: name == "hyprctl")
        monitors = probe.monitors()
        self.assertEqual([m.name for m in monitors], ["eDP-1", "HDMI-A-1"])
        self.assertEqual(mon.focused_monitor(monitors).name, "eDP-1")

        missing = bar_system.SystemProbe(runner=FakeRunner(TWO_MONITORS), have=lambda name: False)
        self.assertEqual(missing.monitors(), [])
        bad = bar_system.SystemProbe(runner=FakeRunner("nope"), have=lambda name: True)
        self.assertEqual(bad.monitors(), [])

    def test_focused_monitor_via_fake_hyprctl(self):
        runner = FakeRunner(TWO_MONITORS_SECOND_FOCUSED)
        focused = mon.focused_monitor(mon.query_hyprctl_monitors(runner))
        self.assertEqual(focused.name, "HDMI-A-1")
        self.assertEqual(mon.bar_metrics(focused.scale).bar_height, 60)


class LayoutCommandTests(unittest.TestCase):
    def test_single_or_no_monitor_does_nothing(self):
        self.assertEqual(mon.monitor_apply_commands([], "extended"), [])
        self.assertEqual(mon.monitor_apply_commands(mon.parse_monitors(ONE_MONITOR), "extended"), [])
        self.assertEqual(mon.monitor_apply_commands(mon.parse_monitors(ONE_MONITOR), "mirror"), [])

    def test_extended_uses_auto_right_on_secondary(self):
        commands = mon.monitor_apply_commands(mon.parse_monitors(TWO_MONITORS), "extended")
        self.assertEqual(len(commands), 1)
        self.assertEqual(commands[0][:2], ["hyprctl", "eval"])
        lua = commands[0][2]
        self.assertIn('output = "HDMI-A-1"', lua)
        self.assertIn('position = "auto-right"', lua)
        self.assertIn("scale = 1", lua)
        self.assertNotIn("mirror", lua)

    def test_mirror_targets_primary(self):
        commands = mon.monitor_apply_commands(mon.parse_monitors(TWO_MONITORS), "mirror")
        self.assertEqual(len(commands), 1)
        lua = commands[0][2]
        self.assertIn("hl.monitor(", lua)
        self.assertIn('output = "HDMI-A-1"', lua)
        self.assertIn('mirror = "eDP-1"', lua)
        self.assertIn('position = "auto"', lua)

    def test_scale_formatting(self):
        monitors = [
            mon.Monitor(name="eDP-1", id=0, scale=1.5, focused=True),
            mon.Monitor(name="HDMI-A-1", id=1, scale=1.5, x=1280),
        ]
        lua = mon.monitor_apply_commands(monitors, "extended")[0][2]
        self.assertIn("scale = 1.5", lua)

    def test_apply_layout_runs_commands_and_counts_success(self):
        runner = FakeRunner("", rc=0)
        applied = mon.apply_layout(mon.parse_monitors(TWO_MONITORS), "extended", runner)
        self.assertEqual(applied, 1)
        self.assertEqual(runner.calls[0][:2], ["hyprctl", "eval"])
        failing = FakeRunner("", rc=1)
        self.assertEqual(mon.apply_layout(mon.parse_monitors(TWO_MONITORS), "mirror", failing), 0)


class FakeGeometry:
    x = 1280
    y = 0
    width = 2560
    height = 1440


class FakeGdkMonitor:
    def get_geometry(self):
        return FakeGeometry()


class FakeDisplay:
    instance = None

    def __init__(self):
        self.points: list[tuple[int, int]] = []
        FakeDisplay.instance = self

    @classmethod
    def get_default(cls):
        return cls.instance

    def get_monitor_at_point(self, x, y):
        self.points.append((x, y))
        return FakeGdkMonitor()


class FakeGdk:
    Display = FakeDisplay


class FakeWindow:
    def __init__(self):
        self.position = None

    def move(self, x, y):
        self.position = (x, y)


class GdkMappingTests(unittest.TestCase):
    def setUp(self):
        self.display = FakeDisplay()

    def test_monitor_maps_by_logical_center(self):
        monitor = mon.parse_monitors(TWO_MONITORS)[1]
        result = mon.gdk_monitor_for_display(FakeGdk, monitor)
        self.assertIsInstance(result, FakeGdkMonitor)
        self.assertEqual(self.display.points, [(2560, 720)])
        monitor = mon.parse_monitors(SCALE_2)[0]
        mon.gdk_monitor_for_display(FakeGdk, monitor)
        self.assertEqual(self.display.points[-1], (960, 540))

    def test_missing_monitor_or_gdk(self):
        self.assertIsNone(mon.gdk_monitor_for_display(None, mon.parse_monitors(ONE_MONITOR)[0]))
        self.assertIsNone(mon.gdk_monitor_for_display(FakeGdk, None))

    def test_window_is_centered_on_focused_monitor(self):
        window = FakeWindow()
        monitor = mon.parse_monitors(TWO_MONITORS_SECOND_FOCUSED)[1]
        ok = mon.move_window_to_monitor(window, FakeGdk, monitor, (1280, 720))
        self.assertTrue(ok)
        self.assertEqual(window.position, (1280 + (2560 - 1280) // 2, (1440 - 720) // 2))

    def test_window_falls_back_without_gdk_monitor(self):
        class EmptyDisplay(FakeDisplay):
            def get_monitor_at_point(self, x, y):
                return None

        class EmptyGdk:
            Display = EmptyDisplay

        EmptyDisplay()
        window = FakeWindow()
        ok = mon.move_window_to_monitor(window, EmptyGdk, mon.parse_monitors(ONE_MONITOR)[0], (100, 100))
        self.assertFalse(ok)
        self.assertIsNone(window.position)


class ConfigAndWiringTests(unittest.TestCase):
    def test_hyprland_monitor_defaults(self):
        text = (AIROOTFS_DIR / "etc/skel/.config/hypr/hyprland.lua").read_text(encoding="utf-8")
        self.assertIn("hl.monitor({", text)
        self.assertIn('output   = ""', text)
        self.assertIn('position = "auto-right"', text)
        self.assertIn('scale    = "auto"', text)
        self.assertIn("MONITOR_LAYOUT=mirror", text)

    def test_autostart_runs_angel_monitors_and_bar(self):
        text = (AIROOTFS_DIR / "etc/skel/.config/hypr/conf/autostart.lua").read_text(encoding="utf-8")
        self.assertIn('hl.exec_cmd("angel-monitors apply")', text)
        self.assertIn('hl.exec_cmd("angel-bar")', text)

    def test_window_rules_center_on_focused_monitor(self):
        text = (AIROOTFS_DIR / "etc/skel/.config/hypr/conf/rules.lua").read_text(encoding="utf-8")
        for block in ("angelos-dashboard", "angelos-angel-vlc-glass", "angelos-angelvd-glass"):
            start = text.index(block)
            end = text.find("})", start)
            section = text[start:end]
            self.assertRegex(section, r"center\s*=\s*true", block)
            self.assertRegex(section, r"monitor_w|%", block)
        self.assertNotRegex(text, r"monitor\s*=\s*\"(DP|HDMI|eDP)")

    def test_layer_rules_cover_bar_and_launcher(self):
        text = (AIROOTFS_DIR / "etc/skel/.config/hypr/conf/rules.lua").read_text(encoding="utf-8")
        self.assertIn("angelos-bar|angelos-control|angelos-calendar", text)
        self.assertIn("angelos-launcher", text)

    def test_settings_defaults(self):
        text = (AIROOTFS_DIR / "etc/skel/.config/angelos/settings.conf").read_text(encoding="utf-8")
        self.assertIn("BAR_MONITOR=primary", text)
        self.assertIn("MONITOR_LAYOUT=extended", text)

    def test_profiledef_marks_angel_monitors_executable(self):
        text = (REPO_ROOT / "profile/profiledef.sh").read_text(encoding="utf-8")
        self.assertIn('["/usr/local/bin/angel-monitors"]="0:0:755"', text)
        self.assertTrue((AIROOTFS_DIR / "usr/local/bin/angel-monitors").is_file())

    def test_wiring_in_ui_sources(self):
        bar_ui = (BAR_DIR / "bar_ui.py").read_text(encoding="utf-8")
        bar_core = (BAR_DIR / "bar_ui_core.py").read_text(encoding="utf-8")
        ui_sources = bar_ui + bar_core
        self.assertIn("set_monitor", ui_sources)
        self.assertIn("select_bar_monitors", ui_sources)
        self.assertIn("BAR_MONITOR", (BAR_DIR / "bar_theme.py").read_text(encoding="utf-8"))
        launcher_ui = (LAUNCHER_DIR / "launcher_ui.py").read_text(encoding="utf-8")
        self.assertIn("set_monitor", launcher_ui)
        self.assertIn("focused_monitor", launcher_ui)
        for app in ("angelvd", "angelvlc"):
            source = (ANGELOS_DIR / app / "gtk_ui.py").read_text(encoding="utf-8")
            self.assertIn("focused_monitor", source, app)
            self.assertIn("place_on_monitor", source, app)


class WrapperCliTests(unittest.TestCase):
    WRAPPER = AIROOTFS_DIR / "usr/local/bin/angel-monitors"

    def _run(self, fixture: str, layout: str = "extended"):
        with tempfile.TemporaryDirectory() as tmp:
            tmpdir = Path(tmp)
            bin_dir = tmpdir / "bin"
            bin_dir.mkdir()
            log = tmpdir / "hyprctl.log"
            fixture_file = tmpdir / "fixture.json"
            fixture_file.write_text(fixture, encoding="utf-8")
            fake = bin_dir / "hyprctl"
            fake.write_text(
                "#!/bin/sh\n"
                "printf '%s\\n' \"$*\" >> \"$HYPRCTL_LOG\"\n"
                "case \"$*\" in\n"
                "  '-j monitors') cat \"$HYPRCTL_FIXTURE\" ;;\n"
                "  eval*) exit 0 ;;\n"
                "  *) exit 1 ;;\n"
                "esac\n",
                encoding="utf-8",
            )
            fake.chmod(fake.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
            home = tmpdir / "home"
            (home / ".config/angelos").mkdir(parents=True)
            (home / ".config/angelos/settings.conf").write_text(
                f"BAR=on\nMONITOR_LAYOUT={layout}\n", encoding="utf-8")
            env = dict(os.environ)
            env.update({
                "PATH": f"{bin_dir}:{env.get('PATH', '/usr/bin:/bin')}",
                "HOME": str(home),
                "HYPRCTL_LOG": str(log),
                "HYPRCTL_FIXTURE": str(fixture_file),
            })
            proc = subprocess.run([sys.executable, str(self.WRAPPER), "apply"],
                                  capture_output=True, text=True, env=env, timeout=30)
            calls = log.read_text(encoding="utf-8").splitlines() if log.exists() else []
            return proc, calls

    def test_two_monitors_extended(self):
        proc, calls = self._run(TWO_MONITORS, "extended")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0], "-j monitors")
        self.assertIn("eval hl.monitor(", calls[1])
        self.assertIn('position = "auto-right"', calls[1])
        self.assertIn('output = "HDMI-A-1"', calls[1])

    def test_two_monitors_mirror(self):
        proc, calls = self._run(TWO_MONITORS, "mirror")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(len(calls), 2)
        self.assertIn('mirror = "eDP-1"', calls[1])

    def test_single_monitor_and_no_monitor_do_not_fail(self):
        proc, calls = self._run(ONE_MONITOR, "extended")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(calls, ["-j monitors"])
        proc, calls = self._run("[]", "mirror")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(calls, ["-j monitors"])
        self.assertIn("no monitors", proc.stdout)
        proc, calls = self._run("garbage", "extended")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(calls, ["-j monitors"])


if __name__ == "__main__":
    unittest.main()
