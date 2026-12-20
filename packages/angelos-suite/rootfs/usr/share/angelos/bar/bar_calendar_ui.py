"""AngelOS! Bar - calendar window and overlay control mixin."""

from __future__ import annotations

from datetime import datetime

import bar_model as model
import bar_theme
from bar_model import ICONS

NAMESPACE_CALENDAR = bar_theme.NAMESPACE_CALENDAR
CALENDAR_WIDTH = 312
EXCLUSIVE_ZONE = bar_theme.BAR_EXCLUSIVE_ZONE
BAR_MARGIN = bar_theme.BAR_MARGIN


class CalendarOverlayMixin:
    def _build_calendar_window(self):
        Gtk, Gdk, GLib, Gio, GtkLayerShell = (
            self.Gtk, self.Gdk, self.GLib, self.Gio, self.GtkLayerShell)
        from bar_ui import _make_rgba_window, _setup_layer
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
            self._refresh_updates()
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
