"""AngelOS! Bar - lightweight org.freedesktop.Notifications service.

Uses Gio from python-gobject. When another notification daemon (mako, dunst,
swaync) already owns org.freedesktop.Notifications, start() returns False and
the control center simply shows the stored notifications (possibly none).
"""

from __future__ import annotations

import bar_model as model

BUS_NAME = "org.freedesktop.Notifications"
OBJECT_PATH = "/org/freedesktop/Notifications"
INTERFACE = "org.freedesktop.Notifications"

IFACE_XML = f"""
<node>
  <interface name="{INTERFACE}">
    <method name="Notify">
      <arg name="app_name" type="s" direction="in"/>
      <arg name="replaces_id" type="u" direction="in"/>
      <arg name="app_icon" type="s" direction="in"/>
      <arg name="summary" type="s" direction="in"/>
      <arg name="body" type="s" direction="in"/>
      <arg name="actions" type="as" direction="in"/>
      <arg name="hints" type="a{{sv}}" direction="in"/>
      <arg name="expire_timeout" type="i" direction="in"/>
      <arg name="id" type="u" direction="out"/>
    </method>
    <method name="CloseNotification">
      <arg name="id" type="u" direction="in"/>
    </method>
    <method name="GetCapabilities">
      <arg name="capabilities" type="as" direction="out"/>
    </method>
    <method name="GetServerInformation">
      <arg name="name" type="s" direction="out"/>
      <arg name="vendor" type="s" direction="out"/>
      <arg name="version" type="s" direction="out"/>
      <arg name="spec_version" type="s" direction="out"/>
    </method>
    <signal name="NotificationClosed">
      <arg name="id" type="u"/>
      <arg name="reason" type="u"/>
    </signal>
    <signal name="ActionInvoked">
      <arg name="id" type="u"/>
      <arg name="action_key" type="s"/>
    </signal>
  </interface>
</node>
"""


def gio_available() -> bool:
    try:
        import gi  # noqa: F401
        gi.require_version("Gio", "2.0")
        from gi.repository import Gio, GLib  # noqa: F401
        return True
    except (ImportError, ValueError):
        return False


class NotificationServer:
    """Owns org.freedesktop.Notifications and stores notifications in memory."""

    def __init__(self, center: model.NotificationCenter | None = None, on_change=None):
        self.center = center or model.NotificationCenter()
        self.on_change = on_change
        self.owned = False
        self._bus = None
        self._timers: dict[int, int] = {}

    # --- D-Bus plumbing ---------------------------------------------------

    def start(self) -> bool:
        if not gio_available():
            return False
        from gi.repository import Gio, GLib

        try:
            bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
            flags = 0x4 | 0x1  # DO_NOT_QUEUE | ALLOW_REPLACEMENT
            reply = bus.call_sync(
                "org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                "RequestName", GLib.Variant("(su)", (BUS_NAME, flags)),
                GLib.VariantType.new("(u)"), Gio.DBusCallFlags.NONE, 3000, None,
            )
            result = reply.unpack()[0]
            if result not in (1, 4):  # primary owner or already owner
                return False
            node = Gio.DBusNodeInfo.new_for_xml(IFACE_XML)
            bus.register_object(OBJECT_PATH, node.interfaces[0], self._on_call, self._on_get, None)
            self._bus = bus
            self.owned = True
            return True
        except Exception:
            self.owned = False
            return False

    def _changed(self) -> None:
        if self.on_change is not None:
            self.on_change()

    def _on_get(self, connection, sender, path, interface, property_name):
        return None

    def _emit_closed(self, nid: int, reason: int) -> None:
        if self._bus is None:
            return
        try:
            from gi.repository import GLib
            self._bus.emit_signal(OBJECT_PATH, INTERFACE, "NotificationClosed",
                                  GLib.Variant("(uu)", (int(nid), int(reason))))
        except Exception:
            pass

    def _expire(self, nid: int) -> bool:
        self._timers.pop(nid, None)
        if self.center.close(nid):
            self._emit_closed(nid, 1)  # expired
            self._changed()
        return False

    def _schedule_expiry(self, nid: int, timeout_ms: int) -> None:
        if timeout_ms <= 0:
            return
        try:
            from gi.repository import GLib
            self._timers[nid] = GLib.timeout_add_seconds(
                max(1, timeout_ms // 1000), self._expire, nid)
        except Exception:
            pass

    def _on_call(self, connection, sender, path, interface, method, params, invocation) -> None:
        from gi.repository import GLib

        try:
            if method == "Notify":
                (app_name, replaces_id, app_icon, summary, body,
                 actions, hints, expire_timeout) = params.unpack()
                urgency = 1
                raw = hints.get("urgency", 1) if isinstance(hints, dict) else 1
                if hasattr(raw, "unpack"):
                    raw = raw.unpack()
                try:
                    urgency = int(raw)
                except (TypeError, ValueError):
                    urgency = 1
                nid = self.center.notify(
                    app_name, summary, body, urgency=urgency, replaces_id=int(replaces_id),
                    timestamp=__import__("time").time(), app_icon=app_icon or "")
                invocation.return_value(GLib.Variant("(u)", (nid,)))
                self._schedule_expiry(nid, int(expire_timeout))
                self._changed()
                return
            if method == "CloseNotification":
                (nid,) = params.unpack()
                if self.center.close(int(nid)):
                    self._emit_closed(int(nid), 2)  # dismissed by API
                    self._changed()
                invocation.return_value(None)
                return
            if method == "GetCapabilities":
                invocation.return_value(GLib.Variant("(as)", (["body", "actions", "icon-static"],)))
                return
            if method == "GetServerInformation":
                invocation.return_value(
                    GLib.Variant("(ssss)", ("AngelOS Bar", "AngelOS!", "1.0", "1.2")))
                return
            invocation.return_value(None)
        except Exception:
            try:
                invocation.return_value(None)
            except Exception:
                pass
