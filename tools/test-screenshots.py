#!/usr/bin/env python3
"""Offline tests for the QEMU screenshot scene logic.

Uses fake guest, Hyprland session, VM and capture objects. No QEMU, ISO,
display or root access is needed.
"""
from __future__ import annotations

import base64
import json
import os
import re
import shlex
import socket
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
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
        self.last_info: dict = {}

    def capture(self, name: str, *, settle: float = 0.5) -> str:
        self.files.append(name)
        self.last_info = {
            "file": name, "width": 1280, "height": 800,
            "resolution": "1280x800", "bytes": 4096, "non_empty": True,
        }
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


class ManifestAndPublishTests(unittest.TestCase):
    def test_scene_run_records_verified_images_for_manifest(self) -> None:
        report = ShotReport()
        capture = FakeCapture()
        vm = FakeVm()
        with mock.patch.object(scenes.time, "sleep", lambda _s: None), \
                mock.patch.object(scenes, "HyprSession", FakeSession):
            scenes.run_desktop_scenes(FakeGuest(), vm, capture, report)
        by_scene = {image["scene"]: image for image in report.images}
        for scene in scenes.DESKTOP_SCENES:
            self.assertIn(scene, by_scene)
            self.assertTrue(by_scene[scene]["non_empty"])
            self.assertEqual(by_scene[scene]["resolution"], "1280x800")
        with tempfile.TemporaryDirectory() as tmp:
            path = report.write_manifest(Path(tmp), "PASS")
            manifest = json.loads(path.read_text())
        self.assertEqual(manifest["verdict"], "PASS")
        self.assertIn("desktop.png", [i["file"] for i in manifest["images"]])

    def test_publish_copies_only_pass_non_empty_and_updates_readme(self) -> None:
        from screenshots import publish
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            out = root / "out"
            out.mkdir()
            (out / "desktop.png").write_bytes(b"real-png")
            (out / "shell.png").write_bytes(b"blank-png")
            (out / "manifest.json").write_text(json.dumps({"images": [
                {"scene": "desktop (top bar)", "file": "desktop.png",
                 "status": "PASS", "non_empty": True},
                {"scene": "shell (kitty)", "file": "shell.png",
                 "status": "PASS", "non_empty": False},
                {"scene": "Yazi file manager", "file": "yazi.png",
                 "status": "FAIL", "non_empty": True},
            ]}))
            readme = root / "README.md"
            readme.write_text("# Project\n")
            images = root / "docs" / "images"
            result = publish.publish(out, readme, images)
            self.assertEqual(result["copied"], ["desktop.png"])
            self.assertTrue((images / "desktop.png").is_file())
            self.assertFalse((images / "shell.png").exists())
            self.assertFalse((images / "yazi.png").exists())
            text = readme.read_text()
            self.assertIn("![Desktop with the top bar](docs/images/desktop.png)", text)
            self.assertNotIn("Shell (kitty)", text)

    def test_publish_dry_run_changes_nothing(self) -> None:
        from screenshots import publish
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            out = root / "out"
            out.mkdir()
            (out / "desktop.png").write_bytes(b"real-png")
            (out / "manifest.json").write_text(json.dumps({"images": [
                {"scene": "desktop (top bar)", "file": "desktop.png",
                 "status": "PASS", "non_empty": True},
            ]}))
            readme = root / "README.md"
            readme.write_text("# Project\n")
            result = publish.publish(out, readme, root / "docs" / "images", dry_run=True)
            self.assertEqual(result["copied"], ["desktop.png"])
            self.assertFalse((root / "docs").exists())
            self.assertEqual(readme.read_text(), "# Project\n")


class QmpTests(unittest.TestCase):
    class FakeSock:
        def __init__(self, replies: list[dict]) -> None:
            payload = "".join(json.dumps(r) + "\n" for r in replies).encode()
            self.buf = bytearray(payload)
            self.sent: list[bytes] = []

        def recv(self, n: int) -> bytes:
            chunk = bytes(self.buf[:n])
            del self.buf[:n]
            return chunk

        def sendall(self, data: bytes) -> None:
            self.sent.append(data)

        def close(self) -> None:
            pass

    def test_qmp_key_events_order(self) -> None:
        from screenshots import qmp
        events = qmp.qmp_key_events("meta_l-spc")
        self.assertEqual([e["data"]["key"]["data"] for e in events],
                         ["meta_l", "spc", "spc", "meta_l"])
        self.assertEqual([e["data"]["down"] for e in events],
                         [True, True, False, False])

    def test_qmp_client_commands_over_existing_socket(self) -> None:
        from screenshots import qmp
        sock = self.FakeSock([
            {"QMP": {"version": {}, "capabilities": []}},
            {"return": {}},
            {"return": {}},
            {"return": "ok"},
            {"error": {"desc": "not supported"}},
            {"return": ""},
        ])
        client = qmp.QmpClient("/nonexistent/qmp.sock", sock=sock).connect()
        client.sendkey("meta_l-spc")
        client.hmp("mouse_button 1")
        client.sendkey("esc")
        sent = [json.loads(item.decode()) for item in sock.sent]
        self.assertEqual(sent[1]["execute"], "input-send-event")
        self.assertEqual(sent[2]["execute"], "human-monitor-command")
        self.assertEqual(sent[3]["execute"], "input-send-event")
        self.assertEqual(sent[4]["execute"], "human-monitor-command")
        self.assertIn("send-key esc", sent[4]["arguments"]["command-line"])

    def test_qemu_vm_adds_qmp_socket_only_when_enabled(self) -> None:
        from qemu_smoke import vm as vm_mod
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ovmf_code = root / "code.fd"
            ovmf_vars = root / "vars.fd"
            ovmf_code.write_bytes(b"code")
            ovmf_vars.write_bytes(b"vars")
            iso = root / "angelos.iso"
            iso.write_bytes(b"iso")
            work = root / "work"
            work.mkdir()
            esp = root / "esp.img"
            esp.write_bytes(b"esp")
            with mock.patch.object(vm_mod, "find_ovmf", return_value=(str(ovmf_code), str(ovmf_vars))):
                vm_qmp = vm_mod.QemuVm(iso=iso, esp=esp, work=work, out=root,
                                       mem_mb=1024, cpus=1, qmp=True)
                cmd = vm_qmp.build_cmd()
                self.assertIn("-qmp", cmd)
                self.assertIn(f"unix:{vm_qmp.qmp_sock},server=on,wait=off", cmd)
                vm_hmp = vm_mod.QemuVm(iso=iso, esp=esp, work=work, out=root,
                                       mem_mb=1024, cpus=1)
                self.assertNotIn("-qmp", vm_hmp.build_cmd())

    def test_hypr_session_prefers_qmp_for_input(self) -> None:
        from screenshots.session import HyprSession

        class FakeQmp:
            def __init__(self) -> None:
                self.keys: list[str] = []
                self.clicks: list[tuple[int, int]] = []

            def sendkey(self, keys: str) -> None:
                self.keys.append(keys)

            def click(self, x: int, y: int) -> None:
                self.clicks.append((x, y))

        class FakeVmQmp(FakeVm):
            def __init__(self) -> None:
                super().__init__()
                self.qmp = FakeQmp()

            def monitor(self, command: str, timeout: float = 15) -> str:
                raise AssertionError(f"HMP must not be used when QMP works: {command}")

        vm = FakeVmQmp()
        session = HyprSession(FakeGuest(), vm)
        with mock.patch("screenshots.session.time.sleep", lambda _s: None):
            session.sendkey("meta_l-spc")
            session.click(1250, 20)
        self.assertEqual(vm.qmp.keys, ["meta_l-spc"])
        self.assertEqual(vm.qmp.clicks, [(1250, 20)])


class WorkflowTests(unittest.TestCase):
    def test_workflow_skips_without_iso_and_uploads_artifact(self) -> None:
        workflow = (TOOLS.parent / ".github" / "workflows" / "screenshots.yml").read_text()
        self.assertIn("qemu-smoke-resolve.sh", workflow)
        self.assertIn("steps.resolve.outputs.skip == 'true'", workflow)
        self.assertIn("name: angelos-x-screenshots", workflow)
        self.assertIn("screenshots-out/*.png", workflow)
        self.assertIn("screenshots-out/manifest.json", workflow)
        self.assertNotIn("screenshots-out/screens/", workflow)

    def test_dry_run_writes_skip_summary_and_manifest(self) -> None:
        from screenshots import main as shots_main
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "out"
            with mock.patch.object(sys, "argv", ["screenshots.py", "--dry-run", "--out", str(out)]), \
                    redirect_stdout(StringIO()):
                rc = shots_main.main()
            self.assertEqual(rc, 0)
            self.assertIn("SKIP", (out / "summary.md").read_text())
            manifest = json.loads((out / "manifest.json").read_text())
            self.assertEqual(manifest["verdict"], "SKIP")
            self.assertEqual(manifest["images"], [])

    def test_resolver_without_iso_outputs_skip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            out = root / "out"
            gh_out = root / "gh-output.txt"
            env = dict(os.environ, OUT_DIR=str(out), GITHUB_OUTPUT=str(gh_out),
                       SUMMARY_TITLE="AngelOS! X screenshots", SKIP_LABEL="SKIP screenshots")
            env.pop("REPO", None)
            env.pop("GH_TOKEN", None)
            proc = subprocess.run(["bash", str(TOOLS / "qemu-smoke-resolve.sh")],
                                  env=env, capture_output=True, text=True, timeout=30)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn("skip=true", gh_out.read_text())
            self.assertIn("SKIP", (out / "skip-summary.md").read_text())
            self.assertIn("SKIP screenshots", (out / "serial.log").read_text())


if __name__ == "__main__":
    unittest.main()
