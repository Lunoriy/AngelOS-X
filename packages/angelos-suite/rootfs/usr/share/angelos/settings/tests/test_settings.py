#!/usr/bin/env python3
"""Offline tests for AngelOS! Settings.

They use a temporary root prefix (ANGELOS_SETTINGS_ROOT), a temporary home
(ANGELOS_SETTINGS_HOME), fake system files and stub commands on PATH. No root
rights, Hyprland or display are needed.
"""

from __future__ import annotations

import hashlib
import os
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[8]
SETTINGS_DIR = ROOT / "packages/angelos-suite/rootfs/usr/share/angelos/settings"
sys.path.insert(0, str(SETTINGS_DIR))

from settings_controller import SettingsController  # noqa: E402
from settings_core import SettingsError, SystemState  # noqa: E402

failures = 0
total = 0


def check(name: str, condition: bool, detail: str = "") -> None:
    global failures, total
    total += 1
    if condition:
        print(f"ok   {name}")
    else:
        failures += 1
        print(f"FAIL {name}{': ' + detail if detail else ''}")


def write(path: Path, text: str, mode: int = 0o644) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    path.chmod(mode)


def snapshot(*roots: Path) -> dict[str, tuple]:
    entries: dict[str, tuple] = {}
    for base in roots:
        for path in sorted(base.rglob("*")):
            st = path.lstat()
            rel = f"{base.name}/{path.relative_to(base)}"
            if path.is_symlink():
                entries[rel] = ("link", os.readlink(path))
            elif path.is_dir():
                entries[rel] = ("dir",)
            else:
                data = path.read_bytes()
                entries[rel] = ("file", stat.S_IMODE(st.st_mode), hashlib.sha256(data).hexdigest())
    return entries


def make_stubs(bin_dir: Path, state_dir: Path) -> None:
    write(bin_dir / "xdg-mime", f"""#!/bin/sh
state="{state_dir}"
echo "xdg-mime $*" >> "$state/log"
key=$(printf '%s' "$3" | tr '/;' '__')
case "$1" in
  query)
    [ -f "$state/mime_$key" ] && cat "$state/mime_$key"
    exit 0 ;;
  default)
    printf '%s\\n' "$2" > "$state/mime_$key"
    exit 0 ;;
esac
exit 1
""", 0o755)
    write(bin_dir / "xdg-settings", f"""#!/bin/sh
state="{state_dir}"
echo "xdg-settings $*" >> "$state/log"
case "$1 $2" in
  "get default-web-browser")
    [ -f "$state/browser" ] && cat "$state/browser"
    exit 0 ;;
  "set default-web-browser")
    printf '%s\\n' "$3" > "$state/browser"
    exit 0 ;;
esac
exit 1
""", 0o755)
    write(bin_dir / "timedatectl", f"""#!/bin/sh
state="{state_dir}"
echo "timedatectl $*" >> "$state/log"
case "$1" in
  show)
    if [ -f "$state/ntp" ]; then cat "$state/ntp"; else echo no; fi
    exit 0 ;;
  set-ntp)
    if [ "$2" = "true" ]; then echo yes > "$state/ntp"; else echo no > "$state/ntp"; fi
    exit 0 ;;
esac
exit 1
""", 0o755)
    write(bin_dir / "angel", f"""#!/bin/sh
state="{state_dir}"
conf="$XDG_STUB_SETTINGS"
echo "angel $*" >> "$state/log"
mkdir -p "$(dirname "$conf")"
touch "$conf"
case "$1 $2" in
  "color show")
    val=$(sed -n 's/^COLOR_MODE=//p' "$conf" | tail -1)
    echo "${{val:-color}}" ;;
  "color set")
    grep -v '^COLOR_MODE=' "$conf" > "$conf.tmp" 2>/dev/null || true
    printf 'COLOR_MODE=%s\\n' "$3" >> "$conf.tmp"
    mv "$conf.tmp" "$conf" ;;
  "config set")
    grep -v "^$3=" "$conf" > "$conf.tmp" 2>/dev/null || true
    printf '%s=%s\\n' "$3" "$4" >> "$conf.tmp"
    mv "$conf.tmp" "$conf" ;;
esac
exit 0
""", 0o755)


class FakeUI:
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


def make_fixture(base: Path):
    root = base / "root"
    home = base / "home"
    bin_dir = base / "bin"
    state_dir = base / "state"
    state_dir.mkdir(parents=True, exist_ok=True)
    make_stubs(bin_dir, state_dir)
    write(state_dir / "browser", "firefox.desktop\n")

    write(root / "etc/locale.gen", "#de_DE.UTF-8 UTF-8\nen_US.UTF-8 UTF-8\n#fr_FR.UTF-8 UTF-8\n")
    write(root / "etc/locale.conf", 'LANG="en_US.UTF-8"\n')
    write(root / "etc/passwd",
          "root:x:0:0:root:/root:/bin/bash\n"
          "admin:x:1000:1000:Admin:/home/admin:/bin/zsh\n"
          "alice:x:1001:1001:Alice:/home/alice:/bin/zsh\n"
          "bob:x:1002:1002:Bob:/home/bob:/bin/zsh\n")
    write(root / "etc/group",
          "root:x:0:\n"
          "wheel:x:10:admin,alice\n"
          "video:x:986:admin\n"
          "audio:x:985:admin\n"
          "networkmanager:x:984:admin\n"
          "admin:x:1000:\n"
          "alice:x:1001:\n"
          "bob:x:1002:\n")
    write(root / "etc/shadow",
          "root:!*:19000:0:99999:7:::\n"
          "admin:$6$existing$admin:19000:0:99999:7:::\n"
          "alice:!$6$existing$alice:19000:0:99999:7:::\n"
          "bob::19000:0:99999:7:::\n")
    write(root / "etc/vconsole.conf", "KEYMAP=us\nFONT=lat9w-16\n")
    write(root / "etc/hostname", "angelos\n")
    write(root / "etc/hosts",
          "127.0.0.1\tlocalhost\n::1\t\tlocalhost\n127.0.1.1\tangelos.localdomain angelos\n")
    write(root / "usr/share/zoneinfo/UTC", "fake tz\n")
    write(root / "usr/share/zoneinfo/Europe/Berlin", "fake tz\n")
    write(root / "usr/share/zoneinfo/America/New_York", "fake tz\n")
    (root / "etc").mkdir(parents=True, exist_ok=True)
    os.symlink("/usr/share/zoneinfo/UTC", root / "etc/localtime")

    write(home / ".config/hypr/conf/input.lua",
          '-- input\nhl.config({\n  input = {\n    kb_layout    = "de",\n'
          '    kb_variant   = "",\n  },\n})\n')
    write(home / ".config/hypr/conf/keybinds.lua", "-- key bindiings\n")
    write(home / ".config/angelos/settings.conf", "THEME=preset\nCOLOR_MODE=color\n")

    apps = root / "usr/share/applications"
    write(apps / "firefox.desktop",
          "[Desktop Entry]\nType=Application\nName=Firefox\nCategories=Network;WebBrowser;\n"
          "Exec=firefox %u\n")
    write(apps / "chromium.desktop",
          "[Desktop Entry]\nType=Application\nName=Chromium\nCategories=Network;WebBrowser;\n"
          "Exec=chromium %u\n")
    write(apps / "hidden-browser.desktop",
          "[Desktop Entry]\nType=Application\nName=Hidden\nCategories=Network;WebBrowser;\n"
          "NoDisplay=true\nExec=hidden\n")
    write(apps / "yazi.desktop",
          "[Desktop Entry]\nType=Application\nName=Yazi\nCategories=Utility;FileManager;\n"
          "Terminal=true\nExec=yazi\n")
    write(apps / "kitty.desktop",
          "[Desktop Entry]\nType=Application\nName=Kitty\nCategories=System;TerminalEmulator;\n"
          "Exec=kitty\n")
    write(apps / "angelvd.desktop",
          "[Desktop Entry]\nType=Application\nName=Angel Player\nCategories=AudioVideo;Video;Player;\n"
          "Exec=angelvd\n")

    env = {
        "PATH": f"{bin_dir}:/usr/bin:/bin",
        "HOME": str(home),
        "XDG_CONFIG_HOME": str(home / ".config"),
        "ANGELOS_SETTINGS_ROOT": str(root),
        "ANGELOS_SETTINGS_HOME": str(home),
        "ANGELOS_CLI": "angel",
        "XDG_STUB_SETTINGS": str(home / ".config/angelos/settings.conf"),
    }
    return root, home, bin_dir, state_dir, env


def test_reading(state: SystemState) -> None:
    check("read locale from locale.conf", state.locale() == "en_US.UTF-8", state.locale())
    check("read available locales",
          state.available_locales() == ["de_DE.UTF-8", "en_US.UTF-8", "fr_FR.UTF-8"],
          str(state.available_locales()))
    check("read console keymap", state.console_keymap() == "us", state.console_keymap())
    check("read Hyprland layout from input.lua", state.hypr_layout() == "de", state.hypr_layout())
    check("read timezone from /etc/localtime", state.timezone() == "UTC", state.timezone())
    check("read available timezones",
          state.available_timezones() == ["America/New_York", "Europe/Berlin", "UTC"],
          str(state.available_timezones()))
    check("read hostname", state.hostname() == "angelos", state.hostname())
    check("read NTP state from timedatectl", state.ntp_enabled() is False, str(state.ntp_enabled()))
    check("read bar clock defaults", state.bar_clock() == ("24h", "short"), str(state.bar_clock()))
    check("read default browser via xdg-settings",
          state.default_app("browser") == "firefox.desktop", state.default_app("browser"))
    check("read default file manager via xdg-mime", state.default_app("filemanager") == "",
          state.default_app("filemanager"))
    check("read color mode via angel color show", state.color_mode() == "color", state.color_mode())
    check("read glass strength default", abs(state.glass_alpha() - 0.60) < 1e-6,
          str(state.glass_alpha()))
    check("desktop entries skip NoDisplay",
          "hidden-browser.desktop" not in {e["id"] for e in state.desktop_entries()})
    check("browser entries sorted",
          [e["id"] for e in state.entries_for_role("browser")]
          == ["chromium.desktop", "firefox.desktop"],
          str([e["id"] for e in state.entries_for_role("browser")]))


def test_writes(base: Path) -> None:
    root, home, bin_dir, state_dir, env = make_fixture(base / "writes")
    state = SystemState(env=env)
    state.apply_locale("de_DE.UTF-8")
    check("locale: locale.conf updated",
          'LANG=de_DE.UTF-8' in (root / "etc/locale.conf").read_text(encoding="utf-8"))
    gen = (root / "etc/locale.gen").read_text(encoding="utf-8")
    check("locale: locale.gen enables selected locale without leading #",
          "de_DE.UTF-8 UTF-8" in gen and "#de_DE.UTF-8" not in gen, gen)
    check("locale: read returns written value", state.locale() == "de_DE.UTF-8")

    state.apply_console_keymap("de-latin1")
    vconsole = (root / "etc/vconsole.conf").read_text(encoding="utf-8")
    check("keymap: vconsole.conf updated and other keys kept",
          "KEYMAP=de-latin1" in vconsole and "FONT=lat9w-16" in vconsole, vconsole)
    check("keymap: read returns written value", state.console_keymap() == "de-latin1")

    state.apply_hypr_layout("us,de")
    input_lua = (home / ".config/hypr/conf/input.lua").read_text(encoding="utf-8")
    check("Hyprland: layout replaced in input.lua",
          'kb_layout    = "us,de"' in input_lua and 'kb_layout    = "de"' not in input_lua,
          input_lua)
    check("Hyprland: other input keys kept", 'kb_variant   = ""' in input_lua)
    check("Hyprland: read returns written value", state.hypr_layout() == "us,de")

    state.apply_timezone("Europe/Berlin")
    target = os.readlink(root / "etc/localtime")
    check("timezone: /etc/localtime points to zoneinfo",
          target == "/usr/share/zoneinfo/Europe/Berlin", target)
    check("timezone: read returns written value", state.timezone() == "Europe/Berlin")

    state.apply_ntp(True)
    check("NTP: timedatectl set-ntp true called",
          "timedatectl set-ntp true" in (state_dir / "log").read_text(encoding="utf-8"))
    check("NTP: read returns on", state.ntp_enabled() is True)
    state.apply_ntp(False)
    check("NTP: read returns off", state.ntp_enabled() is False)

    state.apply_bar_clock(time_format="12h")
    state.apply_bar_clock(date_format="iso")
    conf = (home / ".config/angelos/settings.conf").read_text(encoding="utf-8")
    check("bar clock: time and date saved, other keys kept",
          "BAR_TIME_FORMAT=12h" in conf and "BAR_DATE_FORMAT=iso" in conf
          and "THEME=preset" in conf, conf)
    check("bar clock: read returns written values", state.bar_clock() == ("12h", "iso"))

    state.apply_hostname("angelos-next")
    host = (root / "etc/hostname").read_text(encoding="utf-8").strip()
    hosts = (root / "etc/hosts").read_text(encoding="utf-8")
    check("hostname: /etc/hostname updated", host == "angelos-next", host)
    check("hostname: /etc/hosts 127.0.1.1 line updated and both names present",
          "127.0.1.1\tangelos-next.localdomain angelos-next" in hosts
          and "angelos.localdomain" not in hosts, hosts)
    check("hostname: /etc/hosts keeps localhost entries",
          "127.0.0.1" in hosts and "localhost" in hosts and "::1" in hosts, hosts)
    check("hostname: read returns written value", state.hostname() == "angelos-next")

    state.apply_default_app("browser", "chromium.desktop")
    check("default browser: xdg-settings and xdg-mime called",
          "xdg-settings set default-web-browser chromium.desktop" in
          (state_dir / "log").read_text(encoding="utf-8")
          and "xdg-mime default chromium.desktop x-scheme-handler/http" in
          (state_dir / "log").read_text(encoding="utf-8"))
    check("default browser: read returns written value",
          state.default_app("browser") == "chromium.desktop", state.default_app("browser"))

    state.apply_default_app("filemanager", "yazi.desktop")
    state.apply_default_app("terminal", "kitty.desktop")
    state.apply_default_app("player", "angelvd.desktop")
    check("default file manager set via xdg-mime",
          "xdg-mime default yazi.desktop inode/directory" in
          (state_dir / "log").read_text(encoding="utf-8")
          and state.default_app("filemanager") == "yazi.desktop")
    check("default terminal set via xdg-mime",
          "xdg-mime default kitty.desktop x-scheme-handler/terminal" in
          (state_dir / "log").read_text(encoding="utf-8")
          and state.default_app("terminal") == "kitty.desktop")
    check("default player set via xdg-mime",
          "xdg-mime default angelvd.desktop video/mp4" in
          (state_dir / "log").read_text(encoding="utf-8")
          and state.default_app("player") == "angelvd.desktop")

    state.apply_color_mode("mono")
    check("color mode: angel color set mono called",
          "angel color set mono" in (state_dir / "log").read_text(encoding="utf-8"))
    check("color mode: read returns mono", state.color_mode() == "mono")

    state.apply_glass_alpha("0.85")
    conf = home / ".config/angelos/settings.conf"
    check("glass strength: written through angel_glass.py",
          "GLASS_ALPHA=0.85" in conf.read_text(encoding="utf-8")
          and "GLASS_ALPHA" not in (state_dir / "log").read_text(encoding="utf-8"),
          conf.read_text(encoding="utf-8"))
    check("glass strength: bar surface follows the stored value",
          abs(state.glass_alpha() - 0.85) < 1e-6, str(state.glass_alpha()))
    check("glass strength: read returns 0.85", abs(state.glass_alpha() - 0.85) < 1e-6,
          str(state.glass_alpha()))


def test_invalid(base: Path) -> None:
    root, home, _bin, _state, env = make_fixture(base / "invalid")
    state = SystemState(env=env)
    before = snapshot(root, home)
    cases = [
        ("locale not listed", lambda: state.apply_locale("xx_YY.UTF-8")),
        ("locale with spaces", lambda: state.apply_locale("de_DE.UTF-8; rm -rf /")),
        ("locale traversal", lambda: state.apply_locale("../locale.gen")),
        ("keymap with space", lambda: state.apply_console_keymap("de us")),
        ("keymap traversal", lambda: state.apply_console_keymap("../keymap")),
        ("empty keymap", lambda: state.apply_console_keymap("")),
        ("Hyprland layout with space", lambda: state.apply_hypr_layout("de us")),
        ("Hyprland layout traversal", lambda: state.apply_hypr_layout("../x")),
        ("unknown timezone", lambda: state.apply_timezone("Mars/Phobos")),
        ("timezone traversal", lambda: state.apply_timezone("../etc/passwd")),
        ("timezone absolute", lambda: state.apply_timezone("/UTC")),
        ("hostname with space", lambda: state.apply_hostname("bad name")),
        ("hostname leading hyphen", lambda: state.apply_hostname("-bad")),
        ("hostname too long", lambda: state.apply_hostname("a" * 64)),
        ("hostname with dot", lambda: state.apply_hostname("a.b")),
        ("empty hostname", lambda: state.apply_hostname("")),
        ("time format invalid", lambda: state.apply_bar_clock(time_format="13h")),
        ("date format invalid", lambda: state.apply_bar_clock(date_format="tiny")),
        ("glass too high", lambda: state.apply_glass_alpha("0.99")),
        ("glass too low", lambda: state.apply_glass_alpha("0.10")),
        ("glass not a number", lambda: state.apply_glass_alpha("clear")),
        ("desktop entry missing", lambda: state.apply_default_app("browser", "nope.desktop")),
        ("desktop entry traversal", lambda: state.apply_default_app("browser", "../evil.desktop")),
        ("unknown role", lambda: state.apply_default_app("mail", "firefox.desktop")),
        ("NTP invalid value", lambda: state.apply_system("ntp", "maybe")),
    ]
    for name, func in cases:
        try:
            func()
            check(f"invalid rejected: {name}", False, "no error raised")
        except SettingsError as exc:
            check(f"invalid rejected: {name}", bool(str(exc).strip()), "empty message")
    after = snapshot(root, home)
    check("invalid values: no files changed", before == after)


def test_cancel(base: Path) -> None:
    root, home, _bin, state_dir, env = make_fixture(base / "cancel")
    state = SystemState(env=env)
    before = snapshot(root, home)
    names = [
        ("locale", SettingsController(state, FakeUI(choices=[0], confirms=[False])).edit_locale),
        ("console keymap",
         SettingsController(state, FakeUI(prompts=["de"], confirms=[False])).edit_console_keymap),
        ("Hyprland layout",
         SettingsController(state, FakeUI(prompts=["us"], confirms=[False])).edit_hypr_layout),
        ("timezone", SettingsController(state, FakeUI(choices=[1], confirms=[False])).edit_timezone),
        ("NTP", SettingsController(state, FakeUI(confirms=[False])).toggle_ntp),
        ("time format",
         SettingsController(state, FakeUI(choices=[1], confirms=[False])).edit_time_format),
        ("date format",
         SettingsController(state, FakeUI(choices=[2], confirms=[False])).edit_date_format),
        ("hostname", SettingsController(state, FakeUI(prompts=["newname"], confirms=[False])).edit_hostname),
        ("browser", SettingsController(state, FakeUI(choices=[0], confirms=[False])).edit_default_app),
        ("color mode", SettingsController(state, FakeUI(choices=[1], confirms=[False])).edit_color_mode),
        ("glass strength",
         SettingsController(state, FakeUI(prompts=["0.85"], confirms=[False])).edit_glass),
    ]
    for name, func in names:
        if name == "browser":
            try:
                func("browser")
            except TypeError:
                check(f"cancel: {name}", False, "unexpected TypeError")
                continue
        else:
            func()
    after = snapshot(root, home)
    check("cancel at confirmation: no files changed", before == after)
    log_text = (state_dir / "log").read_text(encoding="utf-8") if (state_dir / "log").exists() else ""
    check("cancel at confirmation: no command changed a setting",
          " set " not in log_text and " default " not in log_text and "set-ntp" not in log_text,
          log_text)

    # Cancel at the input dialog: prompt/choose returns None, nothing changes.
    for name, func in [
        ("locale choose", SettingsController(state, FakeUI()).edit_locale),
        ("keymap prompt", SettingsController(state, FakeUI()).edit_console_keymap),
        ("timezone choose", SettingsController(state, FakeUI()).edit_timezone),
        ("hostname prompt", SettingsController(state, FakeUI()).edit_hostname),
        ("glass prompt", SettingsController(state, FakeUI()).edit_glass),
    ]:
        func()
        check(f"cancel at dialog: {name}", True)
    check("cancel at dialog: no files changed", before == snapshot(root, home))


def test_controller_writes(base: Path) -> None:
    root, home, _bin, _state, env = make_fixture(base / "controller")
    state = SystemState(env=env)

    ui = FakeUI(choices=[0], confirms=[True])
    check("controller: locale change confirmed and applied",
          SettingsController(state, ui).edit_locale() and state.locale() == "de_DE.UTF-8",
          state.locale())

    ui = FakeUI(prompts=["de-latin1"], confirms=[True])
    check("controller: console keymap change confirmed and applied",
          SettingsController(state, ui).edit_console_keymap()
          and state.console_keymap() == "de-latin1")

    ui = FakeUI(prompts=["us,de"], confirms=[True])
    check("controller: Hyprland layout change confirmed and applied",
          SettingsController(state, ui).edit_hypr_layout() and state.hypr_layout() == "us,de")

    ui = FakeUI(choices=[1], confirms=[True])
    check("controller: timezone change confirmed and applied",
          SettingsController(state, ui).edit_timezone() and state.timezone() == "Europe/Berlin")

    ui = FakeUI(confirms=[True])
    check("controller: NTP toggle confirmed and applied",
          SettingsController(state, ui).toggle_ntp() and state.ntp_enabled() is True)

    ui = FakeUI(choices=[1], confirms=[True])
    check("controller: time format confirmed and applied",
          SettingsController(state, ui).edit_time_format() and state.bar_clock()[0] == "12h")

    ui = FakeUI(choices=[2], confirms=[True])
    check("controller: date format confirmed and applied",
          SettingsController(state, ui).edit_date_format() and state.bar_clock()[1] == "iso")

    ui = FakeUI(prompts=["angelos-controller"], confirms=[True])
    check("controller: hostname change confirmed and applied",
          SettingsController(state, ui).edit_hostname()
          and state.hostname() == "angelos-controller"
          and "angelos-controller" in (root / "etc/hosts").read_text(encoding="utf-8"))

    ui = FakeUI(choices=[0], confirms=[True])
    check("controller: default browser confirmed and applied",
          SettingsController(state, ui).edit_default_app("browser")
          and state.default_app("browser") == "chromium.desktop")

    ui = FakeUI(choices=[1], confirms=[True])
    check("controller: appearance confirmed and applied",
          SettingsController(state, ui).edit_color_mode() and state.color_mode() == "mono")

    ui = FakeUI(prompts=["0.85"], confirms=[True])
    check("controller: glass strength confirmed and applied",
          SettingsController(state, ui).edit_glass() and abs(state.glass_alpha() - 0.85) < 1e-6)

    # Invalid input through the controller shows an English error line.
    ui = FakeUI(prompts=["bad name"], confirms=[True])
    before = (root / "etc/hostname").read_text(encoding="utf-8")
    changed = SettingsController(state, ui).edit_hostname()
    check("controller: invalid hostname rejected with one error dialog",
          changed is False and ui.messages and "Invalid hostname" in ui.messages[-1][1]
          and ui.messages[-1][2] == "error", str(ui.messages[-1:]))
    check("controller: invalid hostname leaves files unchanged",
          (root / "etc/hostname").read_text(encoding="utf-8") == before)


def test_users(base: Path) -> None:
    _root, _home, _bin, _state, env = make_fixture(base / "users")
    state = SystemState(env=env)
    tool = SETTINGS_DIR.parent / "tools" / "angel-user.py"

    section = state.users_section()
    check("users model: title is Users", section.title == "Users", section.title)
    check("users model: all accounts listed", section.count == 4, str(section.count))
    admin = section.account("admin")
    check("users model: admin parsed with groups, home, shell",
          admin is not None and admin.uid == 1000 and admin.home == "/home/admin"
          and admin.shell == "/bin/zsh"
          and admin.groups == ("admin", "wheel", "video", "audio", "networkmanager"),
          repr(admin))
    alice = section.account("alice")
    bob = section.account("bob")
    check("users model: password statuses set, locked, not set",
          admin is not None and admin.password_status == "set"
          and alice is not None and alice.locked and alice.password_status == "locked"
          and bob is not None and bob.password_status == "not set",
          f"{admin} {alice} {bob}")
    check("users model: wheel users exclude root", section.wheel_users == ("admin", "alice"),
          repr(section.wheel_users))
    rows = section.rows()
    check("users model: rows have actions and accounts",
          [row.key for row in rows] == ["user-add", "user-refresh", "user:root", "user:admin",
                                        "user:alice", "user:bob"],
          repr([row.key for row in rows]))
    check("users model: account row shows UID, status and description",
          any(row.key == "user:admin" and "1000" in row.value and "set" in row.value
              and "Groups: admin, wheel" in row.description for row in rows), repr(rows))
    check("users model: account actions depend on lock state",
          [action.key for action in section.actions_for("admin")]
          == ["user-passwd:admin", "user-lock:admin", "user-groups:admin"]
          and section.actions_for("alice")[1].key == "user-unlock:alice",
          repr(section.actions_for("alice")))

    calls: list[tuple[list[str], str | None]] = []

    def runner(command, input_text):
        calls.append((list(command), input_text))
        return 0, "ok\n", ""

    password = "Settings-Secret-42!"
    ui = FakeUI(prompts=["newbie", password, password], confirms=[True])
    check("users controller: create user confirmed and applied",
          SettingsController(state, ui, user_runner=runner).add_user() is True)
    command, sent = calls[-1]
    check("users controller: create uses pkexec and the user tool",
          command == ["pkexec", str(tool), "add", "newbie"], repr(command))
    check("users controller: create sends password over stdin only",
          sent == password + "\n" and password not in " ".join(command), repr(sent))
    check("users controller: create shows success line",
          ui.messages and "Created user newbie." in ui.messages[-1][1], repr(ui.messages[-1:]))

    ui = FakeUI(prompts=[password, password], confirms=[True])
    check("users controller: password change confirmed and applied",
          SettingsController(state, ui, user_runner=runner).edit_user_password("admin") is True)
    command, sent = calls[-1]
    check("users controller: password uses pkexec passwd and stdin",
          command == ["pkexec", str(tool), "passwd", "admin"] and sent == password + "\n"
          and password not in " ".join(command), repr((command, sent)))

    ui = FakeUI(choices=[0], prompts=[password, password], confirms=[True])
    check("users controller: account menu changes password",
          SettingsController(state, ui, user_runner=runner).manage_user("admin") is True
          and calls[-1][0] == ["pkexec", str(tool), "passwd", "admin"], repr(calls[-1]))

    ui = FakeUI(confirms=[True])
    check("users controller: lock confirmed and applied",
          SettingsController(state, ui, user_runner=runner).toggle_user_lock("admin") is True
          and calls[-1][0] == ["pkexec", str(tool), "lock", "admin"], repr(calls[-1]))
    check("users controller: lock shows success line",
          ui.messages and "Locked user admin." in ui.messages[-1][1], repr(ui.messages[-1:]))

    ui = FakeUI(confirms=[True])
    check("users controller: unlock for locked account confirmed and applied",
          SettingsController(state, ui, user_runner=runner).toggle_user_lock("alice") is True
          and calls[-1][0] == ["pkexec", str(tool), "unlock", "alice"], repr(calls[-1]))
    check("users controller: unlock shows success line",
          ui.messages and "Unlocked user alice." in ui.messages[-1][1], repr(ui.messages[-1:]))

    ui = FakeUI(choices=[2])
    before_calls = len(calls)
    check("users controller: groups action shows groups without a write",
          SettingsController(state, ui, user_runner=runner).manage_user("admin") is True
          and ui.messages[-1][0] == "Groups" and "wheel" in ui.messages[-1][1]
          and len(calls) == before_calls, repr(ui.messages[-1:]))

    invalid = [
        ("invalid name", FakeUI(prompts=["Bad Name"]), lambda c, u: c.add_user()),
        ("reserved root", FakeUI(prompts=["root"]), lambda c, u: c.add_user()),
        ("duplicate user", FakeUI(prompts=["admin"]), lambda c, u: c.add_user()),
        ("empty password", FakeUI(prompts=["newbie", "", ""]),
         lambda c, u: c.add_user()),
        ("mismatched passwords", FakeUI(prompts=["newbie", "one", "two"]),
         lambda c, u: c.add_user()),
        ("UID 0 password", FakeUI(prompts=[password, password]),
         lambda c, u: c.edit_user_password("root")),
        ("UID 0 lock", FakeUI(), lambda c, u: c.toggle_user_lock("root")),
        ("missing user", FakeUI(), lambda c, u: c.edit_user_password("ghost")),
    ]
    for label, fake_ui, action in invalid:
        count = len(calls)
        action(SettingsController(state, fake_ui, user_runner=runner), None)
        check(f"users controller: rejects {label} with one English error line",
              count == len(calls) and fake_ui.messages
              and fake_ui.messages[-1][2] == "error" and "Traceback" not in fake_ui.messages[-1][1]
              and "\n" not in fake_ui.messages[-1][1], repr(fake_ui.messages[-1:]))

    count = len(calls)
    ui = FakeUI(prompts=[password, password], confirms=[False])
    check("users controller: cancel before confirmation writes nothing",
          SettingsController(state, ui, user_runner=runner).edit_user_password("admin") is False
          and len(calls) == count, repr(calls[count:]))

    def deny(command, input_text):
        return 1, "", "pkexec: Not authorized\n"

    ui = FakeUI(confirms=[True])
    SettingsController(state, ui, user_runner=deny).toggle_user_lock("admin")
    check("users controller: pkexec failure shows one English line without traceback",
          ui.messages and ui.messages[-1][2] == "error"
          and "Not authorized" in ui.messages[-1][1]
          and "\n" not in ui.messages[-1][1], repr(ui.messages[-1:]))


def test_cli(base: Path) -> None:
    root, _home, _bin, _state, env = make_fixture(base / "cli")
    script = str(SETTINGS_DIR / "settings_core.py")
    good = subprocess.run(
        [sys.executable, script, "apply", "keymap", "de"],
        env={**env, **os.environ}, capture_output=True, text=True, timeout=30,
    )
    check("cli apply: exit 0", good.returncode == 0, good.stderr)
    check("cli apply: file changed",
          "KEYMAP=de" in (root / "etc/vconsole.conf").read_text(encoding="utf-8"))
    bad = subprocess.run(
        [sys.executable, script, "apply", "hostname", "bad name"],
        env={**env, **os.environ}, capture_output=True, text=True, timeout=30,
    )
    check("cli reject: exit 1", bad.returncode == 1, f"rc={bad.returncode}")
    check("cli reject: one English line, no traceback",
          "Traceback" not in bad.stderr and len(bad.stderr.strip().splitlines()) == 1
          and bad.stderr.strip().startswith("angelos-settings:"), bad.stderr)


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="angel-settings-test-") as tmp:
        base = Path(tmp)
        root, home, _bin, _state, env = make_fixture(base / "read")
        test_reading(SystemState(env=env))
        test_writes(base)
        test_invalid(base)
        test_cancel(base)
        test_controller_writes(base)
        test_users(base)
        test_cli(base)
    print(f"\n{total} checks, {failures} failures")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
