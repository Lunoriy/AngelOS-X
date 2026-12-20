#!/usr/bin/env python3
"""Wingline – progress line renderer for AngelOS.

Architecture: job -> model (truth: phase, done, total, unit, step) -> view
(tip eases 220 ms, never ahead, never backwards) -> frame (n cells from
f(tip, state, clock)) -> writer (diff, only changed cells on stderr).

Modules: wingline_base (constants, cells), wingline_model, wingline_view,
wingline_track, wingline_bar, wingline_io, wingline_writer and wingline_cli.
One renderer for native downloads, package/OS updates, Git, installations and
long file copies. stdout stays clean; live output goes to stderr only.
"""

from __future__ import annotations

import sys

from wingline_base import *  # noqa: F401,F403
from wingline_writer import _Writer, _truncate_plain  # noqa: F401
from wingline_model import WinglineModelMixin
from wingline_view import WinglineViewMixin
from wingline_track import WinglineTrackMixin
from wingline_bar import WinglineBarMixin
from wingline_io import WinglineIOMixin


class Wingline(WinglineModelMixin, WinglineViewMixin, WinglineTrackMixin,
               WinglineBarMixin, WinglineIOMixin):
    """One job with phases, animated tip, receipts and a diff writer."""

    def __init__(self, *, stream=None, width: int | None = None, clock=time.monotonic,
                 mode: str | None = None, depth: str | None = None,
                 ascii: bool | None = None, reduced_motion: bool | None = None,
                 live: bool | None = None, fps: float | None = None):
        self.stream = stream if stream is not None else sys.stderr
        self.clock = clock
        self._fixed_width = width
        self.tty = bool(getattr(self.stream, "isatty", lambda: False)())
        if live is None:
            live = self.tty
        self.live = bool(live)
        if mode is None:
            mode = normalize_mode(os.environ.get("ANGELOS_COLOR_MODE", "color"))
        self.mode = normalize_mode(mode)
        self.depth = depth if depth is not None else (
            Style.create(tty=self.live, mode=self.mode).depth if self.live else "none")
        self.palette = palette(self.mode)
        self.unicode = (not ascii) if ascii is not None else supports_unicode(stream=self.stream)
        self.reduced_motion = (bool(os.environ.get("ANGELOS_REDUCED_MOTION"))
                               if reduced_motion is None else bool(reduced_motion))
        self.fps = fps if fps is not None else (15 if self.depth == "none" else 60)
        self._rgb = {k: hex_to_rgb(v) for k, v in self.palette.items()}

        self.state = "running"       # running | finishing | done | error | canceled | committed
        self.phase = PhaseModel("", "", started=0.0, last_progress=0.0)
        self.job_start = self.clock()
        self.job_phase_name: str | None = None
        self._measured: tuple[float, float | None, str, float] | None = None
        self._prev_phase: str | None = None
        self._prev_phase_old = ""
        self._prev_phase_start = 0.0
        self._phase_start = self.job_start
        self._phase_last_progress = self.job_start
        self._phase_done = 0.0
        self._phase_total: float | None = None
        self._eta_text = "ETA --"
        self._eta_time = -1e9
        self._eta_restart = self.clock()
        self._view_x = 0.0
        self._view_from = 0.0
        self._view_start = 0.0
        self._view_target = 0.0
        self._last_tip = 0.0
        self._last_rm_time = -1e9
        self._last_rm_x = 0.0
        self._finish_start = 0.0
        self._end_start = 0.0
        self._receipt_done = False
        self._result_marker = "✓"
        self._result_verb = "Finished"
        self._result_subject = ""
        self._result_text = ""
        self._result_role = "ok"
        self._error_msg = "failed"

        self.writer = _Writer(self)
        self._hide_cursor()

def main(argv: list[str] | None = None) -> int:
    from wingline_cli import main as _main
    return _main(argv)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except BrokenPipeError:
        sys.exit(0)
