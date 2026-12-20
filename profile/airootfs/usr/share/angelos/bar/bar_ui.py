"""AngelOS! Bar - Bluetooth, audio-profile and refresh extensions.

Window and control-center layout live in bar_ui_core.py. This module extends
BarUi with the Bluetooth audio profile controls, the unpair action and
background refresh logic so the GTK thread never waits for system commands.
"""

from __future__ import annotations

import bar_model as model
import bar_netbt as netbt
from bar_ui_core import *  # noqa: F401,F403
from bar_ui_core import (  # noqa: F401
    BarApplication, BarUi as _CoreBarUi, gtk_available, run_bar,
)

__all__ = ["BarUi", "BarApplication", "run_bar", "gtk_available"]


class BarUi(_CoreBarUi):
    """BarUi with Bluetooth audio profile controls and off-thread refresh."""

    def _build_bluetooth_section(self, panel):
        Gtk = self.Gtk
        panel.pack_start(self._section_title("Bluetooth"), False, False, 0)
        self.bt_status_label = self._css_class(Gtk.Label(label="--"), "dim-soft")
        self.bt_status_label.set_xalign(0)
        self.bt_status_label.set_line_wrap(True)
        self.bt_status_label.set_max_width_chars(40)
        panel.pack_start(self.bt_status_label, False, False, 0)
        profile_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6,
                              homogeneous=True)
        self.bt_profile_buttons = {}
        for key, label, tip in (
                ("a2dp", "A2DP", "High-quality stereo audio (A2DP)"),
                ("hfp", "HSP/HFP", "Headset profile with microphone")):
            button = Gtk.Button(label=label)
            button.set_relief(Gtk.ReliefStyle.NONE)
            self._css_class(button, "tile")
            button.set_sensitive(False)
            button.set_tooltip_text(tip)
            button.connect("clicked", lambda _b, pref=key: self._bt_set_profile(pref))
            profile_row.pack_start(button, True, True, 0)
            self.bt_profile_buttons[key] = button
        panel.pack_start(profile_row, False, False, 0)
        actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6,
                          homogeneous=True)
        self.bt_scan_button = Gtk.Button(label="Scan")
        self.bt_scan_button.set_relief(Gtk.ReliefStyle.NONE)
        self._css_class(self.bt_scan_button, "tile")
        self.bt_scan_button.set_tooltip_text("Scan for Bluetooth devices")
        self.bt_scan_button.connect("clicked", lambda *_a: self._bt_scan())
        actions.pack_start(self.bt_scan_button, True, True, 0)
        panel.pack_start(actions, False, False, 0)
        self.bt_list_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        panel.pack_start(self._list_scroller(self.bt_list_box), False, False, 0)
        self.bt_message_label = self._css_class(Gtk.Label(label=""), "dim")
        self.bt_message_label.set_xalign(0)
        self.bt_message_label.set_line_wrap(True)
        self.bt_message_label.set_max_width_chars(40)
        panel.pack_start(self.bt_message_label, False, False, 0)

    def _refresh_status(self):
        """Collect status off the GTK thread; coalesce overlapping requests."""
        if getattr(self, "_status_refreshing", False):
            self._status_refresh_pending = True
            return
        self._status_refreshing = True
        probe = self.probe

        def work():
            return probe.probe_status(), probe.wifi_enabled()

        def finish():
            self._status_refreshing = False
            pending = getattr(self, "_status_refresh_pending", False)
            self._status_refresh_pending = False
            if pending:
                self._refresh_status()

        def done(result):
            if result is not None:
                state, wifi_on = result
                self._apply_status(state, wifi_on)
            finish()

        def fail(error):
            self._set_message(self.action_message_label,
                              f"Status check failed: {error}", "error")
            finish()

        self._run_bg(work, done, fail)

    def _apply_status(self, state, wifi_on):
        self.state = state
        self.wifi_on = wifi_on
        self.bt_on = state.bluetooth.powered
        items = model.status_items(state)
        self._render_status(items)
        self.volume_value.set_text("Muted" if state.volume.muted else
                                   (f"{state.volume.percent}%"
                                    if state.volume.percent is not None else "--"))
        self.mute_label.set_text(ICONS["volume-mute"] if state.volume.muted
                                 else ICONS["volume"])
        if state.volume.percent is not None:
            self._updating = True
            self.volume_scale.set_value(state.volume.percent)
            self._updating = False
        bright = state.brightness
        if bright.available and bright.percent is not None:
            self.brightness_section.show()
            self.brightness_value.set_text(f"{bright.percent}%")
            if self._pending_brightness is None:
                self._updating = True
                self.brightness_scale.set_value(bright.percent)
                self._updating = False
        else:
            self.brightness_section.hide()
        self._render_toggles()
        self._update_battery(state.battery)
        self._update_brightness_persistence(bright)

    def _refresh_net(self):
        """Collect Wi-Fi/Bluetooth state off the GTK thread."""
        if getattr(self, "_net_refreshing", False):
            self._net_refresh_pending = True
            return
        self._net_refreshing = True
        netbt_backend = self.netbt

        def work():
            return netbt_backend.wifi_state(), netbt_backend.bt_state()

        def finish():
            self._net_refreshing = False
            pending = getattr(self, "_net_refresh_pending", False)
            self._net_refresh_pending = False
            if pending:
                self._refresh_net()

        def done(result):
            if result is not None:
                self.wifi_state, self.bt_state = result
                self.wifi_on = self.wifi_state.radio == "enabled"
                self.bt_on = self.bt_state.powered
                self._render_toggles()
                self._render_net()
            finish()

        def fail(error):
            self._set_message(self.wifi_message_label,
                              f"Network check failed: {error}", "error")
            finish()

        self._run_bg(work, done, fail)

    def _render_net(self):
        self.wifi_status_label.set_text(netbt.wifi_status_text(self.wifi_state))
        self.bt_status_label.set_text(netbt.bt_status_text(self.bt_state))
        wifi_usable = self.wifi_state.available and self.wifi_state.radio != "disabled"
        self.wifi_scan_button.set_sensitive(wifi_usable and not self.wifi_busy)
        self.wifi_disconnect_button.set_sensitive(self.wifi_state.connected and not self.wifi_busy)
        self.bt_scan_button.set_sensitive(
            self.bt_state.available and self.bt_state.powered and not self.bt_busy)
        self._render_bt_profiles()
        self._render_wifi_list()
        self._render_bt_list()

    def _render_bt_profiles(self):
        buttons = getattr(self, "bt_profile_buttons", {})
        if not buttons:
            return
        audio = self.bt_state.audio
        connected = bool(self.bt_state.connected_mac)
        available = {"a2dp": audio.a2dp_available, "hfp": audio.headset_available}
        active = {"a2dp": netbt.is_a2dp_sink(audio.profile),
                  "hfp": netbt.is_headset_profile(audio.profile)}
        for key, button in buttons.items():
            button.set_sensitive(connected and available.get(key, False) and not self.bt_busy)
            context = button.get_style_context()
            if active.get(key, False):
                context.add_class("active")
            else:
                context.remove_class("active")

    def _render_bt_list(self):
        Gtk = self.Gtk
        for child in self.bt_list_box.get_children():
            self.bt_list_box.remove(child)
        if not self.bt_devices:
            hint = "Scanning ..." if self.bt_busy else "Press Scan to find devices."
            label = self._css_class(Gtk.Label(label=hint), "dim")
            label.set_xalign(0)
            label.set_line_wrap(True)
            label.set_max_width_chars(40)
            self.bt_list_box.pack_start(label, False, False, 0)
        else:
            for device in self.bt_devices[:12]:
                row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
                button = Gtk.Button(label=netbt.bt_row_text(device))
                button.set_relief(Gtk.ReliefStyle.NONE)
                self._css_class(button, "tile", "net-row")
                button.set_sensitive(not self.bt_busy)
                action = ("Disconnect" if device.connected
                          else ("Connect" if device.paired else "Pair and connect"))
                button.set_tooltip_text(action)
                button.connect("clicked", lambda _b, dev=device: self._bt_choose(dev))
                row.pack_start(button, True, True, 0)
                if device.paired:
                    forget = Gtk.Button(label="Unpair")
                    forget.set_relief(Gtk.ReliefStyle.NONE)
                    self._css_class(forget, "tile", "net-row")
                    forget.set_sensitive(not self.bt_busy)
                    forget.set_tooltip_text("Unpair this device")
                    forget.connect("clicked", lambda _b, dev=device: self._bt_forget(dev))
                    row.pack_start(forget, False, False, 0)
                self.bt_list_box.pack_start(row, False, False, 0)
        self.bt_list_box.show_all()

    def _bt_choose(self, device):
        if self.bt_busy:
            return
        if not self.bt_state.available:
            self._set_message(self.bt_message_label, netbt.bt_status_text(self.bt_state), "error")
            return
        if not self.bt_state.powered:
            self._set_message(self.bt_message_label, "Bluetooth is off. Turn it on first.", "warn")
            return
        self.bt_busy = True
        action = ("Disconnecting from" if device.connected
                  else ("Connecting to" if device.paired else "Pairing with"))
        self._set_message(self.bt_message_label, f"{action} {device.display} ...", "dim")
        self._render_net()

        def work():
            if device.connected:
                ok, message = self.netbt.bt_disconnect(device.mac)
            elif not device.paired:
                ok, message = self.netbt.bt_pair(device.mac)
                if ok:
                    connected, connect_message = self.netbt.bt_connect(device.mac)
                    if connected:
                        message = f"{device.display} connected"
                    else:
                        ok, message = False, f"{message}, but connect failed: {connect_message}"
            else:
                ok, message = self.netbt.bt_connect(device.mac)
                if ok:
                    message = f"{device.display} connected"
            devices, _ = self.netbt.bt_devices()
            return ok, message, devices

        def done(result):
            self.bt_busy = False
            if result is None:
                ok, message, devices = False, "Bluetooth action failed", None
            else:
                ok, message, devices = result
            if devices is not None:
                self.bt_devices = devices
            self._refresh_status()
            self._refresh_net()
            self._set_message(self.bt_message_label, message, "ok" if ok else "error")

        self._run_bg(work, done)

    def _bt_set_profile(self, preference: str):
        if self.bt_busy:
            return
        mac = self.bt_state.connected_mac
        if not mac or not self.bt_state.connected_name:
            self._set_message(self.bt_message_label,
                              "Connect a Bluetooth audio device first.", "warn")
            return
        self.bt_busy = True
        self._set_message(self.bt_message_label, "Switching audio profile ...", "dim")
        self._render_net()

        def work():
            ok, message = self.netbt.bt_set_profile(mac, preference)
            devices, _ = self.netbt.bt_devices()
            return ok, message, devices

        def done(result):
            self.bt_busy = False
            if result is None:
                ok, message, devices = False, "Could not change the audio profile", None
            else:
                ok, message, devices = result
            if devices is not None:
                self.bt_devices = devices
            self._refresh_status()
            self._refresh_net()
            self._set_message(self.bt_message_label, message, "ok" if ok else "error")

        self._run_bg(work, done)

    def _bt_forget(self, device):
        if self.bt_busy:
            return
        self.bt_busy = True
        self._set_message(self.bt_message_label, f"Unpairing {device.display} ...", "dim")
        self._render_net()

        def work():
            if device.connected:
                self.netbt.bt_disconnect(device.mac)
            ok, message = self.netbt.bt_forget(device.mac)
            devices, _ = self.netbt.bt_devices()
            if ok:
                message = f"{device.display} removed"
            return ok, message, devices

        def done(result):
            self.bt_busy = False
            if result is None:
                ok, message, devices = False, "Could not remove the device", None
            else:
                ok, message, devices = result
            if devices is not None:
                self.bt_devices = devices
            self._refresh_status()
            self._refresh_net()
            self._set_message(self.bt_message_label, message, "ok" if ok else "error")

        self._run_bg(work, done)


# BarApplication (in bar_ui_core) constructs BarUi from its module globals.
import bar_ui_core as _core  # noqa: E402

_core.BarUi = BarUi
