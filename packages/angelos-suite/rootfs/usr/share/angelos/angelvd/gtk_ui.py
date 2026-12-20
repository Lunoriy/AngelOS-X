"""GTK 3 front end for AngelVD.

The window uses an RGBA visual: the window background and the control bars
are translucent (Hyprland blurs what is behind them), the video area stays
opaque black, and fullscreen switches to a solid background with no UI.
Text is never faded - only the surfaces behind it are translucent.

The video output is embedded through libvlc_media_player_set_xwindow(), so
AngelVD runs on XWayland (``GDK_BACKEND=x11``) under Hyprland. The launcher
sets that variable before GTK starts.
"""

from __future__ import annotations

import time

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("Pango", "1.0")

from gi.repository import Gdk, Gio, GLib, Gtk, Pango  # noqa: E402

from . import monitors as monitor_util  # noqa: E402
from .angel_colors import GLASS as glass, Palette, build_css  # noqa: E402
from .config import Settings  # noqa: E402
from .core import (  # noqa: E402
    PlayerCore,
    PlayerError,
    PlayerStatus,
    format_time,
    parse_drop,
)

# Nerd Font glyphs (JetBrainsMono Nerd Font is part of the AngelOS package set).
GLYPH_PLAY = "\uf04b"
GLYPH_PAUSE = "\uf04c"
GLYPH_PREV = "\uf048"
GLYPH_NEXT = "\uf051"
GLYPH_FULLSCREEN = "\uf065"
GLYPH_EXIT_FULLSCREEN = "\uf066"
GLYPH_VOLUME = "\uf028"
GLYPH_MUTE = "\uf026"
GLYPH_LIST = "\uf03a"
GLYPH_FOLDER = "\uf07c"
GLYPH_LINK = "\uf0c1"
GLYPH_SUBTITLE = "\uf20a"
GLYPH_AUDIO = "\uf025"

SEEK_SCALE_MAX = 1000
TICK_MS = 250


class AngelVDWindow(Gtk.ApplicationWindow):
    """The glass player window."""

    def __init__(self, app: "AngelVDApplication", core: PlayerCore, palette: Palette, settings: Settings) -> None:
        super().__init__(application=app, title="AngelVD")
        self.core = core
        self.palette = palette
        self.settings = settings
        self._syncing = False
        self._dragging_seek = False
        self._playlist_open = False
        self._fullscreen_applied = False
        self._window_attached = False
        self._timer_id: int | None = None
        self._toast_token = 0
        self._pending_sources: list[str] = []
        self._pending_subtitle: str | None = None

        self.set_wmclass("angelvd", "AngelVD")
        monitor_mod = monitor_util.load()
        self.monitor = (monitor_mod.focused_monitor(monitor_mod.query_hyprctl_monitors())
                        or monitor_mod.Monitor(name="", scale=1.0))
        self.scale = self.monitor.scale
        self.set_default_size(round(1024 * self.scale), round(640 * self.scale))
        self.set_size_request(max(640, round(640 * self.scale)), max(400, round(400 * self.scale)))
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
        self.get_style_context().add_class("angelvd")

        self._build_ui()
        self._setup_dnd()

        self.add_events(
            Gdk.EventMask.POINTER_MOTION_MASK
            | Gdk.EventMask.BUTTON_PRESS_MASK
            | Gdk.EventMask.KEY_PRESS_MASK
        )
        self.connect("key-press-event", self._on_key_press)
        self.connect("motion-notify-event", self._on_motion)
        self.connect("button-press-event", self._on_motion)
        self.connect("window-state-event", self._on_window_state)
        self.connect("map-event", self._on_map_event)
        self.connect("destroy", self._on_destroy)
        self._timer_id = GLib.timeout_add(TICK_MS, self._on_tick)

    # -- construction -----------------------------------------------------
    def _build_ui(self) -> None:
        self._overlay = Gtk.Overlay()
        self.add(self._overlay)

        self._video = Gtk.DrawingArea()
        self._video.set_hexpand(True)
        self._video.set_vexpand(True)
        self._video.set_can_focus(True)
        self._video.set_widget_name("video-surface")
        self._video.get_style_context().add_class("video-surface")
        self._overlay.add(self._video)

        # Top bar: title + open + playlist + fullscreen
        top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=glass.XS)
        top.get_style_context().add_class("glass-panel")
        top.get_style_context().add_class("top-bar")
        self._title_label = Gtk.Label(label="AngelVD")
        self._title_label.set_xalign(0.0)
        self._title_label.set_hexpand(True)
        self._title_label.set_ellipsize(Pango.EllipsizeMode.END)
        top.pack_start(self._title_label, True, True, 4)
        top.pack_end(self._button(GLYPH_FULLSCREEN, "Fullscreen (F)", self._on_fullscreen), False, False, 0)
        top.pack_end(self._button(GLYPH_LIST, "Playlist", self._on_toggle_playlist), False, False, 0)
        top.pack_end(self._button(GLYPH_LINK, "Open URL", self._choose_url), False, False, 0)
        top.pack_end(self._button(GLYPH_FOLDER, "Open file", self._choose_file), False, False, 0)

        self._top_revealer = Gtk.Revealer()
        self._top_revealer.set_transition_type(Gtk.RevealerTransitionType.SLIDE_DOWN)
        self._top_revealer.set_transition_duration(glass.REVEAL_MS)
        self._top_revealer.set_valign(Gtk.Align.START)
        self._top_revealer.set_halign(Gtk.Align.FILL)
        self._top_revealer.set_margin_top(glass.MD)
        self._top_revealer.set_margin_start(glass.MD)
        self._top_revealer.set_margin_end(glass.MD)
        self._top_revealer.add(top)
        self._overlay.add_overlay(self._top_revealer)

        # Bottom control bar
        bottom = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=glass.SM)
        bottom.get_style_context().add_class("glass-panel")
        bottom.get_style_context().add_class("control-bar")
        bottom.pack_start(self._button(GLYPH_PREV, "Previous (P)", self._on_previous), False, False, 0)
        self._play_button = self._button(GLYPH_PLAY, "Play / Pause (Space)", self._on_play_pause, primary=True)
        bottom.pack_start(self._play_button, False, False, 0)
        bottom.pack_start(self._button(GLYPH_NEXT, "Next (N)", self._on_next), False, False, 0)

        self._time_current = Gtk.Label(label="00:00")
        self._time_current.set_width_chars(5)
        bottom.pack_start(self._time_current, False, False, 4)

        self._seek = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, SEEK_SCALE_MAX, 1)
        self._seek.set_draw_value(False)
        self._seek.set_can_focus(False)
        self._seek.set_hexpand(True)
        self._seek.set_size_request(160, -1)
        self._seek.connect("change-value", self._on_seek_change)
        self._seek.connect("button-press-event", self._on_seek_press)
        self._seek.connect("button-release-event", self._on_seek_release)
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
        self._volume.set_value(self.core.volume)
        self._volume.connect("value-changed", self._on_volume_change)
        bottom.pack_start(self._volume, False, False, 0)

        bottom.pack_start(self._track_button(GLYPH_SUBTITLE, "Subtitles", "subtitle"), False, False, 0)
        bottom.pack_start(self._track_button(GLYPH_AUDIO, "Audio track", "audio"), False, False, 0)

        self._bottom_revealer = Gtk.Revealer()
        self._bottom_revealer.set_transition_type(Gtk.RevealerTransitionType.SLIDE_UP)
        self._bottom_revealer.set_transition_duration(glass.REVEAL_MS)
        self._bottom_revealer.set_valign(Gtk.Align.END)
        self._bottom_revealer.set_halign(Gtk.Align.FILL)
        self._bottom_revealer.set_margin_bottom(glass.MD)
        self._bottom_revealer.set_margin_start(glass.MD)
        self._bottom_revealer.set_margin_end(glass.MD)
        self._bottom_revealer.add(bottom)
        self._overlay.add_overlay(self._bottom_revealer)

        # Playlist panel (slides in from the right)
        playlist_panel = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=glass.SM)
        playlist_panel.get_style_context().add_class("playlist-panel")
        heading = Gtk.Label(label="Playlist")
        heading.set_xalign(0.0)
        heading.get_style_context().add_class("accent")
        playlist_panel.pack_start(heading, False, False, 0)
        scroller = Gtk.ScrolledWindow()
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroller.set_vexpand(True)
        self._playlist_list = Gtk.ListBox()
        self._playlist_list.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self._playlist_list.set_activate_on_single_click(True)
        self._playlist_list.connect("row-activated", self._on_playlist_activated)
        scroller.add(self._playlist_list)
        playlist_panel.pack_start(scroller, True, True, 0)
        self._playlist_panel = playlist_panel
        playlist_panel.set_size_request(300, -1)

        self._playlist_revealer = Gtk.Revealer()
        self._playlist_revealer.set_transition_type(Gtk.RevealerTransitionType.SLIDE_LEFT)
        self._playlist_revealer.set_transition_duration(glass.SLOW_MS)
        self._playlist_revealer.set_valign(Gtk.Align.FILL)
        self._playlist_revealer.set_halign(Gtk.Align.END)
        self._playlist_revealer.set_margin_top(64)
        self._playlist_revealer.set_margin_bottom(84)
        self._playlist_revealer.set_margin_end(glass.MD)
        self._playlist_revealer.add(playlist_panel)
        self._overlay.add_overlay(self._playlist_revealer)

        # Toast for errors and hints
        self._toast = Gtk.Label(label="")
        self._toast.get_style_context().add_class("toast")
        self._toast.set_halign(Gtk.Align.CENTER)
        self._toast.set_valign(Gtk.Align.START)
        self._toast.set_margin_top(64)
        self._toast.set_no_show_all(True)
        self._toast_revealer = Gtk.Revealer()
        self._toast_revealer.set_transition_type(Gtk.RevealerTransitionType.CROSSFADE)
        self._toast_revealer.set_transition_duration(glass.REVEAL_MS)
        self._toast_revealer.set_halign(Gtk.Align.CENTER)
        self._toast_revealer.set_valign(Gtk.Align.START)
        self._toast_revealer.set_margin_top(64)
        self._toast_revealer.add(self._toast)
        self._overlay.add_overlay(self._toast_revealer)

    def _button(self, glyph: str, tooltip: str, callback, primary: bool = False) -> Gtk.Button:
        button = Gtk.Button(label=glyph)
        button.set_relief(Gtk.ReliefStyle.NONE)
        button.set_can_focus(False)
        button.set_tooltip_text(tooltip)
        context = button.get_style_context()
        context.add_class("flat-glass")
        if primary:
            context.add_class("primary")
        button.connect("clicked", lambda _button: callback())
        return button

    def _track_button(self, glyph: str, tooltip: str, kind: str) -> Gtk.MenuButton:
        button = Gtk.MenuButton()
        button.set_relief(Gtk.ReliefStyle.NONE)
        button.set_can_focus(False)
        button.set_tooltip_text(tooltip)
        button.get_style_context().add_class("flat-glass")
        label = Gtk.Label(label=glyph)
        button.add(label)
        popover = Gtk.Popover()
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=glass.XS)
        box.set_border_width(6)
        box.show_all()
        popover.add(box)
        popover.connect("show", self._fill_track_popover, box, kind)
        button.set_popover(popover)
        return button

    # -- helpers ----------------------------------------------------------
    def _now(self) -> float:
        return time.monotonic()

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

        GLib.timeout_add(3000, hide)

    def place_on_monitor(self) -> bool:
        """Centre the window on the monitor that currently has the focus."""
        return monitor_util.load().move_window_to_monitor(
            self, Gdk, self.monitor, self.get_size())

    # -- attaching the video window ---------------------------------------
    def set_initial(self, sources: list[str], subtitle: str | None) -> None:
        self._pending_sources = list(sources)
        self._pending_subtitle = subtitle

    def _on_map_event(self, _widget, _event) -> bool:
        self._attach_video_window()
        GLib.idle_add(self._flush_pending)
        return False

    def _attach_video_window(self) -> None:
        if self._window_attached:
            return
        gdk_window = self._video.get_window()
        if gdk_window is None:
            return
        try:
            from gi.repository import GdkX11

            xid = GdkX11.X11Window.get_xid(gdk_window)
        except Exception:
            xid = None
        if not xid:
            self._notify("No X11 window id available. Start AngelVD with GDK_BACKEND=x11.")
            return
        try:
            self.core.attach_window(int(xid))
            self._window_attached = True
        except PlayerError as exc:
            self._notify(f"Video output could not be attached: {exc}")

    def _flush_pending(self) -> bool:
        if self._pending_sources:
            sources = self._pending_sources
            subtitle = self._pending_subtitle
            self._pending_sources = []
            self._pending_subtitle = None
            self._open_sources(sources, replace=True, subtitle=subtitle)
        return False

    # -- actions ----------------------------------------------------------
    def _open_sources(self, sources: list[str], *, replace: bool = False, subtitle: str | None = None) -> None:
        sources = [source for source in sources if (source or "").strip()]
        if not sources:
            return
        try:
            if replace or not self.core.playlist:
                self.core.play_sources(sources, subtitle=subtitle)
            else:
                added = self.core.add_sources(sources)
                if not added:
                    self._notify("No playable media in the dropped items.")
                    return
                if not self.core.play_index(added[0]) and self.core.error_message:
                    self._notify(self.core.error_message)
                    self.core.error_message = ""
        except PlayerError as exc:
            self._notify(str(exc))
        self._refresh_playlist()
        self._refresh(self.core.tick(self._now()))

    def _on_play_pause(self) -> None:
        self.core.toggle_pause()
        self._refresh(self.core.tick(self._now()))

    def _on_previous(self) -> None:
        if not self.core.previous_track():
            self.core.seek_to(0.0)
        self._refresh_playlist()
        self._refresh(self.core.tick(self._now()))

    def _on_next(self) -> None:
        self.core.next_track()
        self._refresh_playlist()
        self._refresh(self.core.tick(self._now()))

    def _on_mute(self) -> None:
        self.core.toggle_mute()
        self._refresh(self.core.tick(self._now()))

    def _on_fullscreen(self) -> None:
        self.core.toggle_fullscreen()
        self._refresh(self.core.tick(self._now()))

    def _on_toggle_playlist(self) -> None:
        self._playlist_open = not self._playlist_open
        self._refresh_playlist()
        self._refresh(self.core.tick(self._now()))

    def _on_volume_change(self, scale: Gtk.Scale) -> None:
        if self._syncing:
            return
        self.core.set_volume(int(round(scale.get_value())))
        self.core.poke_activity(self._now())
        self._refresh(self.core.tick(self._now()))

    def _on_seek_press(self, _scale, _event) -> bool:
        self._dragging_seek = True
        return False

    def _on_seek_release(self, scale, _event) -> bool:
        self._dragging_seek = False
        self.core.seek_fraction(scale.get_value() / SEEK_SCALE_MAX)
        self.core.poke_activity(self._now())
        self._refresh(self.core.tick(self._now()))
        return False

    def _on_seek_change(self, scale, _scroll, value) -> bool:
        if self._dragging_seek:
            return False
        self.core.seek_fraction(value / SEEK_SCALE_MAX)
        self.core.poke_activity(self._now())
        return False

    def _on_playlist_activated(self, _listbox, row: Gtk.ListBoxRow) -> None:
        self.core.play_index(row.get_index())
        self._refresh_playlist()
        self._refresh(self.core.tick(self._now()))

    def _fill_track_popover(self, _popover, box: Gtk.Box, kind: str) -> None:
        for child in box.get_children():
            box.remove(child)
        tracks = self.core.tracks(kind)
        current = self.core.current_track(kind)
        if not tracks:
            empty = Gtk.Label(label="No subtitles available" if kind == "subtitle" else "No tracks available")
            empty.get_style_context().add_class("dim")
            box.add(empty)
        for track in tracks:
            marker = "\u25cf " if track.track_id == current else "\u25cb "
            button = Gtk.Button(label=marker + track.name)
            button.set_relief(Gtk.ReliefStyle.NONE)
            button.set_can_focus(False)
            button.connect("clicked", self._on_track_clicked, kind, track.track_id, _popover)
            box.add(button)
        box.show_all()

    def _on_track_clicked(self, _button, kind: str, track_id: int, popover: Gtk.Popover) -> None:
        self.core.select_track(kind, track_id)
        popover.popdown()
        self.core.poke_activity(self._now())

    def _refresh_playlist(self) -> None:
        for child in self._playlist_list.get_children():
            self._playlist_list.remove(child)
        for number, item in enumerate(self.core.playlist):
            label = Gtk.Label(label=f"{number + 1}. {item.display_title}")
            label.set_xalign(0.0)
            label.set_ellipsize(Pango.EllipsizeMode.END)
            label.set_max_width_chars(26)
            row = Gtk.ListBoxRow()
            row.add(label)
            row.set_tooltip_text(item.source)
            self._playlist_list.add(row)
        index = self.core.playlist.index
        if 0 <= index < len(self.core.playlist):
            row = self._playlist_list.get_row_at_index(index)
            if row is not None:
                self._playlist_list.select_row(row)
        self._playlist_list.show_all()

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
                self._open_sources(files, replace=True)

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
                self._open_sources([url], replace=True)

        dialog.connect("response", on_response)
        dialog.show_all()
        entry.grab_focus()

    # -- input ------------------------------------------------------------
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
        if not self.core.playlist:
            self._open_sources(sources, replace=True)
        else:
            self._open_sources(sources, replace=False)

    def _on_motion(self, _widget, _event) -> bool:
        self.core.poke_activity(self._now())
        return False

    def _on_key_press(self, _widget, event: Gdk.EventKey) -> bool:
        name = (Gdk.keyval_name(event.keyval) or "").lower()
        modifiers = event.state & Gtk.accelerator_get_default_mod_mask()
        if modifiers & Gdk.ModifierType.CONTROL_MASK and name == "o":
            self._choose_file()
            return True
        if modifiers & Gdk.ModifierType.SHIFT_MASK and name in ("left", "right"):
            name = "shift+" + name
        if name == "o":
            self._choose_file()
            return True
        if name == "u":
            self._choose_url()
            return True
        if self.core.handle_key(name):
            if self.core.quit_requested and not self.core.fullscreen:
                self.destroy()
                return True
            self._refresh_playlist()
            self._refresh(self.core.tick(self._now()))
            return True
        return False

    def _on_window_state(self, _widget, event: Gdk.EventWindowState) -> bool:
        is_fullscreen = bool(event.new_window_state & Gdk.WindowState.FULLSCREEN)
        if is_fullscreen != self.core.fullscreen:
            self.core.set_fullscreen(is_fullscreen)
            self._refresh(self.core.tick(self._now()))
        return False

    # -- fullscreen and redraw --------------------------------------------
    def _apply_fullscreen(self) -> None:
        fullscreen = self.core.fullscreen
        self._fullscreen_applied = fullscreen
        context = self.get_style_context()
        if fullscreen:
            context.add_class("fullscreen")
            self._playlist_revealer.set_reveal_child(False)
            self.fullscreen()
        else:
            context.remove_class("fullscreen")
            self._playlist_revealer.set_reveal_child(self._playlist_open)
            self.unfullscreen()

    def _refresh(self, status: PlayerStatus) -> None:
        self._syncing = True
        try:
            self._title_label.set_text(status.title or "AngelVD")
            self._play_button.set_label(GLYPH_PAUSE if status.state == 3 else GLYPH_PLAY)
            self._time_current.set_text(format_time(status.time))
            self._time_total.set_text(format_time(status.length))
            if not self._dragging_seek and status.length and status.length > 0:
                self._seek.set_value(
                    max(0.0, min(1.0, status.time / status.length)) * SEEK_SCALE_MAX
                )
            elif not status.length:
                self._seek.set_value(0)
            self._volume.set_value(status.volume)
            self._volume_button.set_label(GLYPH_MUTE if status.muted or status.volume == 0 else GLYPH_VOLUME)
        finally:
            self._syncing = False

        if status.fullscreen != self._fullscreen_applied:
            self._apply_fullscreen()

        show_controls = bool(status.controls_visible) and not status.fullscreen
        self._bottom_revealer.set_reveal_child(show_controls)
        self._top_revealer.set_reveal_child(show_controls)
        self._playlist_revealer.set_reveal_child(self._playlist_open and not status.fullscreen)

    def _on_tick(self) -> bool:
        status = self.core.tick(self._now())
        self._refresh(status)
        if status.error and status.state == 7:
            message = status.error
            self.core.error_message = ""
            self._notify(message)
        return True

    def _on_destroy(self, _widget) -> None:
        if self._timer_id is not None:
            GLib.source_remove(self._timer_id)
            self._timer_id = None


class AngelVDApplication(Gtk.Application):
    """Gtk.Application with a single player window."""

    def __init__(
        self,
        core: PlayerCore,
        palette: Palette,
        settings: Settings,
        initial_sources: list[str],
        initial_subtitle: str | None = None,
    ) -> None:
        super().__init__(
            application_id="org.angelos.AngelVD",
            flags=Gio.ApplicationFlags.NON_UNIQUE,
        )
        self.core = core
        self.palette = palette
        self.settings = settings
        self._initial_sources = list(initial_sources)
        self._initial_subtitle = initial_subtitle

    def do_activate(self) -> None:  # noqa: N802 (GTK naming)
        window = self.props.active_window
        if window is None:
            window = AngelVDWindow(self, self.core, self.palette, self.settings)
            window.set_initial(self._initial_sources, self._initial_subtitle)
        window.show_all()
        window.present()
        window.place_on_monitor()


def create_application(
    core: PlayerCore,
    palette: Palette,
    settings: Settings,
    *,
    initial_sources: list[str] | None = None,
    initial_subtitle: str | None = None,
) -> AngelVDApplication:
    """Prepare process names (Hyprland window class) and return the app."""
    GLib.set_prgname("angelvd")
    GLib.set_application_name("AngelVD")
    Gdk.set_program_class("angelvd")
    return AngelVDApplication(
        core,
        palette,
        settings,
        list(initial_sources or []),
        initial_subtitle,
    )
