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

import bar_audio
import bar_gaming
import bar_model as model
import bar_netbt as netbt
import bar_system
import bar_theme
import bar_update
import monitors as monitor_util
from bar_model import ICONS, MenuState, NotificationCenter, StatusState
from bar_update_ui import UpdatePanelMixin
from bar_gaming_ui import GamingPanelMixin
from bar_ui_core_actions import BarUiActionsMixin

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
                 exclusive_zone: int = 0, margins: dict | None = None,
                 monitor=None) -> None:
    GtkLayerShell.init_for_window(window)
    if monitor is not None and hasattr(GtkLayerShell, "set_monitor"):
        GtkLayerShell.set_monitor(window, monitor)
    GtkLayerShell.set_namespace(window, namespace)
    GtkLayerShell.set_layer(window, layer)
    for edge_name, enabled in anchors.items():
        edge = getattr(GtkLayerShell.Edge, edge_name)
        GtkLayerShell.set_anchor(window, edge, bool(enabled))
    GtkLayerShell.set_exclusive_zone(window, exclusive_zone)
    for edge_name, value in (margins or {}).items():
        edge = getattr(GtkLayerShell.Edge, edge_name)
        GtkLayerShell.set_margin(window, edge, int(value))


class BarUi(BarUiActionsMixin, bar_audio.AudioPanelMixin, UpdatePanelMixin, GamingPanelMixin):
    """Builds and drives the bar, control center and calendar."""

    def __init__(self, app, probe, server=None, monitor=None):
        self.Gtk, self.Gdk, self.GLib, self.Gio, self.GtkLayerShell = gtk_available()
        self.app = app
        self.probe = probe
        self.monitor = monitor or monitor_util.load().Monitor(name="", scale=1.0)
        self.scale = self.monitor.scale
        self.metrics = monitor_util.load().bar_metrics(self.scale)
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
        self._brightness_timer = None
        self._pending_brightness: int | None = None
        self._init_audio()
        self._init_printers()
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
        self.updates = bar_update.UpdateMonitor()
        self._update_signature = None
        self._update_dialog = None
        self.gaming = bar_gaming.GamingMonitor()
        self.gaming_status = bar_gaming.GamingStatus()
        self.gaming_gamemode = True
        self.gaming_mangohud = True
        self._gaming_busy = False
        self._gaming_dialog = None

        self._build_windows()
        self._apply_theme(force=True)
        self._refresh_clock()
        self._refresh_status()
        self._refresh_net()
        self._refresh_workspaces()
        self._refresh_info()
        self._refresh_updates()
        self._refresh_gaming()
        self._start_command_server()
        self._refresh_audio()
        self._refresh_profile()
        self._refresh_printers()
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
        m = self.metrics
        gdk_monitor = monitor_util.load().gdk_monitor_for_display(Gdk, self.monitor)
        window = self._new_window()
        _make_rgba_window(Gtk, Gdk, window)
        _setup_layer(
            GtkLayerShell, window, NAMESPACE_BAR, GtkLayerShell.Layer.TOP,
            {"TOP": True, "LEFT": True, "RIGHT": True}, m.exclusive_zone,
            {"TOP": m.margin, "LEFT": m.margin, "RIGHT": m.margin},
            monitor=gdk_monitor,
        )
        GtkLayerShell.set_keyboard_mode(window, GtkLayerShell.KeyboardMode.NONE)
        window.set_size_request(-1, m.bar_height)
        window.connect("key-press-event", self._on_key_press)

        bar_box = self._css_class(Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL), "bar-box")
        overlay = Gtk.Overlay()
        bar_box.pack_start(overlay, True, True, 0)

        # Left: workspaces
        self.workspace_box = self._css_class(Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL),
                                             "bar-left")
        self.workspace_box.set_valign(Gtk.Align.CENTER)
        self.workspace_box.set_margin_start(m.margin)
        overlay.add_overlay(self.workspace_box)

        # Centre: clock button
        self.clock_button = Gtk.Button()
        self.clock_button.set_relief(Gtk.ReliefStyle.NONE)
        self._css_class(self.clock_button, "bar-btn", "clock-btn")
        self.clock_button.set_valign(Gtk.Align.CENTER)
        self.clock_button.set_halign(Gtk.Align.CENTER)
        self.clock_button.set_tooltip_text("Calendar")
        clock_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=m.px(8))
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
        self.status_box.set_margin_end(m.margin)
        overlay.add_overlay(self.status_box)

        # Short on-screen indicator for the media keys
        self.osd_label = self._css_class(Gtk.Label(label=""), "osd-pill")
        self.osd_label.set_valign(Gtk.Align.CENTER)
        self.osd_label.set_halign(Gtk.Align.CENTER)
        self.osd_label.set_no_show_all(True)
        self.osd_label.hide()
        overlay.add_overlay(self.osd_label)

        window.add(bar_box)
        self.bar_window = window
        window.show_all()

    def _build_control_window(self):
        Gtk, Gdk, GLib, Gio, GtkLayerShell = (
            self.Gtk, self.Gdk, self.GLib, self.Gio, self.GtkLayerShell)
        m = self.metrics
        gdk_monitor = monitor_util.load().gdk_monitor_for_display(Gdk, self.monitor)
        window = self._new_window()
        _make_rgba_window(Gtk, Gdk, window)
        _setup_layer(
            GtkLayerShell, window, NAMESPACE_CONTROL, GtkLayerShell.Layer.OVERLAY,
            {"TOP": True, "BOTTOM": True, "LEFT": True, "RIGHT": True}, 0,
            monitor=gdk_monitor,
        )
        GtkLayerShell.set_keyboard_mode(window, GtkLayerShell.KeyboardMode.NONE)
        window.connect("key-press-event", self._on_key_press)
        window.connect("button-press-event", lambda _w, ev: self._on_overlay_click("control", ev))

        root = self._css_class(Gtk.Box(orientation=Gtk.Orientation.VERTICAL), "overlay-root")
        panel = self._css_class(Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10), "panel")
        panel.set_size_request(m.px(PANEL_WIDTH), -1)
        panel.set_halign(Gtk.Align.END)
        panel.set_valign(Gtk.Align.START)
        scroller = Gtk.ScrolledWindow()
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroller.set_propagate_natural_height(True)
        screen = Gdk.Screen.get_default()
        if gdk_monitor is not None:
            screen_height = gdk_monitor.get_geometry().height
        else:
            screen_height = screen.get_height() if screen is not None else 900
        scroller.set_max_content_height(max(m.px(320), min(m.px(840), screen_height - m.exclusive_zone - m.px(24))))
        scroller.set_min_content_height(0)
        scroller.set_halign(Gtk.Align.END)
        scroller.set_valign(Gtk.Align.START)
        scroller.set_margin_top(m.exclusive_zone)
        scroller.set_margin_end(m.margin + m.px(4))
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

        self._build_update_section(panel)
        self._build_gaming_section(panel)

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

        self._build_audio_section(panel)
        self._build_printers_section(panel)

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
        self.brightness_value.set_size_request(self.metrics.px(42), -1)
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
        scroller.set_max_content_height(self.metrics.px(176))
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
        m = self.metrics
        gdk_monitor = monitor_util.load().gdk_monitor_for_display(Gdk, self.monitor)
        window = self._new_window()
        _make_rgba_window(Gtk, Gdk, window)
        _setup_layer(
            GtkLayerShell, window, NAMESPACE_CALENDAR, GtkLayerShell.Layer.OVERLAY,
            {"TOP": True, "BOTTOM": True, "LEFT": True, "RIGHT": True}, 0,
            monitor=gdk_monitor,
        )
        GtkLayerShell.set_keyboard_mode(window, GtkLayerShell.KeyboardMode.NONE)
        window.connect("key-press-event", self._on_key_press)
        window.connect("button-press-event", lambda _w, ev: self._on_overlay_click("calendar", ev))

        root = self._css_class(Gtk.Box(orientation=Gtk.Orientation.VERTICAL), "overlay-root")
        panel = self._css_class(Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8), "panel")
        panel.set_size_request(m.px(CALENDAR_WIDTH), -1)
        panel.set_halign(Gtk.Align.CENTER)
        panel.set_valign(Gtk.Align.START)
        panel.set_margin_top(m.exclusive_zone)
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

        self.calendar_grid = Gtk.Grid(column_spacing=self.metrics.px(2), row_spacing=self.metrics.px(2),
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
        GLib.timeout_add(500, self._tick_update)
        GLib.timeout_add(8000, self._tick_gaming)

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
                self._audio_poll += 1
                if self._audio_poll >= 2 and not self.audio_busy:
                    self._audio_poll = 0
                    self._refresh_audio()
                self._print_poll += 1
                if self._print_poll >= 4 and not self.print_busy:
                    self._print_poll = 0
                    self._refresh_printers()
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
        settings = bar_theme.load_settings()
        hour12 = model.bar_clock_hour12(settings)
        date_style = model.bar_date_style(settings)
        self.clock_label.set_text(model.format_clock(now, hour12=hour12))
        self.date_label.set_text(model.format_date(now, date_style))
        self.control_date.set_text(model.format_date(now, date_style))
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
            if item.id == "update":
                self._css_class(button, "update-btn")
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

    # Printing section hooks (implemented in bar_ui.py, no-ops without it).

    def _init_printers(self):
        pass

    def _build_printers_section(self, panel):
        pass

    def _refresh_printers(self):
        pass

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
        self.uis = []
        self.monitor_server = None

    def _on_activate(self, _app):
        if self.ui is not None:
            return
        import bar_system

        probe = bar_system.SystemProbe()
        monitor_mod = monitor_util.load()
        setting = bar_theme.bar_monitor_setting()
        selected = monitor_mod.select_bar_monitors(probe.monitors(), setting)
        if not selected:
            selected = [monitor_mod.Monitor(name="", scale=1.0)]
        uis = [BarUi(self.app, probe, monitor=monitor) for monitor in selected]
        server = None
        try:
            from bar_notifications import NotificationServer

            def changed():
                for item in uis:
                    item._notifications_changed()

            server = NotificationServer(uis[0].center, changed)
            if not server.start():
                server = None
        except Exception:
            server = None
        for ui in uis:
            ui.server = server
            ui._render_notifications()
        self.uis = uis
        self.monitor_server = server
        self.ui = uis[0]

    def run(self, argv: list[str] | None = None) -> int:
        return int(self.app.run(list(argv) if argv is not None else []))


def run_bar(argv: list[str] | None = None) -> int:
    return BarApplication().run(argv)
