#!/usr/bin/env python3
"""Offline tests for the QEMU screenshot scene logic.

Uses fake guest, Hyprland session, VM and capture objects. No QEMU, ISO,
display or root access is needed.
"""
from __future__ import annotations

import base64
import re
import shlex
import sys
import unittest
from pathlib import Path
from unittest import mock

TOOLS = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS))

from screenshots import scenes  # noqa: E402
from screenshots.report import ShotReport  # noqa: E402

CLIP = "/usr/share/angelos/backgrounds/angelos-auriel.mp4"


class FakeCapture:
    def __init__(self) -> None:
        self.files: list[str] = []

    def capture(self, name: str, *, settle: float = 0.5) -> str:
        self.files.append(name)
        return name


class FakeVm:
    def __init__(self) -> None:
        self.proc = None
        self.patterns: list[str] = []

    def wait_for(self, pattern: str, timeout: float, start: int = 0):
        self.patterns.append(pattern)
        return True

    def monitor(self, command: str, timeout: float = 15) -> str:
        return ""

    def text(self) -> str:
        return ""


class FakeGuest:
    def __init__(self, *, clip: str = CLIP, hypr: bool = True,
                 headless: bool = True, installer_info: str = "",
                 login_ok: bool = True,
                 angelbootd: list[str] | None = None) -> None:
        self.clip = clip
        self.hypr = hypr
        self.headless = headless
        self.installer_info = installer_info
        self.login_ok = login_ok
        self.angelbootd = list(angelbootd or [""])
        self.commands: list[str] = []
        self.files: dict[str, str] = {}

    def run(self, command: str, timeout: float = 90) -> tuple[int, str]:
        self.commands.append(command)
        m = re.search(r"printf '%s' (\S+) \| base64 -d > (\S+) && chmod 755", command)
        if m:
            encoded = shlex.split(m.group(1))[0]
            path = shlex.split(m.group(2))[0]
            self.files[path] = base64.b64decode(encoded).decode("utf-8")
            return 0, ""
        if "pgrep -a Hyprland" in command:
            return 0, "123 Hyprland" if self.hypr else ""
        if "WLR_BACKENDS=headless" in command:
            return 0, "HEADLESS_RUNNING" if self.headless else "HEADLESS_EXITED"
        if "find /usr/share/angelos" in command:
            return 0, self.clip or ""
        if "background_opacity" in command:
            return 0, "background_opacity 0.82 dynamic_background_opacity yes"
        if "cat /run/angelos/mode" in command:
            return 0, self.installer_info
        if "pgrep -x angelbootd" in command:
            return 0, self.angelbootd.pop(0) if self.angelbootd else ""
        if "pgrep -af" in command:
            return 0, ""
        return 0, ""

    def login(self, *args, **kwargs) -> bool:
        return self.login_ok


class FakeSession:
    missing: set[str] = set()
    instances: list["FakeSession"] = []

    def __init__(self, guest, vm) -> None:
        self.guest = guest
        self.vm = vm
        self.signature = "test-signature"
        self.width = 1280
        self.height = 800
        self.dispatched: list[str] = []
        self.executed: list[str] = []
        self.keys: list[str] = []
        self.clicks: list[tuple[int, int]] = []
        FakeSession.instances.append(self)

    def connect(self, timeout: float = 90) -> bool:
        return True

    def layers(self) -> str:
        return "angelos-control\nangelos-launcher\n"

    def wait_for_layer(self, namespace: str, timeout: float = 6) -> bool:
        return True

    def find_client(self, *tokens: str) -> str | None:
        if any(token.lower() in self.missing for token in tokens):
            return None
        return "0xabc123"

    def wait_for_client(self, *tokens: str, timeout: float = 20) -> str | None:
        return self.find_client(*tokens)

    def exec_cmd(self, command: str) -> None:
        self.executed.append(command)

    def dispatch(self, action: str) -> None:
        self.dispatched.append(action)

    def sendkey(self, keys: str) -> None:
        self.keys.append(keys)

    def click(self, x: int, y: int) -> None:
        self.clicks.append((x, y))


class DesktopSceneTests(unittest.TestCase):
    def setUp(self) -> None:
        self.report = ShotReport()
        self.capture = FakeCapture()
        self.vm = FakeVm()
        self.sleep = mock.patch.object(scenes.time, "sleep", lambda _s: None)
        self.sleep.start()
        self.addCleanup(self.sleep.stop)
        FakeSession.instances.clear()

    def _run(self, guest: FakeGuest) -> None:
        with mock.patch.object(scenes, "HyprSession", FakeSession):
            scenes.run_desktop_scenes(guest, self.vm, self.capture, self.report)

    def _statuses(self) -> dict[str, str]:
        return {entry.name: entry.status for entry in self.report.scenes}

    def test_all_desktop_scenes_pass_with_clip(self) -> None:
        guest = FakeGuest()
        self._run(guest)
        statuses = self._statuses()
        for scene in scenes.DESKTOP_SCENES:
            self.assertEqual(statuses.get(scene), "PASS", scene)
        for name, _detail in scenes.OPTIONAL_SCENES:
            self.assertEqual(statuses.get(name), "SKIP", name)
        self.assertIn("terminal-glass.png", self.capture.files)
        self.assertIn("angel-vlc.png", self.capture.files)
        self.assertEqual(
            guest.files[scenes.VLC_LAUNCH_PATH],
            f"#!/bin/sh\nexec angel vlc {CLIP}\n",
        )
        self.assertIn(scenes.VLC_LAUNCH_PATH, FakeSession.instances[0].executed)
        self.assertIn(scenes.GLASS_TERMINAL_PATH, FakeSession.instances[0].executed)
        self.assertIn("l", FakeSession.instances[0].keys)
        entries = {entry.name: entry for entry in self.report.scenes}
        self.assertIn(CLIP, entries["AngelOS VLC (glass controller)"].detail)
        self.assertIn("background_opacity 0.82",
                      entries["terminal (glass, kitty + blur)"].detail)

    def test_vlc_scene_falls_back_to_empty_playlist(self) -> None:
        guest = FakeGuest(clip="")
        self._run(guest)
        self.assertEqual(
            guest.files[scenes.VLC_LAUNCH_PATH],
            "#!/bin/sh\nexec angel vlc\n",
        )
        entry = next(e for e in self.report.scenes
                     if e.name == "AngelOS VLC (glass controller)")
        self.assertEqual(entry.status, "PASS")
        self.assertIn("empty playlist", entry.detail)
        self.assertIn("angel-vlc.png", self.capture.files)

    def test_missing_vlc_window_is_reported_as_fail(self) -> None:
        FakeSession.missing = {"angel-vlc", "title: angelos vlc"}
        self.addCleanup(setattr, FakeSession, "missing", set())
        self._run(FakeGuest())
        entry = next(e for e in self.report.scenes
                     if e.name == "AngelOS VLC (glass controller)")
        self.assertEqual(entry.status, "FAIL")
        self.assertIn("no visible angel-vlc", entry.detail)
        self.assertNotIn("angel-vlc.png", self.capture.files)

    def test_missing_glass_terminal_is_reported_as_fail(self) -> None:
        FakeSession.missing = {"glassterminal"}
        self.addCleanup(setattr, FakeSession, "missing", set())
        self._run(FakeGuest())
        entry = next(e for e in self.report.scenes
                     if e.name == "terminal (glass, kitty + blur)")
        self.assertEqual(entry.status, "FAIL")
        self.assertIn("glass kitty window did not appear", entry.detail)
        self.assertNotIn("terminal-glass.png", self.capture.files)

    def test_headless_fallback_skips_all_desktop_scenes(self) -> None:
        self._run(FakeGuest(hypr=False))
        statuses = self._statuses()
        for scene in scenes.DESKTOP_SCENES:
            self.assertEqual(statuses.get(scene), "SKIP", scene)
        self.assertEqual(statuses.get("hyprland/headless fallback"), "PASS")
        self.assertIn("tty1-no-hyprland.png", self.capture.files)
        self.assertEqual(self.capture.files.count("angel-vlc.png"), 0)


class InstallerSceneTests(unittest.TestCase):
    def setUp(self) -> None:
        self.report = ShotReport()
        self.capture = FakeCapture()
        self.vm = FakeVm()
        self.sleep = mock.patch.object(scenes.time, "sleep", lambda _s: None)
        self.sleep.start()
        self.addCleanup(self.sleep.stop)

    def _run(self, guest: FakeGuest) -> None:
        with mock.patch.object(scenes, "Guest", lambda _vm, _report: guest):
            scenes.capture_installer_display(
                self.vm, self.capture, self.report, 300)

    def _entries(self) -> dict[str, object]:
        return {entry.name: entry for entry in self.report.scenes}

    def test_installer_boot_captures_splash_and_installer(self) -> None:
        guest = FakeGuest(
            installer_info=(
                "MODE=installer\n"
                "SPLASH_PATH=splash\n"
                "INSTALLER=123 bash /usr/share/angelos/tools/angelos-install-core\n"
            ),
        )
        self._run(guest)
        entries = self._entries()
        splash = entries["boot splash (static AngelBoot, angelos.boot=installer)"]
        installer = entries["installer screen (angelos.boot=installer, tty1)"]
        self.assertEqual(splash.status, "PASS")
        self.assertEqual(splash.files, ["boot-splash.png"])
        self.assertEqual(installer.status, "PASS")
        self.assertEqual(installer.files, ["installer.png"])
        self.assertEqual(entries["installer boot mode"].status, "PASS")
        self.assertEqual(entries["boot splash path"].status, "PASS")
        self.assertIn("angelos.boot=installer", entries["installer boot mode"].detail)
        self.assertEqual(self.capture.files, ["boot-splash.png", "installer.png"])

    def test_wrong_boot_mode_is_reported(self) -> None:
        guest = FakeGuest(installer_info="MODE=normal\nSPLASH_PATH=video\n")
        self._run(guest)
        entries = self._entries()
        self.assertEqual(entries["installer boot mode"].status, "FAIL")
        self.assertEqual(entries["boot splash path"].status, "FAIL")
        self.assertEqual(
            entries["installer screen (angelos.boot=installer, tty1)"].status,
            "FAIL",
        )

    def test_missing_kernel_fails_both_installer_scenes(self) -> None:
        bad_vm = FakeVm()
        bad_vm.wait_for = lambda pattern, timeout, start=0: None
        with mock.patch.object(scenes, "Guest", lambda _vm, _report: FakeGuest()):
            scenes.capture_installer_display(
                bad_vm, self.capture, self.report, 300)
        entries = self._entries()
        self.assertEqual(
            entries["boot splash (static AngelBoot, angelos.boot=installer)"].status,
            "FAIL",
        )
        self.assertEqual(
            entries["installer screen (angelos.boot=installer, tty1)"].status,
            "FAIL",
        )


class PlanTests(unittest.TestCase):
    def test_planned_scenes_include_new_surfaces(self) -> None:
        from screenshots.main import PLANNED_SCENES
        for scene in (
            "terminal (glass, kitty + blur)",
            "AngelOS VLC (glass controller)",
            "boot splash (static AngelBoot, angelos.boot=installer)",
            "installer screen (angelos.boot=installer, tty1)",
        ):
            self.assertIn(scene, PLANNED_SCENES)


if __name__ == "__main__":
    unittest.main()
