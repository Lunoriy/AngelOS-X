"""AngelOS! Bar - GTK3 + gtk-layer-shell top bar and control center.

Surfaces (all on the Wayland layer shell, blured by Hyprland layer rules):
  angelos-bar       top pill bar: workspaces left, clock centre, status right
  angelos-control   full-screen transparent overlay with the control center
                    panel at the top right (click outside or Esc closes it)
  angelos-calendar  full-screen transparent overlay with the month calendar
                    below the clock

No GTK imports happen at module import time so --selftest works on machines
without python-gobject / gtk-layer-shell.
"""

from __future__ import annotations

import threading
from datetime import datetime
from pathlib import Path

import bar_model as model
import bar_netbt as netbt
import bar_system
import bar_theme
from bar_model import ICONS, MenuState, NotificationCenter, StatusState

BAR_HEIGHT = bar_theme.BAR_HEIGHT
BAR_MARGIN = bar_theme.BAR_MARGIN
EXCLUSIVE_ZONE = bar_theme.BAR_EXCLUSIVE_ZONE
NAMESPACE_BAR = bar_theme.NAMESPACE_BAR
NAMESPACE_CONTROL = bar_theme.NAMESPACE_CONTROL
NAMESPACE_CALENDAR = bar_theme.NAMESPACE_CALENDAR
PANEL_WIDTH = 372
CALENDAR_WIDTH = 312


def gtk_available():
    """Return (Gtk, Gdk, GLib, Gio, GtkLayerShell) or raise ImportError."""
    import gi

    gi.require_version("Gtk", "3.0")
    gi.require_version("Gdk", "3.0")
    gi.require_version("GtkLayerShell", "0.1")
    from gi.repository import Gdk, Gio, GLib, Gtk, GtkLayerShell

    return Gtk, Gdk, GLib, Gio, GtkLayerShell


def _make_rgba_window(Gtk, Gdk, window) -> None:
    screen = Gdk.Screen.get_default()
    visual = screen.get_rgba_visual() if screen is not None else None
    if visual is not None and screen.is_composited():
        window.set_visual(visual)
    window.set_app_paintable(True)
    window.set_decorated(False)
    window.set_resizable(False)
    window.set_skip_taskbar_hint(True)
    window.set_skip_pager_hint(True)


def _setup_layer(GtkLayerShell, window, namespace: str, layer, anchors: dict,
                 exclusive_zone: int = 0, margins: dict | None = None) -> None:
    GtkLayerShell.init_for_window(window)
    GtkLayerShell.set_namespace(window, namespace)
    GtkLayerShell.set_layer(window, layer)
    for edge_name, enabled in anchors.items():
        edge = getattr(GtkLayerShell.Edge, edge_name)
        GtkLayerShell.set_anchor(window, edge, bool(enabled))
    GtkLayerShell.set_exclusive_zone(window, exclusive_zone)
    for edge_name, value in (margins or {}).items():
        edge = getattr(GtkLayerShell.Edge, edge_name)
        GtkLayerShell.set_margin(window, edge, int(value))


class BarUi:
    """Builds and drives the bar, control center and calendar."""

    def __init__(self, app, probe, server=None):
        self.Gtk, self.Gdk, self.GLib, self.Gio, self.GtkLayerShell = gtk_available()
        self.app = app
        self.probe = probe
        self.center = NotificationCenter()
        self.menu = MenuState()
        self.state = StatusState()
        self.wifi_on = False
        self.bt_on = False
        self.netbt = netbt.NetBtBackend()
        self.wifi_state = netbt.WifiState()
        self.bt_state = netbt.BtState()
        self.wifi_networks: list[netbt.WifiNetwork] = []
        self.bt_devices: list[netbt.BtDevice] = []
        self.wifi_busy = False
        self.bt_busy = False
        self.pending_ssid: str | None = None
        self._net_poll = 0
        self.workspace_ids: list[int] = []
        self.active_workspace = 0
        self.info = {"load": "--", "memory": "--", "uptime": "--"}
        self.calendar_year = 0
        self.calendar_month = 0
        self._updating = False
        self._volume_timer = None
        self._brightness_timer = None
        self._pending_volume: int | None = None
        self._pending_brightness: int | None = None
        self._status_items: list[model.StatusItem] = []
        self._status_busy = False
        self._info_busy = False
        self._net_busy = False
        self._workspaces_busy = False
        self._profile_busy = False
        self._brightness_ready = False
        self._brightness_saved: int | None = bar_system.load_saved_brightness()
        self.power_confirm = model.PowerConfirmation()
        self.battery_warning = model.BatteryWarning(
            *model.battery_thresholds(bar_theme.load_settings()))
        self.power_profile = model.PowerProfileState()
        self._notif_signature: tuple = ()
        self._css_provider = None
        self._settings_mtime = 0.0
        self.palette = bar_theme.resolve_theme()
        self.server = server

        self._build_windows()
        self._apply_theme(force=True)
        self._refresh_clock()
        self._refresh_status()
        self._refresh_net()
        self._refresh_workspaces()
        self._refresh_info()
        self._refresh_profile()
        self._start_timers()
        self._restore_brightness()

    # --- window construction ---------------------------------------------

    def _css_class(self, widget, *names):
        context = widget.get_style_context()
        for name in names:
            context.add_class(name)
        return widget

    def _build_windows(self):
        self._build_bar_window()
        self._build_control_window()
        self._build_calendar_window()

    def _new_window(self):
        Gtk = self.Gtk
        window = Gtk.Window(type=Gtk.WindowType.TOPLEVEL)
        window.set_application(self.app)
        window.connect("delete-event", lambda *_a: True)
        return window

    def _build_bar_window(self):
        Gtk, Gdk, GLib, Gio, GtkLayerShell = (
            self.Gtk, self.Gdk, self.GLib, self.Gio, self.GtkLayerShell)
        window = self._new_window()
        _make_rgba_window(Gtk, Gdk, window)
        _setup_layer(
            GtkLayerShell, window, NAMESPACE_BAR, GtkLayerShell.Layer.TOP,
            {"TOP": True, "LEFT": True, "RIGHT": True}, EXCLUSIVE_ZONE,
            {"TOP": BAR_MARGIN, "LEFT": BAR_MARGIN, "RIGHT": BAR_MARGIN},
        )
        GtkLayerShell.set_keyboard_mode(window, GtkLayerShell.KeyboardMode.NONE)
        window.set_size_request(-1, BAR_HEIGHT)
        window.connect("key-press-event", self._on_key_press)

        bar_box = self._css_class(Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL), "bar-box")
        overlay = Gtk.Overlay()
        bar_box.pack_start(overlay, True, True, 0)

        # Left: workspaces
        self.workspace_box = self._css_class(Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL),
                                             "bar-left")
        self.workspace_box.set_valign(Gtk.Align.CENTER)
        self.workspace_box.set_margin_start(6)
        overlay.add_overlay(self.workspace_box)

        # Centre: clock button
        self.clock_button = Gtk.Button()
        self.clock_button.set_relief(Gtk.ReliefStyle.NONE)
        self._css_class(self.clock_button, "bar-btn", "clock-btn")
        self.clock_button.set_valign(Gtk.Align.CENTER)
        self.clock_button.set_halign(Gtk.Align.CENTER)
        self.clock_button.set_tooltip_text("Calendar")
        clock_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.clock_label = self._css_class(Gtk.Label(label="--:--"), "clock-time")
        self.date_label = self._css_class(Gtk.Label(label=""), "clock-date")
        clock_row.pack_start(self.clock_label, False, False, 0)
        clock_row.pack_start(self.date_label, False, False, 0)
        self.clock_button.add(clock_row)
        self.clock_button.connect("clicked", lambda *_a: self._toggle("calendar"))
        overlay.add_overlay(self.clock_button)

        # Right: status icons
        self.status_box = self._css_class(Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL),
                                          "bar-right")
        self.status_box.set_valign(Gtk.Align.CENTER)
        self.status_box.set_halign(Gtk.Align.END)
        self.status_box.set_margin_end(6)
        overlay.add_overlay(self.status_box)

        window.add(bar_box)
        self.bar_window = window
        window.show_all()

    def _build_control_window(self):
        Gtk, Gdk, GLib, Gio, GtkLayerShell = (
            self.Gtk, self.Gdk, self.GLib, self.Gio, self.GtkLayerShell)
        window = self._new_window()
        _make_rgba_window(Gtk, Gdk, window)
        _setup_layer(
            GtkLayerShell, window, NAMESPACE_CONTROL, GtkLayerShell.Layer.OVERLAY,
            {"TOP": True, "BOTTOM": True, "LEFT": True, "RIGHT": True}, 0,
        )
        GtkLayerShell.set_keyboard_mode(window, GtkLayerShell.KeyboardMode.NONE)
        window.connect("key-press-event", self._on_key_press)
        window.connect("button-press-event", lambda _w, ev: self._on_overlay_click("control", ev))

        root = self._css_class(Gtk.Box(orientation=Gtk.Orientation.VERTICAL), "overlay-root")
        panel = self._css_class(Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10), "panel")
        panel.set_size_request(PANEL_WIDTH, -1)
        panel.set_halign(Gtk.Align.END)
        panel.set_valign(Gtk.Align.START)
        scroller = Gtk.ScrolledWindow()
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroller.set_propagate_natural_height(True)
        screen = Gdk.Screen.get_default()
        screen_height = screen.get_height() if screen is not None else 900
        scroller.set_max_content_height(max(320, min(840, screen_height - EXCLUSIVE_ZONE - 24)))
        scroller.set_min_content_height(0)
        scroller.set_halign(Gtk.Align.END)
        scroller.set_valign(Gtk.Align.START)
        scroller.set_margin_top(EXCLUSIVE_ZONE)
        scroller.set_margin_end(BAR_MARGIN + 4)
        scroller.add(panel)
        root.pack_start(scroller, True, True, 0)
        window.add(root)
        self.control_window = window
        self.control_panel = panel
        self.control_scroller = scroller
        self._build_control_content(panel)
        window.show_all()
        window.hide()

    def _build_control_content(self, panel):
        Gtk = self.Gtk

        # Header
        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        title = self._css_class(Gtk.Label(label="Control Center"), "panel-title")
        title.set_xalign(0)
        self.control_date = self._css_class(Gtk.Label(label=""), "dim")
        self.control_date.set_xalign(1)
        header.pack_start(title, False, False, 0)
        header.pack_end(self.control_date, False, False, 0)
        panel.pack_start(header, False, False, 0)

        # Info / performance
        panel.pack_start(self._section_title("System"), False, False, 0)
        grid = Gtk.Grid(column_spacing=12, row_spacing=2)
        self.info_labels: dict[str, object] = {}
        rows = [("load", "Load"), ("memory", "Memory"), ("uptime", "Uptime"),
                ("battery", "Battery")]
        for index, (key, label) in enumerate(rows):
            name = self._css_class(Gtk.Label(label=label), "dim")
            name.set_xalign(0)
            value = self._css_class(Gtk.Label(label="--"), "dim-soft")
            value.set_xalign(1)
            value.set_hexpand(True)
            grid.attach(name, 0, index, 1, 1)
            grid.attach(value, 1, index, 1, 1)
            self.info_labels[key] = value
        panel.pack_start(grid, False, False, 0)

        # Quick toggles
        panel.pack_start(self._section_title("Quick"), False, False, 0)
        toggles = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8, homogeneous=True)
        self.wifi_button, self.wifi_button_label = self._tile_button(
            ICONS["wifi"], "Wi-Fi\nOff", lambda *_a: self._toggle_wifi())
        self.bt_button, self.bt_button_label = self._tile_button(
            ICONS["bt-on"], "Bluetooth\nOff", lambda *_a: self._toggle_bluetooth())
        toggles.pack_start(self.wifi_button, True, True, 0)
        toggles.pack_start(self.bt_button, True, True, 0)
        panel.pack_start(toggles, False, False, 0)

        self._build_wifi_section(panel)
        self._build_bluetooth_section(panel)

        apps = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6, homogeneous=True)
        for key, label, icon_name, tui in model.TUI_ACTIONS:
            button, _ = self._tile_button(ICONS.get(icon_name, ""), label,
                                          lambda _b, target=tui: self._open_tui(target))
            button.set_tooltip_text(f"Open {label} (TUI)")
            apps.pack_start(button, True, True, 0)
        panel.pack_start(apps, False, False, 0)

        # Volume
        vol_head = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        vol_head.pack_start(self._section_title("Volume"), False, False, 0)
        self.mute_button = Gtk.Button()
        self.mute_button.set_relief(Gtk.ReliefStyle.NONE)
        self._css_class(self.mute_button, "tile")
        self.mute_button.set_tooltip_text("Mute / unmute")
        self.mute_label = Gtk.Label(label=ICONS["volume"])
        self.mute_button.add(self.mute_label)
        self.mute_button.connect("clicked", lambda *_a: self._toggle_mute())
        vol_head.pack_end(self.mute_button, False, False, 0)
        panel.pack_start(vol_head, False, False, 0)

        vol_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.volume_scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 100, 5)
        self.volume_scale.set_draw_value(False)
        self.volume_scale.set_hexpand(True)
        self.volume_scale.set_value(50)
        self.volume_scale.connect("value-changed", self._on_volume_changed)
        self.volume_value = self._css_class(Gtk.Label(label="--"), "dim-soft")
        self.volume_value.set_size_request(42, -1)
        self.volume_value.set_xalign(1)
        vol_row.pack_start(self.volume_scale, True, True, 0)
        vol_row.pack_start(self.volume_value, False, False, 0)
        panel.pack_start(vol_row, False, False, 0)

        # Brightness (hidden when no backlight is present)
        self.brightness_section = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        bright_head = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        bright_head.pack_start(self._section_title("Brightness"), False, False, 0)
        self.brightness_section.pack_start(bright_head, False, False, 0)
        bright_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        bright_icon = self._css_class(Gtk.Label(label=ICONS["brightness"]), "dim-soft")
        self.brightness_scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 1, 100, 5)
        self.brightness_scale.set_draw_value(False)
        self.brightness_scale.set_hexpand(True)
        self.brightness_scale.set_value(50)
        self.brightness_scale.connect("value-changed", self._on_brightness_changed)
        self.brightness_value = self._css_class(Gtk.Label(label="--"), "dim-soft")
        self.brightness_value.set_size_request(42, -1)
        self.brightness_value.set_xalign(1)
        bright_row.pack_start(bright_icon, False, False, 0)
        bright_row.pack_start(self.brightness_scale, True, True, 0)
        bright_row.pack_start(self.brightness_value, False, False, 0)
        self.brightness_section.pack_start(bright_row, False, False, 0)
        panel.pack_start(self.brightness_section, False, False, 0)

        # Power profile (buttons stay greyed out without powerprofilesctl)
        panel.pack_start(self._section_title("Power profile"), False, False, 0)
        self.profile_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6, homogeneous=True)
        self.profile_buttons: dict[str, object] = {}
        for key, label in model.POWER_PROFILE_CHOICES:
            button = Gtk.Button(label=label)
            button.set_relief(Gtk.ReliefStyle.NONE)
            self._css_class(button, "tile")
            button.set_sensitive(False)
            button.set_tooltip_text("Checking power profiles ...")
            button.connect("clicked", lambda _b, p=key: self._set_power_profile(p))
            self.profile_row.pack_start(button, True, True, 0)
            self.profile_buttons[key] = button
        panel.pack_start(self.profile_row, False, False, 0)

        # Notifications
        notif_head = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        notif_head.pack_start(self._section_title("Notifications"), False, False, 0)
        self.notif_count = self._css_class(Gtk.Label(label="0"), "pill")
        notif_head.pack_start(self.notif_count, False, False, 0)
        self.clear_button = Gtk.Button(label="Clear")
        self.clear_button.set_relief(Gtk.ReliefStyle.NONE)
        self._css_class(self.clear_button, "tile")
        self.clear_button.connect("clicked", lambda *_a: self._clear_notifications())
        notif_head.pack_end(self.clear_button, False, False, 0)
        panel.pack_start(notif_head, False, False, 0)

        scroller = Gtk.ScrolledWindow()
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroller.set_propagate_natural_height(True)
        scroller.set_max_content_height(176)
        scroller.set_min_content_height(0)
        self.notif_list = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        scroller.add(self.notif_list)
        panel.pack_start(scroller, False, False, 0)

        # Appearance: Dawn / Mono (follows COLOR_MODE)
        panel.pack_start(self._section_title("Appearance"), False, False, 0)
        mode_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8, homogeneous=True)
        self.mode_buttons: dict[str, object] = {}
        for mode, label, tip in (("color", "Dawn", "Color mode (Dawn palette)"),
                                 ("mono", "Mono", "Black / Gray / White")):
            button = Gtk.Button(label=label)
            button.set_relief(Gtk.ReliefStyle.NONE)
            self._css_class(button, "tile")
            button.set_tooltip_text(tip)
            button.connect("clicked", lambda _b, m=mode: self._set_color_mode(m))
            mode_row.pack_start(button, True, True, 0)
            self.mode_buttons[mode] = button
        panel.pack_start(mode_row, False, False, 0)

        # Power
        panel.pack_start(self._section_title("Power"), False, False, 0)
        power_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6, homogeneous=True)
        for action, label, icon_name in model.POWER_ACTIONS:
            button, _ = self._tile_button(ICONS.get(icon_name, ""), label,
                                          lambda _b, key=action: self._power(key))
            if action in {"reboot", "shutdown"}:
                self._css_class(button, "danger")
            button.set_tooltip_text(label)
            power_row.pack_start(button, True, True, 0)
        panel.pack_start(power_row, False, False, 0)

        # Inline confirmation: a power action runs only after Confirm
        self.power_confirm_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.power_confirm_box.set_no_show_all(True)
        self.power_confirm_label = self._css_class(Gtk.Label(label=""), "warn-text")
        self.power_confirm_label.set_xalign(0)
        self.power_confirm_label.set_line_wrap(True)
        self.power_confirm_label.set_max_width_chars(40)
        confirm_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6, homogeneous=True)
        self.power_cancel_button = Gtk.Button(label="Cancel")
        self.power_cancel_button.set_relief(Gtk.ReliefStyle.NONE)
        self._css_class(self.power_cancel_button, "tile")
        self.power_cancel_button.set_tooltip_text("Cancel this action")
        self.power_cancel_button.connect("clicked", lambda *_a: self._cancel_power())
        self.power_confirm_button = Gtk.Button(label="Confirm")
        self.power_confirm_button.set_relief(Gtk.ReliefStyle.NONE)
        self._css_class(self.power_confirm_button, "tile", "danger")
        self.power_confirm_button.set_tooltip_text("Run the action now")
        self.power_confirm_button.connect("clicked", lambda *_a: self._confirm_power())
        confirm_row.pack_start(self.power_cancel_button, True, True, 0)
        confirm_row.pack_start(self.power_confirm_button, True, True, 0)
        self.power_confirm_box.pack_start(self.power_confirm_label, False, False, 0)
        self.power_confirm_box.pack_start(confirm_row, False, False, 0)
        panel.pack_start(self.power_confirm_box, False, False, 0)

        self.action_message_label = self._css_class(Gtk.Label(label=""), "dim")
        self.action_message_label.set_xalign(0)
        self.action_message_label.set_line_wrap(True)
        self.action_message_label.set_max_width_chars(40)
        panel.pack_start(self.action_message_label, False, False, 0)

    def _build_wifi_section(self, panel):
        Gtk = self.Gtk
        panel.pack_start(self._section_title("Wi-Fi"), False, False, 0)
        self.wifi_status_label = self._css_class(Gtk.Label(label="--"), "dim-soft")
        self.wifi_status_label.set_xalign(0)
        self.wifi_status_label.set_line_wrap(True)
        self.wifi_status_label.set_max_width_chars(40)
        panel.pack_start(self.wifi_status_label, False, False, 0)
        actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6, homogeneous=True)
        self.wifi_scan_button = Gtk.Button(label="Scan")
        self.wifi_scan_button.set_relief(Gtk.ReliefStyle.NONE)
        self._css_class(self.wifi_scan_button, "tile")
        self.wifi_scan_button.set_tooltip_text("Search for Wi-Fi networks")
        self.wifi_scan_button.connect("clicked", lambda *_a: self._wifi_scan())
        self.wifi_disconnect_button = Gtk.Button(label="Disconnect")
        self.wifi_disconnect_button.set_relief(Gtk.ReliefStyle.NONE)
        self._css_class(self.wifi_disconnect_button, "tile")
        self.wifi_disconnect_button.set_tooltip_text("Disconnect the current Wi-Fi connection")
        self.wifi_disconnect_button.connect("clicked", lambda *_a: self._wifi_disconnect())
        actions.pack_start(self.wifi_scan_button, True, True, 0)
        actions.pack_start(self.wifi_disconnect_button, True, True, 0)
        panel.pack_start(actions, False, False, 0)
        self.wifi_list_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        panel.pack_start(self._list_scroller(self.wifi_list_box), False, False, 0)
        self.wifi_message_label = self._css_class(Gtk.Label(label=""), "dim")
        self.wifi_message_label.set_xalign(0)
        self.wifi_message_label.set_line_wrap(True)
        self.wifi_message_label.set_max_width_chars(40)
        panel.pack_start(self.wifi_message_label, False, False, 0)

        # Inline password form (masked entry, never leaves the panel)
        self.wifi_password_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self.wifi_password_box.set_no_show_all(True)
        self.wifi_password_label = self._css_class(Gtk.Label(label=""), "dim-soft")
        self.wifi_password_label.set_xalign(0)
        self.wifi_password_entry = Gtk.Entry()
        self.wifi_password_entry.set_visibility(False)
        self.wifi_password_entry.set_placeholder_text("Wi-Fi password")
        self.wifi_password_entry.connect("activate", lambda *_a: self._wifi_connect_pending())
        pw_actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6, homogeneous=True)
        self.wifi_password_connect = Gtk.Button(label="Connect")
        self.wifi_password_connect.set_relief(Gtk.ReliefStyle.NONE)
        self._css_class(self.wifi_password_connect, "tile")
        self.wifi_password_connect.connect("clicked", lambda *_a: self._wifi_connect_pending())
        self.wifi_password_cancel = Gtk.Button(label="Cancel")
        self.wifi_password_cancel.set_relief(Gtk.ReliefStyle.NONE)
        self._css_class(self.wifi_password_cancel, "tile")
        self.wifi_password_cancel.connect("clicked", lambda *_a: self._wifi_cancel_pending())
        pw_actions.pack_start(self.wifi_password_connect, True, True, 0)
        pw_actions.pack_start(self.wifi_password_cancel, True, True, 0)
        self.wifi_password_actions = pw_actions
        self.wifi_password_box.pack_start(self.wifi_password_label, False, False, 0)
        self.wifi_password_box.pack_start(self.wifi_password_entry, False, False, 0)
        self.wifi_password_box.pack_start(pw_actions, False, False, 0)
        panel.pack_start(self.wifi_password_box, False, False, 0)

    def _build_bluetooth_section(self, panel):
        Gtk = self.Gtk
        panel.pack_start(self._section_title("Bluetooth"), False, False, 0)
        self.bt_status_label = self._css_class(Gtk.Label(label="--"), "dim-soft")
        self.bt_status_label.set_xalign(0)
        self.bt_status_label.set_line_wrap(True)
        self.bt_status_label.set_max_width_chars(40)
        panel.pack_start(self.bt_status_label, False, False, 0)
        actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6, homogeneous=True)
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

    def _list_scroller(self, box):
        Gtk = self.Gtk
        scroller = Gtk.ScrolledWindow()
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroller.set_propagate_natural_height(True)
        scroller.set_max_content_height(132)
        scroller.set_min_content_height(0)
        scroller.add(box)
        return scroller

    def _section_title(self, text: str):
        label = self._css_class(self.Gtk.Label(label=text), "section-title")
        label.set_xalign(0)
        return label

    def _tile_button(self, icon: str, text: str, callback):
        Gtk = self.Gtk
        button = Gtk.Button()
        button.set_relief(Gtk.ReliefStyle.NONE)
        self._css_class(button, "tile")
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
        icon_label = Gtk.Label(label=icon)
        text_label = Gtk.Label(label=text)
        text_label.set_justify(Gtk.Justification.CENTER)
        box.pack_start(icon_label, False, False, 0)
        box.pack_start(text_label, False, False, 0)
        button.add(box)
        button.connect("clicked", callback)
        return button, text_label

    def _build_calendar_window(self):
        Gtk, Gdk, GLib, Gio, GtkLayerShell = (
            self.Gtk, self.Gdk, self.GLib, self.Gio, self.GtkLayerShell)
        window = self._new_window()
        _make_rgba_window(Gtk, Gdk, window)
        _setup_layer(
            GtkLayerShell, window, NAMESPACE_CALENDAR, GtkLayerShell.Layer.OVERLAY,
            {"TOP": True, "BOTTOM": True, "LEFT": True, "RIGHT": True}, 0,
        )
        GtkLayerShell.set_keyboard_mode(window, GtkLayerShell.KeyboardMode.NONE)
        window.connect("key-press-event", self._on_key_press)
        window.connect("button-press-event", lambda _w, ev: self._on_overlay_click("calendar", ev))

        root = self._css_class(Gtk.Box(orientation=Gtk.Orientation.VERTICAL), "overlay-root")
        panel = self._css_class(Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8), "panel")
        panel.set_size_request(CALENDAR_WIDTH, -1)
        panel.set_halign(Gtk.Align.CENTER)
        panel.set_valign(Gtk.Align.START)
        panel.set_margin_top(EXCLUSIVE_ZONE)
        root.pack_start(panel, True, True, 0)
        window.add(root)
        self.calendar_window = window
        self.calendar_panel = panel

        head = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        prev_button = Gtk.Button(label=ICONS["chevron-left"])
        prev_button.set_relief(Gtk.ReliefStyle.NONE)
        self._css_class(prev_button, "tile", "nav-btn")
        prev_button.set_tooltip_text("Previous month")
        prev_button.connect("clicked", lambda *_a: self._shift_calendar(-1))
        next_button = Gtk.Button(label=ICONS["chevron-right"])
        next_button.set_relief(Gtk.ReliefStyle.NONE)
        self._css_class(next_button, "tile", "nav-btn")
        next_button.set_tooltip_text("Next month")
        next_button.connect("clicked", lambda *_a: self._shift_calendar(1))
        self.month_label = self._css_class(Gtk.Label(label=""), "panel-title")
        self.month_label.set_hexpand(True)
        self.month_label.set_halign(Gtk.Align.CENTER)
        head.pack_start(prev_button, False, False, 0)
        head.pack_start(self.month_label, True, True, 0)
        head.pack_end(next_button, False, False, 0)
        panel.pack_start(head, False, False, 0)

        self.calendar_grid = Gtk.Grid(column_spacing=2, row_spacing=2,
                                      column_homogeneous=True, row_homogeneous=True)
        panel.pack_start(self.calendar_grid, False, False, 0)
        self.calendar_footer = self._css_class(Gtk.Label(label=""), "dim")
        panel.pack_start(self.calendar_footer, False, False, 0)

        window.show_all()
        window.hide()

    # --- timers -----------------------------------------------------------

    def _start_timers(self):
        GLib = self.GLib
        GLib.timeout_add(1000, self._tick_clock)
        GLib.timeout_add(2000, self._tick_status)
        GLib.timeout_add(1500, self._tick_workspaces)
        GLib.timeout_add(2000, self._tick_theme)

    def _tick_clock(self) -> bool:
        try:
            self._refresh_clock()
        except Exception:
            pass
        return True

    def _tick_status(self) -> bool:
        try:
            self._refresh_status()
            if self.menu.is_open("control"):
                self._refresh_info()
                self._net_poll += 1
                if self._net_poll >= 3 and not self.wifi_busy and not self.bt_busy:
                    self._net_poll = 0
                    self._refresh_net()
        except Exception:
            pass
        return True

    def _tick_workspaces(self) -> bool:
        try:
            self._refresh_workspaces()
        except Exception:
            pass
        return True

    def _tick_theme(self) -> bool:
        try:
            if self._theme_changed():
                self._apply_theme()
        except Exception:
            pass
        return True

    # --- refresh ----------------------------------------------------------

    def _refresh_clock(self):
        now = datetime.now()
        self.clock_label.set_text(model.format_clock(now))
        self.date_label.set_text(model.format_date(now))
        self.control_date.set_text(model.format_date(now))
        if self.menu.is_open("calendar"):
            self._draw_calendar()

    def _refresh_status(self):
        """Collect status in a worker thread; never blocks the GTK thread."""
        if self._status_busy:
            return
        self._status_busy = True
        probe = self.probe

        def work():
            return probe.probe_status(), probe.wifi_enabled()

        def done(result):
            self._status_busy = False
            if result is None:
                return
            state, wifi_on = result
            self._apply_status(state, wifi_on)

        def fail(error):
            self._status_busy = False
            self._set_message(self.action_message_label, f"Status check failed: {error}", "error")

        self._run_bg(work, done, fail)

    def _apply_status(self, state, wifi_on):
        self.state = state
        self.wifi_on = wifi_on
        self.bt_on = state.bluetooth.powered
        items = model.status_items(state)
        self._render_status(items)
        self.volume_value.set_text("Muted" if state.volume.muted else
                                   (f"{state.volume.percent}%" if state.volume.percent is not None else "--"))
        self.mute_label.set_text(ICONS["volume-mute"] if state.volume.muted else ICONS["volume"])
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

    def _update_battery(self, battery):
        summary = model.battery_summary(battery)
        self.info_labels["battery"].set_text(summary or "--")
        alert = self.battery_warning.update(battery)
        if alert is not None:
            self.center.notify("Power", alert.message, timestamp=datetime.now().timestamp())
            self._notifications_changed()

    def _update_brightness_persistence(self, bright):
        """Remember brightness changes made outside the slider (for example keys)."""
        if not self._brightness_ready or self._pending_brightness is not None:
            return
        if not bright.available or bright.percent is None:
            return
        if bright.percent != self._brightness_saved:
            if bar_system.save_brightness(bright.percent):
                self._brightness_saved = bright.percent

    def _restore_brightness(self):
        """Apply the saved brightness once at start, in the background."""
        saved = self._brightness_saved
        if saved is None:
            self._brightness_ready = True
            return
        probe = self.probe

        def work():
            return probe.execute(model.command_brightness(saved), timeout=4.0)

        def done(result):
            self._brightness_ready = True
            if not result:
                self._set_message(self.action_message_label,
                                  "Could not restore the saved brightness.", "warn")

        def fail(error):
            self._brightness_ready = True
            self._set_message(self.action_message_label,
                              f"Could not restore brightness: {error}", "warn")

        self._run_bg(work, done, fail)

    def _render_status(self, items):
        if items == self._status_items:
            return
        self._status_items = items
        Gtk = self.Gtk
        for child in self.status_box.get_children():
            self.status_box.remove(child)
        for item in items:
            button = Gtk.Button()
            button.set_relief(Gtk.ReliefStyle.NONE)
            self._css_class(button, "bar-btn", "status-btn")
            context = button.get_style_context()
            if item.level in {"off", "alert", "critical"}:
                context.add_class(item.level)
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=5)
            icon_label = Gtk.Label(label=item.icon)
            text_label = Gtk.Label(label=item.text)
            row.pack_start(icon_label, False, False, 0)
            row.pack_start(text_label, False, False, 0)
            button.add(row)
            button.set_tooltip_text(item.tooltip)
            button.connect("clicked", lambda *_a: self._toggle("control"))
            self.status_box.pack_start(button, False, False, 0)
        self.status_box.show_all()

    def _render_toggles(self):
        self.wifi_button_label.set_text("Wi-Fi\n" + ("On" if self.wifi_on else "Off"))
        self.bt_button_label.set_text("Bluetooth\n" + ("On" if self.bt_on else "Off"))
        for button, active in ((self.wifi_button, self.wifi_on), (self.bt_button, self.bt_on)):
            context = button.get_style_context()
            if active:
                context.add_class("active")
            else:
                context.remove_class("active")

    def _render_info(self):
        for key, label in self.info_labels.items():
            if key == "battery":
                continue  # updated by _update_battery from the battery probe
            label.set_text(self.info.get(key, "--"))
        for mode, button in self.mode_buttons.items():
            context = button.get_style_context()
            if mode == self.palette.mode:
                context.add_class("active")
            else:
                context.remove_class("active")

    def _refresh_info(self):
        if self._info_busy:
            return
        self._info_busy = True
        probe = self.probe

        def work():
            return probe.probe_info()

        def done(result):
            self._info_busy = False
            if result is None:
                return
            self.info = result
            self._render_info()

        def fail(error):
            self._info_busy = False
            self._set_message(self.action_message_label, f"System info failed: {error}", "error")

        self._run_bg(work, done, fail)

    def _refresh_profile(self):
        if self._profile_busy:
            return
        self._profile_busy = True
        probe = self.probe

        def work():
            return probe.probe_power_profile()

        def done(result):
            self._profile_busy = False
            if result is None:
                return
            self.power_profile = result
            self._render_profile()

        def fail(error):
            self._profile_busy = False
            self.power_profile = model.PowerProfileState()
            self._render_profile()
            self._set_message(self.action_message_label,
                              f"Power profile check failed: {error}", "error")

        self._run_bg(work, done, fail)

    def _render_profile(self):
        state = self.power_profile
        for key, button in self.profile_buttons.items():
            button.set_sensitive(state.available and key in state.choices and not self._profile_busy)
            context = button.get_style_context()
            if state.available and key == state.active:
                context.add_class("active")
            else:
                context.remove_class("active")
            if state.available:
                tip = f"Power profile: {model.power_profile_label(key)}"
            else:
                tip = "powerprofilesctl is not installed"
            button.set_tooltip_text(tip)

    def _set_power_profile(self, profile):
        if self._profile_busy or not self.power_profile.available:
            return
        if profile not in self.power_profile.choices:
            return
        self._profile_busy = True
        self._render_profile()
        probe = self.probe

        def work():
            return probe.set_power_profile(profile)

        def done(result):
            self._profile_busy = False
            ok, message = result if result is not None else (False, "Power profile change failed")
            if ok:
                self._set_message(self.action_message_label, message, "ok")
                self._refresh_profile()
            else:
                self._set_message(self.action_message_label, message, "error")
                self._render_profile()

        def fail(error):
            self._profile_busy = False
            self._render_profile()
            self._set_message(self.action_message_label,
                              f"Power profile failed: {error}", "error")

        self._run_bg(work, done, fail)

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
        css = bar_theme.gtk_css(self.palette)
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
                label.set_size_request(34, 28)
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

    def _apply_volume(self) -> bool:
        self._volume_timer = None
        if self._pending_volume is not None:
            value = self._pending_volume
            self._pending_volume = None
            self.probe.launch(model.command_volume(value))
        return False

    def _on_volume_changed(self, scale):
        if self._updating:
            return
        value = int(round(scale.get_value()))
        self.volume_value.set_text(f"{value}%")
        self._pending_volume = value
        if self._volume_timer is None:
            self._volume_timer = self.GLib.timeout_add(180, self._apply_volume)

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

    def _toggle_mute(self):
        self.probe.launch(model.command_mute_toggle())
        self._refresh_status()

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


class BarApplication:
    """Gtk.Application wrapper. Built only when GTK is available."""

    def __init__(self):
        Gtk, Gdk, GLib, Gio, GtkLayerShell = gtk_available()
        self.Gtk = Gtk
        self.Gio = Gio
        self.app = Gtk.Application(application_id="os.angelos.Bar",
                                   flags=Gio.ApplicationFlags.FLAGS_NONE)
        self.app.connect("activate", self._on_activate)
        self.ui = None

    def _on_activate(self, _app):
        if self.ui is not None:
            return
        import bar_system

        probe = bar_system.SystemProbe()
        ui = BarUi(self.app, probe)
        server = None
        try:
            from bar_notifications import NotificationServer

            server = NotificationServer(ui.center, ui._notifications_changed)
            if not server.start():
                server = None
        except Exception:
            server = None
        ui.server = server
        ui._render_notifications()
        self.ui = ui

    def run(self, argv: list[str] | None = None) -> int:
        return int(self.app.run(list(argv) if argv is not None else []))


def run_bar(argv: list[str] | None = None) -> int:
    return BarApplication().run(argv)
