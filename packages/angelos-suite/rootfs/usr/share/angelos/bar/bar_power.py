"""AngelOS! Bar - control center Energy section mixin.

Shows the power profile switch (Saver / Balanced / Performance) only while
power-profiles-daemon runs. Every call into `powerprofilesctl` runs off the
GTK thread through `_run_bg`; errors are shown as English sentences, never as
tracebacks.
"""

from __future__ import annotations

import bar_model as model


class PowerProfilePanelMixin:
    """Power profile buttons in the control center; hidden without the daemon."""

    def _init_power_profile(self):
        self._profile_busy = False
        self.power_profile = model.PowerProfileState()
        self.profile_section = None

    def _build_control_content(self, panel):
        super()._build_control_content(panel)
        self._build_power_profile_section(panel)

    def _build_power_profile_section(self, panel):
        Gtk = self.Gtk
        self.profile_section = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self.profile_section.set_no_show_all(True)
        self.profile_section.pack_start(self._section_title("Power profile"), False, False, 0)
        self.profile_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6,
                                    homogeneous=True)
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
        self.profile_section.pack_start(self.profile_row, False, False, 0)
        panel.pack_start(self.profile_section, False, False, 0)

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
        section = self.profile_section
        if section is None:
            return
        if state.available:
            section.show_all()
        else:
            section.hide()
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
                tip = "Power profile is unavailable (power-profiles-daemon is not running)"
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
