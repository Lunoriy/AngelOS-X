"""AngelOS! Bar - control center update panel mixin.

Update status, package list, confirmation dialog and Wingline progress lines.
The logic lives in bar_update.py; this mixin only builds and updates widgets.
"""

from __future__ import annotations

from datetime import datetime

import bar_update


class UpdatePanelMixin:
    def _update_signature_for(self, snap, now: float):
        return (
            snap.state, snap.channel, snap.error, snap.needs_reboot, snap.checking,
            tuple((pkg.name, pkg.current, pkg.available, pkg.size) for pkg in snap.updates),
            bar_update.format_last_check(snap.checked_at, now),
            snap.install_state, snap.install_error, snap.install_log,
            snap.install_total, snap.install_done, snap.install_phase, snap.install_subject,
        )

    def _tick_update(self) -> bool:
        try:
            self._refresh_updates()
        except Exception:
            pass
        return True

    def _build_update_section(self, panel):
        Gtk = self.Gtk
        panel.pack_start(self._section_title("Updates"), False, False, 0)
        self.update_status_label = self._css_class(
            Gtk.Label(label="Checking for updates ..."), "dim-soft")
        self.update_status_label.set_xalign(0)
        self.update_status_label.set_line_wrap(True)
        self.update_status_label.set_max_width_chars(40)
        panel.pack_start(self.update_status_label, False, False, 0)
        self.update_meta_label = self._css_class(Gtk.Label(label=""), "dim")
        self.update_meta_label.set_xalign(0)
        self.update_meta_label.set_line_wrap(True)
        self.update_meta_label.set_max_width_chars(40)
        panel.pack_start(self.update_meta_label, False, False, 0)
        self.update_list_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        panel.pack_start(self._list_scroller(self.update_list_box), False, False, 0)
        self.update_progress_label = self._css_class(
            Gtk.Label(label=""), "dim-soft")
        self.update_progress_label.set_xalign(0)
        self.update_progress_label.set_line_wrap(True)
        self.update_progress_label.set_max_width_chars(48)
        self.update_progress_label.set_no_show_all(True)
        panel.pack_start(self.update_progress_label, False, False, 0)
        self.update_result_label = self._css_class(Gtk.Label(label=""), "dim")
        self.update_result_label.set_xalign(0)
        self.update_result_label.set_line_wrap(True)
        self.update_result_label.set_max_width_chars(40)
        self.update_result_label.set_selectable(True)
        panel.pack_start(self.update_result_label, False, False, 0)
        self.update_reboot_label = self._css_class(
            Gtk.Label(label="Restart required to use the new kernel."), "warn-text")
        self.update_reboot_label.set_xalign(0)
        self.update_reboot_label.set_line_wrap(True)
        self.update_reboot_label.set_max_width_chars(40)
        self.update_reboot_label.set_no_show_all(True)
        panel.pack_start(self.update_reboot_label, False, False, 0)
        self.update_install_button = Gtk.Button(label="Install update")
        self.update_install_button.set_relief(Gtk.ReliefStyle.NONE)
        self._css_class(self.update_install_button, "tile")
        self.update_install_button.set_tooltip_text("Install the available updates")
        self.update_install_button.set_sensitive(False)
        self.update_install_button.connect("clicked", self._on_update_install_clicked)
        panel.pack_start(self.update_install_button, False, False, 0)

    def _refresh_updates(self):
        try:
            snap = self.updates.refresh()
        except Exception:
            return
        now = datetime.now().timestamp()
        signature = self._update_signature_for(snap, now)
        if signature != self._update_signature:
            self._update_signature = signature
            self._render_updates(snap, now)

    def _render_updates(self, snap, now: float):
        Gtk = self.Gtk
        total = snap.install_total or snap.count
        if snap.install_state == "running":
            self.update_status_label.set_text("Installing updates ...")
        elif snap.install_state == "ok":
            self.update_status_label.set_text("System is up to date.")
        elif snap.install_state == "failed":
            self.update_status_label.set_text("Installing updates failed.")
        elif snap.state == "ok":
            if snap.count:
                noun = "update" if snap.count == 1 else "updates"
                self.update_status_label.set_text(f"{snap.count} {noun} available.")
            else:
                self.update_status_label.set_text("System is up to date.")
        elif snap.state == "error":
            self.update_status_label.set_text("Update check failed.")
        elif snap.checking:
            self.update_status_label.set_text("Checking for updates ...")
        else:
            self.update_status_label.set_text("No update status yet.")
        last = bar_update.format_last_check(snap.checked_at, now)
        channel = snap.channel or "--"
        self.update_meta_label.set_text(f"Channel: {channel} \u00b7 Last check: {last}")

        for child in self.update_list_box.get_children():
            self.update_list_box.remove(child)
        if snap.install_state == "ok":
            pass
        elif snap.state == "error":
            label = self._css_class(Gtk.Label(label=snap.error or "Update check failed."),
                                    "error-text")
            label.set_xalign(0)
            label.set_line_wrap(True)
            label.set_max_width_chars(40)
            self.update_list_box.pack_start(label, False, False, 0)
        elif snap.updates:
            for pkg in snap.updates[:16]:
                label = self._css_class(Gtk.Label(label=pkg.label()), "dim-soft", "net-row")
                label.set_xalign(0)
                label.set_line_wrap(True)
                label.set_max_width_chars(44)
                self.update_list_box.pack_start(label, False, False, 0)
            if len(snap.updates) > 16:
                more = self._css_class(
                    Gtk.Label(label=f"+{len(snap.updates) - 16} more"), "dim")
                more.set_xalign(0)
                self.update_list_box.pack_start(more, False, False, 0)
        elif snap.state == "ok":
            label = self._css_class(Gtk.Label(label="No package updates."), "dim")
            label.set_xalign(0)
            self.update_list_box.pack_start(label, False, False, 0)
        self.update_list_box.show_all()

        if snap.install_state == "running":
            line = bar_update.wingline_progress_line(
                snap.install_phase, snap.install_subject,
                snap.install_done, total)
            self.update_progress_label.set_text(line)
            self.update_progress_label.show()
        elif snap.install_state == "ok":
            detail = f"{total} package(s)"
            if snap.needs_reboot:
                detail += " \u00b7 restart required"
            self.update_progress_label.set_text(
                bar_update.wingline_receipt(True, "System updates", detail))
            self.update_progress_label.show()
        elif snap.install_state == "failed":
            self.update_progress_label.set_text(
                bar_update.wingline_receipt(False, "System updates",
                                            snap.install_error or "Update failed."))
            self.update_progress_label.show()
        else:
            self.update_progress_label.set_text("")
            self.update_progress_label.hide()

        if snap.install_state in ("ok", "failed"):
            self._set_message(
                self.update_result_label,
                f"Result: {snap.install_state} \u00b7 log: {snap.install_log or '--'}",
                "ok" if snap.install_state == "ok" else "error")
            if snap.install_state == "failed" and snap.install_error:
                self.update_result_label.set_text(
                    f"Result: failed ({snap.install_error}) \u00b7 log: {snap.install_log or '--'}")
        elif snap.checking and snap.state == "unknown":
            self._set_message(self.update_result_label, "", "dim")
        else:
            self._set_message(self.update_result_label, "", "dim")

        if snap.needs_reboot and snap.install_state in ("ok", "idle"):
            self.update_reboot_label.show()
        else:
            self.update_reboot_label.hide()

        can_install = (snap.state == "ok" and snap.count > 0
                       and snap.install_state not in ("running",))
        self.update_install_button.set_sensitive(can_install)
        self.update_install_button.set_label(
            "Installing ..." if snap.install_state == "running" else "Install update")

    def _on_update_install_clicked(self, *_args):
        snap = self.updates.snapshot()
        if snap.state != "ok" or snap.count == 0 or snap.install_state == "running":
            return
        Gtk = self.Gtk
        dialog = Gtk.Dialog(title="Install update", transient_for=self.control_window,
                            modal=True, destroy_with_parent=True)
        dialog.add_button("Cancel", Gtk.ResponseType.CANCEL)
        dialog.add_button("Install update", Gtk.ResponseType.OK)
        dialog.set_default_response(Gtk.ResponseType.OK)
        area = dialog.get_content_area()
        area.set_spacing(8)
        area.set_border_width(12)
        message = Gtk.Label()
        message.set_line_wrap(True)
        message.set_max_width_chars(44)
        message.set_xalign(0)
        channel = snap.channel or "configured"
        message.set_text(
            f"Install {snap.count} update(s) from channel {channel}?\n\n"
            "Package signatures are verified. The update runs in the background "
            "and uses pacman without --noconfirm.")
        area.add(message)
        dialog.connect("response", self._on_update_confirm_response)
        dialog.show_all()
        self._update_dialog = dialog

    def _on_update_confirm_response(self, dialog, response):
        dialog.destroy()
        self._update_dialog = None
        if response == self.Gtk.ResponseType.OK:
            self.updates.start_install()
            self._update_signature = None
            self._refresh_updates()
            self._refresh_status()
