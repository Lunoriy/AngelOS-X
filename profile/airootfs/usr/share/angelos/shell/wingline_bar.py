"""Wingline bar mixin: layout slots, responsive degradation and animations."""
from __future__ import annotations

from wingline_base import *  # noqa: F401,F403
from wingline_writer import _truncate_plain

class WinglineBarMixin:
    def bar_frame(self, now: float) -> list[Cell]:
        p = self.phase
        width = self._width()
        usable = max(1, width - 1)  # never write the last column
        g = self._glyphs()
        unknown = p.total is None or p.total <= 0
        stunned = now - self._phase_last_progress >= STALL_AFTER
        stalled = stunned
        role_state = "running"
        if self.state == "error":
            role_state = "error"
        elif self.state == "canceled":
            role_state = "canceled"

        # Build the flexible slots and degrade on narrow terminals.
        marker_kind = "running"
        if self.state == "error":
            marker_kind = "error"
        elif self.state == "canceled":
            marker_kind = "canceled"
        marker = self._marker(marker_kind)

        phase_name = p.name
        # Phase transition: sweep + reel + phase word crossfade.
        trans_t = now - self._prev_phase_start if self._prev_phase else 99.0
        if self._prev_phase and trans_t < PHASE_TOTAL and self.state == "running":
            if trans_t < PHASE_SWEEP:
                pass
            elif trans_t < PHASE_SWEEP + PHASE_REEL:
                pass
            elif trans_t < PHASE_TOTAL:
                pass

        pct_txt = "--%" if unknown else f"{int(max(0.0, min(1.0, p.done / p.total)) * 100)}%"
        eta_txt = self._eta_text_for(now)
        eta_short = self._eta_short(now)
        detail_full, detail_bytes, _speed = self._detail_parts(now)
        if unknown:
            detail_full = p.step or ""
            detail_bytes = ""
        subject_full = p.subject or phase_name

        def build(subj_w, track_w, phase_w, eta_w, detail_txt, show_phase, show_subj, show_track):
            cells: list[Cell] = []
            cells.append(self._make_cell(marker, "halo" if role_state == "running" else role_state,
                                         bold=(role_state == "running")))
            cells.extend(self._plain(" "))
            if show_phase:
                pname = phase_name[:phase_w].ljust(phase_w)
                if pname:
                    cells.extend(self._plain(pname, "dim"))
            if show_subj and subj_w > 0:
                s = middle_truncate(subject_full, subj_w).ljust(subj_w)
                cells.extend(self._plain(s, "fg", bold=True))
                cells.extend(self._plain("  "))
            if show_track and track_w > 0:
                x = self._tip_cells(now, track_w)
                lens_phase = ((now - self._phase_start) / LENS_PERIOD) if unknown else 0.0
                if self.reduced_motion and unknown:
                    lens_phase = 0.0
                tcells = self._track_cells(now, track_w, x, unknown=unknown,
                                           lens_phase=lens_phase, stalled=stalled,
                                           state_role=role_state)
                # Phase transition sweep/reel over the track.
                if self._prev_phase and trans_t < PHASE_TOTAL and self.state == "running" and not unknown:
                    if trans_t < PHASE_SWEEP:
                        k = int(ease_out(trans_t / PHASE_SWEEP) * (track_w - 1))
                        for j in range(max(0, k - 2), min(track_w, k + 1)):
                            tcells[j] = self._make_cell(tcells[j].glyph, "halo", bold=True)
                    elif trans_t < PHASE_SWEEP + PHASE_REEL:
                        frac = (trans_t - PHASE_SWEEP) / PHASE_REEL
                        keep = int(track_w * (1 - frac))
                        for j in range(keep, track_w):
                            tcells[j] = self._make_cell(g["track"], "track")
                cells.extend(tcells)
                cells.extend(self._plain("  "))
            cells.extend(self._plain(f"{pct_txt:>4}" if (show_phase or show_subj or show_track) else pct_txt,
                                     "fg", bold=True))
            if show_phase or show_subj or show_track:
                cells.extend(self._plain("  "))
            if eta_w > 0:
                cells.extend(self._plain(eta_txt[:eta_w].ljust(eta_w),
                                         "warn" if (eta_txt == "stalled") else "dim"))
            if detail_txt:
                cells.extend(self._plain("  " + detail_txt, "dim"))
            return cells

        # Try full layout then degrade in the specified order.
        subj_w, track_w, phase_w, eta_w, detail = 14, 24, 12, 12, detail_full
        # Subject grows to 28 on wide terminals.
        widest = 2 + phase_w + 28 + 2 + track_w + 2 + 4 + 2 + eta_w + 2 + len(detail)
        if widest <= usable:
            subj_w = 28
        steps = []
        # 1) drop speed, then bytes
        steps.append((subj_w, track_w, phase_w, eta_w, detail_bytes))
        steps.append((subj_w, track_w, phase_w, eta_w, ""))
        # 2) drop phase word
        steps.append((subj_w, track_w, 0, eta_w, ""))
        # 3) subject 12 then 8
        steps.append((12, track_w, 0, eta_w, ""))
        steps.append((8, track_w, 0, eta_w, ""))
        # 4) track 16 -> 10 -> 6
        steps.append((8, 16, 0, eta_w, ""))
        steps.append((8, 10, 0, eta_w, ""))
        steps.append((8, 6, 0, eta_w, ""))
        # 5) ETA short, then subject gone
        steps.append((8, 6, 0, len(eta_short), ""))
        steps.append((0, 6, 0, len(eta_short), ""))
        # 6) track gone under 20 cols; percent and ETA never gone
        steps.append((0, 0, 0, len(eta_short), ""))

        chosen = None
        def needed(sw, tw, pw, ew, det):
            n = 2 + pw + sw + (2 if sw else 0) + tw + (2 if tw else 0) + 4 + 2 + ew
            if det:
                n += 2 + len(det)
            if sw and not tw:
                n -= 0
            if not tw:
                n -= 2 if (pw or sw) else 2
                # final narrow layout uses no percent padding
                n = 2 + len(pct_txt) + 2 + ew
            if pw and not sw and not tw:
                n = 2 + pw + 2 + 4 + 2 + ew
            return n

        full = (subj_w, track_w, phase_w, eta_w, detail_full)
        if needed(*full) <= usable:
            chosen = full
        else:
            for st in steps:
                if needed(*st) <= usable:
                    chosen = st
                    break
        if chosen is None:
            chosen = steps[-1]

        # Narrow final layout: "● 65%  ~6s" (marker, percent, short ETA).
        if chosen[1] == 0:
            cells: list[Cell] = []
            cells.append(self._make_cell(marker, "halo" if role_state == "running" else role_state,
                                         bold=(role_state == "running")))
            gap = "  " if (2 + len(pct_txt) + 2 + len(eta_short)) <= usable else " "
            cells.extend(self._plain(" " + pct_txt + gap, "fg", bold=True))
            cells.extend(self._plain(eta_short, "warn" if eta_txt == "stalled" else "dim"))
            return cells[:usable]

        sw, tw, pw, ew, det = chosen
        cells = build(sw, tw, pw, ew, det, bool(pw), bool(sw), bool(tw))

        # Entrance: 160 ms ease-out after 300 ms runtime (prefix reveal).
        if self.live and not self.reduced_motion and self.state == "running":
            age = now - self.job_start
            if SHOW_DELAY <= age < SHOW_DELAY + ENTRANCE:
                frac = ease_out((age - SHOW_DELAY) / ENTRANCE)
                keep = max(1, int(math.ceil(len(cells) * frac)))
                cells = cells[:keep]

        # Narrow final layout uses short ETA; standard layout uses 12-wide.

        # Finish sequence: flash 80 ms, sweep 200 ms, reel-in 240 ms.
        if self.state == "finishing" and self.live and not self.reduced_motion:
            t = now - self._finish_start
            if t < FINISH_FLASH:
                for c in cells:
                    if c.glyph == marker:
                        c.bold = True
            elif t < FINISH_FLASH + FINISH_SWEEP:
                # light sweep across the line
                pass
            elif t < FINISH_TOTAL:
                frac = min(1.0, (t - FINISH_FLASH - FINISH_SWEEP) / FINISH_REEL)
                keep = max(0, int(len(cells) * (1 - frac)))
                cells = cells[:keep]
            # Clip to usable width.
        return cells[:usable]
