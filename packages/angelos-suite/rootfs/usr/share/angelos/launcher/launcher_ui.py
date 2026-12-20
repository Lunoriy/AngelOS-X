"""AngelOS! Launcher - GTK 3 + gtk-layer-shell overlay UI.

Layer-shell namespace: angelos-launcher. Hyprland blurs the layer surface;
the GTK CSS supplies the milky translucent fill, rounded corners and sharp
text. Colors come only from launcher_theme (Dawn / Mono / active theme).
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import threading
from pathlib import Path

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("Pango", "1.0")
gi.require_version("GtkLayerShell", "0.1")
from gi.repository import Gdk, GLib, Gtk, GtkLayerShell, Pango  # noqa: E402

import file_search  # noqa: E402
import launcher_core as core  # noqa: E402
import launcher_theme as theme  # noqa: E402
import monitors as monitor_util  # noqa: E402

glass = theme.GLASS

MAX_RESULTS = 60
PANEL_WIDTH = 720
LIST_HEIGHT = 300
FILE_SEARCH_DELAY_MS = 200
FILE_SEARCH_LIMIT = 20
FILE_SEARCH_TIMEOUT = 2.0


def _install_css(palette: theme.Palette, scale: float = 1.0) -> None:
    provider = Gtk.CssProvider()
    provider.load_from_data(theme.gtk_css(palette, scale=scale).encode("utf-8"))
    screen = Gdk.Screen.get_default()
    if screen is not None:
        Gtk.StyleContext.add_provider_for_screen(
            screen, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )


def _make_layer_shell(window: Gtk.Window, monitor=None) -> None:
    GtkLayerShell.init_for_window(window)
    if monitor is not None and hasattr(GtkLayerShell, "set_monitor"):
        GtkLayerShell.set_monitor(window, monitor)
    GtkLayerShell.set_namespace(window, theme.NAMESPACE)
    GtkLayerShell.set_layer(window, GtkLayerShell.Layer.OVERLAY)
    GtkLayerShell.set_keyboard_mode(window, GtkLayerShell.KeyboardMode.EXCLUSIVE)
    for edge in (GtkLayerShell.Edge.TOP, GtkLayerShell.Edge.BOTTOM,
                 GtkLayerShell.Edge.LEFT, GtkLayerShell.Edge.RIGHT):
        GtkLayerShell.set_anchor(window, edge, True)


class LauncherWindow:
    def __init__(self) -> None:
        self.entries = core.all_entries()
        self.favorites = core.load_favorites()
        self.palette = theme.resolve_theme()
        monitor_mod = monitor_util.load()
        self.monitor = (monitor_mod.focused_monitor(monitor_mod.query_hyprctl_monitors())
                        or monitor_mod.Monitor(name="", scale=1.0))
        self.scale = self.monitor.scale
        self.metrics = monitor_mod.bar_metrics(self.scale)
        self.items: list[core.Entry] = []
        self._search_seq = 0
        self._file_cancel: threading.Event | None = None
        self._file_timer: int | None = None
        self.window = Gtk.Window(type=Gtk.WindowType.TOPLEVEL)
        self._build()
        self.refresh("")

    # --- construction -----------------------------------------------------
    def _build(self) -> None:
        m = self.metrics
        gdk_monitor = monitor_util.load().gdk_monitor_for_display(Gdk, self.monitor)
        _install_css(self.palette, self.scale)
        win = self.window
        win.set_decorated(False)
        win.set_app_paintable(True)
        win.set_skip_taskbar_hint(True)
        win.set_skip_pager_hint(True)
        win.get_style_context().add_class("launcher-root")
        screen = win.get_screen()
        if screen is not None:
            visual = screen.get_rgba_visual()
            if visual is not None:
                win.set_visual(visual)
        _make_layer_shell(win, gdk_monitor)

        overlay = Gtk.Overlay()
        backdrop = Gtk.EventBox()
        backdrop.set_visible_window(False)
        backdrop.connect("button-press-event", self._on_backdrop_click)
        overlay.add(backdrop)

        holder = Gtk.Box()
        holder.set_halign(Gtk.Align.CENTER)
        holder.set_valign(Gtk.Align.CENTER)
        overlay.add_overlay(holder)

        panel = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=glass.MD)
        panel.get_style_context().add_class("launcher-panel")
        panel.set_size_request(m.px(PANEL_WIDTH), -1)
        holder.add(panel)

        title = Gtk.Label(label="ANGELOS! LAUNCHER")
        title.get_style_context().add_class("launcher-title")
        title.set_halign(Gtk.Align.START)
        panel.pack_start(title, False, False, 0)

        self.search = Gtk.Entry()
        self.search.get_style_context().add_class("search-entry")
        self.search.set_placeholder_text("Search apps and files, or type a command…")
        self.search.connect("changed", self._on_search_changed)
        self.search.connect("key-press-event", self._on_entry_key)
        panel.pack_start(self.search, False, False, 0)

        scroller = Gtk.ScrolledWindow()
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroller.set_min_content_height(m.px(LIST_HEIGHT))
        scroller.set_max_content_height(m.px(LIST_HEIGHT))
        scroller.set_propagate_natural_height(False)
        scroller.set_shadow_type(Gtk.ShadowType.NONE)
        panel.pack_start(scroller, True, True, 0)

        self.listbox = Gtk.ListBox()
        self.listbox.get_style_context().add_class("result-list")
        self.listbox.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self.listbox.set_activate_on_single_click(False)
        self.listbox.connect("row-selected", self._on_row_selected)
        self.listbox.connect("row-activated", self._on_row_activated)
        scroller.add(self.listbox)

        preview = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=glass.XS)
        preview.get_style_context().add_class("preview")
        panel.pack_start(preview, False, False, 0)

        self.preview_title = Gtk.Label(label="")
        self.preview_title.get_style_context().add_class("preview-title")
        self.preview_title.set_halign(Gtk.Align.START)
        self.preview_title.set_ellipsize(Pango.EllipsizeMode.END)
        preview.pack_start(self.preview_title, False, False, 0)

        self.preview_exec = Gtk.Label(label="")
        self.preview_exec.get_style_context().add_class("preview-exec")
        self.preview_exec.set_halign(Gtk.Align.START)
        self.preview_exec.set_ellipsize(Pango.EllipsizeMode.END)
        preview.pack_start(self.preview_exec, False, False, 0)

        self.preview_meta = Gtk.Label(label="")
        self.preview_meta.get_style_context().add_class("preview-meta")
        self.preview_meta.set_halign(Gtk.Align.START)
        preview.pack_start(self.preview_meta, False, False, 0)

        hint = Gtk.Label(label="Enter open · Ctrl+Enter yazi · Shift+Enter copy path · Esc close")
        hint.get_style_context().add_class("hint")
        hint.set_halign(Gtk.Align.CENTER)
        panel.pack_start(hint, False, False, 0)

        win.add(overlay)
        win.connect("key-press-event", self._on_window_key)
        win.connect("destroy", lambda *_a: Gtk.main_quit())

    # --- data flow --------------------------------------------------------
    def _on_search_changed(self, entry: Gtk.Entry) -> None:
        self.refresh(entry.get_text())

    def _cancel_file_search(self) -> None:
        self._search_seq += 1
        if self._file_cancel is not None:
            self._file_cancel.set()
            self._file_cancel = None
        if self._file_timer is not None:
            GLib.source_remove(self._file_timer)
            self._file_timer = None

    def _queue_preview(self) -> None:
        # Preview comes after the result list, never before.
        self._preview_seq = getattr(self, "_preview_seq", 0) + 1
        seq = self._preview_seq
        GLib.idle_add(self._update_preview, seq)

    def refresh(self, query: str) -> None:
        self._cancel_file_search()
        seq = self._search_seq
        results = core.search(self.entries, query, self.favorites)
        items = results[:MAX_RESULTS]
        command = core.command_entry(query)
        if core.should_search_files(query, results):
            rows = core.merge_results([], [], command)
            self.items = rows
            self._fill_list(rows)
            self._queue_preview()
            self._file_timer = GLib.timeout_add(
                FILE_SEARCH_DELAY_MS, self._start_file_search, seq, query
            )
            return
        rows = core.merge_results(items, [], command)
        self.items = rows
        self._fill_list(rows)
        self._queue_preview()

    def _start_file_search(self, seq: int, query: str) -> bool:
        self._file_timer = None
        if seq != self._search_seq:
            return False
        cancel = threading.Event()
        self._file_cancel = cancel
        worker = threading.Thread(
            target=self._file_search_worker,
            args=(seq, query, cancel),
            daemon=True,
        )
        worker.start()
        return False

    def _file_search_worker(self, seq: int, query: str,
                            cancel: threading.Event) -> None:
        try:
            outcome = file_search.search_files(
                query,
                [Path.home()],
                limit=FILE_SEARCH_LIMIT,
                timeout=FILE_SEARCH_TIMEOUT,
                cancel=cancel,
            )
        except Exception as exc:  # keep the launcher alive on search errors
            GLib.idle_add(self._apply_file_error, seq, query, str(exc))
            return
        GLib.idle_add(self._apply_file_results, seq, query, outcome)

    def _apply_file_error(self, seq: int, query: str, detail: str) -> bool:
        if seq != self._search_seq or self.search.get_text() != query:
            return False
        command = core.command_entry(query)
        rows = core.merge_results(
            [], [], command, f"File search failed: {detail}" if detail else "File search failed."
        )
        self.items = rows
        self._fill_list(rows)
        self._queue_preview()
        return False

    def _apply_file_results(self, seq: int, query: str,
                            outcome: file_search.SearchOutcome) -> bool:
        if seq != self._search_seq or self.search.get_text() != query:
            return False
        file_items = [core.file_entry(hit) for hit in outcome.results]
        notice = outcome.message() if outcome.timed_out else ""
        rows = core.merge_results(
            [], file_items, core.command_entry(query), notice
        )
        self.items = rows
        self._fill_list(rows)
        self._queue_preview()
        return False

    def _fill_list(self, items: list[core.Entry]) -> None:
        for child in self.listbox.get_children():
            self.listbox.remove(child)
        if not items:
            placeholder = Gtk.ListBoxRow()
            placeholder.set_selectable(False)
            label = Gtk.Label(label="No matches")
            label.get_style_context().add_class("empty")
            placeholder.add(label)
            self.listbox.add(placeholder)
            self.listbox.select_row(None)
            return
        first_row = None
        for index, item in enumerate(items):
            if item.kind in core.NON_SELECTABLE_KINDS:
                header = Gtk.ListBoxRow()
                header.set_selectable(False)
                header.set_activatable(False)
                label = Gtk.Label(label=item.name)
                label.set_halign(Gtk.Align.START)
                label.set_line_wrap(True)
                label.get_style_context().add_class(
                    "section-title" if item.kind == "section" else "file-notice"
                )
                header.add(label)
                self.listbox.add(header)
                continue
            row = Gtk.ListBoxRow()
            row.get_style_context().add_class("result-row")
            if item.kind == "command":
                row.get_style_context().add_class("command-row")
            box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=glass.MD)
            glyph = Gtk.Label(label=core.row_glyph(item))
            glyph.get_style_context().add_class("row-glyph")
            glyph.set_valign(Gtk.Align.CENTER)
            box.pack_start(glyph, False, False, 0)
            texts = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=glass.XS)
            name = Gtk.Label(label=item.name)
            name.get_style_context().add_class("row-name")
            name.set_halign(Gtk.Align.START)
            name.set_ellipsize(Pango.EllipsizeMode.END)
            texts.pack_start(name, False, False, 0)
            sub = Gtk.Label(label=core.subtitle(item))
            sub.get_style_context().add_class("row-sub")
            sub.set_halign(Gtk.Align.START)
            sub.set_ellipsize(Pango.EllipsizeMode.END)
            texts.pack_start(sub, False, False, 0)
            box.pack_start(texts, True, True, 0)
            row.add(box)
            row.index = index
            self.listbox.add(row)
            if first_row is None:
                first_row = row
        self.listbox.show_all()
        if first_row is not None:
            self.listbox.select_row(first_row)

    def _update_preview(self, seq: int) -> bool:
        if seq != getattr(self, "_preview_seq", 0):
            return False
        row = self.listbox.get_selected_row()
        index = getattr(row, "index", None) if row is not None else None
        if index is None or index >= len(self.items):
            return False
        return self._show_preview(self.items[index])

    def _show_preview(self, item: core.Entry) -> bool:
        title, command, meta = core.preview_lines(item)
        self.preview_title.set_text(title)
        self.preview_exec.set_text(command)
        self.preview_meta.set_text(meta)
        return False

    # --- events -----------------------------------------------------------
    def _on_row_selected(self, _listbox: Gtk.ListBox, row: Gtk.ListBoxRow | None) -> None:
        if row is None:
            return
        index = getattr(row, "index", None)
        if index is None or index >= len(self.items):
            return
        GLib.idle_add(self._show_preview, self.items[index])

    def _on_row_activated(self, _listbox: Gtk.ListBox, row: Gtk.ListBoxRow) -> None:
        index = getattr(row, "index", None)
        if index is not None and index < len(self.items):
            self.activate(self.items[index])

    def _move_selection(self, delta: int) -> None:
        rows = [r for r in self.listbox.get_children()
                if getattr(r, "index", None) is not None]
        if not rows:
            return
        current = self.listbox.get_selected_row()
        pos = 0
        if current in rows:
            pos = rows.index(current)
        pos = max(0, min(len(rows) - 1, pos + delta))
        row = rows[pos]
        self.listbox.select_row(row)
        allocation = row.get_allocation()
        adjustment = self.listbox.get_adjustment()
        if adjustment is not None and allocation.height > 0:
            top = adjustment.get_value()
            bottom = top + adjustment.get_page_size()
            if allocation.y < top:
                adjustment.set_value(allocation.y)
            elif allocation.y + allocation.height > bottom:
                adjustment.set_value(allocation.y + allocation.height - adjustment.get_page_size())

    def _on_entry_key(self, _widget: Gtk.Widget, event: Gdk.EventKey) -> bool:
        key = event.keyval
        if key == Gdk.KEY_Escape:
            self.close()
            return True
        if key == Gdk.KEY_Down:
            self._move_selection(1)
            return True
        if key == Gdk.KEY_Up:
            self._move_selection(-1)
            return True
        if key in (Gdk.KEY_Return, Gdk.KEY_KP_Enter, Gdk.KEY_ISO_Enter):
            row = self.listbox.get_selected_row()
            index = getattr(row, "index", None) if row is not None else None
            if index is not None and index < len(self.items):
                action = "open"
                if event.state & Gdk.ModifierType.CONTROL_MASK:
                    action = "yazi"
                elif event.state & Gdk.ModifierType.SHIFT_MASK:
                    action = "copy"
                self.activate(self.items[index], action)
            return True
        return False

    def _on_window_key(self, _widget: Gtk.Widget, event: Gdk.EventKey) -> bool:
        if event.keyval == Gdk.KEY_Escape:
            self.close()
            return True
        return False

    def _on_backdrop_click(self, _widget: Gtk.Widget, _event: Gdk.EventButton) -> bool:
        self.close()
        return True

    # --- actions ----------------------------------------------------------
    def _spawn(self, argv: list[str], label: str) -> None:
        if not argv:
            return
        try:
            subprocess.Popen(
                argv,
                start_new_session=True,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                close_fds=True,
            )
        except OSError as exc:
            print(f"angel-launcher: could not start {label}: {exc}", file=sys.stderr)

    def _copy_path(self, entry: core.Entry) -> None:
        path = core.clipboard_text(entry)
        if not path:
            return
        copied = False
        if shutil.which("wl-copy"):
            try:
                proc = subprocess.Popen(
                    ["wl-copy"],
                    stdin=subprocess.PIPE,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    close_fds=True,
                )
                if proc.stdin is not None:
                    proc.stdin.write(path.encode("utf-8", "replace"))
                    proc.stdin.close()
                copied = True
            except OSError:
                copied = False
        if not copied:
            clipboard = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
            clipboard.set_text(path, -1)
            clipboard.store()
        self.preview_meta.set_text(f"Copied path: {path}")

    def activate(self, entry: core.Entry, action: str = "open") -> None:
        if entry.kind in core.FILE_KINDS:
            if action == "copy":
                self._copy_path(entry)
                return
            if action == "yazi":
                self._spawn(core.open_in_yazi_argv(entry), entry.name)
                self.close()
                return
        self._spawn(core.build_launch_argv(entry), entry.name)
        self.close()

    def close(self) -> None:
        self._cancel_file_search()
        self.window.destroy()
        Gtk.main_quit()

    def present(self) -> None:
        self.window.show_all()
        self.search.grab_focus()
        # Focus again once the layer surface is mapped.
        GLib.timeout_add(60, self._ensure_focus)

    def _ensure_focus(self) -> bool:
        self.window.present()
        self.search.grab_focus()
        return False


def run_launcher(argv: list[str] | None = None) -> int:
    del argv
    launcher = LauncherWindow()
    launcher.present()
    Gtk.main()
    return 0
