"""Settings in the AngelOS preset design.

Bundles appearance, system, preset and app launch. Writes user values to
~/.config/angelos/settings.conf and uses the existing angel CLI or
hostnamectl/timedatectl over sudo for system changes.
"""

from __future__ import annotations

import curses
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

import system as system_module
import ui
from system import (
    ANGEL_SHARE, Privileged, USER_CONF, angel_command, have, install_preset_configs,
    read_release, read_settings, run, setting, write_setting,
)

THEMES_DIR = ANGEL_SHARE / "themes"
SPLASH_DIR = ANGEL_SHARE / "splash"
PRESET_DIR = ANGEL_SHARE / "preset"
PROFILES = ["development", "admin", "monitoring", "recovery"]
BOOT_MODES = ["normal", "verbose", "recovery", "debug"]
BACKGROUNDS = ["jpeg", "video", "off"]


@dataclass
class Row:
    key: str
    label: str
    value: str
    description: str


def themes() -> list[str]:
    try:
        return sorted(path.name for path in THEMES_DIR.iterdir() if path.is_dir())
    except OSError:
        return ["preset"]


def splash_themes() -> list[str]:
    try:
        return sorted(path.name for path in SPLASH_DIR.iterdir() if path.is_dir())
    except OSError:
        return []


def current_timezone() -> str:
    rc, out, _ = run(["timedatectl", "show", "-p", "Timezone", "--value"], timeout=3)
    return out.strip() if rc == 0 and out.strip() else "–"


def on_off(value: str) -> str:
    return "on" if value == "1" or value == "on" else "off"


def system_boot_setting(key: str, default: str) -> str:
    """Read a system-level value from /etc/angelos/boot.conf."""
    try:
        lines = Path("/etc/angelos/boot.conf").read_text(encoding="utf-8").splitlines()
    except OSError:
        return default
    for line in lines:
        line = line.strip()
        if line.startswith(key + "="):
            return line.split("=", 1)[1].strip().strip('"') or default
    return default


class SettingsApp:
    def __init__(self, screen: ui.Screen):
        self.screen = screen
        self.priv = Privileged(screen)
        self.tab = "look"
        self.tabs = [
            ("look", "Appearance"),
            ("system", "System"),
            ("preset", "Preset"),
            ("apps", "Apps"),
            ("info", "Info"),
        ]
        self.selected = 0
        self.offset = 0
        self.status = ""
        self.status_until = 0.0
        self.release = read_release()

    def notify(self, text: str, seconds: float = 5.0):
        self.status = text
        self.status_until = time.time() + seconds

    def cfg(self) -> dict[str, str]:
        return read_settings()

    def rows(self) -> list[Row]:
        cfg = self.cfg()
        if self.tab == "look":
            return [
                Row("theme", "Theme", cfg.get("THEME", "preset"),
                    "Color palette for shell, Kitty and Hyprland. Preset is black/white."),
                Row("transparency", "Transparency", cfg.get("TRANSPARENCY", "0.82"),
                    "Opacity of terminal windows. 1.0 is opaque, 0.5 is very transparent."),
                Row("background", "Background", cfg.get("BACKGROUND_MODE", "jpeg"),
                    "jpeg/PNG via hyprpaper, video via mpvpaper or off."),
                Row("startsound", "Start sound", on_off(system_boot_setting("STARTSOUND", "off")),
                    "Plays /usr/share/angelos/sounds/start.oga at session start."),
                Row("profile", "Shell profile", cfg.get("SHELL_PROFILE", "development"),
                    "Aliases and guard rules of AngelShell; apply after exec zsh."),
            ]
        if self.tab == "system":
            channel = "stable"
            try:
                channel = Path("/etc/angelos/channel").read_text(encoding="utf-8").strip() or "stable"
            except OSError:
                pass
            return [
                Row("channel", "Update channel", channel,
                    "stable, preview or nightly. Writes /etc/pacman.d/angelos-repo.conf."),
                Row("boot_mode", "Boot mode", system_boot_setting("BOOT_MODE", "normal"),
                    "normal, verbose, recovery or debug; applies to the next boot."),
                Row("splash", "Splash theme", system_boot_setting("SPLASH_THEME", "dark-angel"),
                    "Change boot banner and emblem from /usr/share/angelos/splash."),
                Row("hostname", "Hostname", socket.gethostname(),
                    "Sets the system name via hostnamectl; /etc/hosts stays unchanged."),
                Row("timezone", "Timezone", current_timezone(),
                    "Changes the system timezone via timedatectl."),
                Row("password", "Change password", "→",
                    "Starts angel-passwd with the strict AngelOS password policy."),
                Row("update", "Update system", "→",
                    "Leaves the UI and starts sudo pacman -Syu in the terminal."),
            ]
        if self.tab == "preset":
            return [
                Row("icons", "Nerd Font icons", on_off(cfg.get("PRESET_ICONS", "1")),
                    "Icons in prompt and apps. Off for terminals without Nerd Font."),
                Row("fetch", "fastfetch at login", on_off(cfg.get("PRESET_FETCH", "on")),
                    "Shows logo and system info in the first interactive shell."),
                Row("reset", "Repair preset", "→",
                    "Copies fastfetch configuration and btop theme back to ~/.config."),
                Row("preview", "Show icon test", "→",
                    "Shows all icons in the terminal; boxes mean: Nerd Font is missing."),
            ]
        if self.tab == "apps":
            return [
                Row("media", "Media player", "AngelPlayer",
                    "VLC rebuild with library, playlist, seeking and volume."),
                Row("bt", "Bluetooth", "BlueZ",
                    "Search, pair, connect and trust devices, and show battery level."),
                Row("net", "Network", "NetworkManager",
                    "Connect WLAN and LAN, show IP, gateway and DNS."),
                Row("audio", "Audio", "PipeWire",
                    "Control output, input and streams, choose the default device."),
                Row("center", "Control center", "Overview",
                    "Launch all five apps in one place."),
            ]
        return []

    def draw(self):
        screen = self.screen
        screen.begin()
        screen.header("SETTINGS", "AngelOS! · Preset", self.release.get("ANGELOS_VERSION", "1.0"))
        x = 1
        for key, title in self.tabs:
            text = f" {title} "
            screen.put(2, x, text, "reverse" if self.tab == key else "muted")
            x += ui.text_width(text) + 1
        body_y = 4
        body_height = max(5, screen.h - 7)
        if self.tab == "info":
            self.draw_info(body_y, 0, body_height, screen.w)
        else:
            rows = self.rows()
            if screen.w >= 92:
                left = max(44, int(screen.w * 0.54))
                self.draw_rows(body_y, 0, body_height, left, rows)
                self.draw_description(body_y, left, body_height, screen.w - left, rows)
            else:
                list_height = max(5, body_height - 5)
                self.draw_rows(body_y, 0, list_height, screen.w, rows)
                self.draw_description(body_y + list_height, 0, 5, screen.w, rows)
        hints = "1-5 Tabs · ↑↓ Select · Enter change · Tab tab · q Quit"
        if self.status and time.time() < self.status_until:
            hints = self.status
        screen.footer(hints)
        screen.end()

    def draw_rows(self, y: int, x: int, height: int, width: int, rows: list[Row]):
        screen = self.screen
        screen.panel(y, x, height, width, "Options")
        visible = max(1, height - 2)
        self.selected = max(0, min(len(rows) - 1, self.selected)) if rows else 0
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
            screen.put(y + 1 + row, x + 2, ui.pad(line, available), "reverse" if selected else "text", available)

    def draw_description(self, y: int, x: int, height: int, width: int, rows: list[Row]):
        screen = self.screen
        screen.panel(y, x, height, width, "Description")
        if not rows:
            return
        index = max(0, min(len(rows) - 1, self.selected))
        row = rows[index]
        screen.put(y + 1, x + 2, row.label, "strong", width - 4)
        for line_index, line in enumerate(ui.wrap_text(row.description, width - 4)[: max(1, height - 4)]):
            screen.put(y + 2 + line_index, x + 2, line, "text", width - 4)
        screen.put(y + height - 2, x + 2, f"Current: {ui.clip(row.value, width - 14)}", "muted", width - 4)

    def draw_info(self, y: int, x: int, height: int, width: int):
        screen = self.screen
        screen.panel(y, x, height, width, "System information")
        cfg = self.cfg()
        lines = [
            f"{self.release.get('ANGELOS_NAME', 'AngelOS!')} {self.release.get('ANGELOS_VERSION', '1.0')} "
            f"({self.release.get('ANGELOS_CODENAME', 'Auriel')})",
            f"Kernel: {os.uname().release}   Architecture: {os.uname().machine}",
            f"Hostname: {socket.gethostname()}   Session: {os.environ.get('XDG_SESSION_TYPE', 'tty')}",
            f"Theme: {cfg.get('THEME', 'preset')}   Shell profile: {cfg.get('SHELL_PROFILE', 'development')}",
            f"Transparency: {cfg.get('TRANSPARENCY', '0.82')}   Background: {cfg.get('BACKGROUND_MODE', 'jpeg')}",
            "",
            f"Preset icons: {'on' if cfg.get('PRESET_ICONS', '1') == '1' else 'off'}   "
            f"fastfetch: {'on' if cfg.get('PRESET_FETCH', 'on') != 'off' else 'off'}",
            f"User configuration: {USER_CONF}",
            "",
            "Tools: " + ", ".join(
                f"{name} {'✓' if have(name) else '✗'}"
                for name in ("mpv", "bluetoothctl", "nmcli", "wpctl", "fastfetch", "btop")
            ),
            "",
            "All apps: angel center · angel media · angel bt · angel net · angel audio",
        ]
        for index, line in enumerate(lines[: max(1, height - 2)]):
            screen.put(y + 1 + index, x + 2, ui.clip(line, width - 4), "strong" if index == 0 else "text", width - 4)

    # -- Actions ----------------------------------------------------------
    def angel(self, *args: str, timeout: float = 20) -> tuple[int, str]:
        rc, out, err = run([angel_command(), *args], timeout=timeout)
        return rc, (err or out).strip()

    def choose_theme(self):
        current = self.cfg().get("THEME", "preset")
        options = themes()
        index = self.screen.choose("Choose theme", options, options.index(current) if current in options else 0)
        if index is None:
            return
        name = options[index]
        rc, message = self.angel("theme", "set", name)
        if rc == 0:
            self.notify(f"Theme: {name}")
        else:
            self.notify(message or "Could not set theme", 7)

    def change_transparency(self):
        current = self.cfg().get("TRANSPARENCY", "0.82")
        value = self.screen.prompt("Transparency (0.5 – 1.0)", initial=current, hint="e.g. 0.82")
        if value is None:
            return
        try:
            number = float(value)
        except ValueError:
            self.notify("Please enter a number between 0.5 and 1.0", 6)
            return
        if not 0.5 <= number <= 1.0:
            self.notify("Value must be between 0.5 and 1.0", 6)
            return
        rc, message = self.angel("transparency", f"{number:.2f}")
        self.notify(f"Transparency: {number:.2f}" if rc == 0 else message, 6)

    def cycle_background(self):
        current = self.cfg().get("BACKGROUND_MODE", "jpeg")
        value = BACKGROUNDS[(BACKGROUNDS.index(current) + 1) % len(BACKGROUNDS)] if current in BACKGROUNDS else "jpeg"
        rc, message = self.angel("config", "set", "BACKGROUND_MODE", value)
        self.notify(f"Background: {value}" if rc == 0 else message, 6)

    def toggle_startsound(self):
        current = system_boot_setting("STARTSOUND", "off")
        target = "off" if current == "on" else "on"
        rc, out, err = self.priv.root([angel_command(), "boot", "sound", target], timeout=20)
        message = (err or out or "Error").strip()
        self.notify(f"Start sound: {target} (next session)" if rc == 0 else message, 6)

    def cycle_profile(self):
        current = self.cfg().get("SHELL_PROFILE", "development")
        value = PROFILES[(PROFILES.index(current) + 1) % len(PROFILES)] if current in PROFILES else PROFILES[0]
        rc, message = self.angel("config", "set", "SHELL_PROFILE", value)
        self.notify(f"Shell profile: {value} (exec zsh)" if rc == 0 else message, 7)

    def toggle_icons(self):
        current = self.cfg().get("PRESET_ICONS", "1")
        target = "0" if current == "1" else "1"
        write_setting("PRESET_ICONS", target)
        source = PRESET_DIR / "fastfetch" / ("config-plain.jsonc" if target == "0" else "config.jsonc")
        config_home = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
        target_file = config_home / "fastfetch" / "config.jsonc"
        if source.is_file():
            target_file.parent.mkdir(parents=True, exist_ok=True)
            try:
                shutil.copy2(source, target_file)
            except OSError:
                pass
        self.notify(f"Icons: {'on' if target == '1' else 'off'} (new shell)", 6)

    def toggle_fetch(self):
        current = self.cfg().get("PRESET_FETCH", "on")
        target = "off" if current != "off" else "on"
        write_setting("PRESET_FETCH", target)
        self.notify(f"fastfetch: {'on' if target == 'on' else 'off'} (new shell)", 6)

    def reset_preset(self):
        messages = install_preset_configs()
        self.screen.message("Repair preset", messages or ["Nothing to do."], "ok")

    def show_icons(self):
        script = PRESET_DIR / "test-icons.sh"
        if not script.is_file():
            self.notify("Icon test is missing", 5)
            return
        self.screen.suspend()
        try:
            subprocess.call(["bash", str(script)])
            input("\nPress Enter to return …")
        except (OSError, EOFError):
            pass
        finally:
            self.screen.resume()

    def choose_channel(self):
        options = ["stable", "preview", "nightly"]
        current = "stable"
        try:
            current = Path("/etc/angelos/channel").read_text(encoding="utf-8").strip() or "stable"
        except OSError:
            pass
        index = self.screen.choose("Update channel", options, options.index(current) if current in options else 0)
        if index is None:
            return
        name = options[index]
        rc, out, err = self.priv.root([angel_command(), "channel", "set", name], timeout=25)
        self.notify(f"Update channel: {name}" if rc == 0 else (err or out or "Error"), 7)

    def cycle_boot_mode(self):
        current = system_boot_setting("BOOT_MODE", "normal")
        value = BOOT_MODES[(BOOT_MODES.index(current) + 1) % len(BOOT_MODES)] if current in BOOT_MODES else "normal"
        rc, out, err = self.priv.root([angel_command(), "boot", "mode", value], timeout=25)
        message = (err or out or "Error").strip()
        self.notify(f"Boot mode: {value} (next boot)" if rc == 0 else message, 7)

    def choose_splash(self):
        options = splash_themes()
        if not options:
            self.notify("No splash themes installed", 6)
            return
        current = system_boot_setting("SPLASH_THEME", "dark-angel")
        index = self.screen.choose("Splash theme", options, options.index(current) if current in options else 0)
        if index is None:
            return
        name = options[index]
        rc, out, err = self.priv.root([angel_command(), "boot", "splash", name], timeout=20)
        self.notify(f"Splash: {name}" if rc == 0 else (err or out or "Error"), 7)

    def change_hostname(self):
        value = self.screen.prompt("Hostname", initial=socket.gethostname(), hint="e.g. angelos")
        if not value:
            return
        if not re.match(r"^[a-zA-Z0-9][a-zA-Z0-9.-]{0,62}$", value):
            self.notify("Invalid hostname", 6)
            return
        rc, out, err = self.priv.root(["hostnamectl", "set-hostname", value], timeout=20)
        self.notify(f"Hostname: {value}" if rc == 0 else (err or out or "Error"), 7)

    def change_timezone(self):
        value = self.screen.prompt("Timezone", initial=current_timezone(), hint="e.g. Europe/Berlin")
        if not value:
            return
        if not (Path("/usr/share/zoneinfo") / value).exists():
            self.notify("Unknown timezone", 6)
            return
        rc, out, err = self.priv.root(["timedatectl", "set-timezone", value], timeout=20)
        self.notify(f"Timezone: {value}" if rc == 0 else (err or out or "Error"), 7)

    def change_password(self):
        self.screen.suspend()
        try:
            subprocess.call(["angel-passwd"])
        except OSError:
            pass
        finally:
            self.screen.resume()
        self.notify("Password process finished")

    def update_system(self):
        if not self.screen.confirm("Open terminal for sudo pacman -Syu? The UI pauses."):
            return
        self.screen.suspend()
        try:
            subprocess.call(["sudo", "pacman", "-Syu"])
        except OSError:
            pass
        finally:
            self.screen.resume()
        self.notify("Update finished – R in the System tab shows the channel")

    def open_app(self, name: str):
        command = [angel_command(), name]
        self.screen.suspend()
        try:
            subprocess.call(command)
        except OSError as exc:
            self.screen.resume()
            self.screen.message("App", str(exc), "error")
            return
        self.screen.resume()

    def activate(self):
        rows = self.rows()
        if not rows:
            return
        index = max(0, min(len(rows) - 1, self.selected))
        key = rows[index].key
        actions = {
            "theme": self.choose_theme,
            "transparency": self.change_transparency,
            "background": self.cycle_background,
            "startsound": self.toggle_startsound,
            "profile": self.cycle_profile,
            "channel": self.choose_channel,
            "boot_mode": self.cycle_boot_mode,
            "splash": self.choose_splash,
            "hostname": self.change_hostname,
            "timezone": self.change_timezone,
            "password": self.change_password,
            "update": self.update_system,
            "icons": self.toggle_icons,
            "fetch": self.toggle_fetch,
            "reset": self.reset_preset,
            "preview": self.show_icons,
            "media": lambda: self.open_app("media"),
            "bt": lambda: self.open_app("bt"),
            "net": lambda: self.open_app("net"),
            "audio": lambda: self.open_app("audio"),
            "center": lambda: self.open_app("center"),
        }
        action = actions.get(key)
        if action:
            action()

    def help(self):
        self.screen.message(
            "Settings – Help",
            [
                "1 Appearance, 2 System, 3 Preset, 4 Apps, 5 Info; Tab switches.",
                "↑↓ selects a row, Enter opens the change.",
                "Theme, transparency and preset apply to new shells/windows immediately",
                "or after exec zsh. System changes ask for the sudo password.",
            ],
        )

    def handle(self, ch: int) -> bool:
        if ch == -1:
            return True
        if ch == ord("q"):
            return False
        if ch == ord("?"):
            self.help()
            return True
        if ch == ord("\t"):
            order = [key for key, _ in self.tabs]
            self.tab = order[(order.index(self.tab) + 1) % len(order)]
            self.selected = 0
            self.offset = 0
            return True
        for index, (key, _) in enumerate(self.tabs, start=1):
            if ch == ord(str(index)):
                self.tab = key
                self.selected = 0
                self.offset = 0
                return True
        if ch in (curses.KEY_LEFT,):
            order = [key for key, _ in self.tabs]
            self.tab = order[(order.index(self.tab) - 1) % len(order)]
            self.selected = 0
            self.offset = 0
            return True
        if ch in (curses.KEY_RIGHT,):
            order = [key for key, _ in self.tabs]
            self.tab = order[(order.index(self.tab) + 1) % len(order)]
            self.selected = 0
            self.offset = 0
            return True
        if ch in (curses.KEY_UP, ord("k")):
            self.selected = max(0, self.selected - 1)
            return True
        if ch in (curses.KEY_DOWN, ord("j")):
            rows = self.rows()
            self.selected = min(max(0, len(rows) - 1), self.selected + 1)
            return True
        if ch in (10, 13, curses.KEY_ENTER):
            self.activate()
            return True
        return True

    def tick(self):
        if self.status and time.time() >= self.status_until:
            self.status = ""

    def run(self) -> int:
        while True:
            self.draw()
            ch = self.screen.getch()
            if ch == -1:
                self.tick()
                continue
            if not self.handle(ch):
                break
        return 0


def selftest() -> int:
    old = system_module.USER_CONF
    with tempfile.TemporaryDirectory(prefix="angel-settings-test-") as tmp:
        system_module.USER_CONF = Path(tmp) / "settings.conf"
        write_setting("THEME", "preset")
        write_setting("PRESET_ICONS", "0")
        values = read_settings()
        assert values["THEME"] == "preset"
        assert values["PRESET_ICONS"] == "0"
        write_setting("THEME", "minimal")
        assert setting("THEME") == "minimal"
    system_module.USER_CONF = old
    assert "preset" in themes()
    print("angel-settings selftest: ok")
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--selftest" in argv:
        return selftest()
    if "--help" in argv or "-h" in argv:
        print("AngelOS! Settings")
        print("Usage: angel settings   (TUI)")
        print("Options: --selftest")
        return 0
    try:
        curses.wrapper(lambda stdscr: SettingsApp(ui.Screen(stdscr)).run())
    except KeyboardInterrupt:
        return 130
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
