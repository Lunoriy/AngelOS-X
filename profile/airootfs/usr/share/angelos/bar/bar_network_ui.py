"""Wi-Fi and Bluetooth controls for the bar. GTK is supplied by BarUi."""

import threading

import bar_netbt as netbt


class NetworkControls:
    """Render device lists and run network actions off the GTK thread."""

    # --- network / bluetooth control center -------------------------------

    def _refresh_net(self):
        self.wifi_state = self.netbt.wifi_state()
        self.bt_state = self.netbt.bt_state()
        self.wifi_on = self.wifi_state.radio == "enabled"
        self.bt_on = self.bt_state.powered
        self._render_toggles()
        self._render_net()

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

    def _run_bg(self, work, done):
        def worker():
            try:
                result = work()
            except Exception:
                result = None
            self.GLib.idle_add(lambda: (done(result), False)[1])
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
