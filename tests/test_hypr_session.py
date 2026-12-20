#!/usr/bin/env python3
"""Offline checks for the Hyprland live session (no display or boot needed)."""

from __future__ import annotations

import importlib.util
import os
import re
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# The AngelOS! suite ships as the package angelos-suite from this source tree.
SUITE = ROOT / "packages" / "angelos-suite" / "rootfs"
# Live-only files and enablement links stay in the ISO profile.
PROFILE_ROOT = ROOT / "profile" / "airootfs"
HYPR = SUITE / "etc" / "skel" / ".config" / "hypr"
# Suite unit files are packaged; the live .wants links and the autologin
# drop-in stay in the profile.
SYSTEMD = SUITE / "etc" / "systemd" / "system"
LIVE_SYSTEMD = PROFILE_ROOT / "etc" / "systemd" / "system"
BINDIR = SUITE / "usr" / "local" / "bin"
ANGELBG = BINDIR / "angelbg"
SESSION = BINDIR / "angel-session"
BAR = SUITE / "usr" / "share" / "angelos" / "bar" / "bar.py"
PACKAGES = ROOT / "profile" / "packages.x86_64"
EXTRA_PACKAGES = SUITE / "usr" / "share" / "angelos" / "install" / "extra-packages.tsv"

BIN_PACKAGE_MAP = {
    "kitty": "kitty",
    "hyprlock": "hyprlock",
    "hyprpaper": "hyprpaper",
    "hyprctl": "hyprland",
    "wpctl": "wireplumber",
    "notify-send": "libnotify",
}
REQUIRED_KEYBINDS = {
    "bar": "angel-bar",
    "launcher": "angel-launcher",
    "file manager": "angel-files",
    "screenshot": "angel-shot",
    "recording": "angel-record",
    "lock": "hyprlock",
}

EXEC_RE = re.compile(r"hl(?:\.dsp)?\.exec_cmd\(")


def extract_exec_exprs(line: str) -> list[str]:
    exprs: list[str] = []
    pos = 0
    while True:
        match = EXEC_RE.search(line, pos)
        if match is None:
            break
        i = match.end()
        depth = 1
        quote = None
        escaped = False
        while i < len(line) and depth > 0:
            ch = line[i]
            if quote:
                if escaped:
                    escaped = False
                elif ch == "\\":
                    escaped = True
                elif ch == quote:
                    quote = None
            elif ch in ('"', "'"):
                quote = ch
            elif ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
                if depth == 0:
                    break
            i += 1
        exprs.append(line[match.end():i].strip())
        pos = i + 1
    return exprs


def lua_string(literal: str) -> str | None:
    literal = literal.strip()
    if len(literal) < 2 or literal[0] != '"' or literal[-1] != '"':
        return None
    body = literal[1:-1]
    out: list[str] = []
    escapes = {"n": "\n", "t": "\t", '"': '"', "\\": "\\", "'": "'"}
    i = 0
    while i < len(body):
        if body[i] == "\\" and i + 1 < len(body):
            out.append(escapes.get(body[i + 1], body[i + 1]))
            i += 2
            continue
        out.append(body[i])
        i += 1
    return "".join(out)


def exec_command(expr: str) -> str | None:
    expr = expr.strip()
    direct = lua_string(expr)
    if direct is not None:
        return direct
    if expr == "term":
        return "kitty"
    match = re.match(r'^term\s*\.\.\s*("(?:[^"\\]|\\.)*")$', expr, re.S)
    if match:
        return "kitty" + (lua_string(match.group(1)) or "")
    return None


def lua_exec_commands(text: str) -> list[tuple[int, str]]:
    commands: list[tuple[int, str]] = []
    for number, line in enumerate(text.splitlines(), 1):
        if line.lstrip().startswith("--"):
            continue
        for expr in extract_exec_exprs(line):
            command = exec_command(expr)
            if command is not None:
                commands.append((number, command))
    return commands


def read_package_set(path: Path, tsv: bool = False) -> set[str]:
    names: set[str] = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        item = line.split("#", 1)[0].strip()
        if not item:
            continue
        names.add(item.split("\t", 1)[0].strip() if tsv else item)
    return names


def load_bar_module():
    spec = importlib.util.spec_from_file_location("angel_bar_under_test", BAR)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class HyprStaticTests(unittest.TestCase):
    def test_hyprland_requires_existing_modules(self):
        text = (HYPR / "hyprland.lua").read_text(encoding="utf-8")
        modules = re.findall(r'require\("([^"]+)"\)', text)
        self.assertTrue(modules)
        for module in modules:
            self.assertTrue((HYPR / f"{module}.lua").is_file(), f"missing {module}.lua")

    def test_every_keybind_target_exists(self):
        suite = {path.name for path in BINDIR.iterdir() if path.is_file()}
        packages = read_package_set(PACKAGES)
        optional = read_package_set(EXTRA_PACKAGES, tsv=True)
        text = (HYPR / "conf" / "keybinds.lua").read_text(encoding="utf-8")
        commands = lua_exec_commands(text)
        self.assertGreater(len(commands), 20)
        errors: list[str] = []
        used: set[str] = set()
        for number, raw in commands:
            command = raw.strip()
            guard = re.match(r"command\s+-v\s+([A-Za-z0-9_.+-]+)", command)
            if guard:
                word = guard.group(1)
                guarded = True
            else:
                match = re.match(r"([A-Za-z0-9_./+-]+)", command)
                word = match.group(1) if match else ""
                guarded = False
            used.add(word)
            if word in suite:
                continue
            if word in BIN_PACKAGE_MAP and BIN_PACKAGE_MAP[word] in packages:
                continue
            if word in packages:
                continue
            if word in optional:
                if not guarded and f"command -v {word}" not in command:
                    errors.append(f"line {number}: optional app '{word}' is not guarded")
                continue
            errors.append(f"line {number}: '{word}' is not provided by usr/local/bin or packages.x86_64")
        for label, target in REQUIRED_KEYBINDS.items():
            if target not in used:
                errors.append(f"missing keybinding for {label} ({target})")
        self.assertEqual([], errors)

    def test_optional_apps_are_guarded(self):
        text = (HYPR / "conf" / "keybinds.lua").read_text(encoding="utf-8")
        for app in ("firefox", "discord", "telegram-desktop"):
            self.assertIn(f'optional_app("{app}")', text)
        self.assertIn('command -v " .. name .. " >/dev/null 2>&1 && exec " .. name', text)
        self.assertIn("notify-send", text)

    def test_autostart_each_once(self):
        commands = [
            command.strip()
            for _, command in lua_exec_commands(
                (HYPR / "conf" / "autostart.lua").read_text(encoding="utf-8")
            )
        ]
        for expected in ("angelbg", "angel-clip watch", "angel-bar"):
            self.assertEqual(1, commands.count(expected), expected)
        self.assertEqual(1, sum(1 for c in commands if c.startswith("kitty ")))

    def test_hyprpaper_config_and_wallpaper_asset(self):
        conf = (HYPR / "hyprpaper.conf").read_text(encoding="utf-8")
        self.assertRegex(conf, r"(?m)^\s*wallpaper\s*\{")
        self.assertRegex(conf, r"(?m)^\s*path\s*=\s*/usr/share/angelos/backgrounds/angelos-auriel\.jpg\s*$")
        self.assertRegex(conf, r"(?m)^\s*ipc\s*=\s*true\s*$")
        asset = SUITE / "usr" / "share" / "angelos" / "backgrounds" / "angelos-auriel.jpg"
        self.assertTrue(asset.is_file())
        self.assertGreater(asset.stat().st_size, 0)

    def test_angelbg_uses_current_hyprpaper_ipc(self):
        text = ANGELBG.read_text(encoding="utf-8")
        self.assertIn("hyprctl hyprpaper wallpaper", text)
        self.assertNotRegex(text, r"hyprctl\s+hyprpaper\s+(?:preload|unload)\b")

    def test_session_launcher_resolves_hyprland(self):
        text = SESSION.read_text(encoding="utf-8")
        self.assertIn("ANGELOS_HYPRLAND_BIN", text)
        self.assertIn("command -v Hyprland", text)
        self.assertIn('"$HYPRLAND_BIN"', text)
        self.assertNotIn("\nHyprland >>", text)
        zshenv = (SUITE / "etc" / "zsh" / "zshenv").read_text(encoding="utf-8")
        self.assertIn("[[ -o login", zshenv)
        self.assertIn("exec /usr/local/bin/angel-session", zshenv)


class SystemdOrderTests(unittest.TestCase):
    def test_autologin_dropin_orders_network_and_user_setup(self):
        text = (LIVE_SYSTEMD / "getty@tty1.service.d" / "autologin.conf").read_text(encoding="utf-8")
        self.assertIn("--autologin angel", text)
        for unit in ("angelos-user-setup.service", "NetworkManager.service"):
            self.assertRegex(text, rf"(?m)^Wants=.*\b{re.escape(unit)}\b")
            self.assertRegex(text, rf"(?m)^After=.*\b{re.escape(unit)}\b")

    def test_getty_tty1_is_enabled(self):
        link = LIVE_SYSTEMD / "getty.target.wants" / "getty@tty1.service"
        self.assertTrue(link.is_symlink(), f"{link} is not a symlink")
        self.assertTrue(os.readlink(link).endswith("getty@tty1.service"))

    def test_boot_video_wanted_by_sysinit_without_conflicts(self):
        link = LIVE_SYSTEMD / "sysinit.target.wants" / "angelos-boot-video.service"
        self.assertTrue(link.is_symlink(), f"{link} is not a symlink")
        self.assertTrue(os.readlink(link).endswith("angelos-boot-video.service"))
        boot_video = (SYSTEMD / "angelos-boot-video.service").read_text(encoding="utf-8")
        self.assertIn("ExecCondition=/usr/local/bin/angel-boot-video --selected", boot_video)
        self.assertNotRegex(boot_video, r"(?m)^Conflicts=")
        angelbootd = (SYSTEMD / "angelbootd.service").read_text(encoding="utf-8")
        self.assertNotRegex(angelbootd, r"(?m)^Conflicts=")
        self.assertIn("ExecCondition=/usr/local/bin/angel-boot-video --splash", angelbootd)


class AngelbgTests(unittest.TestCase):
    def run_angelbg(self, mode, with_config=False, hyprpaper_running=False):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        bindir = base / "bin"
        bindir.mkdir()
        log = base / "hyprctl.log"
        starts = base / "hyprpaper.starts"
        media = base / "backgrounds"
        media.mkdir()
        (media / "clip.mp4").write_bytes(b"mp4")
        (media / "pic.jpg").write_bytes(b"jpg")
        config_home = base / "config"
        (config_home / "angelos").mkdir(parents=True)
        (config_home / "angelos" / "settings.conf").write_text(
            "BACKGROUND_MODE=" + mode + "\n"
            "BACKGROUND_DIR=" + str(media) + "\n"
            "BACKGROUND_FILE=\n",
            encoding="utf-8",
        )
        if with_config:
            (config_home / "hypr").mkdir(parents=True)
            (config_home / "hypr" / "hyprpaper.conf").write_text(
                "wallpaper {\n    monitor =\n    path = /keep/me.jpg\n    fit_mode = cover\n}\n",
                encoding="utf-8",
            )

        def stub(name, body):
            path = bindir / name
            path.write_text("#!/usr/bin/env bash\n" + body, encoding="utf-8")
            path.chmod(0o755)

        stub("hyprctl", f'printf "%s\\n" "$*" >> "{log}"\nexit 0\n')
        stub(
            "pgrep",
            f'if [[ $* == "-x hyprpaper" ]]; then exit {0 if hyprpaper_running else 1}; fi\nexit 1\n',
        )
        stub("hyprpaper", f'printf "start\\n" >> "{starts}"\nexit 0\n')
        (base / "run").mkdir()
        env = {
            "PATH": f"{bindir}:/usr/bin:/bin",
            "HOME": str(base),
            "XDG_CONFIG_HOME": str(config_home),
            "XDG_RUNTIME_DIR": str(base / "run"),
        }
        proc = subprocess.run(
            ["bash", str(ANGELBG), "start"], env=env, capture_output=True, text=True, timeout=30
        )
        return proc, log.read_text(encoding="utf-8") if log.exists() else "", starts, config_home

    def test_video_without_mpvpaper_falls_back_to_static(self):
        proc, log, starts, config_home = self.run_angelbg("video")
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertIn("mpvpaper is missing", proc.stderr)
        self.assertIn("hyprpaper wallpaper ,", log)
        self.assertIn("pic.jpg,cover", log)
        self.assertNotIn("clip.mp4", log)
        self.assertNotIn("preload", log)
        self.assertNotIn("unload", log)
        self.assertEqual(1, len(starts.read_text(encoding="utf-8").splitlines()))
        generated = (config_home / "hypr" / "hyprpaper.conf").read_text(encoding="utf-8")
        self.assertIn("wallpaper {", generated)
        self.assertIn("pic.jpg", generated)
        self.assertTrue((config_home.parent / "run" / "angelbg" / "current").is_file())

    def test_image_mode_uses_existing_config_and_running_hyprpaper(self):
        proc, log, starts, config_home = self.run_angelbg("image", with_config=True, hyprpaper_running=True)
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertIn("pic.jpg,cover", log)
        self.assertFalse(starts.exists(), "hyprpaper must not be started twice")
        self.assertIn("/keep/me.jpg", (config_home / "hypr" / "hyprpaper.conf").read_text(encoding="utf-8"))

    def test_background_mode_off_does_nothing(self):
        proc, log, starts, _config_home = self.run_angelbg("off")
        self.assertEqual(0, proc.returncode)
        self.assertNotIn("wallpaper", log)
        self.assertFalse(starts.exists())


class SingleInstanceTests(unittest.TestCase):
    def test_bar_file_lock_blocks_second_process(self):
        bar = load_bar_module()
        with tempfile.TemporaryDirectory() as tmp:
            old = os.environ.get("XDG_RUNTIME_DIR")
            os.environ["XDG_RUNTIME_DIR"] = tmp

            def restore():
                if old:
                    os.environ["XDG_RUNTIME_DIR"] = old
                else:
                    os.environ.pop("XDG_RUNTIME_DIR", None)

            self.addCleanup(restore)
            bar._BAR_LOCK_FD = None
            self.assertTrue(bar._acquire_instance_lock())
            self.addCleanup(lambda: os.close(bar._BAR_LOCK_FD) if bar._BAR_LOCK_FD is not None else None)
            code = (
                "import importlib.util\n"
                f"spec = importlib.util.spec_from_file_location('b', {str(BAR)!r})\n"
                "m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)\n"
                "print('LOCKED' if not m._acquire_instance_lock() else 'ACQUIRED')\n"
            )
            proc = subprocess.run(
                [sys.executable, "-c", code],
                env={**os.environ, "XDG_RUNTIME_DIR": tmp},
                capture_output=True,
                text=True,
                timeout=20,
            )
            self.assertEqual("LOCKED", proc.stdout.strip(), proc.stderr)

    def test_clipboard_watcher_has_lock(self):
        tools = (SUITE / "usr" / "share" / "angelos" / "tools" / "desktop_tools.py").read_text(
            encoding="utf-8"
        )
        self.assertIn("clip-watch.lock", tools)
        self.assertIn("fcntl.flock", tools)

    def test_services_are_executable(self):
        for script in (ANGELBG, SESSION, BINDIR / "angel-bar"):
            mode = script.stat().st_mode
            self.assertTrue(mode & stat.S_IXUSR, f"{script.name} must be executable")


if __name__ == "__main__":
    unittest.main()
