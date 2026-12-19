"""Wingline track mixin: glyph cells (━ ─ ╸), lens and color mixing per depth."""
from __future__ import annotations

from wingline_base import *  # noqa: F401,F403

class WinglineTrackMixin:
    def _track_cells(self, now: float, width: int, x: float, *, unknown: bool,
                     lens_phase: float, stalled: bool, state_role: str = "running") -> list[Cell]:
        g = self._glyphs()
        cells: list[Cell] = []
        if self.depth == "truecolor":
            c_track = self._rgb["track"]
            c_sky = self._rgb["sky"]
            c_halo = self._rgb["halo"]
        # Lens for unknown total: 7 cells gliding, 1.4 s per pass.
        if unknown:
            lens_w = min(7, width)
            if self.reduced_motion:
                cells = [self._make_cell(g["track"], "track") for _ in range(width)]
                return cells
            span = max(1, width - lens_w)
            pos = (lens_phase % 1.0) * span
            pat = g["lens_l"] + g["bar"] * (lens_w - 2) + g["lens_r"] if lens_w >= 2 else g["lens_r"]
            for i in range(width):
                if pos <= i < pos + lens_w:
                    k = int(i - pos)
                    is_tip = k == lens_w - 1
                    if self.depth == "truecolor":
                        rgb = c_halo if is_tip else c_sky
                        cells.append(self._make_cell(pat[k], "sky", rgb=rgb, bold=is_tip))
                    elif self.depth == "256":
                        cells.append(self._make_cell(pat[k], "halo" if is_tip else "sky", bold=is_tip))
                    elif self.depth == "16":
                        cells.append(self._make_cell(pat[k], "sky", bold=is_tip, ansi16=97 if is_tip else ANSI16[self.mode]["sky"]))
                    else:
                        cells.append(self._make_cell(pat[k], "fg", bold=is_tip))
                else:
                    cells.append(self._make_cell(g["track"], "track"))
            return cells

        # Stall/shimmer.
        shimmer_pos = None
        if not stalled and not self.reduced_motion and width >= 3:
            t = (now % SHIMMER_PERIOD) / SHIMMER_PERIOD
            if t < 0.5:
                shimmer_pos = ease_in_out(t * 2) * (width - 1)

        for i in range(width):
            cover = max(0.0, min(1.0, x - i))
            if state_role == "error":
                glyph = g["bar"] if cover >= 0.75 else g["half"] if cover >= 0.25 else g["track"]
                cells.append(self._make_cell(glyph, "err", bold=False))
                continue
            if state_role == "canceled":
                glyph = g["bar"] if cover >= 0.75 else g["half"] if cover >= 0.25 else g["track"]
                cells.append(self._make_cell(glyph, "dim"))
                continue
            glyph = g["bar"] if cover >= 0.75 else g["half"] if cover >= 0.25 else g["track"]
            if self.depth == "truecolor":
                color = mix_linear(c_track, c_sky, cover)
                d = max(0.0, x - i - 0.5)
                if d < 6:
                    color = mix_linear(color, c_halo, cover * (1 - d / 6.0) ** 2)
                if 0 < i - x <= 0.5:
                    color = mix_linear(color, c_halo, 0.25)
                elif 0 < i - x <= 1.5:
                    color = mix_linear(color, c_halo, 0.10)
                if shimmer_pos is not None:
                    dist = abs(i - shimmer_pos)
                    if dist < 3:
                        color = mix_linear(color, c_halo, 0.12 * (1 - dist / 3.0))
                cells.append(self._make_cell(glyph, "sky", rgb=color))
            elif self.depth == "256":
                idx = ANSI256[self.mode]["track"]
                if cover > 0:
                    idx = ANSI256[self.mode]["sky"]
                    # 3-step tail on the last filled cells, glow only first track cell.
                    if cover >= 0.75:
                        if abs((i + 1) - x) < 0.75:
                            idx = ANSI256[self.mode]["halo"]
                        elif abs((i + 1) - x) < 1.6:
                            idx = rgb_to_xterm256(mix_linear(c_sky, c_halo, 0.5))
                    else:
                        idx = ANSI256[self.mode]["halo"]
                elif 0 < i - x <= 0.5:
                    idx = rgb_to_xterm256(mix_linear(c_sky, c_halo, 0.25))
                cells.append(self._make_cell(glyph, "sky", idx256=idx))
            elif self.depth == "16":
                if cover >= 0.25 and abs((i + 1) - x) < 0.75:
                    cells.append(self._make_cell(glyph, "sky", bold=True,
                                                 ansi16=ANSI16[self.mode]["fg"]))  # tip bright white
                elif cover > 0:
                    cells.append(self._make_cell(glyph, "sky"))
                else:
                    cells.append(self._make_cell(glyph, "track"))
            else:
                tip_here = 0.25 <= cover < 0.999 or (cover >= 0.999 and i == int(math.floor(x)))
                cells.append(self._make_cell(glyph, "fg", bold=tip_here and cover > 0))
        return cells
