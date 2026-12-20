"""AngelOS! Bar - notification list mixin for the control center."""

from __future__ import annotations

from datetime import datetime

import bar_model as model
from bar_model import ICONS


class NotificationsMixin:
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

    def _dismiss_notification(self, nid: int):
        self.center.close(nid)
        self._render_notifications()

    def _clear_notifications(self):
        self.center.clear()
        self._render_notifications()
