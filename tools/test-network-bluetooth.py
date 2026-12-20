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
SUITE = ROOT / "packages" / "angelos-suite" / "rootfs"
TUI_DIR = SUITE / "usr" / "share" / "angelos" / "tui"
BAR_DIR = SUITE / "usr" / "share" / "angelos" / "bar"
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


def make_backend(runner, sudo_prefix=None, have=None):
    return bar_netbt.NetBtBackend(
        runner=runner, have=have or (lambda name: True),
        sudo_prefix=[] if sudo_prefix is None else sudo_prefix,
        audio_probe_attempts=1, audio_probe_delay=0.0,
    )


SHOW_ONLINE = (
    "Controller 00:11:22:33:44:55 (Public)\n"
    "        Name: angelos\n"
    "        Alias: AngelOS\n"
    "        Powered: yes\n"
)
SHOW_OFFLINE = SHOW_ONLINE.replace("Powered: yes", "Powered: no")

PACTL_CARDS = (
    "Card #40\n"
    "\tName: alsa_card.pci-0000_00_1f.3\n"
    "\tProfiles:\n"
    "\t\toutput:analog-stereo: Analog Stereo (sinks: 1, sources: 0, available: yes)\n"
    "\tActive Profile: output:analog-stereo\n"
    "Card #51\n"
    "\tName: bluez_card.AA_BB_CC_DD_EE_FF\n"
    "\tProperties:\n"
    "\t\tdevice.bus = \"bluetooth\"\n"
    "\t\tdevice.string = \"AA:BB:CC:DD:EE:FF\"\n"
    "\tProfiles:\n"
    "\t\ta2dp-sink: High Fidelity Playback (A2DP Sink) (sinks: 1, sources: 0, priority: 40, available: yes)\n"
    "\t\theadset-head-unit: Headset Head Unit (HSP/HFP) (sinks: 1, sources: 1, priority: 30, available: yes)\n"
    "\t\toff: Off (sinks: 0, sources: 0, priority: 0, available: yes)\n"
    "\tActive Profile: headset-head-unit\n"
)
ONLY_HEADSET_CARDS = (
    "Card #51\n"
    "\tName: bluez_card.AA_BB_CC_DD_EE_FF\n"
    "\tProfiles:\n"
    "\t\theadset-head-unit: Headset Head Unit (HSP/HFP) (sinks: 1, sources: 1, available: yes)\n"
    "\tActive Profile: headset-head-unit\n"
)


def bt_ready_responses():
    return {
        ("systemctl", "is-active", "bluetooth"): (0, "active\n", ""),
        ("bluetoothctl", "show"): (0, SHOW_ONLINE, ""),
    }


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
        runner = StubRunner({("sudo", "-n", "nmcli", "--ask", "device", "wifi", "connect",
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


class BtProfileParserTests(unittest.TestCase):
    def test_parse_pactl_cards_and_find_card(self):
        cards = bar_netbt.parse_pactl_cards(PACTL_CARDS)
        self.assertEqual(len(cards), 2)
        card = bar_netbt.find_bt_card(cards, "aa:bb:cc:dd:ee:ff")
        self.assertIsNotNone(card)
        self.assertEqual(card.name, "bluez_card.AA_BB_CC_DD_EE_FF")
        self.assertEqual(card.address, "AA:BB:CC:DD:EE:FF")
        self.assertEqual(card.active_profile, "headset-head-unit")
        self.assertEqual(card.profile_names,
                         ("a2dp-sink", "headset-head-unit", "off"))
        self.assertIsNone(bar_netbt.find_bt_card(cards, "11:22:33:44:55:66"))
        self.assertEqual(bar_netbt.parse_pactl_cards(""), [])

    def test_choose_profiles_a2dp_and_headset_fallback(self):
        card = bar_netbt.find_bt_card(bar_netbt.parse_pactl_cards(PACTL_CARDS),
                                      "AA:BB:CC:DD:EE:FF")
        self.assertEqual(bar_netbt.choose_bt_profile(card, "a2dp"), "a2dp-sink")
        self.assertEqual(bar_netbt.choose_bt_profile(card, "hfp"), "headset-head-unit")
        self.assertEqual(bar_netbt.pick_a2dp_profile(["headset-head-unit"]), "")
        only_headset = bar_netbt.BtCard(
            "bluez_card.AA_BB_CC_DD_EE_FF", "AA:BB:CC:DD:EE:FF",
            (("headset-head-unit", True),), "headset-head-unit")
        self.assertEqual(bar_netbt.choose_bt_profile(only_headset, "a2dp"), "")
        self.assertEqual(bar_netbt.choose_bt_profile(only_headset, "hsp"),
                         "headset-head-unit")
        self.assertEqual(bar_netbt.bt_profile_label("a2dp-sink"), "A2DP")
        self.assertEqual(bar_netbt.bt_profile_label("a2dp_sink"), "A2DP")
        self.assertEqual(bar_netbt.bt_profile_label("headset-head-unit"), "HSP/HFP")


class BarBluetoothBackendTests(unittest.TestCase):
    def bt_responses(self, powered=True, service="active"):
        show = SHOW_ONLINE if powered else SHOW_OFFLINE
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

    def test_pair_success_uses_agent_session_and_trust(self):
        mac = "AA:BB:CC:DD:EE:FF"
        responses = bt_ready_responses()
        responses[("bluetoothctl",)] = (0, "Agent registered\nPairing successful\n", "")
        responses[("bluetoothctl", "trust", mac)] = (
            0, f"Changing {mac} trust succeeded\n", "")
        runner = StubRunner(responses)
        ok, message = make_backend(runner).bt_pair(mac)
        self.assertTrue(ok)
        self.assertEqual(message, "Paired and trusted")
        session = [call for call in runner.calls if call[0] == ["bluetoothctl"]]
        self.assertEqual(len(session), 1)
        script = session[0][1]
        self.assertIn("agent KeyboardDisplay", script)
        self.assertIn("default-agent", script)
        self.assertIn(f"pair {mac}", script)
        self.assertIn("yes\n", script)
        self.assertIn(["bluetoothctl", "trust", mac], runner.commands())

        untrusted = StubRunner({
            **bt_ready_responses(),
            ("bluetoothctl",): (0, "Pairing successful\n", ""),
            ("bluetoothctl", "trust", mac):
                (1, "", "Failed to trust: org.bluez.Error.Failed\n"),
        })
        ok, message = make_backend(untrusted).bt_pair(mac)
        self.assertTrue(ok)
        self.assertIn("trust failed", message)

    def test_pair_errors_are_clear(self):
        mac = "AA:BB:CC:DD:EE:FF"
        auth = {
            **bt_ready_responses(),
            ("bluetoothctl",): (1, "", "Failed to pair: org.bluez.Error.AuthenticationFailed\n"),
        }
        ok, message = make_backend(StubRunner(auth)).bt_pair(mac)
        self.assertFalse(ok)
        self.assertIn("authentication was rejected", message)

        passkey = {
            **bt_ready_responses(),
            ("bluetoothctl",): (1, "Confirm passkey 123456 (yes/no): ", ""),
        }
        ok, message = make_backend(StubRunner(passkey)).bt_pair(mac)
        self.assertFalse(ok)
        self.assertIn("Passkey confirmation", message)

        pin = {
            **bt_ready_responses(),
            ("bluetoothctl",): (1, "Enter PIN code: ", ""),
        }
        ok, message = make_backend(StubRunner(pin)).bt_pair(mac)
        self.assertFalse(ok)
        self.assertIn("PIN", message)

        already = {
            **bt_ready_responses(),
            ("bluetoothctl",): (0, "Failed to pair: org.bluez.Error.AlreadyExists\n", ""),
            ("bluetoothctl", "trust", mac): (0, "trust succeeded\n", ""),
        }
        ok, message = make_backend(StubRunner(already)).bt_pair(mac)
        self.assertTrue(ok)

        off = {
            ("systemctl", "is-active", "bluetooth"): (0, "active\n", ""),
            ("bluetoothctl", "show"): (0, SHOW_OFFLINE, ""),
        }
        runner = StubRunner(off)
        ok, message = make_backend(runner).bt_pair(mac)
        self.assertFalse(ok)
        self.assertEqual(message, "Bluetooth is off")
        self.assertNotIn(["bluetoothctl"], runner.commands())

    def test_connect_and_disconnect(self):
        mac = "AA:BB:CC:DD:EE:FF"
        responses = {
            **bt_ready_responses(),
            ("bluetoothctl", "connect", mac): (0, "Connection successful\n", ""),
            ("bluetoothctl", "disconnect", mac): (0, "Successful disconnected\n", ""),
        }
        runner = StubRunner(responses)
        backend = make_backend(runner)
        self.assertEqual(backend.bt_connect(mac), (True, "Connected"))
        self.assertEqual(backend.bt_disconnect(mac), (True, "Disconnected"))

        failing = StubRunner({
            **bt_ready_responses(),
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
        self.assertTrue(ok)
        self.assertEqual(message, "Already disconnected")

    def test_bt_state_reads_audio_profile_and_volume(self):
        responses = self.bt_responses()
        responses.update({
            ("pactl", "list", "cards"): (0, PACTL_CARDS, ""),
            ("wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@"): (0, "Volume: 0.60\n", ""),
        })
        state = make_backend(StubRunner(responses)).bt_state()
        self.assertEqual(state.audio.profile, "headset-head-unit")
        self.assertEqual(state.audio.profile_label, "HSP/HFP")
        self.assertEqual(state.audio.volume, 60)
        self.assertFalse(state.audio.muted)
        self.assertTrue(state.audio.a2dp_available)
        self.assertTrue(state.audio.headset_available)
        self.assertEqual(bar_netbt.bt_status_text(state),
                         "On · Connected: Headphones · HSP/HFP · 60%")

    def test_bt_connect_switches_to_a2dp_sink(self):
        mac = "AA:BB:CC:DD:EE:FF"
        responses = bt_ready_responses()
        responses.update({
            ("bluetoothctl", "connect", mac): (0, "Connection successful\n", ""),
            ("pactl", "list", "cards"): (0, PACTL_CARDS, ""),
            ("pactl", "set-card-profile", "bluez_card.AA_BB_CC_DD_EE_FF", "a2dp-sink"):
                (0, "", ""),
        })
        runner = StubRunner(responses)
        ok, message = make_backend(runner).bt_connect(mac)
        self.assertEqual((ok, message), (True, "Connected"))
        commands = runner.commands()
        set_cmd = ["pactl", "set-card-profile", "bluez_card.AA_BB_CC_DD_EE_FF", "a2dp-sink"]
        self.assertIn(set_cmd, commands)
        self.assertLess(commands.index(["bluetoothctl", "connect", mac]),
                        commands.index(set_cmd))

    def test_bt_connect_without_a2dp_profile_stays_hfp(self):
        mac = "AA:BB:CC:DD:EE:FF"
        responses = bt_ready_responses()
        responses.update({
            ("bluetoothctl", "connect", mac): (0, "Connection successful\n", ""),
            ("pactl", "list", "cards"): (0, ONLY_HEADSET_CARDS, ""),
        })
        runner = StubRunner(responses)
        ok, _ = make_backend(runner).bt_connect(mac)
        self.assertTrue(ok)
        self.assertFalse(any(args[:2] == ["pactl", "set-card-profile"]
                             for args in runner.commands()))

    def test_bt_connect_errors_off_missing_adapter_and_gone(self):
        mac = "AA:BB:CC:DD:EE:FF"
        off_runner = StubRunner({
            ("systemctl", "is-active", "bluetooth"): (0, "active\n", ""),
            ("bluetoothctl", "show"): (0, SHOW_OFFLINE, ""),
        })
        ok, message = make_backend(off_runner).bt_connect(mac)
        self.assertFalse(ok)
        self.assertEqual(message, "Bluetooth is off")
        self.assertNotIn(["bluetoothctl", "connect", mac], off_runner.commands())

        missing = StubRunner({
            ("systemctl", "is-active", "bluetooth"): (0, "active\n", ""),
            ("bluetoothctl", "show"): (1, "No default controller available\n", ""),
        })
        ok, message = make_backend(missing).bt_connect(mac)
        self.assertFalse(ok)
        self.assertEqual(message, "No Bluetooth adapter found")

        gone = StubRunner({
            **bt_ready_responses(),
            ("bluetoothctl", "connect", mac):
                (1, "", "Failed to connect: org.bluez.Error.Failed: "
                        f"Device {mac} not available\n"),
        })
        ok, message = make_backend(gone).bt_connect(mac)
        self.assertFalse(ok)
        self.assertIn("no longer available", message)

    def test_bt_set_profile_a2dp_hfp_and_errors(self):
        mac = "AA:BB:CC:DD:EE:FF"
        card = "bluez_card.AA_BB_CC_DD_EE_FF"
        active_a2dp = PACTL_CARDS.replace("Active Profile: headset-head-unit",
                                          "Active Profile: a2dp-sink")
        to_a2dp = StubRunner({
            ("pactl", "list", "cards"): (0, PACTL_CARDS, ""),
            ("pactl", "set-card-profile", card, "a2dp-sink"): (0, "", ""),
        })
        ok, message = make_backend(to_a2dp).bt_set_profile(mac, "a2dp")
        self.assertTrue(ok)
        self.assertIn("A2DP", message)
        self.assertIn(["pactl", "set-card-profile", card, "a2dp-sink"],
                      to_a2dp.commands())

        to_hfp = StubRunner({
            ("pactl", "list", "cards"): (0, active_a2dp, ""),
            ("pactl", "set-card-profile", card, "headset-head-unit"): (0, "", ""),
        })
        ok, message = make_backend(to_hfp).bt_set_profile(mac, "hfp")
        self.assertTrue(ok)
        self.assertIn("HSP/HFP", message)
        self.assertIn(["pactl", "set-card-profile", card, "headset-head-unit"],
                      to_hfp.commands())

        noop = StubRunner({("pactl", "list", "cards"): (0, active_a2dp, "")})
        ok, message = make_backend(noop).bt_set_profile(mac, "a2dp")
        self.assertTrue(ok)
        self.assertFalse(any(args[:2] == ["pactl", "set-card-profile"]
                             for args in noop.commands()))

        unavailable = StubRunner({("pactl", "list", "cards"): (0, ONLY_HEADSET_CARDS, "")})
        ok, message = make_backend(unavailable).bt_set_profile(mac, "a2dp")
        self.assertFalse(ok)
        self.assertIn("not available", message)

        missing = StubRunner({("pactl", "list", "cards"): (0, "", "")})
        ok, message = make_backend(missing).bt_set_profile(mac, "a2dp")
        self.assertFalse(ok)
        self.assertEqual(message, "No Bluetooth audio device found")

        no_pactl = make_backend(StubRunner(), have=lambda name: name != "pactl")
        ok, message = no_pactl.bt_set_profile(mac, "a2dp")
        self.assertFalse(ok)
        self.assertEqual(message, "pactl is not installed")

    def test_disconnect_gone_and_forget(self):
        mac = "AA:BB:CC:DD:EE:FF"
        gone = StubRunner({
            **bt_ready_responses(),
            ("bluetoothctl", "disconnect", mac):
                (1, "", "Failed to disconnect: org.bluez.Error.DoesNotExist\n"),
        })
        ok, message = make_backend(gone).bt_disconnect(mac)
        self.assertFalse(ok)
        self.assertIn("no longer available", message)

        forget = StubRunner({
            ("bluetoothctl", "remove", mac): (0, "Device has been removed\n", ""),
        })
        self.assertEqual(make_backend(forget).bt_forget(mac), (True, "Device removed"))
        self.assertIn(["bluetoothctl", "remove", mac], forget.commands())

        missing = StubRunner({
            ("bluetoothctl", "remove", mac):
                (1, "", f"Device {mac} not available\n"),
        })
        ok, message = make_backend(missing).bt_forget(mac)
        self.assertFalse(ok)
        self.assertIn("no longer available", message)


if __name__ == "__main__":
    unittest.main(verbosity=2)
