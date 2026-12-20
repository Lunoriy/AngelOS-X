#!/usr/bin/env python3
"""AngelOS! Settings - state, validation and safe writers.

Every value is read from its real source (system files, xdg tools or the
existing ``angel`` CLI). Nothing is cached or stored twice. Writes to system
files go through this module's ``apply`` command, which the app starts with
``pkexec``; user-level writes use the existing ``angel`` CLI or user config.

Test overrides:
  ANGELOS_SETTINGS_ROOT  prefix for all absolute system paths (default: empty)
  ANGELOS_SETTINGS_HOME  home directory for user configuration
  ANGELOS_CLI            angel CLI command (default: angel)
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from dataclasses import dataclass
from pathlib import Path

VALUE_KINDS = ("locale", "keymap", "timezone", "hostname", "ntp", "power_lid")
GLASS_MIN = 0.35
GLASS_MAX = 0.95
GLASS_DEFAULT = "0.60"
POWER_PROFILES = ("power-saver", "balanced", "performance")
POWER_PROFILE_LABELS = {
    "power-saver": "Power saver",
    "balanced": "Balanced",
    "performance": "Performance",
}
LID_MODES = ("ignore", "suspend", "hibernate")
LID_MODE_LABELS = {
    "ignore": "Ignore lid close",
    "suspend": "Suspend on lid close",
    "hibernate": "Hibernate on lid close",
}
IDLE_MAX_MINUTES = 720


def _load_angel_glass():
    """Load the shared glass scale from ../angel_glass.py."""
    candidate = Path(__file__).resolve().parent.parent / "angel_glass.py"
    if not candidate.is_file():
        return None
    try:
        spec = importlib.util.spec_from_file_location("angel_settings_glass", candidate)
        if spec is None or spec.loader is None:
            return None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    except Exception:
        return None


ANGEL_GLASS = _load_angel_glass()
BAR_TIME_VALUES = ("24h", "12h")
BAR_DATE_VALUES = ("short", "long", "iso")
ROLES = ("browser", "filemanager", "terminal", "player")
ROLE_LABELS = {
    "browser": "Web browser",
    "filemanager": "File manager",
    "terminal": "Terminal",
    "player": "Media player",
}
ROLE_CATEGORIES = {
    "browser": {"webbrowser"},
    "filemanager": {"filemanager"},
    "terminal": {"terminalemulator"},
    "player": {"audiovideo", "video", "audio", "player"},
}
ROLE_MIMES = {
    "browser": ("x-scheme-handler/http", "x-scheme-handler/https", "text/html"),
    "filemanager": ("inode/directory",),
    "terminal": ("x-scheme-handler/terminal",),
    "player": ("video/mp4", "video/x-matroska", "audio/mpeg", "video/webm"),
}

LOCALE_RE = re.compile(r"^(?:[A-Za-z]{2,3}(?:_[A-Z]{2})?|C|POSIX)(?:\.[A-Za-z0-9-]+)?(?:@[A-Za-z0-9]+)?$")
KEYMAP_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")
LAYOUT_RE = re.compile(r"^[A-Za-z0-9_-]+(?:,[A-Za-z0-9_-]+)*$")
TZ_RE = re.compile(r"^[A-Za-z0-9_+-]+(?:/[A-Za-z0-9_+-]+)*$")
HOSTNAME_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?$")
USERNAME_RE = re.compile(r"^[a-z_][a-z0-9_-]{0,31}$")
RESERVED_NAMES = ("root", "nobody")
STANDARD_GROUPS = ("wheel", "video", "audio", "networkmanager")
DESKTOP_ID_RE = re.compile(r"^[A-Za-z0-9._+-]+\.desktop$")
DESKTOP_LAYOUT_RE = re.compile(r'(kb_layout\s*=\s*")[^"]*(")')


class SettingsError(Exception):
    """A user-facing error with one English sentence."""


@dataclass(frozen=True)
class PowerOverview:
    """Data model of the Energy section, built from `angel power status --json`."""

    profile: str = "unavailable"
    profile_available: bool = False
    daemon_running: bool = False
    lid_mode: str = "suspend"
    lid_state: str = "unknown"
    battery: bool = False
    idle_minutes: int = 0
    suspend_available: bool = False
    hibernate_available: bool = False
    events: tuple[str, ...] = ()

    @property
    def idle_label(self) -> str:
        return "off" if self.idle_minutes <= 0 else f"{self.idle_minutes} min"


def parse_power_status(data: object) -> PowerOverview:
    """Parse the JSON output of `angel power status --json`."""
    data = data if isinstance(data, dict) else {}
    profile = data.get("profile") if isinstance(data.get("profile"), dict) else {}
    lid = data.get("lid") if isinstance(data.get("lid"), dict) else {}
    idle = data.get("idle") if isinstance(data.get("idle"), dict) else {}
    suspend = data.get("suspend") if isinstance(data.get("suspend"), dict) else {}
    hibernate = data.get("hibernate") if isinstance(data.get("hibernate"), dict) else {}
    active = str(profile.get("active") or "")
    profile_available = bool(profile.get("available")) and active in POWER_PROFILES
    try:
        minutes = max(0, int(idle.get("minutes") or 0))
    except (TypeError, ValueError):
        minutes = 0
    return PowerOverview(
        profile=active if profile_available else "unavailable",
        profile_available=profile_available,
        daemon_running=bool(profile.get("daemon_running")),
        lid_mode=str(lid.get("mode") or "suspend"),
        lid_state=str(lid.get("state") or "unknown"),
        battery=bool(lid.get("battery")),
        idle_minutes=minutes,
        suspend_available=bool(suspend.get("available")),
        hibernate_available=bool(hibernate.get("available")),
        events=tuple(str(item) for item in (data.get("events") or [])),
    )


def _first_line(text: str) -> str:
    for line in (text or "").splitlines():
        line = line.strip()
        if line:
            return line
    return ""


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _kv_get(path: Path, key: str, default: str = "") -> str:
    value = default
    for raw in _read_text(path).splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, rest = line.split("=", 1)
        if name.strip() == key:
            value = rest.strip().strip('"').strip("'")
    return value


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        mode = path.stat().st_mode & 0o777
    except OSError:
        mode = 0o644
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
        os.chmod(tmp_name, mode)
        os.replace(tmp_name, path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _kv_set(path: Path, key: str, value: str) -> None:
    lines = []
    for raw in _read_text(path).splitlines():
        stripped = raw.strip()
        if stripped and not stripped.startswith("#") and "=" in stripped:
            name = stripped.split("=", 1)[0].strip()
            if name == key:
                continue
        lines.append(raw)
    lines.append(f"{key}={value}")
    _atomic_write(path, "\n".join(lines) + "\n")


class SystemState:
    """Read and write the real system state under an optional root prefix."""

    def __init__(self, root: Path | str | None = None, home: Path | str | None = None,
                 env: dict[str, str] | None = None, run=None, cli: str | None = None):
        self.env = dict(os.environ) if env is None else env
        if root is None:
            root = self.env.get("ANGELOS_SETTINGS_ROOT", "")
        self.root = Path(root) if str(root) else None
        if home is None:
            home = self.env.get("ANGELOS_SETTINGS_HOME", "")
        self.home = Path(home) if str(home) else Path(self.env.get("HOME", str(Path.home())))
        self._run = run
        self.cli = cli or self.env.get("ANGELOS_CLI", "angel")

    # -- paths and commands -------------------------------------------------
    def system_path(self, rel: str) -> Path:
        base = self.root if self.root is not None else Path("/")
        return base / rel.lstrip("/")

    def user_settings(self) -> Path:
        return self.home / ".config" / "angelos" / "settings.conf"

    def run_cmd(self, args: list[str], timeout: float = 30.0,
                input_text: str | None = None) -> tuple[int, str, str]:
        if self._run is not None:
            return self._run(args)
        try:
            proc = subprocess.run(
                args, input=input_text, capture_output=True, text=True, timeout=timeout,
                env=self.env,
            )
            return proc.returncode, proc.stdout, proc.stderr
        except FileNotFoundError:
            return 127, "", f"{args[0]} is not available."
        except subprocess.TimeoutExpired:
            return 124, "", f"{args[0]} timed out."
        except OSError as exc:
            return 1, "", f"{args[0]} failed: {exc.strerror or exc}"

    # -- language and keyboard ---------------------------------------------
    def locale(self) -> str:
        return _kv_get(self.system_path("etc/locale.conf"), "LANG", "")

    def available_locales(self) -> list[str]:
        locales: list[str] = []
        for raw in _read_text(self.system_path("etc/locale.gen")).splitlines():
            content = raw.strip().lstrip("#").strip()
            parts = content.split()
            if len(parts) < 2:
                continue
            name = parts[0]
            if LOCALE_RE.match(name) and parts[1].upper() in {
                "UTF-8", "ISO-8859-1", "ISO-8859-2", "ISO-8859-15", "KOI8-R",
            }:
                if name not in locales:
                    locales.append(name)
        return locales

    def apply_locale(self, value: str) -> str:
        value = (value or "").strip()
        if not LOCALE_RE.match(value):
            raise SettingsError(
                f"Invalid locale: {value or '(empty)'}. Use a name like en_US.UTF-8."
            )
        gen = self.system_path("etc/locale.gen")
        if not gen.is_file():
            raise SettingsError("Locale list is missing: /etc/locale.gen.")
        available = self.available_locales()
        if value not in available:
            raise SettingsError(f"Locale {value} is not listed in /etc/locale.gen.")
        lines = []
        enabled = False
        for raw in _read_text(gen).splitlines():
            stripped = raw.strip()
            content = stripped.lstrip("#").strip()
            parts = content.split()
            if len(parts) >= 2 and parts[0] == value:
                raw = content
                enabled = True
            lines.append(raw)
        if not enabled:
            raise SettingsError(f"Locale {value} has no valid entry in /etc/locale.gen.")
        try:
            _atomic_write(gen, "\n".join(lines) + "\n")
            _kv_set(self.system_path("etc/locale.conf"), "LANG", value)
        except OSError as exc:
            raise SettingsError(f"Could not write locale files: {exc.strerror or exc}")
        if self.root is None and shutil.which("locale-gen"):
            self.run_cmd(["locale-gen"], timeout=60.0)
        return value

    def console_keymap(self) -> str:
        return _kv_get(self.system_path("etc/vconsole.conf"), "KEYMAP", "")

    def apply_console_keymap(self, value: str) -> str:
        value = (value or "").strip()
        if not KEYMAP_RE.match(value) or ".." in value:
            raise SettingsError(
                f"Invalid console keymap: {value or '(empty)'}. Use a name like de or us."
            )
        try:
            _kv_set(self.system_path("etc/vconsole.conf"), "KEYMAP", value)
        except OSError as exc:
            raise SettingsError(f"Could not write /etc/vconsole.conf: {exc.strerror or exc}")
        return value

    def hypr_layout_file(self) -> Path:
        base = self.home / ".config" / "hypr" / "conf"
        for name in ("input.lua", "keybinds.lua"):
            candidate = base / name
            if candidate.is_file():
                return candidate
        return base / "input.lua"

    def hypr_layout(self) -> str:
        base = self.home / ".config" / "hypr" / "conf"
        for name in ("input.lua", "keybinds.lua"):
            path = base / name
            if not path.is_file():
                continue
            match = re.search(r'kb_layout\s*=\s*"([^"]*)"', _read_text(path))
            if match:
                return match.group(1)
        return ""

    def apply_hypr_layout(self, value: str) -> str:
        value = (value or "").strip()
        if not value or len(value) > 128 or not LAYOUT_RE.match(value):
            raise SettingsError(
                f"Invalid Hyprland layout: {value or '(empty)'}. Use a name like de or us,de."
            )
        path = self.hypr_layout_file()
        try:
            if path.is_file():
                text = _read_text(path)
                new_text, count = DESKTOP_LAYOUT_RE.subn(
                    lambda match: match.group(1) + value + match.group(2), text, count=1
                )
                if count == 0:
                    raise SettingsError(f"Hyprland layout entry (kb_layout) is missing in {path}.")
                _atomic_write(path, new_text)
            else:
                _atomic_write(
                    path,
                    "-- AngelOS! - input\n\nhl.config({\n  input = {\n"
                    f'    kb_layout    = "{value}",\n  }},\n}})\n',
                )
        except OSError as exc:
            raise SettingsError(f"Could not write Hyprland config: {exc.strerror or exc}")
        if self.root is None and shutil.which("hyprctl"):
            self.run_cmd(["hyprctl", "reload"], timeout=10.0)
        return value

    def timezone(self) -> str:
        localtime = self.system_path("etc/localtime")
        target = ""
        try:
            if localtime.is_symlink():
                target = os.readlink(localtime)
        except OSError:
            target = ""
        prefix = "/usr/share/zoneinfo/"
        if target.startswith(prefix):
            return target[len(prefix):]
        if "/zoneinfo/" in target:
            return target.split("/zoneinfo/", 1)[1]
        return _first_line(_read_text(self.system_path("etc/timezone")))

    def available_timezones(self) -> list[str]:
        base = self.system_path("usr/share/zoneinfo")
        skip = {
            "zone.tab", "zone1970.tab", "iso3166.tab", "leap-seconds.list",
            "leapseconds", "tzdata.zi", "localtime", "posixrules",
        }
        zones: list[str] = []
        if not base.is_dir():
            return zones
        for path in base.rglob("*"):
            if not path.is_file() or path.is_symlink():
                continue
            rel = path.relative_to(base).as_posix()
            if rel.startswith(("posix/", "right/")) or rel in skip:
                continue
            zones.append(rel)
        return sorted(zones)

    def apply_timezone(self, value: str) -> str:
        value = (value or "").strip()
        if not TZ_RE.match(value) or ".." in value:
            raise SettingsError(
                f"Invalid timezone: {value or '(empty)'}. Use a name like Europe/Berlin."
            )
        zone = self.system_path("usr/share/zoneinfo") / value
        if not zone.is_file():
            raise SettingsError(f"Unknown timezone: {value}.")
        if self.root is None and self._run is None and shutil.which("timedatectl"):
            rc, out, err = self.run_cmd(["timedatectl", "set-timezone", value], timeout=20.0)
            if rc != 0:
                raise SettingsError(_first_line(err or out) or f"Could not set timezone {value}.")
            return value
        localtime = self.system_path("etc/localtime")
        tmp = localtime.with_name(".localtime.angelos-tmp")
        try:
            localtime.parent.mkdir(parents=True, exist_ok=True)
            if tmp.exists() or tmp.is_symlink():
                tmp.unlink()
            os.symlink(f"/usr/share/zoneinfo/{value}", tmp)
            os.replace(tmp, localtime)
        except OSError as exc:
            raise SettingsError(f"Could not write /etc/localtime: {exc.strerror or exc}")
        return value

    # -- clock and top bar --------------------------------------------------
    def ntp_enabled(self) -> bool | None:
        rc, out, _err = self.run_cmd(["timedatectl", "show", "-p", "NTP", "--value"], timeout=5.0)
        value = out.strip().lower()
        if rc == 0 and value in {"yes", "no"}:
            return value == "yes"
        rc, out, _err = self.run_cmd(["timedatectl", "show", "-p", "NTP"], timeout=5.0)
        match = re.search(r"NTP=(yes|no)", out)
        if rc == 0 and match:
            return match.group(1) == "yes"
        return None

    def apply_ntp(self, value: bool) -> bool:
        if not isinstance(value, bool):
            raise SettingsError("NTP value must be on or off.")
        rc, out, err = self.run_cmd(
            ["timedatectl", "set-ntp", "true" if value else "false"], timeout=20.0
        )
        if rc != 0:
            raise SettingsError(_first_line(err or out) or "Could not change NTP.")
        return value

    def bar_clock(self) -> tuple[str, str]:
        conf = self.user_settings()
        time_format = _kv_get(conf, "BAR_TIME_FORMAT", "24h").lower()
        date_format = _kv_get(conf, "BAR_DATE_FORMAT", "short").lower()
        if time_format not in BAR_TIME_VALUES:
            time_format = "24h"
        if date_format not in BAR_DATE_VALUES:
            date_format = "short"
        return time_format, date_format

    def apply_bar_clock(self, time_format: str | None = None,
                        date_format: str | None = None) -> tuple[str, str]:
        if time_format is not None:
            time_format = time_format.strip().lower()
            if time_format not in BAR_TIME_VALUES:
                raise SettingsError("Time format must be 24h or 12h.")
        if date_format is not None:
            date_format = date_format.strip().lower()
            if date_format not in BAR_DATE_VALUES:
                raise SettingsError("Date format must be short, long or iso.")
        conf = self.user_settings()
        try:
            if time_format is not None:
                _kv_set(conf, "BAR_TIME_FORMAT", time_format)
            if date_format is not None:
                _kv_set(conf, "BAR_DATE_FORMAT", date_format)
        except OSError as exc:
            raise SettingsError(f"Could not write user settings: {exc.strerror or exc}")
        return self.bar_clock()

    # -- hostname -----------------------------------------------------------
    def hostname(self) -> str:
        text = _read_text(self.system_path("etc/hostname"))
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        return lines[0] if lines else ""

    def apply_hostname(self, value: str) -> str:
        value = (value or "").strip()
        if not HOSTNAME_RE.match(value):
            raise SettingsError(
                f"Invalid hostname: {value or '(empty)'}. Use letters, digits and hyphens "
                "(1-63 characters, no leading or trailing hyphen)."
            )
        host_path = self.system_path("etc/hostname")
        hosts_path = self.system_path("etc/hosts")
        old_host = _read_text(host_path) if host_path.is_file() else None
        old_hosts = _read_text(hosts_path) if hosts_path.is_file() else None
        hosts_text = old_hosts if old_hosts is not None else (
            "127.0.0.1\tlocalhost\n::1\t\tlocalhost\n"
        )
        entry = f"127.0.1.1\t{value}.localdomain {value}"
        out: list[str] = []
        replaced = False
        for line in hosts_text.splitlines():
            stripped = line.strip()
            fields = stripped.split()
            if fields and not stripped.startswith("#") and fields[0] == "127.0.1.1":
                if not replaced:
                    out.append(entry)
                    replaced = True
                continue
            out.append(line)
        if not replaced:
            out.append(entry)
        new_hosts = "\n".join(out) + "\n"
        wrote_host = False
        try:
            _atomic_write(host_path, value + "\n")
            wrote_host = True
            _atomic_write(hosts_path, new_hosts)
        except OSError as exc:
            if wrote_host:
                try:
                    if old_host is None:
                        host_path.unlink()
                    else:
                        _atomic_write(host_path, old_host)
                except OSError:
                    pass
            raise SettingsError(f"Could not write hostname files: {exc.strerror or exc}")
        return value

    # -- default applications ----------------------------------------------
    def desktop_entries(self) -> list[dict]:
        dirs = [
            self.system_path("usr/share/applications"),
            self.system_path("usr/local/share/applications"),
            self.home / ".local" / "share" / "applications",
        ]
        entries: list[dict] = []
        seen: set[str] = set()
        for directory in dirs:
            if not directory.is_dir():
                continue
            try:
                paths = sorted(directory.glob("*.desktop"))
            except OSError:
                continue
            for path in paths:
                if path.name in seen or not path.is_file():
                    continue
                values: dict[str, str] = {}
                in_entry = False
                for raw in _read_text(path).splitlines():
                    line = raw.strip()
                    if not line or line.startswith("#"):
                        continue
                    if line.startswith("[") and line.endswith("]"):
                        if in_entry:
                            break
                        in_entry = line == "[Desktop Entry]"
                        continue
                    if in_entry and "=" in line:
                        key, rest = line.split("=", 1)
                        values.setdefault(key.strip(), rest.strip())
                if not in_entry and not values:
                    continue
                if values.get("Type", "Application") != "Application":
                    continue
                if values.get("Hidden", "").lower() == "true":
                    continue
                if values.get("NoDisplay", "").lower() == "true":
                    continue
                seen.add(path.name)
                categories = {
                    item.strip().lower()
                    for item in values.get("Categories", "").split(";")
                    if item.strip()
                }
                entries.append({
                    "id": path.name,
                    "name": values.get("Name", path.stem) or path.stem,
                    "categories": categories,
                })
        return entries

    def entries_for_role(self, role: str) -> list[dict]:
        if role not in ROLES:
            raise SettingsError(f"Unknown app role: {role}.")
        wanted = ROLE_CATEGORIES[role]
        matches = [e for e in self.desktop_entries() if e["categories"] & wanted]
        return sorted(matches, key=lambda item: (item["name"].casefold(), item["id"]))

    def default_app(self, role: str) -> str:
        if role not in ROLES:
            raise SettingsError(f"Unknown app role: {role}.")
        if role == "browser":
            rc, out, _err = self.run_cmd(["xdg-settings", "get", "default-web-browser"])
            if rc == 0 and out.strip():
                return out.strip().splitlines()[-1].strip()
        rc, out, _err = self.run_cmd(["xdg-mime", "query", "default", ROLE_MIMES[role][0]])
        if rc == 0 and out.strip():
            return out.strip().splitlines()[-1].strip()
        return ""

    def apply_default_app(self, role: str, desktop_id: str) -> str:
        if role not in ROLES:
            raise SettingsError(f"Unknown app role: {role}.")
        desktop_id = (desktop_id or "").strip()
        if not DESKTOP_ID_RE.match(desktop_id):
            raise SettingsError(
                f"Invalid desktop entry: {desktop_id or '(empty)'}. Pick an installed app."
            )
        known = {entry["id"] for entry in self.desktop_entries()}
        if desktop_id not in known:
            raise SettingsError(f"Desktop entry not found: {desktop_id}.")
        if role == "browser":
            rc, out, err = self.run_cmd(
                ["xdg-settings", "set", "default-web-browser", desktop_id]
            )
            if rc != 0:
                raise SettingsError(
                    _first_line(err or out) or f"Could not set default {role}."
                )
        for mime in ROLE_MIMES[role]:
            rc, out, err = self.run_cmd(["xdg-mime", "default", desktop_id, mime])
            if rc != 0:
                raise SettingsError(
                    _first_line(err or out) or f"Could not set default {role} for {mime}."
                )
        return desktop_id

    # -- appearance ---------------------------------------------------------
    def color_mode(self) -> str:
        rc, out, _err = self.run_cmd([self.cli, "color", "show"], timeout=10.0)
        if rc == 0:
            for line in reversed(out.splitlines()):
                value = line.strip().lower()
                if value in ("color", "mono"):
                    return value
        return "color"

    def apply_color_mode(self, mode: str) -> str:
        mode = (mode or "").strip().lower()
        if mode not in ("color", "mono"):
            raise SettingsError("Color mode must be color (Dawn) or mono.")
        rc, out, err = self.run_cmd([self.cli, "color", "set", mode], timeout=30.0)
        if rc != 0:
            raise SettingsError(_first_line(err or out) or "Could not change the color mode.")
        return mode

    def glass_alpha(self) -> float:
        if ANGEL_GLASS is not None:
            value = float(ANGEL_GLASS.read_glass_alpha(self.user_settings()))
            if GLASS_MIN <= value <= GLASS_MAX:
                return value
        return float(GLASS_DEFAULT)

    def apply_glass_alpha(self, value: str | float) -> str:
        try:
            number = float(str(value).strip())
        except ValueError:
            raise SettingsError(
                f"Glass strength must be a number between {GLASS_MIN:.2f} and {GLASS_MAX:.2f}."
            )
        if not GLASS_MIN <= number <= GLASS_MAX:
            raise SettingsError(
                f"Glass strength must be between {GLASS_MIN:.2f} and {GLASS_MAX:.2f}."
            )
        text = f"{number:.2f}"
        if ANGEL_GLASS is None:
            raise SettingsError("Could not change glass strength: angel_glass.py is missing.")
        try:
            ANGEL_GLASS.set_glass_alpha(text, self.user_settings())
        except (OSError, ValueError) as exc:
            raise SettingsError(f"Could not change glass strength: {exc}")
        return text

    # -- users (read-only model) -------------------------------------------
    def accounts(self) -> tuple[UserAccount, ...]:
        return load_accounts(self.root)

    def users_section(self) -> UsersSection:
        return UsersSection(accounts=self.accounts())

    # -- energy -------------------------------------------------------------
    def power_overview(self) -> PowerOverview:
        rc, out, err = self.run_cmd([self.cli, "power", "status", "--json"], timeout=10.0)
        if rc != 0:
            raise SettingsError(_first_line(err or out) or "Could not read the power status.")
        try:
            data = json.loads(out)
        except ValueError:
            raise SettingsError("angel power status --json returned no valid JSON.")
        return parse_power_status(data)

    def apply_power_profile(self, profile: str) -> str:
        profile = (profile or "").strip().lower()
        if profile not in POWER_PROFILES:
            raise SettingsError(f"Power profile must be one of: {', '.join(POWER_PROFILES)}.")
        rc, out, err = self.run_cmd([self.cli, "power", "profile", profile], timeout=20.0)
        if rc != 0:
            raise SettingsError(_first_line(err or out) or "Could not set the power profile.")
        return profile

    def apply_idle_minutes(self, value: str | int) -> str:
        text = str(value).strip().lower()
        if text in ("off", "0"):
            target = "off"
        elif re.fullmatch(r"[0-9]+", text) and 1 <= int(text) <= IDLE_MAX_MINUTES:
            target = str(int(text))
        else:
            raise SettingsError(f"Idle suspend must be 1-{IDLE_MAX_MINUTES} minutes or off.")
        rc, out, err = self.run_cmd([self.cli, "power", "idle", target], timeout=20.0)
        if rc != 0:
            raise SettingsError(_first_line(err or out) or "Could not set the idle time.")
        return target

    def apply_power_lid(self, mode: str) -> str:
        """Write the logind lid drop-in through `angel power lid` (root only)."""
        mode = (mode or "").strip().lower()
        if mode not in LID_MODES:
            raise SettingsError(f"Lid action must be one of: {', '.join(LID_MODES)}.")
        rc, out, err = self.run_cmd([self.cli, "power", "lid", mode], timeout=25.0)
        if rc != 0:
            raise SettingsError(_first_line(err or out) or "Could not set the lid action.")
        return mode

    # -- privileged writes --------------------------------------------------
    def apply_system(self, kind: str, value: str) -> str:
        if kind not in VALUE_KINDS:
            raise SettingsError(f"Unknown system setting: {kind}.")
        if self.root is None and os.geteuid() != 0:
            raise SettingsError("Root rights required: run this through pkexec.")
        if kind == "locale":
            return self.apply_locale(value)
        if kind == "keymap":
            return self.apply_console_keymap(value)
        if kind == "timezone":
            return self.apply_timezone(value)
        if kind == "hostname":
            return self.apply_hostname(value)
        if kind == "power_lid":
            return self.apply_power_lid(value)
        word = str(value).strip().lower()
        if word in ("on", "true", "yes", "1"):
            flag = True
        elif word in ("off", "false", "no", "0"):
            flag = False
        else:
            raise SettingsError("NTP value must be on or off.")
        self.apply_ntp(flag)
        return "on" if flag else "off"


def username_error(name: str) -> str | None:
    """Return an English error line, or None when the name is valid POSIX."""
    if not isinstance(name, str) or not name:
        return "Enter a user name."
    if not USERNAME_RE.fullmatch(name):
        return (
            "Invalid user name. Use 1-32 lowercase letters, digits, '_' or '-', "
            "starting with a letter or '_'."
        )
    if name in RESERVED_NAMES:
        return f"Reserved account name: {name}"
    return None


def validate_username(name: str) -> str:
    error = username_error(name)
    if error:
        raise SettingsError(error)
    return name


@dataclass(frozen=True)
class UserAccount:
    name: str
    uid: int
    gid: int
    home: str
    shell: str
    groups: tuple[str, ...] = ()
    password: str = "not set"

    @property
    def password_status(self) -> str:
        return self.password

    @property
    def locked(self) -> bool:
        return self.password == "locked"

    @property
    def is_uid0(self) -> bool:
        return self.uid == 0

    @property
    def in_wheel(self) -> bool:
        return "wheel" in self.groups


@dataclass(frozen=True)
class UserAction:
    key: str
    label: str
    description: str


@dataclass(frozen=True)
class SectionRow:
    key: str
    label: str
    value: str
    description: str


DEFAULT_USER_ACTIONS: tuple[UserAction, ...] = (
    UserAction("user-add", "Create user",
               "Create a local account with a home directory and password."),
    UserAction("user-refresh", "Refresh list", "Reload accounts from the system."),
)


def account_actions(account: UserAccount) -> tuple[UserAction, ...]:
    lock_label = "Unlock account" if account.locked else "Lock account"
    lock_key = "user-unlock" if account.locked else "user-lock"
    return (
        UserAction(f"user-passwd:{account.name}", "Change password",
                   f"Set a new password for {account.name}. The password is sent over stdin."),
        UserAction(f"{lock_key}:{account.name}", lock_label,
                   f"{'Unlock' if account.locked else 'Lock'} the password of {account.name}."),
        UserAction(f"user-groups:{account.name}", "Show groups",
                   f"Show the group memberships of {account.name}."),
    )


def _users_root(root: str | Path | None = None) -> Path:
    if root is not None and str(root):
        return Path(root)
    value = os.environ.get("ANGEL_USER_ROOT", "").strip()
    return Path(value) if value else Path("/")


def _user_accounts(root: Path) -> list[dict[str, object]]:
    accounts: list[dict[str, object]] = []
    for line in _read_text(root / "etc/passwd").splitlines():
        fields = line.split(":")
        if len(fields) < 7 or not fields[0]:
            continue
        try:
            uid = int(fields[2])
            gid = int(fields[3])
        except ValueError:
            continue
        accounts.append({
            "name": fields[0], "passwd": fields[1], "uid": uid, "gid": gid,
            "home": fields[5], "shell": fields[6],
        })
    return accounts


def _user_groups(root: Path) -> tuple[dict[str, tuple[int, tuple[str, ...]]], list[str]]:
    groups: dict[str, tuple[int, tuple[str, ...]]] = {}
    order: list[str] = []
    for line in _read_text(root / "etc/group").splitlines():
        fields = line.split(":")
        if len(fields) < 4 or not fields[0]:
            continue
        try:
            gid = int(fields[2])
        except ValueError:
            continue
        members = tuple(member for member in fields[3].split(",") if member)
        groups[fields[0]] = (gid, members)
        order.append(fields[0])
    return groups, order


def _user_shadow(root: Path) -> dict[str, str]:
    shadow: dict[str, str] = {}
    for line in _read_text(root / "etc/shadow").splitlines():
        fields = line.split(":")
        if len(fields) >= 2 and fields[0]:
            shadow[fields[0]] = fields[1]
    return shadow


def _user_password_status(entry: dict[str, object], shadow: dict[str, str]) -> str:
    name = str(entry["name"])
    if name in shadow:
        value = shadow[name]
    else:
        passwd_value = str(entry.get("passwd", ""))
        value = "" if passwd_value == "x" else passwd_value
    if not value:
        return "not set"
    if value.startswith(("!", "*")):
        return "locked"
    return "set"


def _user_groups_for(entry: dict[str, object],
                     groups: dict[str, tuple[int, tuple[str, ...]]],
                     order: list[str]) -> tuple[str, ...]:
    result: list[str] = []
    gid = int(entry["gid"])
    name = str(entry["name"])
    for group_name in order:
        group_gid, _members = groups[group_name]
        if group_gid == gid and group_name not in result:
            result.append(group_name)
            break
    for group_name in order:
        _gid, members = groups[group_name]
        if name in members and group_name not in result:
            result.append(group_name)
    return tuple(result)


def load_accounts(root: str | Path | None = None) -> tuple[UserAccount, ...]:
    """Read local accounts from passwd, group and shadow (read-only)."""
    base = _users_root(root)
    groups, order = _user_groups(base)
    shadow = _user_shadow(base)
    accounts: list[UserAccount] = []
    for entry in _user_accounts(base):
        accounts.append(UserAccount(
            name=str(entry["name"]),
            uid=int(entry["uid"]),
            gid=int(entry["gid"]),
            home=str(entry["home"]),
            shell=str(entry["shell"]),
            groups=_user_groups_for(entry, groups, order),
            password=_user_password_status(entry, shadow),
        ))
    return tuple(accounts)


def wheel_users(accounts: tuple[UserAccount, ...] | list[UserAccount]) -> tuple[str, ...]:
    return tuple(account.name for account in accounts if account.uid != 0 and account.in_wheel)


@dataclass(frozen=True)
class UsersSection:
    """Data model for the Users section of the settings app."""

    accounts: tuple[UserAccount, ...] = ()
    actions: tuple[UserAction, ...] = DEFAULT_USER_ACTIONS

    @property
    def title(self) -> str:
        return "Users"

    @property
    def count(self) -> int:
        return len(self.accounts)

    @property
    def wheel_users(self) -> tuple[str, ...]:
        return wheel_users(self.accounts)

    def account(self, name: str) -> UserAccount | None:
        return next((account for account in self.accounts if account.name == name), None)

    def actions_for(self, name: str) -> tuple[UserAction, ...]:
        account = self.account(name)
        if account is None:
            raise SettingsError(f"User not found: {name}")
        return account_actions(account)

    def rows(self) -> list[SectionRow]:
        rows = [
            SectionRow(action.key, action.label, "->", action.description)
            for action in self.actions
        ]
        for account in self.accounts:
            rows.append(SectionRow(
                f"user:{account.name}",
                account.name,
                f"UID {account.uid} - {account.password}",
                f"Groups: {', '.join(account.groups) or '-'}  Home: {account.home}  "
                f"Shell: {account.shell}",
            ))
        return rows


def load_users_section(root: str | Path | None = None) -> UsersSection:
    return UsersSection(accounts=load_accounts(root))


def cli_main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="settings_core.py",
        description="AngelOS! Settings helper. The app starts system writes with pkexec.",
    )
    parser.add_argument("action", choices=("apply",))
    parser.add_argument("kind", choices=VALUE_KINDS)
    parser.add_argument("value")
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return int(exc.code or 0)
    try:
        state = SystemState()
        result = state.apply_system(args.kind, args.value)
        print(f"{args.kind}: {result}")
        return 0
    except SettingsError as exc:
        print(f"angelos-settings: {exc}", file=sys.stderr)
        return 1
    except Exception as exc:  # never show a traceback to the user
        print(f"angelos-settings: error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(cli_main())
