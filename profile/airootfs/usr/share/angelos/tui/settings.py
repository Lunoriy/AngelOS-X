"""Einstellungen im AngelOS-Preset-Design.

Bündelt Darstellung, System, Preset und App-Start. Schreibt Benutzerwerte in
~/.config/angelos/settings.conf und nutzt für Systemänderungen die vorhandene
angel-CLI bzw. hostnamectl/timedatectl über sudo.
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
    return "an" if value == "1" or value == "on" else "aus"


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
            ("look", "Darstellung"),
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
                    "Farbpalette für Shell, Kitty und Hyprland. Preset ist schwarz/weiß."),
                Row("transparency", "Transparenz", cfg.get("TRANSPARENCY", "0.82"),
                    "Deckkraft der Terminalfenster. 1.0 ist deckend, 0.5 sehr transparent."),
                Row("background", "Hintergrund", cfg.get("BACKGROUND_MODE", "jpeg"),
                    "jpeg/PNG über hyprpaper, video über mpvpaper oder off."),
                Row("startsound", "Startsound", on_off(system_boot_setting("STARTSOUND", "off")),
                    "Spielt beim Sitzungsstart /usr/share/angelos/sounds/start.oga."),
                Row("profile", "Shell-Profil", cfg.get("SHELL_PROFILE", "development"),
                    "Aliase und Schutzregeln der AngelShell; gilt nach exec zsh."),
            ]
        if self.tab == "system":
            channel = "stable"
            try:
                channel = Path("/etc/angelos/channel").read_text(encoding="utf-8").strip() or "stable"
            except OSError:
                pass
            return [
                Row("channel", "Update-Kanal", channel,
                    "stable, preview oder nightly. Schreibt /etc/pacman.d/angelos-repo.conf."),
                Row("boot_mode", "Boot-Modus", system_boot_setting("BOOT_MODE", "normal"),
                    "normal, verbose, recovery or debug; applies to the next boot."),
                Row("splash", "Splash-Theme", system_boot_setting("SPLASH_THEME", "dark-angel"),
                    "Boot-Banner und Emblem aus /usr/share/angelos/splash wechseln."),
                Row("hostname", "Hostname", socket.gethostname(),
                    "Setzt den Systemnamen über hostnamectl; /etc/hosts bleibt unverändert."),
                Row("timezone", "Zeitzone", current_timezone(),
                    "Ändert die Systemzeitzone über timedatectl."),
                Row("password", "Passwort ändern", "→",
                    "Startet angel-passwd mit der strengen AngelOS-Passwortrichtlinie."),
                Row("update", "System aktualisieren", "→",
                    "Beendet die Oberfläche und startet sudo pacman -Syu im Terminal."),
            ]
        if self.tab == "preset":
            return [
                Row("icons", "Nerd-Font-Icons", on_off(cfg.get("PRESET_ICONS", "1")),
                    "Icons in Prompt und Apps. Aus für Terminals ohne Nerd Font."),
                Row("fetch", "fastfetch beim Login", on_off(cfg.get("PRESET_FETCH", "on")),
                    "Zeigt Logo und Systemdaten in der ersten interaktiven Shell."),
                Row("reset", "Preset reparieren", "→",
                    "Kopiert fastfetch-Konfiguration und btop-Theme neu nach ~/.config."),
                Row("preview", "Icon-Test anzeigen", "→",
                    "Zeigt alle Icons im Terminal; Kästchen bedeuten: Nerd Font fehlt."),
            ]
        if self.tab == "apps":
            return [
                Row("media", "Medienplayer", "AngelPlayer",
                    "VLC-Umbau mit Bibliothek, Playlist, Spulen und Lautstärke."),
                Row("bt", "Bluetooth", "BlueZ",
                    "Geräte suchen, koppeln, verbinden, vertrauen und Akkustand."),
                Row("net", "Netzwerk", "NetworkManager",
                    "WLAN und LAN verbinden, IP, Gateway und DNS anzeigen."),
                Row("audio", "Audio", "PipeWire",
                    "Ausgabe, Eingabe und Streams regeln, Standardgerät wählen."),
                Row("center", "Kontrollzentrum", "Übersicht",
                    "Alle fünf Apps an einem Ort starten."),
            ]
        return []

    def draw(self):
        screen = self.screen
        screen.begin()
        screen.header("EINSTELLUNGEN", "AngelOS! · Preset", self.release.get("ANGELOS_VERSION", "1.0"))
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
        hints = "1-5 Reiter · ↑↓ Auswahl · Enter ändern · Tab Reiter · q Ende"
        if self.status and time.time() < self.status_until:
            hints = self.status
        screen.footer(hints)
        screen.end()

    def draw_rows(self, y: int, x: int, height: int, width: int, rows: list[Row]):
        screen = self.screen
        screen.panel(y, x, height, width, "Optionen")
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
        screen.panel(y, x, height, width, "Beschreibung")
        if not rows:
            return
        index = max(0, min(len(rows) - 1, self.selected))
        row = rows[index]
        screen.put(y + 1, x + 2, row.label, "strong", width - 4)
        for line_index, line in enumerate(ui.wrap_text(row.description, width - 4)[: max(1, height - 4)]):
            screen.put(y + 2 + line_index, x + 2, line, "text", width - 4)
        screen.put(y + height - 2, x + 2, f"Aktuell: {ui.clip(row.value, width - 14)}", "muted", width - 4)

    def draw_info(self, y: int, x: int, height: int, width: int):
        screen = self.screen
        screen.panel(y, x, height, width, "Systeminformationen")
        cfg = self.cfg()
        lines = [
            f"{self.release.get('ANGELOS_NAME', 'AngelOS!')} {self.release.get('ANGELOS_VERSION', '1.0')} "
            f"({self.release.get('ANGELOS_CODENAME', 'Auriel')})",
            f"Kernel: {os.uname().release}   Architektur: {os.uname().machine}",
            f"Hostname: {socket.gethostname()}   Sitzung: {os.environ.get('XDG_SESSION_TYPE', 'tty')}",
            f"Theme: {cfg.get('THEME', 'preset')}   Shell-Profil: {cfg.get('SHELL_PROFILE', 'development')}",
            f"Transparenz: {cfg.get('TRANSPARENCY', '0.82')}   Hintergrund: {cfg.get('BACKGROUND_MODE', 'jpeg')}",
            "",
            f"Preset-Icons: {'an' if cfg.get('PRESET_ICONS', '1') == '1' else 'aus'}   "
            f"fastfetch: {'an' if cfg.get('PRESET_FETCH', 'on') != 'off' else 'aus'}",
            f"Benutzerkonfiguration: {USER_CONF}",
            "",
            "Werkzeuge: " + ", ".join(
                f"{name} {'✓' if have(name) else '✗'}"
                for name in ("mpv", "bluetoothctl", "nmcli", "wpctl", "fastfetch", "btop")
            ),
            "",
            "Alle Apps: angel center · angel media · angel bt · angel net · angel audio",
        ]
        for index, line in enumerate(lines[: max(1, height - 2)]):
            screen.put(y + 1 + index, x + 2, ui.clip(line, width - 4), "strong" if index == 0 else "text", width - 4)

    # -- Aktionen ---------------------------------------------------------
    def angel(self, *args: str, timeout: float = 20) -> tuple[int, str]:
        rc, out, err = run([angel_command(), *args], timeout=timeout)
        return rc, (err or out).strip()

    def choose_theme(self):
        current = self.cfg().get("THEME", "preset")
        options = themes()
        index = self.screen.choose("Theme wählen", options, options.index(current) if current in options else 0)
        if index is None:
            return
        name = options[index]
        rc, message = self.angel("theme", "set", name)
        if rc == 0:
            self.notify(f"Theme: {name}")
        else:
            self.notify(message or "Theme konnte nicht gesetzt werden", 7)

    def change_transparency(self):
        current = self.cfg().get("TRANSPARENCY", "0.82")
        value = self.screen.prompt("Transparenz (0.5 – 1.0)", initial=current, hint="z. B. 0.82")
        if value is None:
            return
        try:
            number = float(value)
        except ValueError:
            self.notify("Bitte eine Zahl zwischen 0.5 und 1.0 eingeben", 6)
            return
        if not 0.5 <= number <= 1.0:
            self.notify("Wert muss zwischen 0.5 und 1.0 liegen", 6)
            return
        rc, message = self.angel("transparency", f"{number:.2f}")
        self.notify(f"Transparenz: {number:.2f}" if rc == 0 else message, 6)

    def cycle_background(self):
        current = self.cfg().get("BACKGROUND_MODE", "jpeg")
        value = BACKGROUNDS[(BACKGROUNDS.index(current) + 1) % len(BACKGROUNDS)] if current in BACKGROUNDS else "jpeg"
        rc, message = self.angel("config", "set", "BACKGROUND_MODE", value)
        self.notify(f"Hintergrund: {value}" if rc == 0 else message, 6)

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
        self.notify(f"Shell-Profil: {value} (exec zsh)" if rc == 0 else message, 7)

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
        self.notify(f"Icons: {'an' if target == '1' else 'aus'} (neue Shell)", 6)

    def toggle_fetch(self):
        current = self.cfg().get("PRESET_FETCH", "on")
        target = "off" if current != "off" else "on"
        write_setting("PRESET_FETCH", target)
        self.notify(f"fastfetch: {'an' if target == 'on' else 'aus'} (neue Shell)", 6)

    def reset_preset(self):
        messages = install_preset_configs()
        self.screen.message("Preset reparieren", messages or ["Nichts zu tun."], "ok")

    def show_icons(self):
        script = PRESET_DIR / "test-icons.sh"
        if not script.is_file():
            self.notify("Icon-Test fehlt", 5)
            return
        self.screen.suspend()
        try:
            subprocess.call(["bash", str(script)])
            input("\nEnter zum Zurückkehren …")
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
        index = self.screen.choose("Update-Kanal", options, options.index(current) if current in options else 0)
        if index is None:
            return
        name = options[index]
        rc, out, err = self.priv.root([angel_command(), "channel", "set", name], timeout=25)
        self.notify(f"Update-Kanal: {name}" if rc == 0 else (err or out or "Fehler"), 7)

    def cycle_boot_mode(self):
        current = system_boot_setting("BOOT_MODE", "normal")
        value = BOOT_MODES[(BOOT_MODES.index(current) + 1) % len(BOOT_MODES)] if current in BOOT_MODES else "normal"
        rc, out, err = self.priv.root([angel_command(), "boot", "mode", value], timeout=25)
        message = (err or out or "Error").strip()
        self.notify(f"Boot mode: {value} (next boot)" if rc == 0 else message, 7)

    def choose_splash(self):
        options = splash_themes()
        if not options:
            self.notify("Keine Splash-Themes installiert", 6)
            return
        current = system_boot_setting("SPLASH_THEME", "dark-angel")
        index = self.screen.choose("Splash-Theme", options, options.index(current) if current in options else 0)
        if index is None:
            return
        name = options[index]
        rc, out, err = self.priv.root([angel_command(), "boot", "splash", name], timeout=20)
        self.notify(f"Splash: {name}" if rc == 0 else (err or out or "Fehler"), 7)

    def change_hostname(self):
        value = self.screen.prompt("Hostname", initial=socket.gethostname(), hint="z. B. angelos")
        if not value:
            return
        if not re.match(r"^[a-zA-Z0-9][a-zA-Z0-9.-]{0,62}$", value):
            self.notify("Ungültiger Hostname", 6)
            return
        rc, out, err = self.priv.root(["hostnamectl", "set-hostname", value], timeout=20)
        self.notify(f"Hostname: {value}" if rc == 0 else (err or out or "Fehler"), 7)

    def change_timezone(self):
        value = self.screen.prompt("Zeitzone", initial=current_timezone(), hint="z. B. Europe/Berlin")
        if not value:
            return
        if not (Path("/usr/share/zoneinfo") / value).exists():
            self.notify("Unbekannte Zeitzone", 6)
            return
        rc, out, err = self.priv.root(["timedatectl", "set-timezone", value], timeout=20)
        self.notify(f"Zeitzone: {value}" if rc == 0 else (err or out or "Fehler"), 7)

    def change_password(self):
        self.screen.suspend()
        try:
            subprocess.call(["angel-passwd"])
        except OSError:
            pass
        finally:
            self.screen.resume()
        self.notify("Passwortvorgang beendet")

    def update_system(self):
        if not self.screen.confirm("Terminal für sudo pacman -Syu öffnen? Die Oberfläche pausiert."):
            return
        self.screen.suspend()
        try:
            subprocess.call(["sudo", "pacman", "-Syu"])
        except OSError:
            pass
        finally:
            self.screen.resume()
        self.notify("Aktualisierung beendet")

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
            "Einstellungen – Hilfe",
            [
                "1 Darstellung, 2 System, 3 Preset, 4 Apps, 5 Info; Tab wechselt.",
                "↑↓ wählt eine Zeile, Enter öffnet die Änderung.",
                "Theme, Transparenz und Preset gelten für neue Shells/Fenster sofort",
                "oder nach exec zsh. Systemänderungen fragen nach dem sudo-Passwort.",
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
        print("AngelOS! Einstellungen")
        print("Aufruf: angel settings   (TUI)")
        print("Optionen: --selftest")
        return 0
    try:
        curses.wrapper(lambda stdscr: SettingsApp(ui.Screen(stdscr)).run())
    except KeyboardInterrupt:
        return 130
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
