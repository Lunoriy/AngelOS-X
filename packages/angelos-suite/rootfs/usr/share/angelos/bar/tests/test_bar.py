#!/usr/bin/env python3
"""Unit and self tests for the AngelOS! bar (pure logic plus stubbed system).

Run:  PYTHONPATH=profile/airootfs/usr/share/angelos/bar \
        python3 profile/airootfs/usr/share/angelos/bar/tests/test_bar.py
or:   angel-bar --selftest
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

BAR_DIR = Path(__file__).resolve().parent.parent
if str(BAR_DIR) not in sys.path:
    sys.path.insert(0, str(BAR_DIR))

import bar_audio  # noqa: E402
import bar_model as model  # noqa: E402
import bar_system  # noqa: E402
import bar_theme  # noqa: E402
from bar_model import (  # noqa: E402
    BatteryState, BluetoothState, BrightnessState, MenuState, NetworkState,
    NotificationCenter, StatusState, VolumeState,
)


class ClockTests(unittest.TestCase):
    def test_format_clock(self):
        moment = datetime(2026, 12, 19, 9, 5, 7)
        self.assertEqual(model.format_clock(moment), "09:05")
        self.assertEqual(model.format_clock(moment, seconds=True), "09:05:07")

    def test_format_date(self):
        moment = datetime(2026, 12, 19, 9, 5)
        self.assertEqual(model.format_date(moment), "Sat, 19 Dec")
        self.assertEqual(model.format_long_date(moment), "Saturday, 19 December 2026")

    def test_format_time_ago(self):
        now = 10000.0
        self.assertEqual(model.format_time_ago(now - 10, now), "now")
        self.assertEqual(model.format_time_ago(now - 120, now), "2m")
        self.assertEqual(model.format_time_ago(now - 7200, now), "2h")
        self.assertEqual(model.format_time_ago(now - 172800, now), "2d")
        self.assertEqual(model.format_time_ago(now + 50, now), "now")


class CalendarTests(unittest.TestCase):
    def test_month_grid_december_2026(self):
        grid = model.month_grid(2026, 12)
        self.assertEqual(grid[0], [0, 1, 2, 3, 4, 5, 6])
        days = [day for week in grid for day in week if day]
        self.assertEqual(days, list(range(1, 32)))
        for week in grid:
            self.assertEqual(len(week), 7)
        self.assertEqual(grid[-1], [28, 29, 30, 31, 0, 0, 0])

    def test_month_grid_february_2026_starts_on_sunday(self):
        grid = model.month_grid(2026, 2)
        self.assertEqual(grid[0], [0, 0, 0, 0, 0, 0, 1])
        self.assertEqual(len([d for week in grid for d in week if d]), 28)
        self.assertEqual(len(grid[-1]), 7)

    def test_month_title_and_shift(self):
        self.assertEqual(model.month_title(2026, 12), "December 2026")
        self.assertEqual(model.shift_month(2026, 12, 1), (2027, 1))
        self.assertEqual(model.shift_month(2026, 1, -1), (2025, 12))
        self.assertEqual(model.shift_month(2026, 12, -11), (2026, 1))


class ParserTests(unittest.TestCase):
    def test_nmcli_wifi_connected(self):
        text = "wlan0:wifi:connected:HomeNet\neth0:ethernet:disconnected:\n"
        state = model.parse_nmcli_devices(text)
        self.assertEqual(state, NetworkState("wifi", True, "HomeNet", True))

    def test_nmcli_ethernet_connected(self):
        text = "wlan0:wifi:disconnected:\neth0:ethernet:connected:Wired\n"
        state = model.parse_nmcli_devices(text)
        self.assertEqual(state.kind, "lan")
        self.assertTrue(state.connected)
        self.assertEqual(state.name, "Wired")

    def test_nmcli_wifi_disconnected(self):
        state = model.parse_nmcli_devices("wlan0:wifi:disconnected:\n")
        self.assertEqual(state, NetworkState("wifi", False, "", True))

    def test_nmcli_empty(self):
        self.assertEqual(model.parse_nmcli_devices(""), NetworkState("none", False, "", False))

    def test_radio_state(self):
        self.assertTrue(model.parse_radio_state("enabled\n"))
        self.assertFalse(model.parse_radio_state("disabled\n"))

    def test_wpctl_volume(self):
        self.assertEqual(model.parse_wpctl_volume("Volume: 0.42\n"), (42, False))
        self.assertEqual(model.parse_wpctl_volume("Volume: 0.10 [MUTED]\n"), (10, True))
        self.assertEqual(model.parse_wpctl_volume("garbage"), (None, False))

    def test_bluetooth(self):
        self.assertTrue(model.parse_bluetooth_show("Controller 00:11\n\tPowered: yes\n"))
        self.assertFalse(model.parse_bluetooth_show("\tPowered: no\n"))
        connected = "Device AA:BB:CC:DD:EE:FF Studio Headphones\nDevice 11:22 X\n"
        self.assertEqual(model.parse_bluetooth_connected(connected), "Studio Headphones")
        self.assertEqual(model.parse_bluetooth_connected(""), "")

    def test_bluetooth_profile_labels(self):
        self.assertEqual(model.bt_profile_label("a2dp-sink"), "A2DP")
        self.assertEqual(model.bt_profile_label("a2dp_sink"), "A2DP")
        self.assertEqual(model.bt_profile_label("headset-head-unit"), "HSP/HFP")
        self.assertEqual(model.bt_profile_label("off"), "Off")
        self.assertEqual(model.bt_profile_label(""), "")

    def test_battery(self):
        self.assertEqual(model.parse_battery("78\n", "Charging\n"), BatteryState(78, True))
        self.assertEqual(model.parse_battery("55\n", "Discharging\n"), BatteryState(55, False))
        self.assertFalse(model.parse_battery("", "").present)

    def test_brightness(self):
        self.assertEqual(model.parse_brightnessctl("intel_backlight,backlight,500,1000,50%\n"), 50)
        self.assertIsNone(model.parse_brightnessctl(""))

    def test_proc_parsers(self):
        self.assertEqual(model.parse_loadavg("0.52 0.48 0.40 1/500 1234"), (0.52, 0.48, 0.40))
        mem = "MemTotal: 8000000 kB\nMemFree: 1000000 kB\nMemAvailable: 2000000 kB\n"
        used, total, pct = model.parse_meminfo(mem)
        self.assertEqual((used, total, pct), (6000000, 8000000, 75))
        self.assertEqual(model.parse_uptime("3661.20 3000.00"), 3661.20)
        self.assertEqual(model.format_uptime(0), "0m")
        self.assertEqual(model.format_uptime(90), "1m")
        self.assertEqual(model.format_uptime(3660), "1h 1m")
        self.assertEqual(model.format_uptime(90000), "1d 1h")

    def test_hypr_workspaces(self):
        workspaces = json.dumps([{"id": 3}, {"id": 1}, {"id": -99}])
        active = json.dumps({"id": 3})
        self.assertEqual(model.parse_hypr_workspaces(workspaces, active), ([1, 3], 3))
        self.assertEqual(model.parse_hypr_workspaces("", ""), ([1, 2, 3, 4, 5], 0))
        self.assertEqual(model.parse_hypr_workspaces("not json", "{}"), ([1, 2, 3, 4, 5], 0))


class StatusAssemblyTests(unittest.TestCase):
    def _full_state(self):
        return StatusState(
            network=NetworkState("wifi", True, "HomeNet", True),
            bluetooth=BluetoothState(True, "Headphones"),
            volume=VolumeState(42, False),
            battery=BatteryState(78, False),
            brightness=BrightnessState(60),
        )

    def test_items_order_and_content(self):
        items = model.status_items(self._full_state())
        self.assertEqual([item.id for item in items], ["network", "bluetooth", "volume", "battery"])
        by_id = {item.id: item for item in items}
        self.assertEqual(by_id["network"].icon, model.ICONS["wifi"])
        self.assertEqual(by_id["network"].text, "HomeNet")
        self.assertEqual(by_id["bluetooth"].text, "Headphones")
        self.assertEqual(by_id["volume"].text, "42%")
        self.assertEqual(by_id["battery"].icon, model.ICONS["battery-three"])
        self.assertEqual(by_id["battery"].text, "78%")

    def test_battery_omitted_when_absent(self):
        state = self._full_state()
        state = StatusState(state.network, state.bluetooth, state.volume, BatteryState(), state.brightness)
        ids = [item.id for item in model.status_items(state)]
        self.assertNotIn("battery", ids)

    def test_offline_and_muted_states(self):
        state = StatusState(NetworkState("wifi", False, "", True), BluetoothState(False, ""),
                            VolumeState(30, True), BatteryState(8, False))
        items = {item.id: item for item in model.status_items(state)}
        self.assertEqual(items["network"].level, "off")
        self.assertEqual(items["bluetooth"].level, "off")
        self.assertEqual(items["volume"].icon, model.ICONS["volume-mute"])
        self.assertEqual(items["volume"].level, "off")
        self.assertEqual(items["battery"].level, "critical")
        self.assertEqual(items["battery"].icon, model.ICONS["battery-empty"])

    def test_charging_battery_icon_and_low_warning(self):
        state = StatusState(battery=BatteryState(18, True), volume=VolumeState(None, False))
        items = {item.id: item for item in model.status_items(state)}
        self.assertEqual(items["battery"].icon, model.ICONS["bolt"])
        self.assertEqual(items["battery"].level, "normal")
        self.assertEqual(items["volume"].icon, model.ICONS["volume-mute"])
        state2 = StatusState(battery=BatteryState(18, False))
        self.assertEqual({i.id: i for i in model.status_items(state2)}["battery"].level, "alert")

    def test_bluetooth_profile_and_volume_in_status(self):
        state = StatusState(bluetooth=BluetoothState(True, "Headphones", "a2dp-sink", 60, False))
        items = {item.id: item for item in model.status_items(state)}
        self.assertEqual(items["bluetooth"].text, "Headphones · A2DP · 60%")
        self.assertIn("A2DP", items["bluetooth"].tooltip)
        self.assertIn("60%", items["bluetooth"].tooltip)
        muted = StatusState(bluetooth=BluetoothState(True, "Headphones",
                                                     "headset-head-unit", 0, True))
        self.assertEqual({i.id: i for i in model.status_items(muted)}["bluetooth"].text,
                         "Headphones · HSP/HFP · Muted")

    def test_status_summary(self):
        summary = model.status_summary(self._full_state())
        self.assertIn("network=HomeNet", summary)
        self.assertIn("volume=42%", summary)
        self.assertIn("battery=78%", summary)
        self.assertIn("brightness=60%", summary)


class PaletteTests(unittest.TestCase):
    def _themes_dir(self, tmp: str) -> Path:
        root = Path(tmp) / "themes"
        for name, accent, bg in (("preset", "#f0f0f0", "#000000"),
                                 ("dark-angel", "#b98cff", "#0b0b12")):
            folder = root / name
            folder.mkdir(parents=True)
            (folder / "theme.conf").write_text(
                f'THEME_NAME="{name}"\nACCENT="{accent}"\nACCENT2="#6fe3ff"\n'
                f'BG="{bg}"\nFG="#e6e6f0"\nDIM="#6b6b85"\nOK="#7ee787"\n'
                f'WARN="#ffcc66"\nERR="#ff6b81"\n', encoding="utf-8")
        return root

    def test_color_mode_preset_uses_dawn(self):
        with tempfile.TemporaryDirectory() as tmp:
            themes = self._themes_dir(tmp)
            palette = bar_theme.resolve_theme(mode="color", theme_name="preset", themes_dir=themes)
            self.assertEqual(palette.mode, "color")
            self.assertEqual(palette.accent, bar_theme.DAWN["sky"])
            self.assertEqual(palette.bg, bar_theme.DAWN["bg"])

    def test_color_mode_follows_theme(self):
        with tempfile.TemporaryDirectory() as tmp:
            themes = self._themes_dir(tmp)
            palette = bar_theme.resolve_theme(mode="color", theme_name="dark-angel", themes_dir=themes)
            self.assertEqual(palette.accent, "#b98cff")
            self.assertEqual(palette.bg, "#0b0b12")

    def test_mono_mode_is_black_gray_white(self):
        with tempfile.TemporaryDirectory() as tmp:
            themes = self._themes_dir(tmp)
            palette = bar_theme.resolve_theme(mode="mono", theme_name="dark-angel", themes_dir=themes)
            self.assertEqual(palette.mode, "mono")
            self.assertEqual(palette.bg, bar_theme.MONO["bg"])
            self.assertEqual(palette.fg, bar_theme.MONO["fg"])
            self.assertEqual(palette.accent, bar_theme.MONO["sky"])
            self.assertEqual(palette.dim, bar_theme.MONO["dim"])

    def test_settings_and_env_resolution(self):
        self.assertEqual(bar_theme.resolve_theme(settings={"COLOR_MODE": "mono"}).mode, "mono")
        self.assertEqual(bar_theme.resolve_theme(settings={"COLOR_MODE": "bw"}).mode, "mono")
        self.assertEqual(
            bar_theme.resolve_theme(env={"ANGELOS_COLOR_MODE": "mono"},
                                    settings={"COLOR_MODE": "color"}).mode, "mono")
        self.assertEqual(bar_theme.resolve_theme(env={}, settings={}).mode, "color")

    def test_css_has_glass_and_rounding(self):
        palette = bar_theme.resolve_theme(settings={"COLOR_MODE": "color", "THEME": "preset"})
        css = bar_theme.gtk_css(palette)
        self.assertIn("border-radius: 999px", css)
        self.assertIn("border-radius: 22px", css)
        self.assertIn("rgba(16,19,26,0.920)", css)
        self.assertIn("rgba(", css)
        self.assertIn(bar_theme.FONT_STACK, css)
        bg_r, bg_g, bg_b = palette.rgb(palette.bg)
        self.assertIn(f"rgba({bg_r},{bg_g},{bg_b},0.600)", css)
        mono_css = bar_theme.gtk_css(bar_theme.resolve_theme(settings={"COLOR_MODE": "mono"}))
        self.assertIn("rgba(0,0,0,0.600)", mono_css)

    def test_bar_enabled(self):
        self.assertTrue(bar_theme.bar_enabled(env={}, settings={}))
        self.assertTrue(bar_theme.bar_enabled(env={}, settings={"BAR": "on"}))
        self.assertFalse(bar_theme.bar_enabled(env={}, settings={"BAR": "off"}))
        self.assertFalse(bar_theme.bar_enabled(env={"ANGELOS_BAR": "off"}, settings={"BAR": "on"}))

    def test_set_color_mode_writes_setting(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = {"XDG_CONFIG_HOME": tmp, "HOME": tmp}
            conf = Path(tmp) / "angelos" / "settings.conf"
            conf.parent.mkdir(parents=True)
            conf.write_text("# user\nTHEME=preset\nCOLOR_MODE=color\n", encoding="utf-8")
            self.assertTrue(bar_system.set_color_mode("mono", env))
            self.assertEqual(bar_theme.read_kv(conf)["COLOR_MODE"], "mono")
            self.assertEqual(bar_theme.read_kv(conf)["THEME"], "preset")
            self.assertTrue(bar_system.set_color_mode("dawn", env))
            self.assertEqual(bar_theme.read_kv(conf)["COLOR_MODE"], "color")


class NotificationTests(unittest.TestCase):
    def test_notify_replace_close(self):
        center = NotificationCenter()
        first = center.notify("App", "Hello", "Body", timestamp=10.0)
        second = center.notify("App", "Again", "Body", timestamp=11.0)
        self.assertEqual((first, second), (1, 2))
        self.assertEqual(center.count(), 2)
        self.assertEqual(center.items()[0].summary, "Again")  # newest first
        replaced = center.notify("App", "Replaced", replaces_id=first, timestamp=12.0)
        self.assertEqual(replaced, first)
        self.assertEqual(center.count(), 2)
        self.assertEqual([n.summary for n in center.items()], ["Replaced", "Again"])
        self.assertTrue(center.close(first))
        self.assertFalse(center.close(first))
        center.clear()
        self.assertEqual(center.count(), 0)

    def test_limit_and_urgency(self):
        center = NotificationCenter(limit=3)
        for index in range(5):
            center.notify("App", f"s{index}", urgency=index)
        items = center.items()
        self.assertEqual(len(items), 3)
        self.assertEqual(items[0].summary, "s4")
        self.assertEqual(items[0].urgency, 2)  # clamped to 2
        self.assertEqual(items[2].summary, "s2")

    def test_unknown_replace_id_becomes_new(self):
        center = NotificationCenter()
        nid = center.notify("App", "Hello", replaces_id=99)
        self.assertEqual(nid, 1)
        self.assertEqual(center.count(), 1)


class MenuStateTests(unittest.TestCase):
    def test_toggle_and_escape(self):
        menu = MenuState()
        self.assertIsNone(menu.open)
        self.assertEqual(menu.toggle("control"), "control")
        self.assertTrue(menu.is_open("control"))
        self.assertEqual(menu.toggle("control"), None)
        self.assertEqual(menu.toggle("calendar"), "calendar")
        self.assertEqual(menu.toggle("control"), "control")  # switching closes other
        self.assertFalse(menu.is_open("calendar"))
        self.assertTrue(menu.escape())
        self.assertIsNone(menu.open)
        self.assertFalse(menu.escape())

    def test_show_and_close(self):
        menu = MenuState()
        menu.show("control")
        self.assertTrue(menu.is_open("control"))
        menu.close()
        self.assertFalse(menu.is_open("control"))


class CommandTests(unittest.TestCase):
    def test_command_builders(self):
        self.assertEqual(model.command_wifi(True), ["nmcli", "radio", "wifi", "on"])
        self.assertEqual(model.command_wifi(False), ["nmcli", "radio", "wifi", "off"])
        self.assertEqual(model.command_bluetooth(True), ["bluetoothctl", "power", "on"])
        self.assertEqual(model.command_volume(150), ["wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", "100%"])
        self.assertEqual(model.command_mute_toggle(), ["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "toggle"])
        self.assertEqual(model.command_brightness(0), ["brightnessctl", "set", "1%"])
        self.assertEqual(model.command_power("lock"), ["loginctl", "lock-session"])
        self.assertEqual(model.command_power("logout"), ["hyprctl", "dispatch", "exit"])
        self.assertEqual(model.command_power("suspend"), ["systemctl", "suspend"])
        self.assertEqual(model.command_power("reboot"), ["systemctl", "reboot"])
        self.assertEqual(model.command_power("shutdown"), ["systemctl", "poweroff"])
        self.assertEqual(model.command_power("unknown"), [])
        self.assertEqual(model.command_power_profile("performance"),
                         ["powerprofilesctl", "set", "performance"])
        self.assertEqual(model.command_power_profile("turbo"), [])
        self.assertEqual(model.command_open_tui("settings")[:6],
                         ["kitty", "--class", "angel-portal", "--title", "AngelOS! Settings", "-e"])
        self.assertEqual(model.command_open_tui("net")[-2:], ["angel", "net"])
        self.assertEqual(model.command_workspace(3), ["hyprctl", "dispatch", "workspace", "3"])

    def test_action_lists_are_english(self):
        self.assertEqual([a[0] for a in model.POWER_ACTIONS],
                         ["lock", "logout", "suspend", "reboot", "shutdown"])
        labels = [a[1] for a in model.POWER_ACTIONS] + [a[1] for a in model.TUI_ACTIONS]
        self.assertIn("Lock", labels)
        self.assertIn("Log out", labels)
        self.assertIn("Suspend", labels)
        self.assertIn("Restart", labels)
        self.assertIn("Power off", labels)
        self.assertIn("Settings", labels)


class PowerControlModelTests(unittest.TestCase):
    def test_battery_time_discharging_and_charging(self):
        self.assertEqual(model.battery_time_minutes("Discharging", "25000000", "50000000", "10000000"), 150)
        self.assertEqual(model.battery_time_minutes("Charging", "25000000", "50000000", "10000000"), 150)
        self.assertEqual(model.battery_time_minutes("Full", "50000000", "50000000"), 0)
        # charge_now/current_now fallback when energy files are missing
        self.assertEqual(model.battery_time_minutes("Discharging", "", "", "", "2000000", "4000000", "1000000"), 120)
        self.assertIsNone(model.battery_time_minutes("Discharging", "", "", ""))
        self.assertIsNone(model.battery_time_minutes("Unknown", "25000000", "50000000", "10000000"))
        self.assertEqual(model.format_battery_time(150), "2h 30m")
        self.assertEqual(model.format_battery_time(45), "45m")
        self.assertEqual(model.format_battery_time(None), "")

    def test_battery_summary_and_tooltip(self):
        discharging = BatteryState(78, False, 130)
        self.assertEqual(model.battery_summary(discharging), "78%, discharging, 2h 10m left")
        charging = BatteryState(40, True, 90)
        self.assertEqual(model.battery_summary(charging), "40%, charging, 1h 30m to full")
        full = BatteryState(100, True, 0)
        self.assertEqual(model.battery_summary(full), "100%, full")
        self.assertEqual(model.battery_summary(BatteryState()), "")
        state = StatusState(battery=discharging)
        items = {i.id: i for i in model.status_items(state)}
        self.assertIn("2h 10m left", items["battery"].tooltip)
        self.assertIn("78%", items["battery"].text)

    def test_battery_warning_once_per_threshold(self):
        warning = model.BatteryWarning(low=20, critical=10)
        self.assertIsNone(warning.update(BatteryState(50, False)))
        low = warning.update(BatteryState(19, False))
        self.assertIsNotNone(low)
        self.assertEqual(low.key, "low")
        self.assertIsNone(warning.update(BatteryState(18, False)))
        self.assertIsNone(warning.update(BatteryState(11, False)))
        critical = warning.update(BatteryState(9, False))
        self.assertIsNotNone(critical)
        self.assertEqual(critical.key, "critical")
        self.assertIsNone(warning.update(BatteryState(8, False)))
        # Charging re-arms both thresholds
        self.assertIsNone(warning.update(BatteryState(8, True)))
        self.assertIsNotNone(warning.update(BatteryState(15, False)))
        self.assertIsNone(warning.update(BatteryState(15, False)))

    def test_battery_warning_rearms_above_threshold_and_ignores_absent(self):
        warning = model.BatteryWarning(low=15, critical=5)
        self.assertIsNotNone(warning.update(BatteryState(14, False)))
        self.assertIsNone(warning.update(BatteryState(15, False)))
        self.assertIsNone(warning.update(BatteryState(30, False)))
        self.assertIsNotNone(warning.update(BatteryState(12, False)))
        # Desktop without a battery: no warning, no error
        warning = model.BatteryWarning()
        self.assertIsNone(warning.update(BatteryState()))
        self.assertNotIn("battery", [item.id for item in model.status_items(StatusState())])

    def test_battery_thresholds_from_settings(self):
        self.assertEqual(model.battery_thresholds({}), (20, 10))
        self.assertEqual(model.battery_thresholds({"BATTERY_WARN_THRESHOLD": "30",
                                                   "BATTERY_CRITICAL_THRESHOLD": "15"}), (30, 15))
        self.assertEqual(model.battery_thresholds({"BATTERY_WARN_THRESHOLD": "abc"}), (20, 10))
        self.assertEqual(model.battery_thresholds({"BATTERY_WARN_THRESHOLD": "25",
                                                   "BATTERY_CRITICAL_THRESHOLD": "40"}), (25, 25))

    def test_parse_powerprofiles_list(self):
        text = (
            "  performance:\n      CpuDriver:  intel_pstate\n\n"
            "* balanced:\n      CpuDriver:  intel_pstate\n\n"
            "  power-saver:\n      CpuDriver:  intel_pstate\n")
        choices, active = model.parse_powerprofiles_list(text)
        self.assertEqual(choices, ("power-saver", "balanced", "performance"))
        self.assertEqual(active, "balanced")
        self.assertEqual(model.parse_powerprofiles_list(""), ((), ""))

    def test_power_confirmation_requires_request_and_confirm(self):
        confirm = model.PowerConfirmation()
        # Without a request there is nothing to confirm
        self.assertEqual(confirm.confirm(), [])
        self.assertEqual(confirm.confirm("shutdown"), [])
        prompt = confirm.request("shutdown")
        self.assertIn("Power off", prompt)
        self.assertEqual(confirm.pending, "shutdown")
        # A different action cannot consume the pending request
        self.assertEqual(confirm.confirm("reboot"), [])
        self.assertEqual(confirm.pending, "shutdown")
        self.assertEqual(confirm.confirm(), ["systemctl", "poweroff"])
        self.assertIsNone(confirm.pending)
        # A second confirm runs nothing
        self.assertEqual(confirm.confirm(), [])
        # Cancel discards the request
        confirm.request("suspend")
        confirm.cancel()
        self.assertEqual(confirm.confirm(), [])
        # Unknown actions are refused
        self.assertEqual(confirm.request("format"), "")
        self.assertIsNone(confirm.pending)


class LaptopProbeTests(unittest.TestCase):
    """Fake /sys and commands for battery, brightness, profile and actions."""

    def _probe(self, files=None, outputs=None, tools=None, calls=None, spawned=None,
               batteries=None):
        files = files or {}
        outputs = outputs or {}
        tools = {"brightnessctl", "powerprofilesctl"} if tools is None else tools
        calls = calls if calls is not None else []
        spawned = spawned if spawned is not None else []
        if batteries is None:
            batteries = sorted({path.rsplit("/", 1)[0] for path in files
                                if path.startswith("/sys/class/power_supply/BAT")})

        def runner(args, timeout=3.0):
            calls.append(list(args))
            return outputs.get(tuple(args), (127, "", "not stubbed"))

        def spawn(args):
            spawned.append(list(args))
            return True

        probe = bar_system.SystemProbe(
            runner=runner, reader=lambda path: files.get(path, ""),
            have=lambda name: name in tools, spawn=spawn,
            lister=lambda pattern: list(batteries))
        return probe, calls, spawned

    def _battery_files(self, base="/sys/class/power_supply/BAT0", **values):
        files = {f"{base}/type": "Battery\n"}
        for key, value in values.items():
            files[f"{base}/{key}"] = f"{value}\n"
        return files

    def test_battery_full(self):
        files = self._battery_files(capacity=100, status="Full", energy_now=50000000,
                                    energy_full=50000000, power_now=0)
        probe, _, _ = self._probe(files)
        state = probe.probe_battery()
        self.assertEqual(state, BatteryState(100, True, 0))
        self.assertEqual(model.battery_summary(state), "100%, full")
        status = StatusState(battery=state)
        items = {i.id: i for i in model.status_items(status)}
        self.assertEqual(items["battery"].icon, model.ICONS["bolt"])

    def test_battery_empty_discharging(self):
        files = self._battery_files(capacity=0, status="Discharging", energy_now=0,
                                    energy_full=50000000, power_now=10000000)
        probe, _, _ = self._probe(files)
        state = probe.probe_battery()
        self.assertEqual(state, BatteryState(0, False, None))
        items = {i.id: i for i in model.status_items(StatusState(battery=state))}
        self.assertEqual(items["battery"].level, "critical")
        self.assertEqual(items["battery"].text, "0%")

    def test_battery_discharge_and_charge_time(self):
        files = self._battery_files(capacity=50, status="Discharging", energy_now=25000000,
                                    energy_full=50000000, power_now=10000000)
        probe, _, _ = self._probe(files)
        self.assertEqual(probe.probe_battery().time_remaining_min, 150)
        files = self._battery_files(capacity=50, status="Charging", energy_now=25000000,
                                    energy_full=50000000, power_now=10000000)
        probe, _, _ = self._probe(files)
        state = probe.probe_battery()
        self.assertTrue(state.charging)
        self.assertEqual(state.time_remaining_min, 150)

    def test_battery_missing_on_desktop(self):
        # AC adapter only: no BAT* directory -> no battery, no errors
        files = {"/sys/class/power_supply/AC/type": "Mains\n",
                 "/sys/class/power_supply/AC/online": "1\n"}
        probe, _, _ = self._probe(files, batteries=["/sys/class/power_supply/AC"])
        state = probe.probe_battery()
        self.assertEqual(state, BatteryState())
        self.assertFalse(state.present)
        ids = [item.id for item in model.status_items(StatusState(battery=state))]
        self.assertNotIn("battery", ids)

    def test_missing_powerprofilesctl_is_available_false(self):
        probe, calls, _ = self._probe(tools=set())
        state = probe.probe_power_profile()
        self.assertFalse(state.available)
        self.assertEqual(state.choices, ())
        self.assertEqual(calls, [])
        ok, message = probe.set_power_profile("performance")
        self.assertFalse(ok)
        self.assertIn("powerprofilesctl", message)

    def test_power_profile_probe_and_set(self):
        listing = ("  performance:\n\n* balanced:\n\n  power-saver:\n")
        outputs = {
            ("powerprofilesctl", "list"): (0, listing, ""),
            ("powerprofilesctl", "get"): (0, "balanced\n", ""),
            ("powerprofilesctl", "set", "power-saver"): (0, "", ""),
        }
        probe, calls, _ = self._probe(outputs=outputs)
        state = probe.probe_power_profile()
        self.assertTrue(state.available)
        self.assertEqual(state.active, "balanced")
        self.assertEqual(state.choices, ("power-saver", "balanced", "performance"))
        ok, message = probe.set_power_profile("power-saver")
        self.assertTrue(ok)
        self.assertIn("Saver", message)
        self.assertIn(["powerprofilesctl", "set", "power-saver"], calls)

    def test_power_profile_tool_error_degrades(self):
        outputs = {("powerprofilesctl", "list"): (1, "", "dbus error")}
        probe, _, _ = self._probe(outputs=outputs)
        self.assertFalse(probe.probe_power_profile().available)

    def test_brightness_saved_and_restored(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = {"XDG_CONFIG_HOME": tmp, "HOME": tmp}
            self.assertIsNone(bar_system.load_saved_brightness(env))
            self.assertTrue(bar_system.save_brightness(42, env))
            self.assertEqual(bar_system.load_saved_brightness(env), 42)
            self.assertTrue(bar_system.save_brightness(250, env))
            self.assertEqual(bar_system.load_saved_brightness(env), 100)
            bar_system.brightness_file(env).write_text("garbage\n", encoding="utf-8")
            self.assertIsNone(bar_system.load_saved_brightness(env))
        outputs = {("brightnessctl", "set", "42%"): (0, "", "")}
        probe, calls, _ = self._probe(outputs=outputs)
        self.assertTrue(probe.execute(model.command_brightness(42)))
        self.assertIn(["brightnessctl", "set", "42%"], calls)
        self.assertTrue(probe.last_error == "")

    def test_confirmed_action_executes_only_after_confirm(self):
        outputs = {("systemctl", "poweroff"): (0, "", ""),
                   ("loginctl", "lock-session"): (0, "", "")}
        probe, calls, spawned = self._probe(outputs=outputs)
        confirm = model.PowerConfirmation()
        confirm.request("shutdown")
        self.assertEqual(calls, [])
        self.assertEqual(spawned, [])
        command = confirm.confirm()
        self.assertTrue(probe.execute(command))
        self.assertIn(["systemctl", "poweroff"], calls)
        self.assertEqual(spawned, [])
        confirm.request("lock")
        self.assertTrue(probe.execute(confirm.confirm()))
        self.assertIn(["loginctl", "lock-session"], calls)
        # Cancelled action runs nothing
        confirm.request("suspend")
        confirm.cancel()
        self.assertEqual(confirm.confirm(), [])
        self.assertNotIn(["systemctl", "suspend"], calls)

    def test_failed_action_reports_error(self):
        outputs = {("systemctl", "suspend"): (1, "", "Access denied")}
        probe, _, _ = self._probe(outputs=outputs)
        self.assertFalse(probe.execute(model.command_power("suspend")))
        self.assertEqual(probe.last_error, "Access denied")


class StubProbeTests(unittest.TestCase):
    """SystemProbe with stubbed runner, reader and spawn (no real tools)."""

    def setUp(self):
        self.calls: list[list[str]] = []
        self.spawned: list[list[str]] = []
        self.files = {
            "/proc/loadavg": "0.52 0.48 0.40 1/500 1234\n",
            "/proc/meminfo": "MemTotal: 8000000 kB\nMemAvailable: 2000000 kB\n",
            "/proc/uptime": "3661.20 3000.00\n",
            "/sys/class/power_supply/BAT0/type": "Battery\n",
            "/sys/class/power_supply/BAT0/capacity": "78\n",
            "/sys/class/power_supply/BAT0/status": "Discharging\n",
        }
        self.outputs = {
            ("nmcli", "-t", "-f", "DEVICE,TYPE,STATE,CONNECTION", "device", "status"):
                (0, "wlan0:wifi:connected:HomeNet\n", ""),
            ("nmcli", "radio", "wifi"): (0, "enabled\n", ""),
            ("bluetoothctl", "show"): (0, "Powered: yes\n", ""),
            ("bluetoothctl", "devices", "Connected"): (0, "Device AA:BB:CC:DD:EE:FF Headphones\n", ""),
            ("wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@"): (0, "Volume: 0.42\n", ""),
            ("brightnessctl", "-m"): (0, "intel_backlight,backlight,500,1000,50%\n", ""),
            ("hyprctl", "-j", "workspaces"): (0, json.dumps([{"id": 1}, {"id": 2}]), ""),
            ("hyprctl", "-j", "activeworkspace"): (0, json.dumps({"id": 2}), ""),
            ("loginctl", "lock-session"): (0, "", ""),
        }

    def _probe(self):
        def runner(args, timeout=3.0):
            self.calls.append(list(args))
            return self.outputs.get(tuple(args), (127, "", "not stubbed"))

        def spawn(args):
            self.spawned.append(list(args))
            return True

        return bar_system.SystemProbe(
            runner=runner, reader=lambda path: self.files.get(path, ""),
            have=lambda name: name in {"nmcli", "bluetoothctl", "wpctl", "brightnessctl", "hyprctl"},
            spawn=spawn,
            lister=lambda pattern: ["/sys/class/power_supply/BAT0"],
        )

    def test_probe_status(self):
        state = self._probe().probe_status()
        self.assertEqual(state.network, NetworkState("wifi", True, "HomeNet", True))
        self.assertEqual(state.bluetooth, BluetoothState(True, "Headphones"))
        self.assertEqual(state.volume, VolumeState(42, False))
        self.assertEqual(state.battery, BatteryState(78, False))
        self.assertEqual(state.brightness, BrightnessState(50))
        self.assertTrue(self._probe().wifi_enabled())

    def test_probe_info_and_workspaces(self):
        probe = self._probe()
        info = probe.probe_info()
        self.assertEqual(info["load"], "0.52  0.48  0.40")
        self.assertEqual(info["memory"], "75% of 7 GiB")
        self.assertEqual(info["uptime"], "1h 1m")
        self.assertEqual(probe.workspaces(), ([1, 2], 2))

    def test_missing_tools_degrade_gracefully(self):
        probe = bar_system.SystemProbe(
            runner=lambda args, timeout=3.0: (127, "", "not installed"),
            reader=lambda path: "",             have=lambda name: False, spawn=lambda args: False,
            lister=lambda pattern: [])
        state = probe.probe_status()
        self.assertEqual(state.network, NetworkState())
        self.assertFalse(state.battery.present)
        self.assertIsNone(state.brightness.percent)
        self.assertEqual(probe.workspaces(), ([], 0))
        self.assertFalse(probe.launch(["reboot"]))

    def test_probe_bluetooth_audio_profile_and_volume(self):
        show = ("Controller 00:11:22:33:44:55 (Public)\n"
                "        Alias: AngelOS\n        Powered: yes\n")
        cards = (
            "Card #51\n"
            "\tName: bluez_card.AA_BB_CC_DD_EE_FF\n"
            "\tProfiles:\n"
            "\t\ta2dp-sink: High Fidelity Playback (sinks: 1, sources: 0, available: yes)\n"
            "\t\theadset-head-unit: Headset (sinks: 1, sources: 1, available: yes)\n"
            "\tActive Profile: a2dp-sink\n"
        )
        outputs = {
            ("bluetoothctl", "show"): (0, show, ""),
            ("bluetoothctl", "devices", "Connected"):
                (0, "Device AA:BB:CC:DD:EE:FF Headphones\n", ""),
            ("pactl", "list", "cards"): (0, cards, ""),
            ("wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@"): (0, "Volume: 0.55\n", ""),
        }

        def runner(args, timeout=3.0):
            return outputs.get(tuple(args), (127, "", "not stubbed"))

        probe = bar_system.SystemProbe(
            runner=runner, reader=lambda path: "",
            have=lambda name: name in {"bluetoothctl", "pactl", "wpctl"},
            spawn=lambda args: False, lister=lambda pattern: [])
        state = probe.probe_bluetooth()
        self.assertEqual(state,
                         BluetoothState(True, "Headphones", "a2dp-sink", 55, False))
        items = {i.id: i for i in model.status_items(StatusState(bluetooth=state))}
        self.assertEqual(items["bluetooth"].text, "Headphones · A2DP · 55%")

    def test_actions_use_expected_commands(self):
        probe = self._probe()
        self.assertTrue(probe.launch(model.command_wifi(True)))
        self.assertTrue(probe.launch(model.command_bluetooth(False)))
        self.assertTrue(probe.launch(model.command_volume(65)))
        self.assertTrue(probe.launch(model.command_brightness(40)))
        self.assertTrue(probe.launch(model.command_mute_toggle()))
        self.assertTrue(probe.launch(model.command_power("reboot")))
        self.assertTrue(probe.launch(model.command_open_tui("bt")))
        self.assertTrue(probe.launch(model.command_workspace(2)))
        self.assertEqual(self.spawned, [
            ["nmcli", "radio", "wifi", "on"],
            ["bluetoothctl", "power", "off"],
            ["wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", "65%"],
            ["brightnessctl", "set", "40%"],
            ["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "toggle"],
            ["systemctl", "reboot"],
            ["kitty", "--class", "angel-portal", "--title", "AngelOS! Bluetooth", "-e", "angel", "bt"],
            ["hyprctl", "dispatch", "workspace", "2"],
        ])

    def test_execute_reports_result(self):
        probe = self._probe()
        self.assertTrue(probe.execute(model.command_power("lock")))
        self.assertFalse(probe.execute(["nonexistent-tool"]))
        self.assertTrue(probe.last_error)


WPCTL_STATUS = """
Audio
 ├─ Devices:
 │      41. Built-in Audio                      [alsa]
 │
 ├─ Sinks:
 │  *   48. Built-in Audio Analog Stereo        [vol: 0.50]
 │      49. USB Headphones                      [vol: 0.80]
 │
 ├─ Sources:
 │  *   50. Built-in Audio Analog Stereo        [vol: 1.00]
 │      51. USB Microphone                      [vol: 0.60]
 │
 ├─ Filters:
 │
 └─ Streams:
        55. Firefox
             56. output_FR                        [vol: 1.00]

Video
 └─ Devices:
"""


class AudioBackendTests(unittest.TestCase):
    """Audio state and actions with faked wpctl / pactl output (no PipeWire)."""

    def _backend(self, outputs, tools=("wpctl", "pactl")):
        calls: list[list[str]] = []

        def runner(args, timeout=3.0):
            calls.append(list(args))
            return outputs.get(tuple(args), (127, "", "not stubbed"))

        backend = bar_audio.AudioBackend(runner=runner,
                                         have=lambda name: name in tools)
        return backend, calls

    def _status_outputs(self, status=WPCTL_STATUS, volumes=None):
        outputs = {("wpctl", "status"): (0, status, "")}
        for node_id, text in (volumes or {}).items():
            outputs[("wpctl", "get-volume", str(node_id))] = (0, text, "")
        return outputs

    def test_standard_default_sink(self):
        outputs = self._status_outputs(volumes={
            48: "Volume: 0.50\n", 49: "Volume: 0.80\n",
            50: "Volume: 1.00\n", 51: "Volume: 0.60\n", 56: "Volume: 1.00\n",
        })
        backend, calls = self._backend(outputs)
        state = backend.read_state()
        self.assertTrue(state.available)
        self.assertEqual(state.error, "")
        sink = state.default_sink()
        self.assertIsNotNone(sink)
        self.assertEqual((sink.node_id, sink.name, sink.percent, sink.muted), (48, "Built-in Audio Analog Stereo", 50, False))
        self.assertTrue(sink.default)
        self.assertEqual([node.name for node in state.sinks],
                         ["Built-in Audio Analog Stereo", "USB Headphones"])
        self.assertEqual(len(state.sources), 2)
        self.assertEqual(state.default_source().node_id, 50)
        self.assertEqual(len(state.streams), 1)
        self.assertIn(["wpctl", "get-volume", "48"], calls)

    def test_multiple_devices_and_switch_default(self):
        volumes = {48: "Volume: 0.50\n", 49: "Volume: 0.80\n"}
        outputs = self._status_outputs(volumes=volumes)
        outputs[("wpctl", "set-default", "49")] = (0, "", "")
        backend, calls = self._backend(outputs)
        ok, message = backend.set_default(49)
        self.assertTrue(ok)
        self.assertIn("default", message.lower())
        self.assertIn(["wpctl", "set-default", "49"], calls)
        switched = WPCTL_STATUS.replace("│  *   48.", "│      48.").replace("│      49. USB", "│  *   49. USB")
        outputs[("wpctl", "status")] = (0, switched, "")
        state = backend.read_state()
        self.assertEqual(state.default_sink().node_id, 49)
        self.assertEqual(state.default_sink().name, "USB Headphones")
        self.assertTrue(state.default_sink().default)

    def test_muted_sink(self):
        outputs = self._status_outputs(volumes={48: "Volume: 0.10 [MUTED]\n"})
        backend, _ = self._backend(outputs)
        sink = backend.read_state().default_sink()
        self.assertTrue(sink.muted)
        self.assertEqual(sink.percent, 10)
        self.assertEqual(bar_audio.parse_get_volume("Volume: 0.00 [MUTED]\n"), (0.0, True))
        self.assertEqual(bar_audio.parse_get_volume("garbage"), (None, False))

    def test_volume_bounds_zero_and_above_hundred(self):
        self.assertEqual(bar_audio.command_set_volume(48, -25),
                         ["wpctl", "set-volume", "48", "0%"])
        self.assertEqual(bar_audio.command_set_volume(48, 0),
                         ["wpctl", "set-volume", "48", "0%"])
        self.assertEqual(bar_audio.command_set_volume(48, 100),
                         ["wpctl", "set-volume", "48", "100%"])
        self.assertEqual(bar_audio.command_set_volume(48, 250),
                         ["wpctl", "set-volume", "48", "100%"])
        self.assertEqual(bar_audio.clamp_percent(-5), 0)
        self.assertEqual(bar_audio.clamp_percent(100), 100)
        self.assertEqual(bar_audio.clamp_percent(140), 100)
        self.assertEqual(bar_audio.AudioNode(1, "Loud", "sink", 1.5).percent, 100)
        self.assertEqual(bar_audio.AudioNode(1, "Zero", "sink", 0.0).percent, 0)
        sinks, _, _ = bar_audio.parse_status(
            "Audio\n ├─ Sinks:\n │  *   7. Amplified   [vol: 1.25]\n │      8. Silent      [vol: 0.00]\n")
        self.assertEqual([node.percent for node in sinks], [100, 0])
        outputs = self._status_outputs(volumes={48: "Volume: 0.50\n"})
        outputs[("wpctl", "set-volume", "48", "100%")] = (0, "", "")
        outputs[("wpctl", "set-volume", "48", "0%")] = (0, "", "")
        backend, calls = self._backend(outputs)
        self.assertEqual(backend.set_volume(48, 180), (True, "Volume 100%"))
        self.assertEqual(backend.set_volume(48, -10), (True, "Volume 0%"))
        self.assertIn(["wpctl", "set-volume", "48", "100%"], calls)
        self.assertIn(["wpctl", "set-volume", "48", "0%"], calls)

    def test_missing_wpctl_gives_clear_message(self):
        backend, calls = self._backend({}, tools=("pactl",))
        state = backend.read_state()
        self.assertFalse(state.available)
        self.assertIn("wpctl is missing", state.error)
        self.assertEqual(calls, [])
        self.assertEqual(backend.set_volume(48, 50), (False, bar_audio.MISSING_WPCT))
        self.assertEqual(backend.set_default(48), (False, bar_audio.MISSING_WPCT))
        self.assertEqual(backend.change_default("mute"), (False, bar_audio.MISSING_WPCT))
        self.assertEqual(bar_audio.state_message(state),
                         (bar_audio.MISSING_WPCT, "error"))

    def test_pipewire_not_reachable(self):
        outputs = {("wpctl", "status"): (1, "", "Failed to connect to PipeWire\n")}
        backend, _ = self._backend(outputs, tools=("wpctl",))
        state = backend.read_state()
        self.assertFalse(state.available)
        self.assertIn("PipeWire", state.error)
        self.assertNotIn("Traceback", state.error)
        self.assertEqual(bar_audio.state_message(state)[1], "error")

    def test_no_sink_state_message(self):
        only_sources = """
Audio
 ├─ Sinks:
 ├─ Sources:
 │  *   50. Built-in Audio Analog Stereo        [vol: 1.00]
"""
        outputs = self._status_outputs(status=only_sources,
                                       volumes={50: "Volume: 1.00\n"})
        outputs[("wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "toggle")] = (
            1, "", "Error: No such device '@DEFAULT_AUDIO_SINK@'\n")
        backend, _ = self._backend(outputs)
        state = backend.read_state()
        self.assertTrue(state.available)
        self.assertEqual(state.sinks, [])
        text, level = bar_audio.state_message(state)
        self.assertIn("No output device found", text)
        self.assertEqual(level, "warn")
        ok, message = backend.change_default("mute")
        self.assertFalse(ok)
        self.assertIn("No such device", message)

    def test_pactl_json_fallback(self):
        sinks_json = json.dumps([{
            "index": 10, "name": "alsa_output.pci",
            "description": "Built-in Audio Analog Stereo", "mute": True,
            "volume": {"front-left": {"value_percent": "40%", "value": 26214},
                       "front-right": {"value_percent": "40%", "value": 26214}},
            "properties": {"object.id": "48"},
        }])
        sources_json = json.dumps([{
            "index": 11, "name": "alsa_input.pci",
            "description": "Built-in Audio Microphone", "mute": False,
            "volume": {"mono": {"value_percent": "75%", "value": 49152}},
            "properties": {"object.id": "50"},
        }])
        info_json = json.dumps({"default_sink_name": "alsa_output.pci",
                                "default_source_name": "alsa_input.pci"})
        outputs = {
            ("wpctl", "status"): (1, "", "wpctl: command failed\n"),
            ("pactl", "-f", "json", "list", "sinks"): (0, sinks_json, ""),
            ("pactl", "-f", "json", "list", "sources"): (0, sources_json, ""),
            ("pactl", "-f", "json", "info"): (0, info_json, ""),
        }
        backend, _ = self._backend(outputs)
        state = backend.read_state()
        self.assertTrue(state.available)
        sink = state.default_sink()
        self.assertEqual((sink.node_id, sink.name, sink.percent, sink.muted),
                         (48, "Built-in Audio Analog Stereo", 40, True))
        self.assertTrue(sink.default)
        source = state.default_source()
        self.assertEqual((source.node_id, source.percent, source.muted), (50, 75, False))
        self.assertTrue(source.default)

    def test_device_disappears_during_change(self):
        outputs = self._status_outputs(volumes={48: "Volume: 0.50\n"})
        outputs[("wpctl", "set-volume", "48", "60%")] = (1, "", "Error: Object 48 not found\n")
        outputs[("wpctl", "set-default", "48")] = (1, "", "Error: Object 48 not found\n")
        outputs_after = {
            ("wpctl", "status"): (0, "Audio\n ├─ Sinks:\n ├─ Sources:\n", ""),
        }
        backend, _ = self._backend(outputs)
        ok, message = backend.set_volume(48, 60)
        self.assertFalse(ok)
        self.assertEqual(message, "Object 48 not found")
        ok, message = backend.set_default(48)
        self.assertFalse(ok)
        self.assertIn("not found", message)
        backend._run = lambda args, timeout=3.0: outputs_after.get(tuple(args), (0, "", ""))
        state = backend.read_state()
        self.assertTrue(state.available)
        self.assertIsNone(state.default_sink())
        self.assertEqual(bar_audio.state_message(state)[1], "warn")

    def test_media_key_actions(self):
        outputs = self._status_outputs(volumes={"@DEFAULT_AUDIO_SINK@": "Volume: 0.45\n",
                                                "@DEFAULT_AUDIO_SOURCE@": "Volume: 0.80\n"})
        outputs[("wpctl", "set-volume", "-l", "1", "@DEFAULT_AUDIO_SINK@", "5%+")] = (0, "", "")
        outputs[("wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", "5%-")] = (0, "", "")
        outputs[("wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "toggle")] = (0, "", "")
        outputs[("wpctl", "set-mute", "@DEFAULT_AUDIO_SOURCE@", "toggle")] = (0, "", "")
        backend, calls = self._backend(outputs)
        self.assertEqual(backend.change_default("up"), (True, "Volume 45%"))
        self.assertIn(["wpctl", "set-volume", "-l", "1", "@DEFAULT_AUDIO_SINK@", "5%+"], calls)
        self.assertEqual(backend.change_default("down"), (True, "Volume 45%"))
        self.assertIn(["wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", "5%-"], calls)
        self.assertEqual(backend.change_default("mute"), (True, "Unmuted · 45%"))
        self.assertEqual(backend.change_default("mic-mute"), (True, "Microphone on"))
        outputs[("wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@")] = (0, "Volume: 0.45 [MUTED]\n", "")
        outputs[("wpctl", "get-volume", "@DEFAULT_AUDIO_SOURCE@")] = (0, "Volume: 0.80 [MUTED]\n", "")
        self.assertEqual(backend.change_default("mute"), (True, "Muted · 45%"))
        self.assertEqual(backend.change_default("mic-mute"), (True, "Microphone muted"))
        self.assertEqual(backend.change_default("bogus"), (False, "Unknown audio action."))

    def test_set_mute_and_volume_commands(self):
        outputs = self._status_outputs(volumes={48: "Volume: 0.50\n"})
        outputs[("wpctl", "set-mute", "48", "toggle")] = (0, "", "")
        outputs[("wpctl", "set-volume", "48", "42%")] = (0, "", "")
        backend, calls = self._backend(outputs)
        self.assertEqual(backend.set_mute(48), (True, "Mute toggled."))
        self.assertEqual(backend.set_volume(48, 42), (True, "Volume 42%"))
        self.assertIn(["wpctl", "set-mute", "48", "toggle"], calls)
        self.assertIn(["wpctl", "set-volume", "48", "42%"], calls)
        self.assertEqual(bar_audio.command_step_volume(48, -10),
                         ["wpctl", "set-volume", "48", "10%-"])
        self.assertEqual(bar_audio.command_step_volume("@DEFAULT_AUDIO_SINK@", 5, limit=1.0),
                         ["wpctl", "set-volume", "-l", "1", "@DEFAULT_AUDIO_SINK@", "5%+"])


class PackageConsistencyTests(unittest.TestCase):
    """Guard the package/integration wiring inside the repository checkout."""

    def setUp(self):
        self.root = BAR_DIR.parents[6]
        if not (self.root / "profile").is_dir():
            self.skipTest("not inside the AngelOS repository checkout")

    def test_bar_packages_listed(self):
        for rel in ("profile/packages.x86_64",
                    "packages/angelos-suite/rootfs/usr/share/angelos/install/packages"):
            text = "\n" + (self.root / rel).read_text(encoding="utf-8")
            for package in ("gtk-layer-shell", "brightnessctl"):
                self.assertIn(f"\n{package}\n", text)
            # gtk3 and python-gobject are required by the bar as well; a merged
            # tree may provide them from the AngelVD glass section instead.
            if "# AngelOS! Bar" in text:
                for package in ("gtk3", "python-gobject"):
                    self.assertIn(f"\n{package}\n", text)
            else:
                for package in ("gtk3", "python-gobject"):
                    self.assertIn(f"\n{package}\n", text)

    def test_autostart_and_layer_rules(self):
        autostart = (self.root / "packages/angelos-suite/rootfs/etc/skel/.config/hypr/conf/autostart.lua").read_text(encoding="utf-8")
        self.assertIn('hl.exec_cmd("angel-bar")', autostart)
        rules = (self.root / "packages/angelos-suite/rootfs/etc/skel/.config/hypr/conf/rules.lua").read_text(encoding="utf-8")
        self.assertIn("hl.layer_rule", rules)
        for namespace in ("angelos-bar", "angelos-control", "angelos-calendar"):
            self.assertIn(namespace, rules)
        layer_block = rules.split("hl.layer_rule({", 1)[1]
        self.assertRegex(layer_block, r"blur\s*=\s*true")
        self.assertRegex(layer_block, r"ignore_alpha\s*=\s*(?:glass\.layer_ignore_alpha|[0-9.]+)")

    def test_media_keys_use_bar_volume(self):
        keybinds = (self.root / "packages/angelos-suite/rootfs/etc/skel/.config/hypr/conf/keybinds.lua").read_text(encoding="utf-8")
        for action in ("up", "down", "mute"):
            self.assertIn(f"angel-bar --osd volume {action}", keybinds)
        for action in ("up", "down"):
            self.assertIn(f"angel-bar --osd brightness {action}", keybinds)
        self.assertIn("angel-bar --volume mic-mute", keybinds)
        self.assertNotIn("exec_cmd(\"wpctl", keybinds)

    def test_profile_permissions_and_settings(self):
        pkgbuild = (self.root / "packages/angelos-suite/PKGBUILD").read_text(encoding="utf-8")
        self.assertIn("pkgname=angelos-suite", pkgbuild)
        settings = (self.root / "packages/angelos-suite/rootfs/etc/skel/.config/angelos/settings.conf").read_text(encoding="utf-8")
        self.assertIn("BAR=on", settings)


if __name__ == "__main__":
    unittest.main()
