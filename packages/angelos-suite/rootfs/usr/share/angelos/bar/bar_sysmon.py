"""AngelOS! Bar - system monitor panel for the control center.

Mixed into bar_ui.BarUi. The data comes from angelos tools/sysmon.py (reads
/proc and /sys directly). A background thread collects one snapshot per second
only while the control center is visible; GTK work runs through GLib.idle_add.
"""

from __future__ import annotations

import os
import signal
import sys
import threading
from datetime import datetime
from pathlib import Path

_TOOLS_CANDIDATES = (
    os.environ.get("ANGELOS_SYSMON_DIR", ""),
    str(Path(__file__).resolve().parent.parent / "tools"),
    "/usr/share/angelos/tools",
)
for _candidate in _TOOLS_CANDIDATES:
    if _candidate and (Path(_candidate) / "sysmon.py").is_file():
        if _candidate not in sys.path:
            sys.path.insert(0, _candidate)
        break

import sysmon  # noqa: E402


class SysmonPanelMixin:
    """Compact system monitor section and process actions for the control center.

    Expects the host class (BarUi) to provide Gtk, GLib, _css_class, _run_bg,
    _set_message, _section_title, menu and center. No GTK import happens at
    module level.
    """

    SYSMON_PROCESS_ROWS = 5
    SYSMON_INTERVAL = 1.0

    def _init_sysmon(self):
        self.sysmon = sysmon.SysMon(top_n=10)
        self.sysmon_snapshot = None
        self.sysmon_selected: tuple[int, str] | None = None
        self.sysmon_busy = False
        self._sysmon_stop = threading.Event()
        self._sysmon_thread = None
        self._sysmon_proc_buttons: dict[int, object] = {}
        self._sysmon_proc_signature: tuple = ()
        self._sysmon_confirm: tuple[str, int, str] | None = None
        self._sysmon_thread = threading.Thread(
            target=self._sysmon_loop, name="angelos-sysmon", daemon=True)
        self._sysmon_thread.start()

    # --- UI construction --------------------------------------------------

    def _build_sysmon_section(self, panel):
        Gtk = self.Gtk
        panel.pack_start(self._section_title("Monitor"), False, False, 0)
        grid = Gtk.Grid(column_spacing=8, row_spacing=4)
        self.sysmon_labels: dict[str, object] = {}
        self.sysmon_bars: dict[str, object] = {}
        for index, (key, title) in enumerate((("cpu", "CPU"), ("ram", "RAM"))):
            name = self._css_class(Gtk.Label(label=title), "dim")
            name.set_xalign(0)
            bar = Gtk.ProgressBar()
            bar.set_hexpand(True)
            bar.set_size_request(120, -1)
            value = self._css_class(Gtk.Label(label="--"), "dim-soft")
            value.set_xalign(1)
            value.set_size_request(52, -1)
            grid.attach(name, 0, index, 1, 1)
            grid.attach(bar, 1, index, 1, 1)
            grid.attach(value, 2, index, 1, 1)
            self.sysmon_bars[key] = bar
            self.sysmon_labels[key] = value
        panel.pack_start(grid, False, False, 0)

        self.sysmon_detail = self._css_class(Gtk.Label(label="Temp -- | Swap --"), "dim")
        self.sysmon_detail.set_xalign(0)
        self.sysmon_detail.set_line_wrap(True)
        self.sysmon_detail.set_max_width_chars(44)
        panel.pack_start(self.sysmon_detail, False, False, 0)

        self.sysmon_extra = self._css_class(Gtk.Label(label="Storage --"), "dim")
        self.sysmon_extra.set_xalign(0)
        self.sysmon_extra.set_line_wrap(True)
        self.sysmon_extra.set_max_width_chars(44)
        panel.pack_start(self.sysmon_extra, False, False, 0)

        procs_title = self._css_class(Gtk.Label(label="Top processes"), "dim")
        procs_title.set_xalign(0)
        panel.pack_start(procs_title, False, False, 0)
        self.sysmon_proc_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        panel.pack_start(self.sysmon_proc_box, False, False, 0)

        kill_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6, homogeneous=True)
        self.sysmon_kill_button = Gtk.Button(label="End process")
        self.sysmon_kill_button.set_relief(Gtk.ReliefStyle.NONE)
        self._css_class(self.sysmon_kill_button, "tile")
        self.sysmon_kill_button.set_sensitive(False)
        self.sysmon_kill_button.set_tooltip_text("Select a process first")
        self.sysmon_kill_button.connect("clicked", lambda *_a: self._sysmon_ask_kill())
        kill_row.pack_start(self.sysmon_kill_button, True, True, 0)
        panel.pack_start(kill_row, False, False, 0)

        self.sysmon_confirm_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self.sysmon_confirm_box.set_no_show_all(True)
        self.sysmon_confirm_label = self._css_class(Gtk.Label(label=""), "warn-text")
        self.sysmon_confirm_label.set_xalign(0)
        self.sysmon_confirm_label.set_line_wrap(True)
        self.sysmon_confirm_label.set_max_width_chars(44)
        self.sysmon_confirm_box.pack_start(self.sysmon_confirm_label, False, False, 0)
        confirm_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6, homogeneous=True)
        self.sysmon_cancel_button = Gtk.Button(label="Cancel")
        self.sysmon_cancel_button.set_relief(Gtk.ReliefStyle.NONE)
        self._css_class(self.sysmon_cancel_button, "tile")
        self.sysmon_cancel_button.connect("clicked", lambda *_a: self._sysmon_cancel_kill())
        self.sysmon_confirm_button = Gtk.Button(label="Confirm")
        self.sysmon_confirm_button.set_relief(Gtk.ReliefStyle.NONE)
        self._css_class(self.sysmon_confirm_button, "tile", "danger")
        self.sysmon_confirm_button.connect("clicked", lambda *_a: self._sysmon_confirm_kill())
        confirm_row.pack_start(self.sysmon_cancel_button, True, True, 0)
        confirm_row.pack_start(self.sysmon_confirm_button, True, True, 0)
        self.sysmon_confirm_box.pack_start(confirm_row, False, False, 0)
        self.sysmon_confirm_box.hide()
        panel.pack_start(self.sysmon_confirm_box, False, False, 0)

        self.sysmon_message = self._css_class(Gtk.Label(label=""), "dim")
        self.sysmon_message.set_xalign(0)
        self.sysmon_message.set_line_wrap(True)
        self.sysmon_message.set_max_width_chars(44)
        panel.pack_start(self.sysmon_message, False, False, 0)

    # --- background updates -----------------------------------------------

    def _sysmon_visible(self) -> bool:
        """True only while the control center with the monitor is on screen."""
        try:
            if not self.menu.is_open("control"):
                return False
        except Exception:
            return False
        window = getattr(self, "control_window", None)
        if window is not None and hasattr(window, "get_visible"):
            try:
                return bool(window.get_visible())
            except Exception:
                return False
        return True

    def _sysmon_loop(self):
        while not self._sysmon_stop.is_set():
            try:
                if self._sysmon_visible():
                    snapshot = self.sysmon.collect()
                    self.GLib.idle_add(self._apply_sysmon, snapshot)
            except Exception:
                pass
            self._sysmon_stop.wait(self.SYSMON_INTERVAL)

    def _apply_sysmon(self, snapshot):
        self.sysmon_snapshot = snapshot
        if not self._sysmon_visible() or snapshot is None:
            return False
        cpu = snapshot.cpu
        mem = snapshot.memory
        self.sysmon_bars["cpu"].set_fraction(max(0.0, min(1.0, cpu.percent / 100.0)))
        self.sysmon_labels["cpu"].set_text(f"{cpu.percent:.0f}% ({cpu.count} cores)")
        self.sysmon_bars["ram"].set_fraction(max(0.0, min(1.0, mem.percent / 100.0)))
        if mem.total_kb > 0:
            self.sysmon_labels["ram"].set_text(
                f"{mem.percent:.0f}% ({mem.used_kb / 1048576.0:.1f}/"
                f"{mem.total_kb / 1048576.0:.1f} GiB)")
        else:
            self.sysmon_labels["ram"].set_text("--")
        hottest = sysmon.hottest_temperature(snapshot.temperatures)
        temp_text = (f"{hottest.celsius:.0f} C ({hottest.label})"
                     if hottest is not None else "no sensors")
        if mem.swap_total_kb > 0:
            swap_text = (f"{mem.swap_percent:.0f}% of "
                         f"{mem.swap_total_kb / 1048576.0:.1f} GiB")
        else:
            swap_text = "none"
        self.sysmon_detail.set_text(f"Temp {temp_text} | Swap {swap_text}")
        self.sysmon_extra.set_text(self._sysmon_extra_text(snapshot))
        self._sysmon_render_processes(snapshot)
        for message in snapshot.alerts:
            self.center.notify("Monitor", message, timestamp=datetime.now().timestamp())
        if snapshot.alerts:
            self._notifications_changed()
        return False

    def _sysmon_extra_text(self, snapshot) -> str:
        parts: list[str] = []
        battery = snapshot.battery
        if battery is not None and battery.percent is not None:
            state = "charging" if battery.charging else (battery.status.lower() or "battery")
            parts.append(f"Battery {battery.percent}% {state}")
        if snapshot.disks:
            disk = max(snapshot.disks, key=lambda item: item.total_bytes)
            parts.append(f"Disk {disk.mount} {disk.percent:.0f}% used")
        if snapshot.network:
            up = [net.name for net in snapshot.network if net.state == "up"]
            parts.append("Net " + (", ".join(up) if up else "down"))
        return " | ".join(parts) if parts else "Battery none | Disk none | Net none"

    def _sysmon_render_processes(self, snapshot):
        Gtk = self.Gtk
        rows = snapshot.top_memory[:self.SYSMON_PROCESS_ROWS]
        signature = tuple((proc.pid, proc.name, proc.rss_kb, proc.cpu_percent) for proc in rows)
        if signature != self._sysmon_proc_signature:
            self._sysmon_proc_signature = signature
            self._sysmon_proc_buttons = {}
            for child in self.sysmon_proc_box.get_children():
                self.sysmon_proc_box.remove(child)
            if not rows:
                empty = self._css_class(Gtk.Label(label="No processes"), "dim")
                empty.set_xalign(0)
                self.sysmon_proc_box.pack_start(empty, False, False, 0)
            else:
                for proc in rows:
                    label = (f"{proc.name}  PID {proc.pid}  "
                             f"{proc.rss_kb / 1024.0:.0f} MiB  {proc.cpu_percent:.0f}%")
                    button = Gtk.Button(label=label)
                    button.set_relief(Gtk.ReliefStyle.NONE)
                    self._css_class(button, "tile", "proc-row")
                    button.set_tooltip_text(f"Select {proc.name} (PID {proc.pid})")
                    button.connect("clicked",
                                   lambda _b, pid=proc.pid, name=proc.name:
                                   self._sysmon_select(pid, name))
                    self.sysmon_proc_box.pack_start(button, False, False, 0)
                    self._sysmon_proc_buttons[proc.pid] = button
            self.sysmon_proc_box.show_all()
        if self.sysmon_selected is not None:
            pid = self.sysmon_selected[0]
            if pid not in self._sysmon_proc_buttons:
                self.sysmon_selected = None
        self._sysmon_render_selection()

    def _sysmon_render_selection(self):
        selected_pid = self.sysmon_selected[0] if self.sysmon_selected else None
        for pid, button in self._sysmon_proc_buttons.items():
            context = button.get_style_context()
            if pid == selected_pid:
                context.add_class("active")
            else:
                context.remove_class("active")
        if self.sysmon_selected is None:
            self.sysmon_kill_button.set_sensitive(False)
            self.sysmon_kill_button.set_tooltip_text("Select a process first")
        else:
            pid, name = self.sysmon_selected
            allowed, reason = sysmon.kill_allowed(pid, self_pid=os.getpid())
            self.sysmon_kill_button.set_sensitive(allowed and not self.sysmon_busy)
            self.sysmon_kill_button.set_tooltip_text(
                f"End {name} (PID {pid})" if allowed else reason)

    # --- process selection and termination --------------------------------

    def _sysmon_select(self, pid: int, name: str):
        self.sysmon_selected = (int(pid), name)
        self._sysmon_cancel_kill(clear_message=False)
        self._sysmon_render_selection()
        self._set_message(self.sysmon_message, f"Selected {name} (PID {pid}).", "dim")

    def _sysmon_ask_kill(self):
        if self.sysmon_selected is None or self.sysmon_busy:
            return
        pid, name = self.sysmon_selected
        allowed, reason = sysmon.kill_allowed(pid, self_pid=os.getpid())
        if not allowed:
            self._set_message(self.sysmon_message, reason, "error")
            return
        self._sysmon_confirm = ("term", pid, name)
        self.sysmon_confirm_label.set_text(
            f"Stop {name} (PID {pid})? It receives SIGTERM first.")
        self.sysmon_confirm_box.show_all()
        self._set_message(self.sysmon_message,
                          f"{name} (PID {pid}): press Confirm to send SIGTERM.", "dim")

    def _sysmon_cancel_kill(self, clear_message: bool = True):
        self._sysmon_confirm = None
        if hasattr(self, "sysmon_confirm_box"):
            self.sysmon_confirm_box.hide()
        if clear_message:
            self._set_message(self.sysmon_message, "Cancelled.", "dim")

    def _sysmon_confirm_kill(self):
        pending = self._sysmon_confirm
        self._sysmon_confirm = None
        self.sysmon_confirm_box.hide()
        if pending is None or self.sysmon_busy:
            self._set_message(self.sysmon_message,
                              "No process action is waiting for confirmation.", "warn")
            return
        kind, pid, name = pending
        allowed, reason = sysmon.kill_allowed(pid, self_pid=os.getpid())
        if not allowed:
            self._set_message(self.sysmon_message, reason, "error")
            return
        self.sysmon_busy = True
        self._sysmon_render_selection()
        sig = signal.SIGTERM if kind == "term" else signal.SIGKILL
        self._set_message(self.sysmon_message,
                          f"Sending {signal.Signals(sig).name} to {name} (PID {pid}) ...",
                          "dim")

        def work():
            ok, message = sysmon.signal_process(pid, sig, self_pid=os.getpid())
            still_alive = False
            if ok and kind == "term":
                import time
                time.sleep(1.0)
                still_alive = sysmon.pid_alive(pid)
            return ok, message, still_alive

        def done(result):
            self.sysmon_busy = False
            if result is None:
                ok, message, still_alive = False, "Process action failed.", False
            else:
                ok, message, still_alive = result
            self._set_message(self.sysmon_message, message, "ok" if ok else "error")
            if still_alive:
                self._sysmon_confirm = ("kill", pid, name)
                self.sysmon_confirm_label.set_text(
                    f"{name} (PID {pid}) is still running. Force kill with SIGKILL?")
                self.sysmon_confirm_box.show_all()
            self._sysmon_render_selection()

        def fail(error):
            self.sysmon_busy = False
            self._set_message(self.sysmon_message,
                              f"Process action failed: {error}", "error")
            self._sysmon_render_selection()

        self._run_bg(work, done, fail)

