"""GTK 3 front end for AngelOS VLC.

A translucent, rounded "liquid glass" controller window. VLC itself runs
without its own Qt interface (``--intf=dummy``) and only renders the video
window; Hyprland makes that window translucent, blurred and rounded through
the ``angelos-vlc-glass`` rule in ``rules.lua``. Text in this window stays
opaque because only the surfaces behind it are translucent.
"""

from __future__ import annotations

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("Pango", "1.0")

from gi.repository import Gdk, Gio, GLib, Gtk, Pango  # noqa: E402

from . import monitors as monitor_util  # noqa: E402
from .core import (  # noqa: E402
    SEEK_STEP,
    VOLUME_STEP,
    PlayerState,
    VlcError,
    VlcRcClient,
    format_time,
    parse_drop,
)
from .palette import GLASS as glass, Palette, build_css  # noqa: E402

# Nerd Font glyphs (JetBrainsMono Nerd Font is part of the AngelOS package set).
GLYPH_PLAY = "\uf04b"
GLYPH_PAUSE = "\uf04c"
GLYPH_PREV = "\uf048"
GLYPH_NEXT = "\uf051"
GLYPH_STOP = "\uf04d"
GLYPH_FULLSCREEN = "\uf065"
GLYPH_EXIT_FULLSCREEN = "\uf066"
GLYPH_VOLUME = "\uf028"
GLYPH_MUTE = "\uf026"
GLYPH_LIST = "\uf03a"
GLYPH_FOLDER = "\uf07c"
GLYPH_LINK = "\uf0c1"
GLYPH_FILM = "\uf008"

SEEK_SCALE_MAX = 1000
TICK_MS = 250


class AngelVlcWindow(Gtk.ApplicationWindow):
    """The AngelOS VLC glass controller window."""

    def __init__(self, app: "AngelVlcApplication", client: VlcRcClient, palette: Palette) -> None:
        super().__init__(application=app, title="AngelOS VLC")
        self.client = client
        self.palette = palette
        self._syncing = False
        self._dragging_seek = False
        self._playlist_open = False
        self._playlist_signature: tuple | None = None
        self._toast_token = 0
        self._timer_id: int | None = None

        self.set_wmclass("angel-vlc", "AngelVLC")
        monitor_mod = monitor_util.load()
        self.monitor = (monitor_mod.focused_monitor(monitor_mod.query_hyprctl_monitors())
                        or monitor_mod.Monitor(name="", scale=1.0))
        self.scale = self.monitor.scale
        self.set_default_size(round(1024 * self.scale), round(640 * self.scale))
        self.set_size_request(max(640, round(660 * self.scale)), max(400, round(420 * self.scale)))
        self.set_app_paintable(True)
        screen = self.get_screen()
        visual = screen.get_rgba_visual()
        if visual is not None and screen.is_composited():
            self.set_visual(visual)

        self._style = Gtk.CssProvider()
        self._style.load_from_data(build_css(palette).encode("utf-8"))
        Gtk.StyleContext.add_provider_for_screen(
            screen, self._style, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )
        self.get_style_context().add_class("angelvlc")

        self._build_ui()
        self._setup_dnd()
        self.add_events(Gdk.EventMask.KEY_PRESS_MASK)
        self.connect("key-press-event", self._on_key_press)
        self.connect("destroy", self._on_destroy)
        self._timer_id = GLib.timeout_add(TICK_MS, self._on_tick)
        self._refresh(self.client.snapshot())

    def place_on_monitor(self) -> bool:
        """Centre the window on the monitor that currently has the focus."""
        return monitor_util.load().move_window_to_monitor(
            self, Gdk, self.monitor, self.get_size())

    # -- construction -----------------------------------------------------
    def _build_ui(self) -> None:
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=glass.SM)
        self.add(root)

        # Top bar: brand, open actions, playlist and video fullscreen.
        top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=glass.XS)
        top.get_style_context().add_class("glass-panel")
        top.get_style_context().add_class("top-bar")
        top.set_margin_top(glass.MD)
        top.set_margin_start(glass.MD)
        top.set_margin_end(glass.MD)
        brand = Gtk.Label(label="ANGELOS VLC")
        brand.get_style_context().add_class("brand")
        brand.set_xalign(0.0)
        brand.set_hexpand(True)
        brand.set_margin_start(6)
        top.pack_start(brand, True, True, 0)
        top.pack_end(self._button(GLYPH_FULLSCREEN, "Video fullscreen (F)", self._on_fullscreen), False, False, 0)
        self._playlist_button = self._button(GLYPH_LIST, "Playlist", self._on_toggle_playlist)
        top.pack_end(self._playlist_button, False, False, 0)
        top.pack_end(self._button(GLYPH_LINK, "Open URL (U)", self._choose_url), False, False, 0)
        top.pack_end(self._button(GLYPH_FOLDER, "Open file (O)", self._choose_file), False, False, 0)
        root.pack_start(top, False, False, 0)

        # Content: now-playing panel, playlist overlay and toast.
        content = Gtk.Overlay()
        content.set_hexpand(True)
        content.set_vexpand(True)
        root.pack_start(content, True, True, 0)

        center = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        center.set_hexpand(True)
        center.set_vexpand(True)
        center.set_halign(Gtk.Align.FILL)
        center.set_valign(Gtk.Align.FILL)
        center.set_margin_start(glass.MD)
        center.set_margin_end(glass.MD)
        content.add(center)

        now = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=glass.SM)
        now.get_style_context().add_class("glass-panel")
        now.get_style_context().add_class("now-playing")
        now.set_halign(Gtk.Align.CENTER)
        now.set_valign(Gtk.Align.CENTER)
        now.set_size_request(420, -1)
        self._now_glyph = Gtk.Label(label=GLYPH_FILM)
        self._now_glyph.get_style_context().add_class("now-glyph")
        self._now_glyph.set_justify(Gtk.Justification.CENTER)
        now.pack_start(self._now_glyph, False, False, 0)
        self._now_title = Gtk.Label(label="Nothing playing")
        self._now_title.get_style_context().add_class("now-title")
        self._now_title.set_justify(Gtk.Justification.CENTER)
        self._now_title.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
        self._now_title.set_max_width_chars(44)
        self._now_title.set_line_wrap(True)
        self._now_title.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
        self._now_title.set_lines(2)
        now.pack_start(self._now_title, False, False, 0)
        self._now_state = Gtk.Label(label="Open a file or URL to play in VLC")
        self._now_state.get_style_context().add_class("now-state")
        self._now_state.set_justify(Gtk.Justification.CENTER)
        now.pack_start(self._now_state, False, False, 0)
        hint = Gtk.Label(label="Space play/pause  ·  ←/→ seek  ·  ↑/↓ volume  ·  O file  ·  U URL")
        hint.get_style_context().add_class("dim")
        hint.set_justify(Gtk.Justification.CENTER)
        now.pack_start(hint, False, False, 0)
        center.pack_start(now, True, True, 0)

        # Toast for errors and hints.
        self._toast = Gtk.Label(label="")
        self._toast.get_style_context().add_class("toast")
        self._toast.set_no_show_all(True)
        self._toast_revealer = Gtk.Revealer()
        self._toast_revealer.set_transition_type(Gtk.RevealerTransitionType.CROSSFADE)
        self._toast_revealer.set_transition_duration(glass.REVEAL_MS)
        self._toast_revealer.set_halign(Gtk.Align.CENTER)
        self._toast_revealer.set_valign(Gtk.Align.START)
        self._toast_revealer.set_margin_top(glass.MD)
        self._toast_revealer.add(self._toast)
        content.add_overlay(self._toast_revealer)

        # Playlist panel (slides in from the right).
        playlist_panel = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=glass.SM)
        playlist_panel.get_style_context().add_class("glass-panel")
        playlist_panel.get_style_context().add_class("playlist-panel")
        playlist_panel.set_size_request(320, -1)
        heading_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=glass.XS)
        heading = Gtk.Label(label="Playlist")
        heading.get_style_context().add_class("accent")
        heading.set_xalign(0.0)
        heading.set_hexpand(True)
        heading_row.pack_start(heading, True, True, 0)
        heading_row.pack_end(self._button("Clear", "Clear the playlist", self._on_clear_playlist), False, False, 0)
        playlist_panel.pack_start(heading_row, False, False, 0)
        scroller = Gtk.ScrolledWindow()
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroller.set_vexpand(True)
        self._playlist_list = Gtk.ListBox()
        self._playlist_list.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self._playlist_list.set_activate_on_single_click(True)
        self._playlist_list.connect("row-activated", self._on_playlist_activated)
        scroller.add(self._playlist_list)
        playlist_panel.pack_start(scroller, True, True, 0)
        self._playlist_revealer = Gtk.Revealer()
        self._playlist_revealer.set_transition_type(Gtk.RevealerTransitionType.SLIDE_LEFT)
        self._playlist_revealer.set_transition_duration(glass.SLOW_MS)
        self._playlist_revealer.set_valign(Gtk.Align.FILL)
        self._playlist_revealer.set_halign(Gtk.Align.END)
        self._playlist_revealer.set_margin_top(glass.MD)
        self._playlist_revealer.set_margin_bottom(glass.MD)
        self._playlist_revealer.set_margin_end(glass.MD)
        self._playlist_revealer.add(playlist_panel)
        content.add_overlay(self._playlist_revealer)

        # Bottom control bar.
        bottom = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=glass.SM)
        bottom.get_style_context().add_class("glass-panel")
        bottom.get_style_context().add_class("control-bar")
        bottom.set_margin_start(glass.MD)
        bottom.set_margin_end(glass.MD)
        bottom.set_margin_bottom(glass.MD)
        bottom.pack_start(self._button(GLYPH_PREV, "Previous (P)", self._on_previous), False, False, 0)
        self._play_button = self._button(GLYPH_PLAY, "Play / Pause (Space)", self._on_play_pause, primary=True)
        bottom.pack_start(self._play_button, False, False, 0)
        bottom.pack_start(self._button(GLYPH_NEXT, "Next (N)", self._on_next), False, False, 0)
        bottom.pack_start(self._button(GLYPH_STOP, "Stop", self._on_stop), False, False, 0)

        self._time_current = Gtk.Label(label="00:00")
        self._time_current.set_width_chars(5)
        bottom.pack_start(self._time_current, False, False, 4)

        self._seek = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, SEEK_SCALE_MAX, 1)
        self._seek.set_draw_value(False)
        self._seek.set_can_focus(False)
        self._seek.set_hexpand(True)
        self._seek.set_size_request(160, -1)
        self._seek.connect("button-press-event", self._on_seek_press)
        self._seek.connect("button-release-event", self._on_seek_release)
        self._seek.connect("change-value", self._on_seek_change)
        bottom.pack_start(self._seek, True, True, 4)

        self._time_total = Gtk.Label(label="--:--")
        self._time_total.set_width_chars(5)
        bottom.pack_start(self._time_total, False, False, 4)

        self._volume_button = self._button(GLYPH_VOLUME, "Mute (M)", self._on_mute)
        bottom.pack_start(self._volume_button, False, False, 0)
        self._volume = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 100, 1)
        self._volume.set_draw_value(False)
        self._volume.set_can_focus(False)
        self._volume.set_size_request(92, -1)
        self._volume.connect("value-changed", self._on_volume_change)
        bottom.pack_start(self._volume, False, False, 0)
        root.pack_end(bottom, False, False, 0)

    def _button(self, label: str, tooltip: str, callback, primary: bool = False) -> Gtk.Button:
        button = Gtk.Button(label=label)
        button.set_relief(Gtk.ReliefStyle.NONE)
        button.set_can_focus(False)
        button.set_tooltip_text(tooltip)
        context = button.get_style_context()
        context.add_class("flat-glass")
        if primary:
            context.add_class("primary")
        button.connect("clicked", lambda _button: callback())
        return button

    # -- helpers ----------------------------------------------------------
    def _action(self, function, *args) -> None:
        try:
            function(*args)
        except VlcError as exc:
            self._notify(str(exc))
        self._refresh(self.client.snapshot())

    def _notify(self, text: str) -> None:
        self._toast_token += 1
        token = self._toast_token
        self._toast.set_text(text)
        self._toast.set_no_show_all(False)
        self._toast.show()
        self._toast_revealer.set_reveal_child(True)

        def hide() -> bool:
            if token == self._toast_token:
                self._toast_revealer.set_reveal_child(False)
            return False

        GLib.timeout_add(3200, hide)

    # -- playback actions -------------------------------------------------
    def _on_play_pause(self) -> None:
        self._action(self.client.toggle_pause)

    def _on_previous(self) -> None:
        self._action(self.client.play_previous)

    def _on_next(self) -> None:
        self._action(self.client.play_next)

    def _on_stop(self) -> None:
        self._action(self.client.stop)

    def _on_mute(self) -> None:
        self._action(self.client.toggle_mute)

    def _on_fullscreen(self) -> None:
        self._action(self.client.toggle_video_fullscreen)

    def _on_clear_playlist(self) -> None:
        self._action(self.client.clear_playlist)

    def _on_toggle_playlist(self) -> None:
        self._playlist_open = not self._playlist_open
        context = self._playlist_button.get_style_context()
        if self._playlist_open:
            context.add_class("active")
        else:
            context.remove_class("active")
        self._playlist_revealer.set_reveal_child(self._playlist_open)

    def _on_volume_change(self, scale: Gtk.Scale) -> None:
        if self._syncing:
            return
        self._action(self.client.set_volume, int(round(scale.get_value())))

    def _on_seek_press(self, _scale, _event) -> bool:
        self._dragging_seek = True
        return False

    def _on_seek_release(self, scale, _event) -> bool:
        self._dragging_seek = False
        snapshot = self.client.snapshot()
        if snapshot.length > 0:
            self._action(self.client.seek_to, scale.get_value() / SEEK_SCALE_MAX * snapshot.length)
        return False

    def _on_seek_change(self, _scale, _scroll, value) -> bool:
        return False

    def _on_playlist_activated(self, _listbox, row: Gtk.ListBoxRow) -> None:
        self._action(self.client.select_index, row.get_index())

    # -- dialogs ----------------------------------------------------------
    def _choose_file(self) -> None:
        dialog = Gtk.FileChooserDialog(
            title="Open media",
            transient_for=self,
            action=Gtk.FileChooserAction.OPEN,
        )
        dialog.add_buttons(
            "Cancel", Gtk.ResponseType.CANCEL,
            "Open", Gtk.ResponseType.ACCEPT,
        )
        dialog.set_select_multiple(True)
        media_filter = Gtk.FileFilter()
        media_filter.set_name("Media files")
        for pattern in (
            "*.mp4", "*.mkv", "*.webm", "*.mov", "*.avi", "*.m4v", "*.ts", "*.ogv",
            "*.mp3", "*.flac", "*.ogg", "*.opus", "*.m4a", "*.wav", "*.aac",
        ):
            media_filter.add_pattern(pattern)
        dialog.add_filter(media_filter)
        all_filter = Gtk.FileFilter()
        all_filter.set_name("All files")
        all_filter.add_pattern("*")
        dialog.add_filter(all_filter)

        def on_response(chooser, response_id):
            files = list(chooser.get_filenames()) if response_id == Gtk.ResponseType.ACCEPT else []
            chooser.destroy()
            if files:
                self._action(self.client.open_sources, files, True)

        dialog.connect("response", on_response)
        dialog.show_all()

    def _choose_url(self) -> None:
        dialog = Gtk.Dialog(title="Open URL", transient_for=self, modal=True)
        dialog.add_buttons("Cancel", Gtk.ResponseType.CANCEL, "Open", Gtk.ResponseType.ACCEPT)
        dialog.set_default_response(Gtk.ResponseType.ACCEPT)
        entry = Gtk.Entry()
        entry.set_placeholder_text("https://example.com/video.mp4")
        entry.set_activates_default(True)
        entry.set_size_request(420, -1)
        dialog.get_content_area().set_border_width(14)
        dialog.get_content_area().add(entry)

        def on_response(dlg, response_id):
            url = entry.get_text().strip()
            dlg.destroy()
            if response_id == Gtk.ResponseType.ACCEPT and url:
                self._action(self.client.open_sources, [url], True)

        dialog.connect("response", on_response)
        dialog.show_all()
        entry.grab_focus()

    # -- drag and drop ----------------------------------------------------
    def _setup_dnd(self) -> None:
        targets = [
            Gtk.TargetEntry.new("text/uri-list", 0, 0),
            Gtk.TargetEntry.new("text/plain;charset=utf-8", 0, 1),
            Gtk.TargetEntry.new("text/plain", 0, 1),
        ]
        self.drag_dest_set(Gtk.DestDefaults.ALL, targets, Gdk.DragAction.COPY)
        self.connect("drag-data-received", self._on_drag_data)

    def _on_drag_data(self, _widget, _context, _x, _y, selection_data, _info, _time) -> None:
        data = selection_data.get_data()
        if isinstance(data, (bytes, bytearray)):
            text = bytes(data).decode("utf-8", "replace")
        else:
            text = selection_data.get_text() or ""
        sources = parse_drop(text)
        if not sources:
            return
        replace = not self.client.snapshot().playlist
        self._action(self.client.open_sources, sources, replace)

    # -- keyboard ---------------------------------------------------------
    def _on_key_press(self, _widget, event: Gdk.EventKey) -> bool:
        name = (Gdk.keyval_name(event.keyval) or "").lower()
        modifiers = event.state & Gtk.accelerator_get_default_mod_mask()
        control = bool(modifiers & Gdk.ModifierType.CONTROL_MASK)
        shift = bool(modifiers & Gdk.ModifierType.SHIFT_MASK)
        if control and name == "o":
            self._choose_file()
            return True
        if name == "o":
            self._choose_file()
            return True
        if name == "u":
            self._choose_url()
            return True
        if name == "space":
            self._on_play_pause()
            return True
        if name == "left":
            self._action(self.client.seek_by, -(30.0 if shift else SEEK_STEP))
            return True
        if name == "right":
            self._action(self.client.seek_by, 30.0 if shift else SEEK_STEP)
            return True
        if name == "up":
            self._action(self.client.change_volume, VOLUME_STEP)
            return True
        if name == "down":
            self._action(self.client.change_volume, -VOLUME_STEP)
            return True
        if name == "m":
            self._on_mute()
            return True
        if name == "n":
            self._on_next()
            return True
        if name == "p":
            self._on_previous()
            return True
        if name == "f":
            self._on_fullscreen()
            return True
        if name == "l":
            self._on_toggle_playlist()
            return True
        if name == "escape":
            if self.client.snapshot().video_fullscreen:
                self._on_fullscreen()
                return True
        return False

    # -- refresh ----------------------------------------------------------
    def _refresh_playlist(self, state: PlayerState) -> None:
        signature = tuple((item.title, item.duration) for item in state.playlist)
        if signature == self._playlist_signature:
            return
        self._playlist_signature = signature
        for child in self._playlist_list.get_children():
            self._playlist_list.remove(child)
        for number, item in enumerate(state.playlist):
            label_text = f"{number + 1}. {item.title}"
            if item.duration:
                label_text += f"  ({item.duration})"
            label = Gtk.Label(label=label_text)
            label.set_xalign(0.0)
            label.set_ellipsize(Pango.EllipsizeMode.END)
            label.set_max_width_chars(30)
            row = Gtk.ListBoxRow()
            row.add(label)
            row.set_tooltip_text(item.title)
            self._playlist_list.add(row)
        self._playlist_list.show_all()

    def _state_text(self, state: PlayerState) -> str:
        if state.error and not state.connected:
            return state.error
        if not state.running and not state.connected:
            return "VLC is not running. Open a file or URL to start it."
        if not state.connected and state.running:
            return "Connecting to VLC ..."
        if state.state == "playing":
            return "Playing in the VLC video window"
        if state.state == "paused":
            return "Paused"
        return "Stopped - open a file or URL to play in VLC"

    def _refresh(self, state: PlayerState) -> None:
        self._syncing = True
        try:
            self._now_title.set_text(state.title or "Nothing playing")
            self._now_state.set_text(self._state_text(state))
            if state.state == "playing":
                self._now_glyph.set_label(GLYPH_FILM)
            elif state.state == "paused":
                self._now_glyph.set_label(GLYPH_PAUSE)
            else:
                self._now_glyph.set_label(GLYPH_PLAY)
            self._play_button.set_label(GLYPH_PAUSE if state.state == "playing" else GLYPH_PLAY)
            self._time_current.set_text(format_time(state.time))
            self._time_total.set_text(format_time(state.length) if state.length > 0 else "--:--")
            if not self._dragging_seek:
                if state.length > 0:
                    value = max(0.0, min(1.0, state.time / state.length)) * SEEK_SCALE_MAX
                    self._seek.set_value(value)
                else:
                    self._seek.set_value(0)
            if self._volume.get_value() != state.volume:
                self._volume.set_value(state.volume)
            self._volume_button.set_label(GLYPH_MUTE if state.volume == 0 else GLYPH_VOLUME)
        finally:
            self._syncing = False
        self._refresh_playlist(state)

    def _on_tick(self) -> bool:
        self._refresh(self.client.snapshot())
        return True

    def _on_destroy(self, _widget) -> None:
        if self._timer_id is not None:
            GLib.source_remove(self._timer_id)
            self._timer_id = None


class AngelVlcApplication(Gtk.Application):
    """Gtk.Application with a single AngelOS VLC controller window."""

    def __init__(self, client: VlcRcClient, palette: Palette) -> None:
        super().__init__(
            application_id="org.angelos.AngelVLC",
            flags=Gio.ApplicationFlags.NON_UNIQUE,
        )
        self.client = client
        self.palette = palette

    def do_activate(self) -> None:  # noqa: N802 (GTK naming)
        window = self.props.active_window
        if window is None:
            window = AngelVlcWindow(self, self.client, self.palette)
        window.show_all()
        window.present()
        window.place_on_monitor()


def create_application(client: VlcRcClient, palette: Palette) -> AngelVlcApplication:
    """Set process names (Hyprland window class) and return the application."""
    GLib.set_prgname("angel-vlc")
    GLib.set_application_name("AngelOS VLC")
    Gdk.set_program_class("angel-vlc")
    return AngelVlcApplication(client, palette)
