"""Wingline writer: diff only changed cells on stderr, never the last column."""
from __future__ import annotations

from wingline_base import *  # noqa: F401,F403

def _truncate_plain(text: str, width: int) -> str:
    if len(text) <= width:
        return text
    if width <= 1:
        return text[:width]
    return text[: width - 1] + "…"


class _Writer:
    """Cell diff writer on stderr; one line, never the last column."""

    def __init__(self, wl: Wingline):
        self.wl = wl
        self.prev: list[Cell | None] | None = None
        self.cursor_hidden = False
        self._last_cols = 0

    def _style_code(self, cell: Cell) -> str:
        wl = self.wl
        sgr = ""
        if wl.depth == "truecolor" and cell.rgb is not None:
            r, g, b = (int(round(c * 255)) for c in cell.rgb)
            sgr = f"38;2;{r};{g};{b}"
        elif wl.depth == "256":
            idx = cell.idx256 if cell.idx256 is not None else rgb_to_xterm256(cell.rgb or (1, 1, 1))
            sgr = f"38;5;{idx}"
        elif wl.depth == "16" and cell.ansi16 is not None:
            sgr = str(cell.ansi16)
        if cell.bold:
            sgr = (sgr + ";1") if sgr else "1"
        return sgr

    def _render_run(self, cells: list[Cell]) -> str:
        """Render a run with one SGR pair per contiguous style group."""
        parts: list[str] = []
        i = 0
        n = len(cells)
        while i < n:
            code = self._style_code(cells[i])
            j = i + 1
            while j < n and self._style_code(cells[j]) == code:
                j += 1
            text = "".join(c.glyph for c in cells[i:j])
            if code:
                parts.append(f"\x1b[{code}m{text}\x1b[0m")
            else:
                parts.append(text)
            i = j
        return "".join(parts)

    def draw(self, cells: list[Cell]):
        wl = self.wl
        cols = wl._width()
        usable = max(1, cols - 1)
        new = list(cells[:usable])
        old = self.prev or []
        if not self.cursor_hidden and wl.live:
            wl.stream.write("\x1b[?25l")
            self.cursor_hidden = True
        if new == old:
            return
        out = ["\r"]
        max_len = max(len(old), len(new))
        i = 0
        pos = 0  # current terminal column after the emitted output
        while i < max_len:
            if i < len(new) and i < len(old) and new[i].key() == old[i].key():
                i += 1
                continue
            start = i
            run = []
            while i < max_len:
                if i < len(new) and i < len(old) and new[i].key() == old[i].key():
                    break
                if i < len(new):
                    run.append(new[i])
                elif i < len(old):
                    run.append(Cell(" "))
                i += 1
            if start > pos:
                out.append(f"\x1b[{start - pos}C")
                pos = start
            out.append(self._render_run(run))
            pos += len(run)
        out.append("\x1b[0m")
        if len(new) < len(old):
            out.append("\x1b[K")
        wl.stream.write("".join(out))
        wl.stream.flush()
        self.prev = new

    def log(self, text: str):
        wl = self.wl
        line = text.rstrip("\n")
        if wl.live and self.prev is not None:
            wl.stream.write("\r\x1b[2K" + line + "\n")
            wl.stream.flush()
            self.prev = None
        else:
            wl.stream.write(line + "\n")
            wl.stream.flush()

    def receipt(self, cells: list[Cell]):
        wl = self.wl
        cols = wl._width()
        usable = max(1, cols - 1)
        cells = list(cells[:usable])
        if wl.live:
            wl.stream.write("\r\x1b[2K" + self._render_run(cells) + "\x1b[0m\n")
            wl.stream.flush()
        self.prev = None

    def restore_cursor(self):
        if self.cursor_hidden:
            self.wl.stream.write("\x1b[?25h")
            self.wl.stream.flush()
            self.cursor_hidden = False


# ── CLI helpers ─────────────────────────────────────────────────────────────
