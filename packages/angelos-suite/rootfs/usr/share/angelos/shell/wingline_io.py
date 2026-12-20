"""Wingline I/O mixin: live refresh loop hooks, receipts and line breaks."""
from __future__ import annotations

from wingline_base import *  # noqa: F401,F403

class WinglineIOMixin:
    def receipt_is_due(self, now: float) -> bool:
        if not self.live:
            return True
        if self.state == "finishing":
            return now - self._finish_start >= (0.0 if self.reduced_motion else FINISH_TOTAL)
        if self.state == "error":
            return now - self._end_start >= ERROR_HOLD
        if self.state == "canceled":
            return now - self._end_start >= CANCEL_HOLD
        return self.state in ("done", "committed")

    # ── writer integration ─────────────────────────────────────────────────
    def _hide_cursor(self):
        if self.live and not self.reduced_motion:
            self.stream.write("\x1b[?25l")
            self.stream.flush()

    def refresh(self):
        if not self.live:
            return
        now = self.clock()
        if self.receipt_is_due(now):
            if self.state == "finishing" and not self.reduced_motion:
                self.state = "done"
            self.commit_receipt()
            return
        cells = self.frame(now)
        if cells is not None:
            self.writer.draw(cells)

    def commit_receipt(self):
        if self._receipt_done:
            return
        self._receipt_done = True
        if self.live:
            self.writer.receipt(self.receipt_frame())
        elif self.state not in ("committed",):
            self.state = "committed"
            self.stream.write(self._receipt_plain() + "\n")
            self.stream.flush()
        self.state = "committed"

    def log(self, text: str):
        if not self.live:
            self.stream.write(text.rstrip("\n") + "\n")
            self.stream.flush()
            return
        self.writer.log(text)

    def close(self):
        self.writer.restore_cursor()

    def finish_line(self):
        """Flush final receipt (call after the animation loop ends)."""
        if not self._receipt_done:
            self.commit_receipt()
        self.writer.restore_cursor()
