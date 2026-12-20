"""Shared GTK 3 glass scale. Static desktop consumers are checked by test-glass.py."""

from shell.angel_colors import DAWN, MONO, normalize_mode, resolve_mode

FONT_STACK = '"JetBrainsMono Nerd Font", "Noto Sans", "Noto Sans Symbols2", "Noto Color Emoji", sans-serif'
CAPTION, BODY, TITLE, ICON = 12, 13, 14, 16
XS, SM, MD, LG = 4, 8, 12, 16
CONTROL, WINDOW, PANEL, PILL = 8, 12, 22, 999
BAR_HEIGHT, BAR_MARGIN = 30, 6
BAR_BASE, PANEL_BASE = 0.60, 0.62
SURFACE, OVERLAY = 0.82, 0.92
TILE, HOVER, SELECTED = 0.06, 0.08, 0.12
LINE, EDGE = 0.16, 0.26
SECONDARY = 0.86
FEEDBACK_MS, REVEAL_MS = 120, 160
BLUR_SIZE, BLUR_PASSES = 8, 3
SHADOW = "0 8px 24px rgba(0,0,0,0.40)"


def tint(palette, base):
    """Layer a subtle vertical tint over the base, starting at SURFACE opacity."""
    start = (SURFACE - base) / (1 - base)
    top = palette.rgba(palette.bg, start)
    bottom = palette.rgba(palette.bg, start + 0.10)
    return f"linear-gradient(to bottom, {top}, {bottom})"


def feedback(accent):
    return f"""
button, entry, row, scale slider {{
  transition: background-color {FEEDBACK_MS}ms ease-out, border-color {FEEDBACK_MS}ms ease-out;
}}
button:focus, entry:focus, row:focus, scale:focus slider {{
  outline: 2px solid {accent};
  outline-offset: -2px;
}}
"""
