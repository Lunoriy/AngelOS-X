"""AngelOS! Bar - Bluetooth, audio-profile and refresh extensions.

Window and control-center layout live in bar_ui_core.py. This module extends
BarUi with the Bluetooth audio profile controls, the unpair action and
background refresh logic so the GTK thread never waits for system commands.
"""

from __future__ import annotations

import bar_model as model
import bar_netbt as netbt
import bar_power
import bar_print as printing
import bar_sysmon
import bar_update
from bar_ui_core import *  # noqa: F401,F403
from bar_ui_core import (  # noqa: F401
    BarApplication, BarUi as _CoreBarUi, gtk_available, run_bar,
)

__all__ = ["BarUi", "BarApplication", "run_bar", "gtk_available"]


class BarUi(bar_power.PowerProfilePanelMixin, bar_sysmon.SysmonPanelMixin, _CoreBarUi):
    """BarUi with Bluetooth audio profile controls, monitor panel and off-thread refresh."""

    def __init__(self, app, probe, server=None, monitor=None):
        self._init_power_profile()
        super().__init__(app, probe, server, monitor)
        self._init_sysmon()

    def _build_control_content(self, panel):
        super()._build_control_content(panel)
        self._build_sysmon_section(panel)
        panel.show_all()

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
        items.insert(0, bar_update.bar_item(self.updates.snapshot()))
        self._render_status(items)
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


    # --- printing section -------------------------------------------------

    def _init_printers(self):
        self.printers = printing.PrintBackend()
        self.printer_state = printing.PrintState()
        self.print_busy = False
        self._print_reading = False
        self._print_poll = 0
        self._print_signature: tuple = ()
        self._print_notice: tuple[str, str] = ("", "dim")
        self._printer_buttons: list[tuple[str, object]] = []
        self._job_buttons: list[tuple[str, object]] = []

    def _build_printers_section(self, panel):
        Gtk = self.Gtk
        panel.pack_start(self._section_title("Printing"), False, False, 0)
        self.print_status_label = self._css_class(Gtk.Label(label="--"), "dim-soft")
        self.print_status_label.set_xalign(0)
        self.print_status_label.set_line_wrap(True)
        self.print_status_label.set_max_width_chars(40)
        panel.pack_start(self.print_status_label, False, False, 0)
        self.printer_list_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        panel.pack_start(self._list_scroller(self.printer_list_box), False, False, 0)
        queue_title = self._css_class(Gtk.Label(label="Print queue"), "dim")
        queue_title.set_xalign(0)
        panel.pack_start(queue_title, False, False, 0)
        self.print_job_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        panel.pack_start(self._list_scroller(self.print_job_box), False, False, 0)
        add_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self.print_uri_entry = Gtk.Entry()
        self.print_uri_entry.set_placeholder_text("ipp://printer.local:631/ipp/print")
        self.print_uri_entry.set_tooltip_text("Printer address (ipp://, ipps://, socket://)")
        self.print_uri_entry.connect("activate", lambda *_a: self._print_add())
        self.print_add_button = Gtk.Button(label="Add")
        self.print_add_button.set_relief(Gtk.ReliefStyle.NONE)
        self._css_class(self.print_add_button, "tile")
        self.print_add_button.set_tooltip_text("Add the printer at this address")
        self.print_add_button.connect("clicked", lambda *_a: self._print_add())
        add_row.pack_start(self.print_uri_entry, True, True, 0)
        add_row.pack_start(self.print_add_button, False, False, 0)
        panel.pack_start(add_row, False, False, 0)
        self.print_message_label = self._css_class(Gtk.Label(label=""), "dim")
        self.print_message_label.set_xalign(0)
        self.print_message_label.set_line_wrap(True)
        self.print_message_label.set_max_width_chars(40)
        panel.pack_start(self.print_message_label, False, False, 0)

    def _refresh_printers(self):
        """Read CUPS state off the GTK thread; never block the GTK loop."""
        if self._print_reading:
            return
        self._print_reading = True
        backend = self.printers

        def work():
            return backend.read_state()

        def done(result):
            self._print_reading = False
            if isinstance(result, printing.PrintState):
                self.printer_state = result
            else:
                self.printer_state = printing.PrintState(
                    available=False, error="Could not read the printing state.")
            self._render_printers()

        def fail(error):
            self._print_reading = False
            self.printer_state = printing.PrintState(
                available=False, error=f"Could not read the printing state: {error}")
            self._render_printers()

        self._run_bg(work, done, fail)

    def _print_set_notice(self, message: str, level: str):
        self._print_notice = (message, level)
        self._set_message(self.print_message_label, message, level)

    def _render_printers(self):
        state = self.printer_state
        text, level = printing.state_message(state)
        self._set_message(self.print_status_label, text, level)
        notice_text, notice_level = self._print_notice
        if notice_text:
            self._set_message(self.print_message_label, notice_text, notice_level)
        else:
            self._set_message(self.print_message_label, "", "dim")
        signature = (
            state.available, state.service_active,
            tuple((p.name, p.state, p.enabled, p.is_default) for p in state.printers),
            tuple((j.id, j.printer, j.owner) for j in state.jobs),
        )
        if signature != self._print_signature:
            self._print_signature = signature
            self._rebuild_printer_rows(state)
        sensitive = state.available and not self.print_busy and not state.error
        for name, button in self._printer_buttons:
            button.set_sensitive(sensitive and name != state.default)
        for _job_id, button in self._job_buttons:
            button.set_sensitive(sensitive)
        self.print_add_button.set_sensitive(not self.print_busy)
        self.print_uri_entry.set_sensitive(not self.print_busy)

    def _rebuild_printer_rows(self, state):
        Gtk = self.Gtk
        for box in (self.printer_list_box, self.print_job_box):
            for child in box.get_children():
                box.remove(child)
        self._printer_buttons = []
        self._job_buttons = []
        if state.printers:
            for printer in state.printers:
                row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
                name = ("● " if printer.is_default else "") + printer.name
                label = self._css_class(Gtk.Label(label=name), "dim-soft")
                label.set_xalign(0)
                label.set_ellipsize(3)  # Pango.EllipsizeMode.END
                tip = "Default printer" if printer.is_default else printer.state
                if not printer.enabled:
                    tip += " (disabled)"
                label.set_tooltip_text(tip)
                button = Gtk.Button(label="Default" if printer.is_default else "Set default")
                button.set_relief(Gtk.ReliefStyle.NONE)
                self._css_class(button, "tile", "net-row")
                button.set_tooltip_text("Set this printer as the default")
                button.connect("clicked",
                               lambda _b, target=printer.name: self._print_set_default(target))
                row.pack_start(label, True, True, 0)
                row.pack_start(button, False, False, 0)
                self.printer_list_box.pack_start(row, False, False, 0)
                self._printer_buttons.append((printer.name, button))
        else:
            hint = ("No printers configured. Add one by address below."
                    if state.available and not state.error else "No printers available.")
            label = self._css_class(Gtk.Label(label=hint), "dim")
            label.set_xalign(0)
            label.set_line_wrap(True)
            label.set_max_width_chars(40)
            self.printer_list_box.pack_start(label, False, False, 0)
        if state.jobs:
            for job in state.jobs:
                row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
                text = f"{job.id}" + (f" · {job.owner}" if job.owner else "")
                label = self._css_class(Gtk.Label(label=text), "dim-soft")
                label.set_xalign(0)
                label.set_ellipsize(3)
                label.set_tooltip_text(f"Queued job on {job.printer or 'printer'}")
                button = Gtk.Button(label="Cancel")
                button.set_relief(Gtk.ReliefStyle.NONE)
                self._css_class(button, "tile", "net-row", "danger")
                button.set_tooltip_text("Cancel this print job")
                button.connect("clicked", lambda _b, jid=job.id: self._print_cancel_job(jid))
                row.pack_start(label, True, True, 0)
                row.pack_start(button, False, False, 0)
                self.print_job_box.pack_start(row, False, False, 0)
                self._job_buttons.append((job.id, button))
        else:
            hint = "The print queue is empty." if state.available and not state.error                 else "The print queue is not available."
            label = self._css_class(Gtk.Label(label=hint), "dim")
            label.set_xalign(0)
            label.set_line_wrap(True)
            self.print_job_box.pack_start(label, False, False, 0)
        self.printer_list_box.show_all()
        self.print_job_box.show_all()

    def _print_action(self, work, fallback: str):
        if self.print_busy:
            return
        self.print_busy = True
        self._render_printers()

        def done(result):
            self.print_busy = False
            if isinstance(result, tuple) and len(result) == 2:
                ok, message = result
            else:
                ok, message = False, fallback
            self._print_set_notice(message, "ok" if ok else "error")
            self._refresh_printers()

        def fail(error):
            self.print_busy = False
            self._print_set_notice(f"{fallback}: {error}", "error")
            self._render_printers()

        self._run_bg(work, done, fail)

    def _print_set_default(self, name: str):
        backend = self.printers
        self._print_set_notice(f"Setting default printer to {name} ...", "dim")
        self._print_action(lambda: backend.set_default(name),
                           "Could not set the default printer")

    def _print_cancel_job(self, job_id: str):
        backend = self.printers
        self._print_set_notice(f"Cancelling print job {job_id} ...", "dim")
        self._print_action(lambda: backend.cancel_job(job_id),
                           "Could not cancel the print job")

    def _print_add(self):
        if self.print_busy:
            return
        raw = self.print_uri_entry.get_text()
        ok, result = printing.validate_printer_uri(raw)
        if not ok:
            self._print_set_notice(result, "error")
            return
        existing = tuple(p.name for p in self.printer_state.printers)
        name = printing.suggest_printer_name(result, existing)
        backend = self.printers
        self.print_uri_entry.set_text("")
        self._print_set_notice(f"Adding printer {name} ...", "dim")
        self._print_action(lambda: backend.add_printer(result, name, existing),
                           "Could not add the printer")


# BarApplication (in bar_ui_core) configures BarUi from its module globals.
import bar_ui_core as _core  # noqa: E402

_core.BarUi = BarUi
