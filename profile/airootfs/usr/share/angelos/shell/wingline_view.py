"""Wingline view mixin: tip easing, ETA, frame selection and receipt cells."""
from __future__ import annotations

from wingline_base import *  # noqa: F401,F403
from wingline_writer import _truncate_plain

class WinglineViewMixin:
    # ── view (animation) ───────────────────────────────────────────────────
    def _tip_cells(self, now: float, track_w: int) -> float:
        """Displayed tip position in cells (may be fractional)."""
        total = self.phase.total
        if total is None or total <= 0:
            return 0.0
        progress = max(0.0, min(1.0, self.phase.done / total))
        real_x = progress * track_w
        if self.reduced_motion:
            # At most four updates per second, half-cell steps, never ahead.
            slot = math.floor(now * 4.0) / 4.0
            if slot > self._last_rm_time:
                self._last_rm_time = slot
                target = math.floor(real_x * 2.0) / 2.0
                self._last_rm_x = max(self._last_rm_x, min(target, real_x))
            return min(self._last_rm_x, real_x)
        if real_x > self._view_target:
            start = max(self._view_start, min(now, self.phase.last_progress))
            self._view_from = self._tip_at(start)
            self._view_start = start
            self._view_target = real_x
        x = self._tip_at(now)
        return max(0.0, min(x, real_x))

    def _tip_at(self, at: float) -> float:
        if self.reduced_motion:
            return max(self._last_rm_x, self._view_x)
        dt = max(0.0, at - self._view_start)
        e = ease_out(dt / TIP_EASE) if TIP_EASE > 0 else 1.0
        return self._view_from + (self._view_target - self._view_from) * e

    # ── layout ─────────────────────────────────────────────────────────────
    def _width(self) -> int:
        if self._fixed_width:
            return self._fixed_width
        try:
            return shutil.get_terminal_size((100, 24)).columns
        except OSError:
            return 100

    def _detail_parts(self, now: float):
        p = self.phase
        if p.total is None or p.total <= 0:
            return p.step or "", "", ""
        done, total, unit = p.done, p.total, p.unit
        elapsed = max(1e-6, now - self._phase_start)
        speed_val = done / elapsed if done > 0 and elapsed > 0.2 else 0.0
        bytes_txt = f"{self._fmt_num(done)} / {self._fmt_num(total)} {unit}".strip()
        speed_txt = f"{speed_val:.1f} {unit}/s".strip() if speed_val > 0 else ""
        return bytes_txt + ("  " + speed_txt if speed_txt else ""), bytes_txt, speed_txt

    def _eta_text_for(self, now: float) -> str:
        p = self.phase
        if p.total is None or p.total <= 0:
            return "ETA --"
        stalled_for = now - self._phase_last_progress
        if stalled_for >= STALL_ETA:
            return "stalled"
        if now - self._eta_time < 1.0:
            return self._eta_text
        self._eta_time = now
        elapsed = now - self._phase_start
        if p.done <= 0 or elapsed < 0.5:
            self._eta_text = "estimating…"
            return self._eta_text
        speed = p.done / max(1e-6, elapsed - (self._phase_start - self._eta_restart) * 0)
        if speed <= 0:
            self._eta_text = "estimating…"
        else:
            rem = max(0.0, (p.total - p.done) / speed)
            if rem < 1:
                self._eta_text = "~1s left"
            elif rem >= 60:
                self._eta_text = f"~{int(round(rem / 60))}m left"
            else:
                self._eta_text = f"~{int(round(rem))}s left"
        return self._eta_text

    def _eta_short(self, now: float) -> str:
        txt = self._eta_text_for(now)
        if txt == "stalled":
            return "stalled"
        m = re.search(r"~(\d+)([sm])", txt)
        if m:
            return f"~{m.group(1)}{m.group(2)}"
        if "estimating" in txt:
            return "…"
        return "ETA --"

    # ── frame ──────────────────────────────────────────────────────────────
    def frame(self, now: float) -> list[Cell] | None:
        if self.live:
            if self.state == "running" and now - self.job_start < SHOW_DELAY:
                return None
            if self.state == "error" and now - self._end_start >= ERROR_HOLD:
                return self.receipt_frame()
            if self.state == "canceled" and now - self._end_start >= CANCEL_HOLD:
                return self.receipt_frame()
            if self.state in ("done", "committed"):
                return self.receipt_frame()
        if self.state in ("error", "canceled") and not self.live:
            return None
        return self.bar_frame(now)

    def receipt_frame(self) -> list[Cell]:
        if self.state == "finishing" and self._finish_start == 0.0:
            pass
        role = self._result_role
        verb = self._result_verb[:12].ljust(12)
        subj = _truncate_plain(self._result_subject, 14).ljust(14)
        mk_kind = "done" if role == "ok" else "error" if role == "err" else "canceled"
        glyph = self._marker(mk_kind)
        cells: list[Cell] = []
        cells.append(self._make_cell(glyph, role, bold=(role == "err")))
        cells.extend(self._plain(" "))
        cells.extend(self._plain(verb, role))
        cells.extend(self._plain(subj, "fg", bold=True))
        cells.extend(self._plain("  "))
        cells.extend(self._plain(self._result_text, "dim" if role != "err" else "err"))
        return cells

    # cell/color construction helpers -------------------------------------
    def _role_color(self, role: str):
        if self.depth == "truecolor":
            return self._rgb.get(role, self._rgb["fg"])
        return None

    def _make_cell(self, glyph: str, role: str, *, bold: bool = False, rgb=None,
                   idx256=None, ansi16=None) -> Cell:
        c = Cell(glyph, bold=bold)
        if self.depth == "truecolor":
            c.rgb = rgb if rgb is not None else self._role_color(role)
        elif self.depth == "256":
            c.idx256 = idx256 if idx256 is not None else ANSI256[self.mode][role]
        elif self.depth == "16":
            c.ansi16 = ansi16 if ansi16 is not None else ANSI16[self.mode][role]
        return c

    def _plain(self, text: str, role: str = "fg", *, bold: bool = False) -> list[Cell]:
        return [self._make_cell(ch, role, bold=bold) for ch in text]
