"""AngelOS! key bindings overview - GTK 3 + gtk-layer-shell overlay UI.

Layer-shell namespace: angelos-keys. The surface covers the whole output on
the overlay layer with an exclusive keyboard grab, so keystrokes go to the
filter entry and never reach windows below. Hyprland blurs the layer surface;
the GTK CSS supplies the milky translucent fill, rounded corners and sharp
text. Colors come only from keys_theme (Dawn / Mono / active theme).
"""

from __future__ import annotations

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("Pango", "1.0")
gi.require_version("GtkLayerShell", "0.1")
from gi.repository import Gdk, GLib, Gtk, GtkLayerShell, Pango  # noqa: E402

import keys_model as core  # noqa: E402
import keys_theme as theme  # noqa: E402

PANEL_WIDTH = 860
PANEL_HEIGHT = 640
LIST_HEIGHT = 470
COMBO_WIDTH = 250


def _install_css(palette: theme.Palette) -> None:
    provider = Gtk.CssProvider()
    provider.load_from_data(theme.gtk_css(palette).encode("utf-8"))
    screen = Gdk.Screen.get_default()
    if screen is not None:
        Gtk.StyleContext.add_provider_for_screen(
            screen, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )


def _make_layer_shell(window: Gtk.Window) -> None:
    GtkLayerShell.init_for_window(window)
    GtkLayerShell.set_namespace(window, theme.NAMESPACE)
    GtkLayerShell.set_layer(window, GtkLayerShell.Layer.OVERLAY)
    GtkLayerShell.set_keyboard_mode(window, GtkLayerShell.KeyboardMode.EXCLUSIVE)
    for edge in (GtkLayerShell.Edge.TOP, GtkLayerShell.Edge.BOTTOM,
                 GtkLayerShell.Edge.LEFT, GtkLayerShell.Edge.RIGHT):
        GtkLayerShell.set_anchor(window, edge, True)


class KeysWindow:
    def __init__(self, config_path: str | None = None) -> None:
        self.config_path = config_path
        self.model = core.build_model(config_path)
        self.palette = theme.resolve_theme()
        self.rows: list[dict] = []
        self.window = Gtk.Window(type=Gtk.WindowType.TOPLEVEL)
        self._build()
        self.refresh("")

    # --- construction -----------------------------------------------------
    def _build(self) -> None:
        _install_css(self.palette)
        win = self.window
        win.set_decorated(False)
        win.set_app_paintable(True)
        win.set_skip_taskbar_hint(True)
        win.set_skip_pager_hint(True)
        win.get_style_context().add_class("keys-root")
        screen = win.get_screen()
        if screen is not None:
            visual = screen.get_rgba_visual()
            if visual is not None:
                win.set_visual(visual)
        _make_layer_shell(win)

        overlay = Gtk.Overlay()
        backdrop = Gtk.EventBox()
        backdrop.set_visible_window(False)
        backdrop.connect("button-press-event", self._on_backdrop_click)
        overlay.add(backdrop)

        holder = Gtk.Box()
        holder.set_halign(Gtk.Align.CENTER)
        holder.set_valign(Gtk.Align.CENTER)
        overlay.add_overlay(holder)

        panel = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        panel.get_style_context().add_class("keys-panel")
        panel.set_size_request(PANEL_WIDTH, -1)
        holder.add(panel)

        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        header.get_style_context().add_class("keys-header")
        title = Gtk.Label(label="ANGELOS! KEY BINDINGS")
        title.get_style_context().add_class("keys-title")
        title.set_halign(Gtk.Align.START)
        header.pack_start(title, True, True, 0)
        close = Gtk.Button(label="Esc  ×")
        close.get_style_context().add_class("keys-close")
        close.set_relief(Gtk.ReliefStyle.NONE)
        close.set_can_focus(False)
        close.connect("clicked", lambda *_a: self.close())
        header.pack_end(close, False, False, 0)
        panel.pack_start(header, False, False, 0)

        self.search = Gtk.Entry()
        self.search.get_style_context().add_class("keys-search")
        self.search.set_placeholder_text("Type to filter keys or actions…")
        self.search.connect("changed", self._on_search_changed)
        self.search.connect("key-press-event", self._on_key)
        panel.pack_start(self.search, False, False, 0)

        self.banner = Gtk.Label(label="")
        self.banner.get_style_context().add_class("keys-banner")
        self.banner.set_halign(Gtk.Align.START)
        self.banner.set_no_show_all(True)
        panel.pack_start(self.banner, False, False, 0)

        scroller = Gtk.ScrolledWindow()
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroller.set_min_content_height(LIST_HEIGHT)
        scroller.set_max_content_height(LIST_HEIGHT)
        scroller.set_propagate_natural_height(False)
        scroller.set_shadow_type(Gtk.ShadowType.NONE)
        panel.pack_start(scroller, True, True, 0)

        self.listbox = Gtk.ListBox()
        self.listbox.get_style_context().add_class("keys-list")
        self.listbox.set_selection_mode(Gtk.SelectionMode.NONE)
        self.listbox.set_activate_on_single_click(False)
        scroller.add(self.listbox)

        hint = Gtk.Label(label="Type to filter · Esc or click outside to close")
        hint.get_style_context().add_class("keys-hint")
        hint.set_halign(Gtk.Align.CENTER)
        panel.pack_start(hint, False, False, 0)

        win.add(overlay)
        win.connect("key-press-event", self._on_key)
        win.connect("destroy", lambda *_a: Gtk.main_quit())

    # --- data flow --------------------------------------------------------
    def _on_search_changed(self, entry: Gtk.Entry) -> None:
        self.refresh(entry.get_text())

    def refresh(self, query: str) -> None:
        filtered = core.filter_model(self.model, query)
        self.rows = core.overlay_rows(filtered)
        self._fill_list(self.rows)
        unavailable = filtered["totals"]["unavailable"]
        if unavailable:
            self.banner.set_text(
                f"{unavailable} binding(s) stay listed, but the command is not installed."
            )
            self.banner.show()
        else:
            self.banner.hide()

    def _fill_list(self, rows: list[dict]) -> None:
        for child in self.listbox.get_children():
            self.listbox.remove(child)
        if not rows:
            placeholder = Gtk.ListBoxRow()
            placeholder.set_selectable(False)
            placeholder.set_activatable(False)
            label = Gtk.Label(label="No matches")
            label.get_style_context().add_class("keys-empty")
            placeholder.add(label)
            self.listbox.add(placeholder)
            self.listbox.show_all()
            return
        for row_data in rows:
            row = Gtk.ListBoxRow()
            row.set_selectable(False)
            row.set_activatable(False)
            if row_data["type"] == "group":
                row.get_style_context().add_class("keys-group-row")
                label = Gtk.Label(label=f"{row_data['title'].upper()}  ({row_data['count']})")
                label.get_style_context().add_class("keys-group")
                label.set_halign(Gtk.Align.START)
                row.add(label)
                self.listbox.add(row)
                continue
            row.get_style_context().add_class("keys-row")
            if not row_data["available"]:
                row.get_style_context().add_class("unavailable")
            box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
            combo = Gtk.Label(label=row_data["keys"])
            combo.get_style_context().add_class("keys-combo")
            combo.set_size_request(COMBO_WIDTH, -1)
            combo.set_xalign(0.0)
            combo.set_ellipsize(Pango.EllipsizeMode.END)
            box.pack_start(combo, False, False, 0)
            text_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
            name = Gtk.Label(label=row_data["label"])
            name.get_style_context().add_class("keys-label")
            name.set_halign(Gtk.Align.START)
            name.set_ellipsize(Pango.EllipsizeMode.END)
            text_box.pack_start(name, False, False, 0)
            detail = Gtk.Label(label=row_data["detail"])
            detail.get_style_context().add_class("keys-detail")
            detail.set_halign(Gtk.Align.START)
            detail.set_ellipsize(Pango.EllipsizeMode.END)
            text_box.pack_start(detail, False, False, 0)
            box.pack_start(text_box, True, True, 0)
            if not row_data["available"]:
                missing = row_data["target"] or "command"
                suffix = " (optional)" if row_data["optional"] else ""
                pill = Gtk.Label(label=f"not installed: {missing}{suffix}")
                pill.get_style_context().add_class("keys-missing")
                box.pack_end(pill, False, False, 0)
            row.add(box)
            self.listbox.add(row)
        self.listbox.show_all()

    # --- events -----------------------------------------------------------
    def _on_key(self, _widget: Gtk.Widget, event: Gdk.EventKey) -> bool:
        if event.keyval == Gdk.KEY_Escape:
            self.close()
            return True
        return False

    def _on_backdrop_click(self, _widget: Gtk.Widget, _event: Gdk.EventButton) -> bool:
        self.close()
        return True

    def close(self) -> None:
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


def run_keys(config_path: str | None = None) -> int:
    keys = KeysWindow(config_path)
    keys.present()
    Gtk.main()
    return 0
