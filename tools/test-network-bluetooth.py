#!/usr/bin/env python3
"""Static tests for the network and Bluetooth TUI modules.

Uses mocked nmcli/bluetoothctl behavior so the tests run without network or
Bluetooth hardware. Run with:
    python3 tools/test-network-bluetooth.py
"""

from __future__ import annotations

import os
import stat
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

TUI_DIR = Path(__file__).resolve().parents[1] / "profile" / "airootfs" / "usr" / "share" / "angelos" / "tui"
sys.path.insert(0, str(TUI_DIR))

import bluetooth  # noqa: E402
import network  # noqa: E402


class FakeScreen:
    def __init__(self, answer: str | None = "s3cret"):
        self.answer = answer
        self.messages = []

    def prompt(self, *args, **kwargs):
        return self.answer

    def confirm(self, *args, **kwargs):
        return True

    def message(self, *args, **kwargs):
        self.messages.append(args)
        return True


class FakePrivileged:
    calls = []

    def __init__(self, screen):
        self.screen = screen

    def run(self, args, timeout=25, allow_prompt=True, input_text=None):
        FakePrivileged.calls.append((list(args), input_text))
        return 0, "ok", ""

    def root(self, args, timeout=60, allow_prompt=True, input_text=None):
        return self.run(args, timeout, allow_prompt, input_text)


class NetworkPasswordTests(unittest.TestCase):
    def setUp(self):
        FakePrivileged.calls = []

        def fake_run(args, timeout=15, input_text=None):
            if args[:3] == ["nmcli", "radio", "wifi"]:
                return 0, "enabled\n", ""
            if args[:3] == ["nmcli", "networking", "connectivity"]:
                return 0, "full\n", ""
            if "DEVICE,TYPE,STATE,CONNECTION" in args:
                return 0, "wlan0:wifi:disconnected:\neth0:ethernet:connected:Wired\n", ""
            if "NAME,UUID,TYPE,DEVICE" in args:
                return 0, "", ""
            if "IN-USE,SSID,SIGNAL,SECURITY" in args:
                return 0, " :TestNet:80:WPA2\n", ""
            return 0, "", ""

        patches = [
            mock.patch.object(network, "have", return_value=True),
            mock.patch.object(network, "run", side_effect=fake_run),
            mock.patch.object(network, "Privileged", FakePrivileged),
        ]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)

    def test_hidden_ssid_label_is_english(self):
        found = network.parse_wifi(" : :80:WPA2\n")
        self.assertEqual(found[0].ssid, "(hidden)")

    def test_password_is_sent_via_stdin_not_argv(self):
        screen = FakeScreen(answer="s3cret")
        app = network.NetworkApp(screen)
        wifi = network.Wifi("TestNet", 80, "WPA2", False)
        app.connect_wifi(wifi)
        self.assertTrue(FakePrivileged.calls)
        args, input_text = FakePrivileged.calls[-1]
        self.assertEqual(args[:6], ["nmcli", "--ask", "device", "wifi", "connect", "TestNet"])
        self.assertNotIn("s3cret", " ".join(args))
        self.assertEqual(input_text, "s3cret\n")

    def test_saved_connection_uses_uuid(self):
        screen = FakeScreen()
        app = network.NetworkApp(screen)
        app.saved = [network.SavedConnection("TestNet", "uuid-123", "802-11-wireless", "wan0")]
        app.connect_wifi(network.Wifi("TestNet", 80, "WPA2", False))
        args, input_text = FakePrivileged.calls[-1]
        self.assertEqual(args, ["nmcli", "connection", "up", "uuid-123"])
        self.assertIsNone(input_text)


FAKE_BLUETOOTHCTL = r'''#!/usr/bin/env python3
import sys, time
mode = MODE
mac = "AA:BB:CC:DD:EE:FF"
for raw in sys.stdin:
    line = raw.strip()
    if line.startswith("pair "):
        if mode == "pair_fail":
            print("Failed to pair: org.bluez.Error.AlreadyExists", flush=True)
        else:
            time.sleep(0.1)
            print("Pairing successful", flush=True)
    elif line.startswith("trust "):
        if mode == "trust_fail":
            print("Failed to trust: org.bluez.Error.Failed", flush=True)
        else:
            time.sleep(0.1)
            print(f"Changing {mac} trust succeeded", flush=True)
    elif line.startswith("connect "):
        if mode == "connect_fail":
            print("Failed to connect: org.bluez.Error.Failed", flush=True)
        elif mode != "pair_fail":
            time.sleep(0.6)
            print("Connection successful", flush=True)
    elif line.startswith("quit"):
        break
'''


class BluetoothPairTests(unittest.TestCase):
    def make_fake_bluetoothctl(self, mode: str) -> tempfile.TemporaryDirectory:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / "bluetoothctl"
        shebang, body = FAKE_BLUETOOTHCTL.split("\n", 1)
        path.write_text(f"{shebang}\nMODE = {mode!r}\n" + body)
        path.chmod(path.stat().st_mode | stat.S_IEXEC)
        return tmp

    def run_pair(self, mode: str):
        tmp = self.make_fake_bluetoothctl(mode)
        tmp_path = Path(tmp.name) / "bin"
        tmp_path.mkdir()
        (tmp_path / "bluetoothctl").symlink_to(Path(tmp.name) / "bluetoothctl")
        old_path = os.environ.get("PATH", "")
        os.environ["PATH"] = f"{tmp.name}:{old_path}"
        self.addCleanup(os.environ.__setitem__, "PATH", old_path)
        screen = FakeScreen()
        started = time.time()
        result = bluetooth.pair_session(screen, "AA:BB:CC:DD:EE:FF", "Test Device")
        return result, time.time() - started

    def test_pair_waits_for_pair_trust_and_connect(self):
        (success, message), elapsed = self.run_pair("ok")
        self.assertTrue(success)
        self.assertEqual(message, "Pairing successful")
        self.assertGreaterEqual(elapsed, 0.75)

    def test_pair_failure_is_reported(self):
        (success, message), _ = self.run_pair("pair_fail")
        self.assertFalse(success)
        self.assertIn("Failed to pair", message)

    def test_connect_failure_is_reported_after_pairing(self):
        (success, message), _ = self.run_pair("connect_fail")
        self.assertTrue(success)
        self.assertIn("connect failed", message)
        self.assertIn("Failed to connect", message)

    def test_trust_failure_is_reported(self):
        (success, message), _ = self.run_pair("trust_fail")
        self.assertTrue(success)
        self.assertIn("trust failed", message)


if __name__ == "__main__":
    unittest.main(verbosity=2)
