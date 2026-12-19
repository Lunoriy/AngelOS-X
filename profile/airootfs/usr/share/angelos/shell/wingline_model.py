"""Wingline model mixin: phase/model truth, progress updates and receipts."""
from __future__ import annotations

from wingline_base import *  # noqa: F401,F403
from wingline_writer import _truncate_plain

class WinglineModelMixin:
    # ── model API ──────────────────────────────────────────────────────────
    def phase_start(self, name: str, subject: str, total: float | None = None,
                    unit: str = "", step: str = "", reset: bool = True):
        now = self.clock()
        if self.job_phase_name is None:
            self.job_phase_name = name
        if self.phase and self.phase.name and name != self.phase.name and reset:
            if self.phase.total is not None and self.phase.total > 0:
                self._measured = (self.phase.done, self.phase.total, self.phase.unit,
                                  max(1e-6, now - self._phase_start))
            self._prev_phase = self.phase.name
            self._prev_phase_old = self.phase.name
            self._prev_phase_start = now
        self.phase = PhaseModel(name, subject, 0.0, total, unit, step, now, now)
        self._phase_start = now
        self._phase_last_progress = now
        self._phase_done = 0.0
        self._phase_total = total
        self._eta_restart = now
        self._eta_text = "ETA --"
        self._eta_time = -1e9
        self._view_x = self._view_from = self._view_target = self._last_tip = 0.0
        self._view_start = now
        if not self.live:
            self._offscreen_phase(name, subject)

    def set_phase(self, name: str, subject: str | None = None, total: float | None = None,
                  unit: str | None = None, step: str = ""):
        self.phase_start(name, subject if subject is not None else self.phase.subject,
                         total if total is not None else self.phase.total,
                         unit if unit is not None else self.phase.unit, step)

    def update(self, done: float | None = None, total: float | None = None,
               step: str | None = None, unit: str | None = None):
        now = self.clock()
        changed = False
        if total is not None:
            self.phase.total = total
            self._phase_total = total
        if unit is not None:
            self.phase.unit = unit
        if step is not None and step != self.phase.step:
            self.phase.step = step
            if self.phase.total is None:
                changed = True
        if done is not None:
            if done > self.phase.done:
                changed = True
            self.phase.done = max(0.0, done)
            self._phase_done = self.phase.done
        if changed:
            self.phase.last_progress = now
            self._phase_last_progress = now

    def finish(self, text: str | None = None):
        if self.state != "running":
            return
        now = self.clock()
        self.phase.done = self.phase.total if self.phase.total is not None else self.phase.done
        self._phase_done = self.phase.done
        self.state = "finishing"
        self._finish_start = now
        self._result_marker = "✓"
        self._result_role = "ok"
        self._result_verb = done_verb(self.job_phase_name or self.phase.name or "Running")
        self._result_subject = self.phase.subject
        self._result_text = text if text is not None else self._stats_text()
        if not self.live:
            self._offscreen_receipt()

    def fail(self, message: str | None = None):
        if self.state in ("finishing", "done", "committed"):
            return
        now = self.clock()
        self.state = "error"
        self._end_start = now
        self._error_msg = message or self._stopped_text()
        self._result_marker = "✗"
        self._result_role = "err"
        self._result_verb = "Failed"
        self._result_subject = self.phase.subject
        self._result_text = self._error_msg
        if not self.live:
            self._offscreen_receipt()

    def cancel(self, message: str | None = None):
        if self.state in ("finishing", "done", "committed"):
            return
        now = self.clock()
        self.state = "canceled"
        self._end_start = now
        self._result_marker = "–"
        self._result_role = "dim"
        self._result_verb = "Canceled"
        self._result_subject = self.phase.subject
        self._result_text = message or self._stopped_text()
        if not self.live:
            self._offscreen_receipt()

    # ── text helpers ───────────────────────────────────────────────────────
    def _fmt_num(self, v: float) -> str:
        return f"{v:.0f}" if float(v).is_integer() else f"{v:.1f}"

    def _measured_values(self):
        if self.phase.total is not None and self.phase.total > 0:
            return (self.phase.done, self.phase.total, self.phase.unit,
                    max(1e-6, self.clock() - self._phase_start))
        if self._measured is not None:
            return self._measured
        return None

    def _stats_text(self) -> str:
        m = self._measured_values()
        if m is None:
            return self.phase.step or ""
        done, total, unit, elapsed = m
        if total is not None and total > 0 and done >= total:
            amount = f"{self._fmt_num(total)} {unit}".strip()
            dur = max(1, int(round(elapsed)))
            speed = f"{total / elapsed:.1f} {unit}/s".strip()
            return f"{amount} in {dur}s ({speed})"
        return f"{self._fmt_num(done)} / {self._fmt_num(total or 0)} {unit}".strip()

    def _stopped_text(self) -> str:
        m = self._measured_values()
        done, total, unit = (m[0], m[1], m[2]) if m else (self.phase.done, self.phase.total, self.phase.unit)
        d, t = self._fmt_num(done), self._fmt_num(total or 0)
        action = (self.job_phase_name or self.phase.name or "task").lower()
        if action.endswith("ing") and len(action) > 5:
            action = action[:-3]
        return f"{action} stopped at {d} / {t} {unit}".strip()

    def _offscreen_phase(self, name: str, subject: str):
        if not self.live:
            mk = self._marker("running")
            self.stream.write(f"{mk} {name}  {subject}".rstrip() + "\n")
            self.stream.flush()

    def _offscreen_receipt(self):
        if self.state == "committed":
            return
        self.state = "committed"
        self._receipt_done = True
        line = self._receipt_plain()
        self.stream.write(line + "\n")
        self.stream.flush()

    def _receipt_plain(self) -> str:
        mk = self._marker("done" if self._result_role == "ok" else
                          "error" if self._result_role == "err" else "canceled")
        verb = self._result_verb[:12].ljust(12)
        subj = _truncate_plain(self._result_subject, 14).ljust(14)
        return f"{mk} {verb}{subj}  {self._result_text}".rstrip()

    # ── markers and glyphs ─────────────────────────────────────────────────
    def _marker(self, kind: str) -> str:
        if self.unicode:
            return {"running": "●", "done": "✓", "error": "✗", "canceled": "–"}[kind]
        return {"running": "*", "done": "+", "error": "x", "canceled": "-"}[kind]

    def _glyphs(self):
        if self.unicode:
            return {"track": "─", "bar": "━", "half": "╸", "lens_l": "╺", "lens_r": "╸"}
        return {"track": ".", "bar": "=", "half": ">", "lens_l": "[", "lens_r": "]"}
