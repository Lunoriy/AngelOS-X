#!/usr/bin/env python3
"""AngelOS! OSD pill for volume and brightness.

Usage (through the existing `angel-bar` starter):
    angel-bar --osd volume up|down|mute
    angel-bar --osd brightness up|down
    python3 osd.py --selftest

The first call starts a small server on a local socket. Later calls send
their request to that server, so rapid key presses update one pill instead
of stacking windows. The pill is a Wayland layer surface with namespace
``angelos-osd``; Hyprland blurs it (rules.lua). It stays visible for
OSD_VISIBLE_MS (1.2 s) after the latest change.

Glass, radius, spacing, type and motion come from ../angel_glass.py.
Colors come from the active Dawn/Mono palette (bar/bar_theme.py).
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import socket
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SHARE = HERE.parent

NAMESPACE = "angelos-osd"
VOLUME_STEP = 5
BRIGHTNESS_STEP = 5
IDLE_EXIT_MS = 30000

GLYPH_VOLUME = "\uf028"
GLYPH_MUTE = "\uf026"
GLYPH_BRIGHTNESS = "\uf185"
GLYPH_BRIGHTNESS_LOW = "\uf186"

ACTIONS = {
    "volume": ("up", "down", "mute"),
    "brightness": ("up", "down"),
}


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        return None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _load_glass():
    module = _load("angel_osd_glass", SHARE / "angel_glass.py")
    if module is None:
        raise RuntimeError(f"angel-osd: shared glass scale missing at {SHARE / 'angel_glass.py'}")
    return module


GLASS = _load_glass()


# --- Device commands and parsers (no GTK needed) ---------------------------
def build_commands(kind: str, action: str) -> list[list[str]]:
    """Return the commands that change volume or brightness."""
    if kind == "volume":
        if action == "up":
            return [["wpctl", "set-volume", "-l", "1", "@DEFAULT_AUDIO_SINK@", f"{VOLUME_STEP}%+"]]
        if action == "down":
            return [["wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", f"{VOLUME_STEP}%-"]]
        if action == "mute":
            return [["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "toggle"]]
    elif kind == "brightness":
        if action == "up":
            return [["brightnessctl", "set", f"{BRIGHTNESS_STEP}%+"]]
        if action == "down":
            return [["brightnessctl", "set", f"{BRIGHTNESS_STEP}%-"]]
    raise ValueError(f"unknown OSD request: {kind} {action}")


def probe_commands(kind: str) -> list[list[str]]:
    if kind == "volume":
        return [["wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@"]]
    return [["brightnessctl", "-m"]]


def parse_volume(text: str) -> tuple[int | None, bool]:
    """Parse ``wpctl get-volume`` output into (percent, muted)."""
    match = re.search(r"Volume:\s*([0-9]*\.?[0-9]+)", text or "")
    if match is None:
        return None, False
    percent = int(round(float(match.group(1)) * 100))
    return max(0, min(100, percent)), "[MUTED]" in (text or "")


def parse_brightness(text: str) -> int | None:
    """Parse ``brightnessctl -m`` output (``...,500,1000,50%``) into percent."""
    match = re.search(r"(\d+)%", text or "")
    if match is None:
        return None
    return max(0, min(100, int(match.group(1))))


def describe(kind: str, percent: int | None, muted: bool = False) -> tuple[str, str, int]:
    """Return (glyph, label, fill percent) for the pill."""
    if kind == "volume":
        if muted:
            return GLYPH_MUTE, "Muted", 0
        value = 0 if percent is None else percent
        return (GLYPH_VOLUME if value > 0 else GLYPH_MUTE), f"Volume {value}%", value
    value = 0 if percent is None else percent
    glyph = GLYPH_BRIGHTNESS if value >= 50 else GLYPH_BRIGHTNESS_LOW
    return glyph, f"Brightness {value}%", value


def read_state(kind: str, runner=None) -> tuple[int | None, bool]:
    """Ask the device for the current level. Never raises."""
    if runner is None:
        def runner(argv, timeout=2.0):
            try:
                proc = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
            except (OSError, subprocess.SubprocessError):
                return 127, "", "unavailable"
            return proc.returncode, proc.stdout, proc.stderr

    rc, out, _ = runner(probe_commands(kind)[0])
    if rc != 0:
        return None, False
    if kind == "volume":
        return parse_volume(out)
    return parse_brightness(out), False


def socket_path() -> str:
    runtime = os.environ.get("XDG_RUNTIME_DIR") or "/tmp"
    return os.path.join(runtime, f"angel-osd-{os.getuid()}.sock")


def send_request(kind: str, action: str, path: str | None = None) -> bool:
    """Send one request to a running server. False when no server listens."""
    target = path or socket_path()
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
            client.settimeout(1.0)
            client.connect(target)
            client.sendall((json.dumps({"kind": kind, "action": action}) + "\n").encode("utf-8"))
        return True
    except OSError:
        return False


def osd_css(palette, glass=GLASS) -> str:
    """GTK CSS for the OSD pill (overlay glass, scale radius, scale type)."""
    bg = palette.rgba(palette.bg, glass.OVERLAY_ALPHA)
    border = palette.rgba(palette.fg, glass.LINE_ALPHA)
    fg = palette.rgba(palette.fg, 1.0)
    accent = palette.rgba(palette.accent, 1.0)
    track = palette.rgba(palette.fg, glass.LINE_ALPHA)
    return f"""
window {{
  background-color: transparent;
}}
.osd-pill {{
  background-color: {bg};
  border: 1px solid {border};
  border-radius: {glass.PILL}px;
  box-shadow: {glass.SHADOW};
  padding: {glass.SM}px {glass.LG}px;
}}
.osd-icon {{
  color: {accent};
  font-family: {glass.FONT_STACK};
  font-size: {glass.FONT_DISPLAY}px;
}}
.osd-text {{
  color: {fg};
  font-family: {glass.FONT_STACK};
  font-size: {glass.FONT_BODY}px;
  font-weight: bold;
}}
.osd-level {{
  background-color: {track};
  min-height: {glass.XS}px;
  border-radius: {glass.XS}px;
}}
.osd-level fill {{
  background-color: {accent};
  border-radius: {glass.XS}px;
}}
"""


class OsdServer:
    """One pill, one socket, one hide timer."""

    def __init__(self, kind: str, action: str, sock_path: str | None = None) -> None:
        self.kind = kind
        self.action = action
        self.path = sock_path or socket_path()
        self._http = None
        self._timer_id: int | None = None
        self._idle_id: int | None = None
        self._server: socket.socket | None = None
        self._pending: list[tuple[str, str]] = []

    # -- device and model ------------------------------------------------
    def apply(self, kind: str, action: str) -> tuple[str, str, int]:
        for argv in build_commands(kind, action):
            try:
                subprocess.run(argv, capture_output=True, text=True, timeout=2.0)
            except (OSError, subprocess.SubprocessError):
                pass
        percent, muted = read_state(kind)
        return describe(kind, percent, muted)

    # -- UI ---------------------------------------------------------------
    def _build_ui(self) -> None:
        import gi

        gi.require_version("Gtk", "3.0")
        gi.require_version("Gdk", "3.0")
        gi.require_version("GtkLayerShell", "0.1")
        from gi.repository import Gdk, Gtk, GtkLayerShell

        theme = _load("angel_osd_theme", SHARE / "bar" / "bar_theme.py")
        palette = theme.resolve_theme()
        screen = Gdk.Screen.get_default()
        provider = Gtk.CssProvider()
        provider.load_from_data(osd_css(palette).encode("utf-8"))
        if screen is not None:
            Gtk.StyleContext.add_provider_for_screen(
                screen, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
            )

        window = Gtk.Window(type=Gtk.WindowType.TOPLEVEL)
        window.set_decorated(False)
        window.set_app_paintable(True)
        window.set_skip_taskbar_hint(True)
        window.set_skip_pager_hint(True)
        window.set_accept_focus(False)
        visual = screen.get_rgba_visual() if screen is not None else None
        if visual is not None and screen.is_composited():
            window.set_visual(visual)
        window.set_size_request(-1, -1)

        GtkLayerShell.init_for_window(window)
        GtkLayerShell.set_namespace(window, NAMESPACE)
        GtkLayerShell.set_layer(window, GtkLayerShell.Layer.OVERLAY)
        GtkLayerShell.set_keyboard_mode(window, GtkLayerShell.KeyboardMode.NONE)
        GtkLayerShell.set_anchor(window, GtkLayerShell.Edge.BOTTOM, True)
        GtkLayerShell.set_margin(window, GtkLayerShell.Edge.BOTTOM, GLASS.LG)

        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=GLASS.SM)
        box.get_style_context().add_class("osd-pill")
        self._icon = Gtk.Label(label=GLYPH_VOLUME)
        self._icon.get_style_context().add_class("osd-icon")
        self._text = Gtk.Label(label="")
        self._text.get_style_context().add_class("osd-text")
        box.pack_start(self._icon, False, False, 0)
        box.pack_start(self._text, False, False, 0)

        revealer = Gtk.Revealer()
        revealer.set_transition_type(Gtk.RevealerTransitionType.CROSSFADE)
        revealer.set_transition_duration(GLASS.REVEAL_MS)
        revealer.add(box)

        window.add(revealer)
        window.show_all()
        revealer.set_reveal_child(False)
        self._window = window
        self._revealer = revealer

    def _render(self, kind: str, action: str) -> None:
        glyph, label, _fill = self.apply(kind, action)
        self._icon.set_text(glyph)
        self._text.set_text(label)
        self._window.show_all()
        self._revealer.set_reveal_child(True)
        if self._timer_id is not None:
            self.GLib.source_remove(self._timer_id)
        self._timer_id = self.GLib.timeout_add(GLASS.OSD_VISIBLE_MS, self._hide)

    def _hide(self) -> bool:
        self._timer_id = None
        self._revealer.set_reveal_child(False)
        if self._idle_id is not None:
            self.GLib.source_remove(self._idle_id)
        self._idle_id = self.GLib.timeout_add(IDLE_EXIT_MS, self._quit)
        return False

    def _quit(self) -> bool:
        self._idle_id = None
        self._close_server()
        self.Gtk.main_quit()
        return False

    # -- socket -----------------------------------------------------------
    def _bind(self) -> bool:
        """Bind the local socket. False when another server already owns it."""
        try:
            if os.path.exists(self.path):
                os.unlink(self.path)
        except OSError:
            pass
        server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            server.bind(self.path)
        except OSError:
            server.close()
            return False
        server.listen(8)
        server.setblocking(False)
        self._server = server
        return True

    def _close_server(self) -> None:
        if self._server is not None:
            try:
                self._server.close()
            except OSError:
                pass
            self._server = None
        try:
            if os.path.exists(self.path):
                os.unlink(self.path)
        except OSError:
            pass

    def _on_accept(self, _source, condition) -> bool:
        if not (condition & self.GLib.IO_IN):
            return True
        try:
            conn, _addr = self._server.accept()
        except OSError:
            return True
        with conn:
            conn.settimeout(0.5)
            try:
                data = conn.recv(4096).decode("utf-8", "replace")
            except OSError:
                data = ""
        for line in data.splitlines():
            try:
                request = json.loads(line)
            except ValueError:
                continue
            kind, action = request.get("kind"), request.get("action")
            if kind in ACTIONS and action in ACTIONS[kind]:
                self._pending.append((kind, action))
        if self._pending:
            kind, action = self._pending[-1]
            self._pending.clear()
            self._render(kind, action)
        return True

    def run(self) -> int:
        if not self._bind():
            # Another process won the race: hand the request over.
            if send_request(self.kind, self.action, self.path):
                return 0
            return 1
        import gi

        gi.require_version("Gtk", "3.0")
        from gi.repository import GLib, Gtk

        self.GLib = GLib
        self.Gtk = Gtk
        self._build_ui()
        self._http = GLib.io_add_watch(
            self._server.fileno(), GLib.PRIORITY_DEFAULT,
            GLib.IO_IN | GLib.IO_HUP | GLib.IO_ERR,
            self._on_accept,
        )
        self._render(self.kind, self.action)
        Gtk.main()
        return 0


# --- CLI / selftest ---------------------------------------------------------
def parse_args(argv: list[str]) -> tuple[str, str]:
    if len(argv) != 2:
        raise ValueError("usage: angel-bar --osd <volume|brightness> <up|down|mute>")
    kind, action = argv[0], argv[1]
    if kind not in ACTIONS or action not in ACTIONS[kind]:
        raise ValueError(f"angel-osd: unsupported request '{kind} {action}'")
    return kind, action


def selftest() -> int:
    assert parse_volume("Volume: 0.42\n") == (42, False)
    assert parse_volume("Volume: 0.10 [MUTED]\n") == (10, True)
    assert parse_volume("garbage") == (None, False)
    assert parse_brightness("intel_backlight,backlight,500,1000,50%\n") == 50
    assert parse_brightness("") is None
    assert build_commands("volume", "up")[0][-1] == f"{VOLUME_STEP}%+"
    assert build_commands("brightness", "down")[0] == ["brightnessctl", "set", f"{BRIGHTNESS_STEP}%-"]
    assert describe("volume", 40, False) == (GLYPH_VOLUME, "Volume 40%", 40)
    assert describe("volume", 40, True) == (GLYPH_MUTE, "Muted", 0)
    assert describe("brightness", 70) == (GLYPH_BRIGHTNESS, "Brightness 70%", 70)
    assert GLASS.OSD_VISIBLE_MS == 1200
    assert parse_args(["volume", "mute"]) == ("volume", "mute")
    for bad in (["volume", "sideways"], ["disk", "up"], ["volume"]):
        try:
            parse_args(bad)
        except ValueError:
            pass
        else:
            raise AssertionError(f"accepted bad args {bad}")
    print("angel-osd selftest: ok")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if args == ["--selftest"]:
        return selftest()
    if args in (["--help"], ["-h"]):
        print("usage: angel-bar --osd <volume|brightness> <up|down|mute>")
        return 0
    try:
        kind, action = parse_args(args)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    if send_request(kind, action):
        return 0
    try:
        return OsdServer(kind, action).run()
    except Exception as exc:  # no GTK or no display: change nothing, report once
        print(f"angel-osd: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
