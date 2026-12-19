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

ROOT = Path(__file__).resolve().parents[1]
TUI_DIR = ROOT / "profile" / "airootfs" / "usr" / "share" / "angelos" / "tui"
BAR_DIR = ROOT / "profile" / "airootfs" / "usr" / "share" / "angelos" / "bar"
sys.path.insert(0, str(TUI_DIR))
sys.path.insert(0, str(BAR_DIR))

import bar_netbt  # noqa: E402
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


class StubRunner:
    """Command stub: maps a tuple of argv to (rc, stdout, stderr)."""

    def __init__(self, responses=None, default=(0, "", "")):
        self.responses = dict(responses or {})
        self.default = default
        self.calls = []

    def __call__(self, args, timeout=10.0, input_text=None):
        self.calls.append((list(args), input_text))
        return self.responses.get(tuple(args), self.default)

    def commands(self):
        return [args for args, _ in self.calls]

    def stdin(self):
        return [text for _, text in self.calls]


def make_backend(runner, sudo_prefix=None):
    return bar_netbt.NetBtBackend(
        runner=runner, have=lambda name: True,
        sudo_prefix=[] if sudo_prefix is None else sudo_prefix,
    )


SHOW_ONLINE = (
    "Controller 00:11:22:33:44:55 (Public)\n"
    "        Name: angelos\n"
    "        Alias: AngelOS\n"
    "        Powered: yes\n"
)


def wifi_state_responses(connected=True, radio="enabled"):
    state = "connected" if connected else "disconnected"
    connection = "HomeNet" if connected else ""
    responses = {
        ("nmcli", "radio", "wifi"): (0, f"{radio}\n", ""),
        ("nmcli", "-t", "-f", "DEVICE,TYPE,STATE,CONNECTION", "device", "status"):
            (0, f"wlan0:wifi:{state}:{connection}\neth0:ethernet:disconnected:\n", ""),
    }
    if connected:
        responses[("nmcli", "-t", "-f", "IN-USE,SSID,SIGNAL,SECURITY", "device", "wifi",
                   "list", "--rescan", "no")] = (0, "*:HomeNet:82:WPA2\n", "")
        responses[("nmcli", "-t", "-f", "IP4.ADDRESS", "device", "show", "wlan0")] = (
            0, "IP4.ADDRESS[1]:192.168.1.20/24\n", "")
    return responses


class BarWifiParserTests(unittest.TestCase):
    def test_escaped_colon_in_ssid_and_dedupe(self):
        text = "*:Cafe\\:Guest:72:WPA2\n :Cafe\\:Guest:40:WPA2\n :OpenNet:55:\n"
        networks = bar_netbt.parse_wifi_list(text)
        self.assertEqual([n.ssid for n in networks], ["Cafe:Guest", "OpenNet"])
        self.assertTrue(networks[0].active)
        self.assertEqual(networks[0].signal, 72)
        self.assertEqual(networks[0].security, "WPA2")
        self.assertTrue(networks[0].secured)
        self.assertFalse(networks[1].secured)
        self.assertEqual(networks[1].security, "--")

    def test_parse_wifi_list_sorts_active_then_signal(self):
        text = " :Alpha:30:WPA2\n :Beta:90:WPA2\n*:Gamma:10:WPA2\n"
        networks = bar_netbt.parse_wifi_list(text)
        self.assertEqual([n.ssid for n in networks], ["Gamma", "Beta", "Alpha"])

    def test_parse_saved_and_ip_and_device(self):
        saved = bar_netbt.parse_saved_wireless(
            "HomeNet:802-11-wireless\nWired:802-3-ethernet\nCafe\\:Guest:802-11-wireless\n")
        self.assertEqual(saved, {"HomeNet", "Cafe:Guest"})
        addresses = bar_netbt.parse_ip_addresses(
            "IP4.ADDRESS[1]:10.0.0.5/24\nIP4.ADDRESS[2]:10.0.1.5/24\nIP4.GATEWAY:10.0.0.1\n")
        self.assertEqual(addresses, ("10.0.0.5/24", "10.0.1.5/24"))
        device, state, connection = bar_netbt.find_wifi_device(
            "eth0:ethernet:connected:Wired\nwlan0:wifi:connected:HomeNet\n")
        self.assertEqual((device, state, connection), ("wlan0", "connected", "HomeNet"))
        self.assertEqual(bar_netbt.find_wifi_device("eth0:ethernet:connected:Wired\n"), ("", "", ""))

    def test_parse_bluetooth_helpers(self):
        values = bar_netbt.parse_bt_show(SHOW_ONLINE)
        self.assertEqual(values["Controller"], "00:11:22:33:44:55")
        self.assertEqual(values["Powered"], "yes")
        devices = bar_netbt.parse_bt_devices(
            "Device AA:BB:CC:DD:EE:FF Headphones\nDevice 11:22:33:44:55:66 Keyboard\nDevice bad\n")
        self.assertEqual(devices, [("AA:BB:CC:DD:EE:FF", "Headphones"),
                                   ("11:22:33:44:55:66", "Keyboard")])
        info = ("Device AA:BB:CC:DD:EE:FF (Public)\n"
                "        Alias: Headphones\n        Paired: yes\n"
                "        Trusted: no\n        Connected: no\n")
        device = bar_netbt.parse_bt_info(info, "aa:bb:cc:dd:ee:ff")
        self.assertEqual(device.mac, "AA:BB:CC:DD:EE:FF")
        self.assertEqual(device.display, "Headphones")
        self.assertTrue(device.paired)
        self.assertFalse(device.trusted)
        self.assertFalse(device.connected)


class BarWifiBackendTests(unittest.TestCase):
    def test_wifi_state_reports_ssid_signal_and_ip(self):
        runner = StubRunner(wifi_state_responses())
        state = make_backend(runner).wifi_state()
        self.assertTrue(state.available)
        self.assertEqual(state.radio, "enabled")
        self.assertEqual(state.device, "wlan0")
        self.assertTrue(state.connected)
        self.assertEqual(state.ssid, "HomeNet")
        self.assertEqual(state.signal, 82)
        self.assertEqual(state.ip, "192.168.1.20/24")
        text = bar_netbt.wifi_status_text(state)
        self.assertIn("HomeNet", text)
        self.assertIn("82%", text)
        self.assertIn("192.168.1.20/24", text)

    def test_wifi_state_disabled_and_missing_adapter(self):
        runner = StubRunner(wifi_state_responses(connected=False, radio="disabled"))
        state = make_backend(runner).wifi_state()
        self.assertFalse(state.connected)
        self.assertEqual(bar_netbt.wifi_status_text(state), "Wi-Fi is off")
        no_adapter = StubRunner({
            ("nmcli", "radio", "wifi"): (0, "enabled\n", ""),
            ("nmcli", "-t", "-f", "DEVICE,TYPE,STATE,CONNECTION", "device", "status"):
                (0, "eth0:ethernet:connected:Wired\n", ""),
        })
        state = make_backend(no_adapter).wifi_state()
        self.assertFalse(state.available)
        self.assertEqual(bar_netbt.wifi_status_text(state), "No Wi-Fi adapter found")

    def test_password_is_sent_via_stdin_not_argv_and_uses_sudo(self):
        runner = StubRunner({"("sudo", "-n", "nmcli", "--ask", "device", "wifi", "connect",
                              "CafeNet"): (0, "Device 'wlan0' successfully activated\n", "")})
        backend = make_backend(runner, sudo_prefix=["sudo", "-n"])
        ok, message = backend.connect_wifi("CafeNet", "s3cret")
        self.assertTrue(ok)
        self.assertEqual(message, "Connected to CafeNet")
        args, input_text = runner.calls[-1]
        self.assertEqual(args, ["sudo", "-n", "nmcli", "--ask", "device", "wifi", "connect",
                                "CafeNet"])
        self.assertNotIn("s3cret", " ".join(args))
        self.assertEqual(input_text, "s3cret\n")

    def test_open_network_has_no_ask_and_no_stdin(self):
        runner = StubRunner({("nmcli", "device", "wifi", "connect", "OpenNet"):
                             (0, "Device activated\n", "")})
        ok, _ = make_backend(runner).connect_wifi("OpenNet", None)
        self.assertTrue(ok)
        args, input_text = runner.calls[-1]
        self.assertEqual(args, ["nmcli", "device", "wifi", "connect", "OpenNet"])
        self.assertIsNone(input_text)

    def test_connect_failure_surfaces_nmcli_error(self):
        runner = StubRunner(default=(10, "",
            "Error: Connection activation failed: (7) Secrets were required, but not provided.\n"))
        ok, message = make_backend(runner).connect_wifi("CafeNet", "wrong")
        self.assertFalse(ok)
        self.assertIn("Secrets were required", message)
        self.assertNotIn("wrong", message)

    def test_scan_marks_saved_and_retries_without_rescan(self):
        runner = StubRunner({
            ("nmcli", "-t", "-f", "IN-USE,SSID,SIGNAL,SECURITY", "device", "wifi", "list",
             "--rescan", "yes"): (10, "", "Error: Scanning not allowed immediately following previous scan."),
            ("nmcli", "-t", "-f", "IN-USE,SSID,SIGNAL,SECURITY", "device", "wifi", "list"):
                (0, " :Cafe\\:Guest:72:WPA2\n :OpenNet:55:\n", ""),
            ("nmcli", "-t", "-f", "NAME,TYPE", "connection", "show"):
                (0, "Cafe\\:Guest:802-11-wireless\nWired:802-3-ethernet\n", ""),
        })
        networks, error = make_backend(runner).wifi_networks(rescan=True)
        self.assertEqual(error, "")
        self.assertEqual(len(networks), 2)
        self.assertTrue(networks[0].saved)
        self.assertFalse(networks[1].saved)
        self.assertIn("--rescan", runner.commands()[0])
        self.assertNotIn("--rescan", runner.commands()[1])

    def test_scan_error_is_reported(self):
        runner = StubRunner(default=(10, "", "Error: NetworkManager is not running.\n"))
        networks, error = make_backend(runner).wifi_networks(rescan=False)
        self.assertEqual(networks, [])
        self.assertIn("NetworkManager is not running", error)

    def test_disconnect_requires_connection_and_uses_device(self):
        responses = wifi_state_responses(connected=False)
        runner = StubRunner(responses)
        ok, message = make_backend(runner).disconnect_wifi()
        self.assertFalse(ok)
        self.assertEqual(message, "Wi-Fi is not connected")
        self.assertNotIn(["nmcli", "device", "disconnect", "wlan0"], runner.commands())

        responses = wifi_state_responses(connected=True)
        responses[("sudo", "-n", "nmcli", "device", "disconnect", "wlan0")] = (
            0, "Device 'wlan0' successfully disconnected.\n", "")
        runner = StubRunner(responses)
        ok, message = make_backend(runner, sudo_prefix=["sudo", "-n"]).disconnect_wifi()
        self.assertTrue(ok)
        self.assertEqual(message, "Disconnected")
        self.assertIn(["sudo", "-n", "nmcli", "device", "disconnect", "wlan0"],
                      runner.commands())

    def test_radio_toggle(self):
        runner = StubRunner({("nmcli", "radio", "wifi", "off"): (0, "", "")})
        ok, message = make_backend(runner).set_wifi_radio(False)
        self.assertTrue(ok)
        self.assertEqual(message, "Wi-Fi off")
        self.assertEqual(runner.commands(), [["nmcli", "radio", "wifi", "off"]])
        failure = StubRunner(default=(1, "", "Error: not authorized to disable Wi-Fi.\n"))
        ok, message = make_backend(failure).set_wifi_radio(True)
        self.assertFalse(ok)
        self.assertIn("not authorized", message)

    def test_row_text(self):
        net = bar_netbt.WifiNetwork("HomeNet", 80, "WPA2", active=True, saved=True)
        self.assertEqual(bar_netbt.wifi_row_text(net), "HomeNet  ·  80%  ·  WPA2  ·  connected")
        open_net = bar_netbt.WifiNetwork("OpenNet", 40, "--")
        self.assertEqual(bar_netbt.wifi_row_text(open_net), "OpenNet  ·  40%  ·  open")


class BarBluetoothBackendTests(unittest.TestCase):
    def bt_responses(self, powered=True, service="active"):
        show = SHOW_ONLINE if powered else SHOW_ONLINE.replace("Powered: yes", "Powered: no")
        responses = {
            ("bluetoothctl", "show"): (0, show, ""),
            ("systemctl", "is-active", "bluetooth"): (0, f"{service}\n", ""),
        }
        if powered:
            responses[("bluetoothctl", "devices", "Connected")] = (
                0, "Device AA:BB:CC:DD:EE:FF Headphones\n", "")
        return responses

    def test_bt_state_ok_and_off(self):
        runner = StubRunner(self.bt_responses())
        state = make_backend(runner).bt_state()
        self.assertTrue(state.available)
        self.assertTrue(state.powered)
        self.assertTrue(state.service_active)
        self.assertEqual(state.alias, "AngelOS")
        self.assertEqual(state.mac, "00:11:22:33:44:55")
        self.assertEqual(state.connected_name, "Headphones")
        self.assertEqual(bar_netbt.bt_status_text(state), "On · Connected: Headphones")

        runner = StubRunner(self.bt_responses(powered=False))
        state = make_backend(runner).bt_state()
        self.assertTrue(state.available)
        self.assertFalse(state.powered)
        self.assertEqual(bar_netbt.bt_status_text(state), "Off")

    def test_bt_state_without_adapter_or_service(self):
        runner = StubRunner({
            ("bluetoothctl", "show"): (1, "No default controller available\n", ""),
            ("systemctl", "is-active", "bluetooth"): (3, "inactive\n", ""),
        })
        state = make_backend(runner).bt_state()
        self.assertFalse(state.available)
        self.assertEqual(bar_netbt.bt_status_text(state), "Bluetooth service is stopped")
        runner = StubRunner({
            ("bluetoothctl", "show"): (1, "No default controller available\n", ""),
            ("systemctl", "is-active", "bluetooth"): (0, "active\n", ""),
        })
        self.assertEqual(bar_netbt.bt_status_text(make_backend(runner).bt_state()),
                         "No Bluetooth adapter found")

    def test_scan_when_powered_off_does_not_run_scan(self):
        runner = StubRunner(self.bt_responses(powered=False))
        devices, error = make_backend(runner).bt_scan(6)
        self.assertEqual(devices, [])
        self.assertEqual(error, "Bluetooth is off")
        self.assertFalse(any("scan" in args for args in runner.commands()))

    def test_scan_lists_devices_and_power_on_starts_stopped_service(self):
        responses = self.bt_responses()
        info_text = ("Device AA:BB:CC:DD:EE:FF (Public)\n        Alias: Headphones\n"
                     "        Paired: yes\n        Trusted: yes\n        Connected: no\n")
        responses.update({
            ("bluetoothctl", "--timeout", "6", "scan", "on"): (0, "Discovery started\n", ""),
            ("bluetoothctl", "devices"): (0, "Device AA:BB:CC:DD:EE:FF Headphones\n", ""),
            ("bluetoothctl", "info", "AA:BB:CC:DD:EE:FF"): (0, info_text, ""),
        })
        runner = StubRunner(responses)
        devices, error = make_backend(runner).bt_scan(6)
        self.assertEqual(error, "")
        self.assertEqual(len(devices), 1)
        self.assertTrue(devices[0].paired)
        self.assertEqual(devices[0].display, "Headphones")
        self.assertEqual(bar_netbt.bt_row_text(devices[0]), "Headphones  ·  paired")
        self.assertIn(["bluetoothctl", "--timeout", "6", "scan", "on"], runner.commands())

        stopped = self.bt_responses(powered=True, service="inactive")
        stopped[("sudo", "-n", "systemctl", "start", "bluetooth")] = (0, "", "")
        stopped[("sudo", "-n", "bluetoothctl", "power", "on")] = (
            0, "Changing power on succeeded\n", "")
        runner = StubRunner(stopped)
        ok, message = make_backend(runner, sudo_prefix=["sudo", "-n"]).bt_power(True)
        self.assertTrue(ok)
        self.assertEqual(message, "Bluetooth on")
        commands = runner.commands()
        self.assertIn(["sudo", "-n", "systemctl", "start", "bluetooth"], commands)
        self.assertIn(["sudo", "-n", "bluetoothctl", "power", "on"], commands)
        self.assertLess(commands.index(["sudo", "-n", "systemctl", "start", "bluetooth"]),
                        commands.index(["sudo", "-n", "bluetoothctl", "power", "on"]))

    def test_pair_success_and_failure(self):
        responses = {
            ("bluetoothctl", "pair", "AA:BB:CC:DD:EE:FF"): (0, "Pairing successful\n", ""),
            ("bluetoothctl", "trust", "AA:BB:CC:DD:EE:FF"):
                (0, "Changing AA:BB:CC:DD:EE:FF trust succeeded\n", ""),
        }
        runner = StubRunner(responses)
        ok, message = make_backend(runner).bt_pair("AA:BB:CC:DD:EE:FF")
        self.assertTrue(ok)
        self.assertEqual(message, "Paired and trusted")
        self.assertEqual(runner.commands(), [
            ["bluetoothctl", "pair", "AA:BB:CC:DD:EE:FF"],
            ["bluetoothctl", "trust", "AA:BB:CC:DD:EE:FF"],
        ])

        failure = StubRunner({
            ("bluetoothctl", "pair", "AA:BB:CC:DD:EE:FF"):
                (1, "", "Failed to pair: org.bluez.Error.AuthenticationFailed\n"),
        })
        ok, message = make_backend(failure).bt_pair("AA:BB:CC:DD:EE:FF")
        self.assertFalse(ok)
        self.assertIn("Failed to pair", message)
        self.assertEqual(failure.commands(), [["bluetoothctl", "pair", "AA:BB:CC:DD:EE:FF"]])

        untrusted = StubRunner({
            ("bluetoothctl", "pair", "AA:BB:CC:DD:EE:FF"): (0, "Pairing successful\n", ""),
            ("bluetoothctl", "trust", "AA:BB:CC:DD:EE:FF"):
                (1, "", "Failed to trust: org.bluez.Error.Failed\n"),
        })
        ok, message = make_backend(untrusted).bt_pair("AA:BB:CC:DD:EE:FF")
        self.assertTrue(ok)
        self.assertIn("trust failed", message)

    def test_connect_and_disconnect(self):
        mac = "AA:BB:CC:DD:EE:FF"
        runner = StubRunner({
            ("bluetoothctl", "connect", mac): (0, "Connection successful\n", ""),
            ("bluetoothctl", "disconnect", mac): (0, "Successful disconnected\n", ""),
        })
        backend = make_backend(runner)
        self.assertEqual(backend.bt_connect(mac), (True, "Connected"))
        self.assertEqual(backend.bt_disconnect(mac), (True, "Disconnected"))

        failing = StubRunner({
            ("bluetoothctl", "connect", mac):
                (1, "", "Failed to connect: org.bluez.Error.Failed\n"),
            ("bluetoothctl", "disconnect", mac):
                (1, "", "Failed to disconnect: org.bluez.Error.NotConnected\n"),
        })
        backend = make_backend(failing)
        ok, message = backend.bt_connect(mac)
        self.assertFalse(ok)
        self.assertIn("Failed to connect", message)
        ok, message = backend.bt_disconnect(mac)
        self.assertFalse(ok)
        self.assertIn("Failed to disconnect", message)


class FakeWidget:
    """Minimal stand-in for the GTK widgets used by the control center."""

    def __init__(self):
        self.text = ""
        self.sensitive = True
        self.visible = True
        self.children = []
        self.style = set()

    def set_text(self, text):
        self.text = text

    def get_text(self):
        return self.text

    def set_sensitive(self, flag):
        self.sensitive = flag

    def get_children(self):
        return list(self.children)

    def remove(self, child):
        self.children.remove(child)

    def pack_start(self, child, *args):
        self.children.append(child)

    def show_all(self):
        self.visible = True

    def show(self):
        self.visible = True

    def hide(self):
        self.visible = False

    def grab_focus(self):
        pass

    def set_tooltip_text(self, text):
        pass

    def set_xalign(self, value):
        pass

    def set_line_wrap(self, flag):
        pass

    def set_max_width_chars(self, value):
        pass

    def get_style_context(self):
        return self

    def add_class(self, name):
        self.style.add(name)

    def remove_class(self, name):
        self.style.discard(name)


class BarUiFlowTests(unittest.TestCase):
    """Control center flows with stubbed widgets and a stubbed backend."""

    def make_ui(self):
        import bar_ui

        ui = bar_ui.BarUi.__new__(bar_ui.BarUi)
        ui.netbt = mock.Mock()
        ui.netbt.bt_devices.return_value = ([], "")
        ui.wifi_busy = False
        ui.bt_busy = False
        ui.pending_ssid = None
        ui.wifi_state = bar_netbt.WifiState(True, "enabled", "wlan0", False, "", None, ())
        ui.bt_state = bar_netbt.BtState(True, True, True, "AngelOS", "00:11:22:33:44:55", "", "")
        ui.wifi_networks = []
        ui.bt_devices = []
        ui.wifi_message_label = FakeWidget()
        ui.bt_message_label = FakeWidget()
        ui.wifi_password_box = FakeWidget()
        ui.wifi_password_box.visible = False
        ui.wifi_password_label = FakeWidget()
        ui.wifi_password_entry = FakeWidget()
        ui.wifi_password_actions = FakeWidget()
        ui.wifi_password_connect = FakeWidget()
        ui.wifi_password_cancel = FakeWidget()
        ui._render_net = lambda: None
        ui._refresh_status = lambda: None
        ui._refresh_net = lambda: None

        def run_bg(work, done):
            done(work())

        ui._run_bg = run_bg
        return ui

    def test_secured_network_opens_masked_password_form_and_connects(self):
        ui = self.make_ui()
        ui.netbt.connect_wifi.return_value = (True, "Connected to CafeNet")
        net = bar_netbt.WifiNetwork("CafeNet", 70, "WPA2")
        ui._wifi_choose(net)
        self.assertTrue(ui.wifi_password_box.visible)
        self.assertEqual(ui.pending_ssid, "CafeNet")
        self.assertIn("CafeNet", ui.wifi_password_label.text)
        self.assertTrue(ui.wifi_password_entry.visible)
        ui.netbt.connect_wifi.assert_not_called()

        ui.wifi_password_entry.set_text("")
        ui._wifi_connect_pending()
        ui.netbt.connect_wifi.assert_not_called()
        self.assertIn("password", ui.wifi_message_label.text.lower())
        self.assertIn("error-text", ui.wifi_message_label.style)

        ui.wifi_password_entry.set_text("s3cret")
        ui._wifi_connect_pending()
        ui.netbt.connect_wifi.assert_called_once_with("CafeNet", "s3cret")
        self.assertEqual(ui.wifi_password_entry.text, "")
        self.assertFalse(ui.wifi_password_box.visible)
        self.assertIsNone(ui.pending_ssid)
        self.assertEqual(ui.wifi_message_label.text, "Connected to CafeNet")
        self.assertIn("ok-text", ui.wifi_message_label.style)

    def test_saved_open_and_active_networks(self):
        ui = self.make_ui()
        ui.netbt.connect_wifi.return_value = (True, "Connected to HomeNet")
        saved = bar_netbt.WifiNetwork("HomeNet", 80, "WPA2", saved=True)
        ui._wifi_choose(saved)
        ui.netbt.connect_wifi.assert_called_once_with("HomeNet", None)
        self.assertFalse(ui.wifi_password_box.visible)

        ui.netbt.connect_wifi.reset_mock()
        ui._wifi_choose(bar_netbt.WifiNetwork("OpenNet", 40, "--"))
        ui.netbt.connect_wifi.assert_called_once_with("OpenNet", None)

        ui.netbt.connect_wifi.reset_mock()
        ui._wifi_choose(bar_netbt.WifiNetwork("OpenNet", 40, "--", active=True))
        ui.netbt.connect_wifi.assert_not_called()
        self.assertIn("Already connected", ui.wifi_message_label.text)

    def test_cancel_hides_form_and_clears_password(self):
        ui = self.make_ui()
        ui._wifi_choose(bar_netbt.WifiNetwork("CafeNet", 70, "WPA2"))
        ui.wifi_password_entry.set_text("secret")
        ui._wifi_cancel_pending()
        self.assertEqual(ui.wifi_password_entry.text, "")
        self.assertFalse(ui.wifi_password_box.visible)
        self.assertIsNone(ui.pending_ssid)

    def test_bt_click_pairs_unpaired_then_connects(self):
        ui = self.make_ui()
        ui.netbt.bt_pair.return_value = (True, "Paired and trusted")
        ui.netbt.bt_connect.return_value = (True, "Connected")
        device = bar_netbt.BtDevice("AA:BB:CC:DD:EE:FF", "Headphones")
        ui._bt_choose(device)
        ui.netbt.bt_pair.assert_called_once_with("AA:BB:CC:DD:EE:FF")
        ui.netbt.bt_connect.assert_called_once_with("AA:BB:CC:DD:EE:FF")
        self.assertEqual(ui.bt_message_label.text, "Headphones connected")
        self.assertIn("ok-text", ui.bt_message_label.style)

        ui.netbt.reset_mock()
        ui.netbt.bt_connect.return_value = (True, "Connected")
        ui._bt_choose(bar_netbt.BtDevice("AA:BB:CC:DD:EE:FF", "Headphones", paired=True))
        ui.netbt.bt_pair.assert_not_called()
        ui.netbt.bt_connect.assert_called_once_with("AA:BB:CC:DD:EE:FF")

    def test_bt_click_disconnects_and_reports_errors(self):
        ui = self.make_ui()
        ui.netbt.bt_disconnect.return_value = (True, "Disconnected")
        device = bar_netbt.BtDevice("AA:BB:CC:DD:EE:FF", "Headphones", paired=True, connected=True)
        ui._bt_choose(device)
        ui.netbt.bt_disconnect.assert_called_once_with("AA:BB:CC:DD:EE:FF")
        self.assertEqual(ui.bt_message_label.text, "Disconnected")

        ui.netbt.reset_mock()
        ui.netbt.bt_pair.return_value = (False, "Failed to pair: org.bluez.Error.AuthenticationFailed")
        ui._bt_choose(bar_netbt.BtDevice("11:22:33:44:55:66", "Keyboard"))
        ui.netbt.bt_pair.assert_called_once_with("11:22:33:44:55:66")
        ui.netbt.bt_connect.assert_not_called()
        self.assertIn("Failed to pair", ui.bt_message_label.text)
        self.assertIn("error-text", ui.bt_message_label.style)

    def test_bt_scan_when_off_shows_hint_without_scanning(self):
        ui = self.make_ui()
        ui.bt_state = bar_netbt.BtState(True, True, False, "AngelOS", "00:11:22:33:44:55", "", "")
        ui._bt_scan()
        ui.netbt.bt_scan.assert_not_called()
        self.assertIn("Bluetooth is off", ui.bt_message_label.text)

    def test_bar_ui_imports_without_gtk_and_hides_password_entry(self):
        import bar_ui

        source = (BAR_DIR / "bar_ui.py").read_text(encoding="utf-8")
        self.assertIn("import bar_netbt as netbt", source)
        self.assertIn("self.wifi_password_entry.set_visibility(False)", source)
        self.assertTrue(hasattr(bar_ui.BarUi, "_wifi_scan"))
        self.assertTrue(hasattr(bar_ui.BarUi, "_wifi_connect_pending"))
        self.assertTrue(hasattr(bar_ui.BarUi, "_bt_choose"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
