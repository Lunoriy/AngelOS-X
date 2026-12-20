"""AngelOS! Bar - network, theme, calendar and action methods for BarUi.

Mixed into BarUi in bar_ui_core.py so the main UI module stays readable.
"""

from __future__ import annotations

import threading
from datetime import datetime
from pathlib import Path

import bar_model as model
import bar_netbt as netbt
import bar_system
import bar_theme
import bar_update
from bar_model import ICONS


class BarUiActionsMixin:
    """Network, Bluetooth, theme, calendar, overlay and action methods."""

    # --- network / bluetooth control center -------------------------------

    def _refresh_net(self):
        if self._net_busy:
            return
        self._net_busy = True
        netbt_backend = self.netbt

        def work():
            return netbt_backend.wifi_state(), netbt_backend.bt_state()

        def done(result):
            self._net_busy = False
            if result is None:
                return
            self.wifi_state, self.bt_state = result
            self.wifi_on = self.wifi_state.radio == "enabled"
            self.bt_on = self.bt_state.powered
            self._render_toggles()
            self._render_net()

        def fail(error):
            self._net_busy = False
            self._set_message(self.wifi_message_label, f"Network check failed: {error}", "error")

        self._run_bg(work, done, fail)

    def _render_net(self):
        self.wifi_status_label.set_text(netbt.wifi_status_text(self.wifi_state))
        self.bt_status_label.set_text(netbt.bt_status_text(self.bt_state))
        wifi_usable = self.wifi_state.available and self.wifi_state.radio != "disabled"
        self.wifi_scan_button.set_sensitive(wifi_usable and not self.wifi_busy)
        self.wifi_disconnect_button.set_sensitive(self.wifi_state.connected and not self.wifi_busy)
        self.bt_scan_button.set_sensitive(
            self.bt_state.available and self.bt_state.powered and not self.bt_busy)
        self._render_wifi_list()
        self._render_bt_list()

    def _render_wifi_list(self):
        Gtk = self.Gtk
        for child in self.wifi_list_box.get_children():
            self.wifi_list_box.remove(child)
        if not self.wifi_networks:
            if self.wifi_busy:
                hint = "Scanning ..."
            elif self.wifi_state.connected:
                hint = "Connected. Press Scan to list nearby networks."
            else:
                hint = "Press Scan to search for networks."
            label = self._css_class(Gtk.Label(label=hint), "dim")
            label.set_xalign(0)
            label.set_line_wrap(True)
            label.set_max_width_chars(40)
            self.wifi_list_box.pack_start(label, False, False, 0)
        else:
            for network in self.wifi_networks[:12]:
                button = Gtk.Button(label=netbt.wifi_row_text(network))
                button.set_relief(Gtk.ReliefStyle.NONE)
                self._css_class(button, "tile", "net-row")
                button.set_sensitive(not self.wifi_busy)
                button.set_tooltip_text("Connect to this network")
                button.connect("clicked", lambda _b, net=network: self._wifi_choose(net))
                self.wifi_list_box.pack_start(button, False, False, 0)
        self.wifi_list_box.show_all()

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
                button = Gtk.Button(label=netbt.bt_row_text(device))
                button.set_relief(Gtk.ReliefStyle.NONE)
                self._css_class(button, "tile", "net-row")
                button.set_sensitive(not self.bt_busy)
                action = ("Disconnect" if device.connected
                          else ("Connect" if device.paired else "Pair and connect"))
                button.set_tooltip_text(action)
                button.connect("clicked", lambda _b, dev=device: self._bt_choose(dev))
                self.bt_list_box.pack_start(button, False, False, 0)
        self.bt_list_box.show_all()

    def _set_message(self, label, text, level="dim"):
        label.set_text(text)
        context = label.get_style_context()
        for name in ("dim", "ok-text", "error-text", "warn-text"):
            context.remove_class(name)
        context.add_class({"ok": "ok-text", "error": "error-text",
                           "warn": "warn-text"}.get(level, "dim"))

    def _run_bg(self, work, done, on_error=None):
        """Run work() off the GTK thread; call done(result) or on_error(message) on it."""
        def worker():
            try:
                result = work()
                error = None
            except Exception as exc:
                result = None
                error = str(exc) or exc.__class__.__name__

            def finish():
                try:
                    if error is not None:
                        if on_error is not None:
                            on_error(error)
                        else:
                            done(None)
                    else:
                        done(result)
                except Exception:
                    pass
                return False

            self.GLib.idle_add(finish)
        threading.Thread(target=worker, daemon=True).start()

    def _show_password_box(self, ssid):
        self.pending_ssid = ssid
        self.wifi_password_label.set_text(f"Password for {ssid}")
        self.wifi_password_entry.set_text("")
        for widget in (self.wifi_password_box, self.wifi_password_label, self.wifi_password_entry,
                       self.wifi_password_actions, self.wifi_password_connect,
                       self.wifi_password_cancel):
            widget.show()
        self.wifi_password_entry.grab_focus()

    def _hide_password_box(self):
        self.pending_ssid = None
        self.wifi_password_entry.set_text("")
        self.wifi_password_box.hide()

    def _refresh_workspaces(self):
        if self._workspaces_busy:
            return
        self._workspaces_busy = True
        probe = self.probe

        def work():
            return probe.workspaces()

        def done(result):
            self._workspaces_busy = False
            if result is None:
                return
            ids, active = result
            if ids == self.workspace_ids and active == self.active_workspace:
                return
            self.workspace_ids = ids
            self.active_workspace = active
            Gtk = self.Gtk
            for child in self.workspace_box.get_children():
                self.workspace_box.remove(child)
            for wid in ids:
                button = Gtk.Button(label=str(wid))
                button.set_relief(Gtk.ReliefStyle.NONE)
                self._css_class(button, "ws-btn")
                if wid == active:
                    button.get_style_context().add_class("active")
                button.set_tooltip_text(f"Workspace {wid}")
                button.connect("clicked", lambda _b, target=wid: self._focus_workspace(target))
                self.workspace_box.pack_start(button, False, False, 0)
            self.workspace_box.show_all()

        def fail(error):
            self._workspaces_busy = False

        self._run_bg(work, done, fail)

    def _notifications_changed(self):
        GLib = self.GLib
        GLib.idle_add(self._render_notifications)

    def _render_notifications(self) -> bool:
        items = self.center.items()
        signature = tuple((n.id, n.app, n.summary, n.body) for n in items)
        if signature == self._notif_signature:
            return False
        self._notif_signature = signature
        Gtk = self.Gtk
        for child in self.notif_list.get_children():
            self.notif_list.remove(child)
        self.notif_count.set_text(str(len(items)))
        self.clear_button.set_sensitive(bool(items))
        if not items:
            empty = self._css_class(Gtk.Label(label="No notifications"), "dim")
            empty.set_xalign(0)
            self.notif_list.pack_start(empty, False, False, 0)
        else:
            now = datetime.now().timestamp()
            for item in items[:20]:
                self.notif_list.pack_start(self._notification_row(item, now), False, False, 0)
        self.notif_list.show_all()
        return False

    def _notification_row(self, item, now):
        Gtk = self.Gtk
        frame = self._css_class(Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2), "notif")
        top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        app = self._css_class(Gtk.Label(label=item.app), "notif-app")
        app.set_xalign(0)
        app.set_ellipsize(3)  # Pango.EllipsizeMode.END
        stamp = self._css_class(Gtk.Label(label=model.format_time_ago(item.timestamp, now)),
                                "notif-app")
        close = Gtk.Button(label=ICONS["close"])
        close.set_relief(Gtk.ReliefStyle.NONE)
        self._css_class(close, "notif-close")
        close.set_tooltip_text("Dismiss")
        close.connect("clicked", lambda _b, nid=item.id: self._dismiss_notification(nid))
        top.pack_start(app, True, True, 0)
        top.pack_start(stamp, False, False, 0)
        top.pack_end(close, False, False, 0)
        frame.pack_start(top, False, False, 0)
        summary = self._css_class(Gtk.Label(label=item.summary), "notif-summary")
        summary.set_xalign(0)
        summary.set_line_wrap(True)
        summary.set_max_width_chars(38)
        summary.set_lines(2)
        summary.set_ellipsize(3)
        frame.pack_start(summary, False, False, 0)
        if item.body:
            body = self._css_class(Gtk.Label(label=item.body), "notif-body")
            body.set_xalign(0)
            body.set_line_wrap(True)
            body.set_max_width_chars(38)
            body.set_lines(3)
            body.set_ellipsize(3)
            frame.pack_start(body, False, False, 0)
        if item.urgency >= 2:
            self._css_class(app, "error-text")
        return frame

    # --- theme ------------------------------------------------------------

    def _theme_files(self):
        settings = bar_theme.load_settings()
        theme = settings.get("THEME", "preset") or "preset"
        return [
            bar_theme.settings_path(),
            Path("/etc/angelos/terminal.conf"),
            Path("/usr/share/angelos/themes") / theme / "theme.conf",
        ]

    def _latest_theme_mtime(self) -> float:
        latest = 0.0
        for path in self._theme_files():
            try:
                latest = max(latest, path.stat().st_mtime)
            except OSError:
                pass
        return latest

    def _theme_changed(self) -> bool:
        latest = self._latest_theme_mtime()
        if latest != self._settings_mtime:
            self._settings_mtime = latest
            return True
        return False

    def _apply_theme(self, force: bool = False):
        self.palette = bar_theme.resolve_theme()
        self._settings_mtime = self._latest_theme_mtime()
        css = bar_theme.gtk_css(self.palette, scale=self.scale)
        Gtk, Gdk = self.Gtk, self.Gdk
        provider = Gtk.CssProvider()
        provider.load_from_data(css.encode("utf-8"))
        screen = Gdk.Screen.get_default()
        if self._css_provider is not None:
            Gtk.StyleContext.remove_provider_for_screen(screen, self._css_provider)
        Gtk.StyleContext.add_provider_for_screen(screen, provider, Gtk.STYLE_PROVIDER_PRIORITY_USER)
        self._css_provider = provider
        self._render_toggles()
        if hasattr(self, "mode_buttons"):
            self._render_info()
        if hasattr(self, "calendar_grid") and self.menu.is_open("calendar"):
            self._draw_calendar()

    # --- calendar ---------------------------------------------------------

    def _draw_calendar(self):
        Gtk = self.Gtk
        now = datetime.now()
        for child in self.calendar_grid.get_children():
            self.calendar_grid.remove(child)
        self.month_label.set_text(model.month_title(self.calendar_year, self.calendar_month))
        for column, name in enumerate(model.WEEKDAYS_SHORT):
            label = self._css_class(Gtk.Label(label=name[:2]), "day-head")
            self.calendar_grid.attach(label, column, 0, 1, 1)
        grid = model.month_grid(self.calendar_year, self.calendar_month)
        for row_index, week in enumerate(grid, start=1):
            for column, day in enumerate(week):
                label = Gtk.Label(label=str(day) if day else "")
                label.set_size_request(self.metrics.px(34), self.metrics.px(28))
                self._css_class(label, "day-cell")
                if day == 0:
                    self._css_class(label, "other")
                elif (self.calendar_year, self.calendar_month, day) == (now.year, now.month, now.day):
                    self._css_class(label, "today")
                self.calendar_grid.attach(label, column, row_index, 1, 1)
        self.calendar_footer.set_text(model.format_long_date(now))
        self.calendar_grid.show_all()

    def _shift_calendar(self, delta: int):
        self.calendar_year, self.calendar_month = model.shift_month(
            self.calendar_year, self.calendar_month, delta)
        self._draw_calendar()

    def _open_calendar(self):
        now = datetime.now()
        self.calendar_year, self.calendar_month = now.year, now.month
        self._draw_calendar()

    # --- overlay control --------------------------------------------------

    def _toggle(self, name: str):
        if self.menu.is_open(name):
            self._close_overlays()
        else:
            self.menu.show(name)
            self._open_overlay(name)

    def _close_overlays(self):
        self.menu.close()
        for name in ("control", "calendar"):
            window = self.control_window if name == "control" else self.calendar_window
            self.GtkLayerShell.set_keyboard_mode(window, self.GtkLayerShell.KeyboardMode.NONE)
            window.hide()

    def _open_overlay(self, name: str):
        other = self.calendar_window if name == "control" else self.control_window
        self.GtkLayerShell.set_keyboard_mode(other, self.GtkLayerShell.KeyboardMode.NONE)
        other.hide()
        window = self.control_window if name == "control" else self.calendar_window
        if name == "control":
            self._refresh_status()
            self._refresh_info()
            self._refresh_net()
            self._refresh_profile()
            self._audio_notice = ("", "dim")
            self._audio_poll = 0
            self._refresh_audio()
            self._render_notifications()
        else:
            self._open_calendar()
        self.GtkLayerShell.set_keyboard_mode(window, self.GtkLayerShell.KeyboardMode.EXCLUSIVE)
        window.show_all()
        window.present()

    def _on_overlay_click(self, name: str, event) -> bool:
        if getattr(event, "type", None) not in (self.Gdk.EventType.BUTTON_PRESS,):
            return False
        panel = self.control_panel if name == "control" else self.calendar_panel
        window = self.control_window if name == "control" else self.calendar_window
        ok, px, py = panel.translate_coordinates(window, 0, 0)
        if ok:
            width = panel.get_allocated_width()
            height = panel.get_allocated_height()
            if px <= event.x < px + width and py <= event.y < py + height:
                return False  # click inside the panel
        self._close_overlays()
        return True

    def _on_key_press(self, _widget, event) -> bool:
        if event.keyval == self.Gdk.KEY_Escape:
            return self._close_overlays() or True
        return False

    # --- actions ----------------------------------------------------------

    def _apply_brightness(self) -> bool:
        self._brightness_timer = None
        if self._pending_brightness is not None:
            value = self._pending_brightness
            self._pending_brightness = None
            if self.probe.launch(model.command_brightness(value)):
                if bar_system.save_brightness(value):
                    self._brightness_saved = value
            else:
                self._set_message(self.action_message_label, "Brightness change failed.", "error")
        return False

    def _on_brightness_changed(self, scale):
        if self._updating:
            return
        value = int(round(scale.get_value()))
        self.brightness_value.set_text(f"{value}%")
        self._pending_brightness = value
        if self._brightness_timer is None:
            self._brightness_timer = self.GLib.timeout_add(180, self._apply_brightness)

    def _toggle_wifi(self):
        if self.wifi_busy:
            return
        target = self.wifi_state.radio != "enabled"
        self.wifi_busy = True
        self._set_message(self.wifi_message_label,
                          f"Turning Wi-Fi {'on' if target else 'off'} ...", "dim")
        self._render_net()

        def work():
            return self.netbt.set_wifi_radio(target)

        def done(result):
            self.wifi_busy = False
            ok, message = result if result is not None else (False, "Could not change Wi-Fi radio")
            self._refresh_status()
            self._refresh_net()
            self._set_message(self.wifi_message_label, message, "ok" if ok else "error")

        self._run_bg(work, done)

    def _toggle_bluetooth(self):
        if self.bt_busy:
            return
        target = not self.bt_state.powered
        self.bt_busy = True
        self._set_message(self.bt_message_label,
                          f"Turning Bluetooth {'on' if target else 'off'} ...", "dim")
        self._render_net()

        def work():
            return self.netbt.bt_power(target)

        def done(result):
            self.bt_busy = False
            ok, message = result if result is not None else (False, "Could not change Bluetooth power")
            self._refresh_status()
            self._refresh_net()
            self._set_message(self.bt_message_label, message, "ok" if ok else "error")

        self._run_bg(work, done)

    # --- Wi-Fi and Bluetooth actions --------------------------------------

    def _wifi_scan(self):
        if self.wifi_busy:
            return
        self.wifi_busy = True
        self._set_message(self.wifi_message_label, "Scanning for Wi-Fi networks ...", "dim")
        self._render_net()

        def work():
            return self.netbt.wifi_networks(rescan=True)

        def done(result):
            self.wifi_busy = False
            networks, error = result if result is not None else ([], "Wi-Fi scan failed")
            if error:
                self._set_message(self.wifi_message_label, error, "error")
            else:
                self.wifi_networks = networks
                text = f"{len(networks)} network(s) found" if networks else "No networks found"
                self._set_message(self.wifi_message_label, text, "dim")
            self._refresh_net()

        self._run_bg(work, done)

    def _wifi_choose(self, network):
        if self.wifi_busy:
            return
        if network.active:
            self._set_message(self.wifi_message_label,
                              f"Already connected to {network.ssid}", "dim")
            return
        if network.secured and not network.saved:
            self._show_password_box(network.ssid)
            self._set_message(self.wifi_message_label,
                              "Enter the password and press Connect.", "dim")
            return
        self._start_wifi_connect(network.ssid, None)

    def _wifi_connect_pending(self):
        ssid = self.pending_ssid
        if not ssid or self.wifi_busy:
            return
        password = self.wifi_password_entry.get_text()
        if not password:
            self._set_message(self.wifi_message_label, "Enter the Wi-Fi password.", "error")
            return
        self._hide_password_box()
        self._start_wifi_connect(ssid, password)

    def _wifi_cancel_pending(self):
        self._hide_password_box()
        self._set_message(self.wifi_message_label, "", "dim")

    def _start_wifi_connect(self, ssid, password):
        if self.wifi_busy:
            return
        self.wifi_busy = True
        self._set_message(self.wifi_message_label, f"Connecting to {ssid} ...", "dim")
        self._render_net()

        def work():
            return self.netbt.connect_wifi(ssid, password)

        def done(result):
            self.wifi_busy = False
            ok, message = result if result is not None else (False, "Connection failed")
            if ok:
                self.wifi_networks = [
                    netbt.WifiNetwork(net.ssid, net.signal, net.security,
                                      net.ssid == ssid, net.saved or net.ssid == ssid)
                    for net in self.wifi_networks
                ]
            self._refresh_status()
            self._refresh_net()
            self._set_message(self.wifi_message_label, message, "ok" if ok else "error")

        self._run_bg(work, done)

    def _wifi_disconnect(self):
        if self.wifi_busy or not self.wifi_state.connected:
            return
        self.wifi_busy = True
        self._set_message(self.wifi_message_label, "Disconnecting ...", "dim")
        self._render_net()

        def work():
            return self.netbt.disconnect_wifi()

        def done(result):
            self.wifi_busy = False
            ok, message = result if result is not None else (False, "Disconnect failed")
            if ok:
                self.wifi_networks = [
                    netbt.WifiNetwork(net.ssid, net.signal, net.security, False, net.saved)
                    for net in self.wifi_networks
                ]
            self._refresh_status()
            self._refresh_net()
            self._set_message(self.wifi_message_label, message, "ok" if ok else "error")

        self._run_bg(work, done)

    def _bt_scan(self):
        if self.bt_busy:
            return
        if not self.bt_state.available:
            self._set_message(self.bt_message_label, netbt.bt_status_text(self.bt_state), "error")
            return
        if not self.bt_state.powered:
            self._set_message(self.bt_message_label, "Bluetooth is off. Turn it on first.", "warn")
            return
        self.bt_busy = True
        self._set_message(self.bt_message_label, "Scanning for devices ...", "dim")
        self._render_net()

        def work():
            return self.netbt.bt_scan(6)

        def done(result):
            self.bt_busy = False
            devices, error = result if result is not None else ([], "Bluetooth scan failed")
            if error:
                self._set_message(self.bt_message_label, error, "error")
            else:
                self.bt_devices = devices
                text = f"{len(devices)} device(s) found" if devices else "No devices found"
                self._set_message(self.bt_message_label, text, "dim")
            self._refresh_net()

        self._run_bg(work, done)

    def _bt_choose(self, device):
        if self.bt_busy:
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

    def _open_tui(self, app: str):
        self.probe.launch(model.command_open_tui(app))
        self._close_overlays()

    def _focus_workspace(self, workspace: int):
        self.probe.launch(model.command_workspace(workspace))

    def _power(self, action: str):
        """First click: ask for confirmation. Nothing runs here."""
        prompt = self.power_confirm.request(action)
        if not prompt:
            return
        self.power_confirm_label.set_text(prompt)
        for widget in (self.power_confirm_box, self.power_confirm_label,
                       self.power_cancel_button, self.power_confirm_button):
            widget.show()
        self._set_message(self.action_message_label,
                          f"{model.power_label(action)}: press Confirm to run, or Cancel.", "dim")

    def _cancel_power(self):
        self.power_confirm.cancel()
        self.power_confirm_box.hide()
        self._set_message(self.action_message_label, "Cancelled.", "dim")

    def _confirm_power(self):
        """Second click: run the pending action off the GTK thread."""
        action = self.power_confirm.pending
        command = self.power_confirm.confirm()
        self.power_confirm_box.hide()
        if not command:
            self._set_message(self.action_message_label,
                              "No action is waiting for confirmation.", "warn")
            return
        label = model.power_label(action or "")
        self._set_message(self.action_message_label, f"{label}: sending request ...", "dim")
        probe = self.probe

        def work():
            ok = probe.execute(command, timeout=10.0)
            return ok, probe.last_error

        def done(result):
            ok, error = result if result is not None else (False, "action failed")
            if ok:
                self._set_message(self.action_message_label, f"{label}: request sent.", "ok")
                self._close_overlays()
            else:
                self._set_message(self.action_message_label,
                                  f"{label} failed: {error or 'unknown error'}", "error")

        def fail(error):
            self._set_message(self.action_message_label, f"{label} failed: {error}", "error")

        self._run_bg(work, done, fail)

    def _dismiss_notification(self, nid: int):
        self.center.close(nid)
        self._render_notifications()

    def _clear_notifications(self):
        self.center.clear()
        self._render_notifications()

    def _set_color_mode(self, mode: str):
        import bar_system

        if bar_system.set_color_mode(mode):
            self._apply_theme(force=True)
            self._render_info()
