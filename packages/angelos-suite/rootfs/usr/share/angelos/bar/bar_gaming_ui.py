"""AngelOS! Bar - control center Gaming section mixin.

Shows status, a Setup button and Launch controls with gamemode/mangohud
toggles. Every call into `angel game` runs in a background thread through
`_run_bg`; errors are shown as English sentences, never as tracebacks.
"""

from __future__ import annotations

import bar_gaming


class GamingPanelMixin:
    def _build_gaming_section(self, panel):
        Gtk = self.Gtk
        panel.pack_start(self._section_title("Gaming"), False, False, 0)
        self.gaming_status_label = self._css_class(
            Gtk.Label(label="Checking gaming status ..."), "dim-soft")
        self.gaming_status_label.set_xalign(0)
        self.gaming_status_label.set_line_wrap(True)
        self.gaming_status_label.set_max_width_chars(40)
        panel.pack_start(self.gaming_status_label, False, False, 0)
        self.gaming_detail_label = self._css_class(Gtk.Label(label=""), "dim")
        self.gaming_detail_label.set_xalign(0)
        self.gaming_detail_label.set_line_wrap(True)
        self.gaming_detail_label.set_max_width_chars(46)
        self.gaming_detail_label.set_selectable(True)
        panel.pack_start(self.gaming_detail_label, False, False, 0)

        switches = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6, homogeneous=True)
        self.gaming_gamemode_button = Gtk.Button(label="gamemode: On")
        self.gaming_gamemode_button.set_relief(Gtk.ReliefStyle.NONE)
        self._css_class(self.gaming_gamemode_button, "tile")
        self.gaming_gamemode_button.set_tooltip_text("Start games with gamemoderun")
        self.gaming_gamemode_button.connect(
            "clicked", lambda *_a: self._toggle_gaming_flag("gamemode"))
        self.gaming_mangohud_button = Gtk.Button(label="mangohud: On")
        self.gaming_mangohud_button.set_relief(Gtk.ReliefStyle.NONE)
        self._css_class(self.gaming_mangohud_button, "tile")
        self.gaming_mangohud_button.set_tooltip_text("Start games with the mangohud overlay")
        self.gaming_mangohud_button.connect(
            "clicked", lambda *_a: self._toggle_gaming_flag("mangohud"))
        switches.pack_start(self.gaming_gamemode_button, True, True, 0)
        switches.pack_start(self.gaming_mangohud_button, True, True, 0)
        panel.pack_start(switches, False, False, 0)
        self._render_gaming_switches()

        self.gaming_appid_entry = Gtk.Entry()
        self.gaming_appid_entry.set_placeholder_text("Steam App ID (for example 570)")
        self.gaming_appid_entry.set_max_length(12)
        self.gaming_appid_entry.connect("activate", lambda *_a: self._on_gaming_launch())
        panel.pack_start(self.gaming_appid_entry, False, False, 0)

        actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6, homogeneous=True)
        self.gaming_launch_button = Gtk.Button(label="Launch game")
        self.gaming_launch_button.set_relief(Gtk.ReliefStyle.NONE)
        self._css_class(self.gaming_launch_button, "tile")
        self.gaming_launch_button.set_tooltip_text(
            "Start the Steam App ID with gamemode and mangohud")
        self.gaming_launch_button.connect("clicked", lambda *_a: self._on_gaming_launch())
        self.gaming_setup_button = Gtk.Button(label="Setup gaming")
        self.gaming_setup_button.set_relief(Gtk.ReliefStyle.NONE)
        self._css_class(self.gaming_setup_button, "tile")
        self.gaming_setup_button.set_tooltip_text(
            "Install Steam, Wine, Vulkan, gamemode and mangohud")
        self.gaming_setup_button.connect("clicked", lambda *_a: self._on_gaming_setup_clicked())
        actions.pack_start(self.gaming_launch_button, True, True, 0)
        actions.pack_start(self.gaming_setup_button, True, True, 0)
        panel.pack_start(actions, False, False, 0)

        self.gaming_message_label = self._css_class(Gtk.Label(label=""), "dim")
        self.gaming_message_label.set_xalign(0)
        self.gaming_message_label.set_line_wrap(True)
        self.gaming_message_label.set_max_width_chars(40)
        self.gaming_message_label.set_selectable(True)
        panel.pack_start(self.gaming_message_label, False, False, 0)

    def _render_gaming_switches(self):
        for flag, button, title in (
            ("gamemode", self.gaming_gamemode_button, "gamemode"),
            ("mangohud", self.gaming_mangohud_button, "mangohud"),
        ):
            active = bool(getattr(self, f"gaming_{flag}"))
            button.set_label(f"{title}: {'On' if active else 'Off'}")
            context = button.get_style_context()
            if active:
                context.add_class("active")
            else:
                context.remove_class("active")

    def _toggle_gaming_flag(self, flag: str):
        attr = f"gaming_{flag}"
        setattr(self, attr, not bool(getattr(self, attr)))
        self._render_gaming_switches()

    def _render_gaming(self, status):
        self.gaming_status_label.set_text(bar_gaming.headline(status))
        self.gaming_detail_label.set_text(bar_gaming.detail_lines(status))
        busy = self._gaming_busy
        self.gaming_launch_button.set_sensitive(not busy)
        self.gaming_setup_button.set_sensitive(not busy)
        self.gaming_setup_button.set_label("Installing ..." if busy else "Setup gaming")

    def _refresh_gaming(self):
        if self._gaming_busy:
            return
        self._gaming_busy = True
        self._render_gaming(self.gaming_status)
        monitor = self.gaming

        def work():
            return monitor.refresh()

        def done(result):
            self._gaming_busy = False
            if result is None:
                return
            self.gaming_status = result
            self._render_gaming(result)

        def fail(error):
            self._gaming_busy = False
            status = bar_gaming.GamingStatus(
                state="error", error=f"Gaming status failed: {error}")
            self.gaming_status = status
            self._render_gaming(status)

        self._run_bg(work, done, fail)

    def _tick_gaming(self) -> bool:
        try:
            if self.menu.is_open("control"):
                self._refresh_gaming()
        except Exception:
            pass
        return True

    def _on_gaming_launch(self):
        if self._gaming_busy:
            return
        appid = self.gaming_appid_entry.get_text().strip()
        if not appid.isdigit():
            self._set_message(self.gaming_message_label,
                              "Enter a numeric Steam App ID (for example 570).", "error")
            return
        self._gaming_busy = True
        self._render_gaming(self.gaming_status)
        monitor = self.gaming
        use_gamemode = self.gaming_gamemode
        use_mangohud = self.gaming_mangohud

        def work():
            return monitor.start_launch(appid, use_gamemode, use_mangohud)

        def done(result):
            self._gaming_busy = False
            ok, message = result if result is not None else (False, "Launch failed.")
            self._set_message(self.gaming_message_label, message, "ok" if ok else "error")
            self._render_gaming(self.gaming_status)

        def fail(error):
            self._gaming_busy = False
            self._set_message(self.gaming_message_label, f"Launch failed: {error}", "error")
            self._render_gaming(self.gaming_status)

        self._run_bg(work, done, fail)

    def _on_gaming_setup_clicked(self, *_args):
        if self._gaming_busy:
            return
        Gtk = self.Gtk
        dialog = Gtk.Dialog(title="Setup gaming", transient_for=self.control_window,
                            modal=True, destroy_with_parent=True)
        dialog.add_button("Cancel", Gtk.ResponseType.CANCEL)
        dialog.add_button("Install packages", Gtk.ResponseType.OK)
        dialog.set_default_response(Gtk.ResponseType.OK)
        area = dialog.get_content_area()
        area.set_spacing(8)
        area.set_border_width(12)
        message = Gtk.Label()
        message.set_line_wrap(True)
        message.set_max_width_chars(44)
        message.set_xalign(0)
        message.set_text(
            "Install Steam, Wine, Vulkan tools, gamemode, mangohud and gamescope "
            "with pacman?\n\nThis needs internet access and the [multilib] repository. "
            "Steam asks for your account on first start.")
        area.add(message)
        dialog.connect("response", self._on_gaming_setup_response)
        dialog.show_all()
        self._gaming_dialog = dialog

    def _on_gaming_setup_response(self, dialog, response):
        dialog.destroy()
        self._gaming_dialog = None
        if response == self.Gtk.ResponseType.OK:
            self._start_gaming_setup()

    def _start_gaming_setup(self):
        if self._gaming_busy:
            return
        self._gaming_busy = True
        self._render_gaming(self.gaming_status)
        self._set_message(self.gaming_message_label, "Installing gaming packages ...", "dim")
        monitor = self.gaming

        def work():
            return monitor.start_setup()

        def done(result):
            self._gaming_busy = False
            ok, message = result if result is not None else (False, "Gaming setup failed.")
            self._set_message(self.gaming_message_label, message, "ok" if ok else "error")
            self._render_gaming(self.gaming_status)
            if ok:
                self._refresh_gaming()

        def fail(error):
            self._gaming_busy = False
            self._set_message(self.gaming_message_label, f"Gaming setup failed: {error}",
                              "error")
            self._render_gaming(self.gaming_status)

        self._run_bg(work, done, fail)
