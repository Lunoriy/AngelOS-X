#!/usr/bin/env python3
"""Bluetooth control center UI flow tests with stubbed widgets and backend.

Uses mocked bluetoothctl/backend behavior so the tests run without network or
Bluetooth hardware. Run with:
    python3 tools/test-bluetooth-ui.py
"""

from __future__ import annotations

import sys
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
BAR_DIR = ROOT / "packages" / "angelos-suite" / "rootfs" / "usr" / "share" / "angelos" / "bar"
sys.path.insert(0, str(BAR_DIR))

import bar_netbt  # noqa: E402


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

    def test_bt_adapter_missing_blocks_action(self):
        ui = self.make_ui()
        ui.bt_state = bar_netbt.BtState(False, True, False, "", "", "", "")
        ui._bt_choose(bar_netbt.BtDevice("AA:BB:CC:DD:EE:FF", "Headphones", paired=True))
        ui.netbt.bt_connect.assert_not_called()
        self.assertIn("No Bluetooth adapter found", ui.bt_message_label.text)
        self.assertIn("error-text", ui.bt_message_label.style)

        ui = self.make_ui()
        ui.bt_state = bar_netbt.BtState(False, False, False, "", "", "", "")
        ui._bt_choose(bar_netbt.BtDevice("AA:BB:CC:DD:EE:FF", "Headphones", paired=True))
        self.assertIn("Bluetooth service is stopped", ui.bt_message_label.text)

    def test_bt_paired_device_connect_error_is_clear(self):
        ui = self.make_ui()
        ui.netbt.bt_connect.return_value = (False, "Device is no longer available. Scan again.")
        device = bar_netbt.BtDevice("AA:BB:CC:DD:EE:FF", "Headphones", paired=True)
        ui._bt_choose(device)
        ui.netbt.bt_pair.assert_not_called()
        ui.netbt.bt_connect.assert_called_once_with("AA:BB:CC:DD:EE:FF")
        self.assertIn("no longer available", ui.bt_message_label.text)
        self.assertIn("error-text", ui.bt_message_label.style)

    def test_bt_profile_switch_requires_connection_and_calls_backend(self):
        ui = self.make_ui()
        ui.bt_state = bar_netbt.BtState(
            True, True, True, "AngelOS", "00:11:22:33:44:55",
            "AA:BB:CC:DD:EE:FF", "Headphones",
            bar_netbt.BtAudioState("bluez_card.AA_BB_CC_DD_EE_FF", "a2dp-sink",
                                   ("a2dp-sink", "headset-head-unit"), 60, False))
        ui.netbt.bt_set_profile.return_value = (True, "Audio profile: HSP/HFP")
        ui._bt_set_profile("hfp")
        ui.netbt.bt_set_profile.assert_called_once_with("AA:BB:CC:DD:EE:FF", "hfp")
        self.assertEqual(ui.bt_message_label.text, "Audio profile: HSP/HFP")
        self.assertIn("ok-text", ui.bt_message_label.style)

        ui = self.make_ui()
        ui._bt_set_profile("a2dp")
        ui.netbt.bt_set_profile.assert_not_called()
        self.assertIn("Connect a Bluetooth audio device first", ui.bt_message_label.text)

    def test_bt_forget_disconnects_then_removes(self):
        ui = self.make_ui()
        device = bar_netbt.BtDevice("AA:BB:CC:DD:EE:FF", "Headphones",
                                    paired=True, connected=True)
        ui.netbt.bt_disconnect.return_value = (True, "Disconnected")
        ui.netbt.bt_forget.return_value = (True, "Device removed")
        ui._bt_forget(device)
        ui.netbt.bt_disconnect.assert_called_once_with("AA:BB:CC:DD:EE:FF")
        ui.netbt.bt_forget.assert_called_once_with("AA:BB:CC:DD:EE:FF")
        self.assertEqual(ui.bt_message_label.text, "Headphones removed")
        self.assertIn("ok-text", ui.bt_message_label.style)

    def test_run_bg_runs_work_off_ui_thread_without_traceback(self):
        import threading
        import bar_ui

        ui = bar_ui.BarUi.__new__(bar_ui.BarUi)
        callbacks = []

        class FakeGLib:
            @staticmethod
            def idle_add(callback):
                callbacks.append(callback)
                return 1

        ui.GLib = FakeGLib
        main_thread = threading.current_thread().ident
        worker = {}
        seen = {}

        def work():
            worker["id"] = threading.current_thread().ident
            time.sleep(0.02)
            return "done"

        ui._run_bg(work, lambda result: seen.setdefault("ok", result))
        self.assertEqual(seen, {})  # work must not run inline on the UI thread
        deadline = time.time() + 2
        while not callbacks and time.time() < deadline:
            time.sleep(0.005)
        self.assertTrue(callbacks)
        callbacks[0]()
        self.assertEqual(seen["ok"], "done")
        self.assertNotEqual(worker["id"], main_thread)

        callbacks.clear()

        def boom():
            raise RuntimeError("boom")

        ui._run_bg(boom, lambda result: seen.setdefault("error", result))
        deadline = time.time() + 2
        while not callbacks and time.time() < deadline:
            time.sleep(0.005)
        self.assertTrue(callbacks)
        callbacks[0]()
        self.assertIsNone(seen["error"])

    def test_bar_ui_imports_without_gtk_and_hides_password_entry(self):
        import bar_ui

        source = "\n".join(
            (BAR_DIR / name).read_text(encoding="utf-8")
            for name in ("bar_ui.py", "bar_ui_core.py")
        )
        self.assertIn("import bar_netbt as netbt", source)
        self.assertIn("self.wifi_password_entry.set_visibility(False)", source)
        self.assertTrue(hasattr(bar_ui.BarUi, "_wifi_scan"))
        self.assertTrue(hasattr(bar_ui.BarUi, "_wifi_connect_pending"))
        self.assertTrue(hasattr(bar_ui.BarUi, "_bt_choose"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
