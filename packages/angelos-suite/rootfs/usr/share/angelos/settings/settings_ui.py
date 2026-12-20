#!/usr/bin/env python3
"""AngelOS! Settings - terminal app for the important system settings."""

from __future__ import annotations

import curses
import os
import sys
from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).resolve().parent
for candidate in (
    os.environ.get("ANGELOS_TUI_DIR", "/usr/share/angelos/tui"),
    str(HERE.parent / "tui"),
):
    if candidate and (Path(candidate) / "ui.py").is_file():
        if candidate not in sys.path:
            sys.path.insert(0, candidate)
        break

import ui  # noqa: E402
from settings_controller import SettingsController  # noqa: E402
from settings_core import ROLES, SystemState  # noqa: E402


@dataclass
class Row:
    key: str
    label: str
    value: str
    description: str


def on_off(value: bool | None) -> str:
    if value is None:
        return "unknown"
    return "on" if value else "off"


class SettingsApp:
    def __init__(self, screen: ui.Screen, state: SystemState | None = None):
        self.screen = screen
        self.state = state or SystemState()
        self.controller = SettingsController(self.state, screen)
        self.section = "language"
        self.sections = [
            ("language", "Language & Keyboard"),
            ("clock", "Clock"),
            ("energy", "Energy"),
            ("network", "Network"),
            ("apps", "Default Apps"),
            ("look", "Appearance"),
            ("users", "Users"),
        ]
        self.selected = 0
        self.offset = 0
        self._rows: list[Row] = []
        self.refresh()

    def refresh(self):
        self._rows = self.build_rows()
        if self._rows:
            self.selected = max(0, min(len(self._rows) - 1, self.selected))
        else:
            self.selected = 0

    def build_rows(self) -> list[Row]:
        state = self.state
        if self.section == "language":
            return [
                Row("locale", "System language", state.locale() or "not set",
                    "Reads /etc/locale.conf and enables the locale in /etc/locale.gen."),
                Row("console_keymap", "Console keymap", state.console_keymap() or "not set",
                    "Keyboard layout for the text console (/etc/vconsole.conf)."),
                Row("hypr_layout", "Hyprland keyboard layout", state.hypr_layout() or "not set",
                    "Keyboard layout for the Hyprland session (input.lua)."),
                Row("timezone", "Time zone", state.timezone() or "not set",
                    "System time zone (/etc/localtime)."),
            ]
        if self.section == "clock":
            time_format, date_format = state.bar_clock()
            return [
                Row("ntp", "NTP time sync", on_off(state.ntp_enabled()),
                    "Synchronize the clock over the network (timedatectl)."),
                Row("time_format", "Top bar clock", time_format,
                    "24-hour or 12-hour format of the top bar clock."),
                Row("date_format", "Top bar date", date_format,
                    "Date format of the top bar: short, long or iso."),
            ]
        if self.section == "energy":
            return self.build_energy_rows()
        if self.section == "network":
            return [
                Row("hostname", "Hostname", state.hostname() or "not set",
                    "Sets /etc/hostname and /etc/hosts together."),
            ]
        if self.section == "apps":
            labels = {
                "browser": "Web browser",
                "filemanager": "File manager",
                "terminal": "Terminal",
                "player": "Media player",
            }
            return [
                Row(role, labels[role], state.default_app(role) or "not set",
                    f"Default {labels[role].lower()} from installed .desktop entries.")
                for role in ROLES
            ]
        if self.section == "users":
            return [
                Row(row.key, row.label, row.value, row.description)
                for row in state.users_section().rows()
            ]
        return [
            Row("color_mode", "Light / dark (Dawn / Mono)", state.color_mode(),
                "Dawn is the colored theme, Mono is black, gray and white."),
            Row("glass", "Glass strength", f"{state.glass_alpha():.2f}",
                "Opacity of glass surfaces (0.35 to 0.95)."),
        ]

    def build_energy_rows(self) -> list[Row]:
        """Rows of the Energy section; every change goes through `angel power`."""
        try:
            power = self.state.power_overview()
        except Exception as exc:
            return [Row("power_status", "Power status", "unavailable",
                        f"Could not read the power status: {exc}")]
        return [
            Row("power_profile", "Power profile",
                power.profile if power.profile_available else "unavailable",
                "performance, balanced or power-saver via power-profiles-daemon "
                "(angel power profile)."),
            Row("lid_mode", "Lid close", power.lid_mode,
                "ignore, suspend or hibernate. Writes the logind drop-in via angel power lid."),
            Row("idle_time", "Idle suspend", power.idle_label,
                "Minutes without input until the screen locks and the system suspends; "
                "off disables it."),
        ]

    def draw(self):
        screen = self.screen
        screen.begin()
        screen.header("SETTINGS", "AngelOS! · System settings", "")
        x = 1
        for key, title in self.sections:
            text = f" {title} "
            screen.put(2, x, text, "reverse" if self.section == key else "muted")
            x += ui.text_width(text) + 1
        body_y = 4
        body_height = max(5, screen.h - 7)
        rows = self._rows
        if screen.w >= 92:
            left = max(44, int(screen.w * 0.54))
            self.draw_rows(body_y, 0, body_height, left, rows)
            self.draw_description(body_y, left, body_height, screen.w - left, rows)
        else:
            list_height = max(5, body_height - 5)
            self.draw_rows(body_y, 0, list_height, screen.w, rows)
            self.draw_description(body_y + list_height, 0, 5, screen.w, rows)
        screen.footer("1-6 Sections · ↑↓ Select · Enter change · r Refresh · q Quit")
        screen.end()

    def draw_rows(self, y: int, x: int, height: int, width: int, rows: list[Row]):
        screen = self.screen
        screen.panel(y, x, height, width, "Options")
        visible = max(1, height - 2)
        if not rows:
            screen.put(y + 1, x + 2, "No entries.", "muted", width - 4)
            return
        self.selected = max(0, min(len(rows) - 1, self.selected))
        if self.selected < self.offset:
            self.offset = self.selected
        elif self.selected >= self.offset + visible:
            self.offset = self.selected - visible + 1
        for row in range(visible):
            index = self.offset + row
            if index >= len(rows):
                break
            item = rows[index]
            selected = index == self.selected
            label = f"  {item.label}"
            value = item.value
            available = width - 4
            line = ui.pad(label, max(1, available - ui.text_width(value) - 1)) + value
            screen.put(y + 1 + row, x + 2, ui.pad(line, available),
                       "reverse" if selected else "text", available)

    def draw_description(self, y: int, x: int, height: int, width: int, rows: list[Row]):
        screen = self.screen
        screen.panel(y, x, height, width, "Description")
        if not rows:
            return
        index = max(0, min(len(rows) - 1, self.selected))
        row = rows[index]
        screen.put(y + 1, x + 2, row.label, "strong", width - 4)
        lines = ui.wrap_text(row.description, width - 4)[: max(1, height - 4)]
        for line_index, line in enumerate(lines):
            screen.put(y + 2 + line_index, x + 2, line, "text", width - 4)
        screen.put(y + height - 2, x + 2, f"Current: {ui.clip(row.value, width - 14)}",
                   "muted", width - 4)

    def activate(self):
        if not self._rows:
            return
        row = self._rows[max(0, min(len(self._rows) - 1, self.selected))]
        key = row.key
        actions = {
            "locale": self.controller.edit_locale,
            "console_keymap": self.controller.edit_console_keymap,
            "hypr_layout": self.controller.edit_hypr_layout,
            "timezone": self.controller.edit_timezone,
            "ntp": self.controller.toggle_ntp,
            "time_format": self.controller.edit_time_format,
            "date_format": self.controller.edit_date_format,
            "power_profile": self.controller.edit_power_profile,
            "lid_mode": self.controller.edit_lid_mode,
            "idle_time": self.controller.edit_idle_time,
            "hostname": self.controller.edit_hostname,
            "color_mode": self.controller.edit_color_mode,
            "glass": self.controller.edit_glass,
            "user-add": self.controller.add_user,
        }
        if key in actions:
            actions[key]()
        elif key.startswith("user:"):
            self.controller.manage_user(key.split(":", 1)[1])
        elif key in ROLES:
            self.controller.edit_default_app(key)
        self.refresh()

    def handle(self, ch: int) -> bool:
        if ch == -1:
            return True
        if ch in (ord("q"), 27):
            return False
        if ch in (ord("r"), curses.KEY_F5):
            self.refresh()
            return True
        if ch == ord("\t"):
            order = [key for key, _ in self.sections]
            self.section = order[(order.index(self.section) + 1) % len(order)]
            self.selected = 0
            self.offset = 0
            self.refresh()
            return True
        for index, (key, _) in enumerate(self.sections, start=1):
            if ch == ord(str(index)):
                self.section = key
                self.selected = 0
                self.offset = 0
                self.refresh()
                return True
        if ch == curses.KEY_LEFT:
            order = [key for key, _ in self.sections]
            self.section = order[(order.index(self.section) - 1) % len(order)]
            self.selected = 0
            self.offset = 0
            self.refresh()
            return True
        if ch == curses.KEY_RIGHT:
            order = [key for key, _ in self.sections]
            self.section = order[(order.index(self.section) + 1) % len(order)]
            self.selected = 0
            self.offset = 0
            self.refresh()
            return True
        if ch in (curses.KEY_UP, ord("k")):
            self.selected = max(0, self.selected - 1)
            return True
        if ch in (curses.KEY_DOWN, ord("j")):
            self.selected = min(max(0, len(self._rows) - 1), self.selected + 1)
            return True
        if ch in (10, 13, curses.KEY_ENTER):
            self.activate()
            return True
        return True

    def run(self) -> int:
        while True:
            self.draw()
            if not self.handle(self.screen.getch()):
                break
        return 0


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--help" in argv or "-h" in argv:
        print("AngelOS! Settings")
        print("Usage: angelos-settings   (also: angel settings)")
        print("Changes system files only after a confirmation dialog and with pkexec.")
        return 0
    try:
        curses.wrapper(lambda stdscr: SettingsApp(ui.Screen(stdscr)).run())
    except KeyboardInterrupt:
        return 130
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
