"""AngelVD theme object: Dawn (color) and Mono (black/gray/white).

The palettes follow the AngelOS theme files in ``/usr/share/angelos/themes``.
``resolve_palette`` picks Mono or Dawn and merges colors from the active
desktop theme when that theme is colorful. The CSS builder in this module is
pure Python so it can be checked without GTK.
"""

from __future__ import annotations

import re
import importlib.util
from pathlib import Path
from dataclasses import dataclass, replace
from typing import Mapping

_HEX_RE = re.compile(r"^#?([0-9a-fA-F]{6})$")


def _load_angel_glass():
    """Load the shared glass scale from ../angel_glass.py if present."""
    candidate = Path(__file__).resolve().parent.parent / "angel_glass.py"
    if not candidate.is_file():
        return None
    try:
        spec = importlib.util.spec_from_file_location("angel_player_glass", candidate)
        if spec is None or spec.loader is None:
            return None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    except Exception:
        return None


class _GlassFallback:
    """Mirrors angel_glass.py when the player is copied without it."""

    SHELL_ALPHA, SHELL_ALPHA_END, OVERLAY_ALPHA = 0.82, 0.86, 0.92
    LINE_ALPHA, LINE_STRONG_ALPHA = 0.16, 0.26
    TILE_ALPHA, HOVER_ALPHA, SELECTED_ALPHA = 0.06, 0.08, 0.12
    ACCENT_BORDER_ALPHA = 0.70
    WINDOW, CONTROL, PANEL, PILL = 12, 8, 22, 999
    XS, SM, MD, LG = 4, 8, 12, 16
    FONT_CAPTION, FONT_BODY, FONT_TITLE, FONT_DISPLAY = 12, 13, 14, 16
    FAST_MS, BASE_MS, SLOW_MS = 120, 160, 200
    FONT_STACK = ('"JetBrainsMono Nerd Font", "Symbols Nerd Font", '
                  '"Noto Color Emoji", monospace')


GLASS = _load_angel_glass() or _GlassFallback


@dataclass(frozen=True)
class Palette:
    """One complete color set for the player surfaces and text."""

    name: str
    bg: str
    surface: str
    surface_alt: str
    accent: str
    accent2: str
    fg: str
    dim: str
    ok: str
    warn: str
    err: str
    glass_alpha: float = GLASS.SHELL_ALPHA
    radius: int = GLASS.WINDOW


# Dawn: warm color palette (coral, amber, soft violet glass on a dark base).
DAWN = Palette(
    name="dawn",
    bg="#1a1326",
    surface="#3a2a4d",
    surface_alt="#271c37",
    accent="#ff9e7a",
    accent2="#f6c177",
    fg="#fff4ec",
    dim="#b9a9c9",
    ok="#8be9a8",
    warn="#ffd479",
    err="#ff7b8a",
)

# Mono: black, gray and white only - the AngelOS preset look.
MONO = Palette(
    name="mono",
    bg="#000000",
    surface="#2a2a2a",
    surface_alt="#161616",
    accent="#f0f0f0",
    accent2="#d0d0d0",
    fg="#f0f0f0",
    dim="#9e9e9e",
    ok="#ffffff",
    warn="#c6c6c6",
    err="#ffffff",
)

# Public theme object: ``angel_colors.THEMES["mono"]`` and ``["dawn"]``.
THEMES: dict[str, Palette] = {"dawn": DAWN, "mono": MONO}
PALETTES = THEMES

ALIASES = {
    "auto": "auto",
    "dawn": "dawn",
    "color": "dawn",
    "colour": "dawn",
    "colourful": "dawn",
    "colorful": "dawn",
    "light": "dawn",
    "mono": "mono",
    "monochrome": "mono",
    "grey": "mono",
    "gray": "mono",
    "grayscale": "mono",
    "greyscale": "mono",
    "dark": "mono",
}


def hex_to_rgb(value: str) -> tuple[int, int, int]:
    """Return ``(r, g, b)`` for ``#rrggbb`` or ``rrggbb``; fall back to gray."""
    match = _HEX_RE.match((value or "").strip())
    if not match:
        return (0, 0, 0)
    digits = match.group(1)
    return (int(digits[0:2], 16), int(digits[2:4], 16), int(digits[4:6], 16))


def rgb_to_hex(red: int, green: int, blue: int) -> str:
    return "#{:02x}{:02x}{:02x}".format(
        max(0, min(255, int(round(red)))),
        max(0, min(255, int(round(green)))),
        max(0, min(255, int(round(blue)))),
    )


def rgba(value: str, alpha: float) -> str:
    """Build a CSS ``rgba(r, g, b, a)`` string from a hex color."""
    red, green, blue = hex_to_rgb(value)
    alpha = max(0.0, min(1.0, float(alpha)))
    return f"rgba({red}, {green}, {blue}, {alpha:.3f})"


def mix(first: str, second: str, amount: float) -> str:
    """Blend ``first`` towards ``second`` by ``amount`` (0..1)."""
    amount = max(0.0, min(1.0, float(amount)))
    fr, fg, fb = hex_to_rgb(first)
    sr, sg, sb = hex_to_rgb(second)
    return rgb_to_hex(
        fr + (sr - fr) * amount,
        fg + (sg - fg) * amount,
        fb + (sb - fb) * amount,
    )


def is_colorful(value: str) -> bool:
    """True when a hex color has visible hue (not black, gray or white)."""
    red, green, blue = hex_to_rgb(value)
    high = max(red, green, blue)
    low = min(red, green, blue)
    if high < 24:
        return False
    return (high - low) / high >= 0.12


def normalize_mode(mode: str | None) -> str:
    key = (mode or "auto").strip().lower()
    return ALIASES.get(key, "auto")


def from_theme_conf(values: Mapping[str, str] | None, base: Palette) -> Palette:
    """Overlay BG/ACCENT/ACCENT2/FG/DIM from an AngelOS ``theme.conf``."""
    if not values:
        return base
    bg = values.get("BG") or base.bg
    fg = values.get("FG") or base.fg
    accent = values.get("ACCENT") or base.accent
    accent2 = values.get("ACCENT2") or base.accent2
    return replace(
        base,
        bg=bg,
        surface=mix(bg, fg, 0.20),
        surface_alt=mix(bg, fg, 0.10),
        accent=accent,
        accent2=accent2,
        fg=fg,
        dim=values.get("DIM") or base.dim,
        ok=values.get("OK") or base.ok,
        warn=values.get("WARN") or base.warn,
        err=values.get("ERR") or base.err,
    )


def resolve_palette(
    mode: str | None = "auto",
    theme_values: Mapping[str, str] | None = None,
    *,
    glass_alpha: float | None = None,
    radius: int | None = None,
) -> Palette:
    """Pick the palette for ``mode`` (``auto``, ``dawn``/``color``, ``mono``).

    In ``auto`` mode a colorful desktop theme selects Dawn (with the theme
    colors merged in); the monochrome preset and missing themes select Mono.
    """
    wanted = normalize_mode(mode)
    if wanted == "auto":
        colorful = bool(
            theme_values
            and (
                is_colorful(theme_values.get("ACCENT", ""))
                or is_colorful(theme_values.get("ACCENT2", ""))
                or is_colorful(theme_values.get("BG", ""))
            )
        )
        wanted = "dawn" if colorful else "mono"

    if wanted == "dawn":
        palette = from_theme_conf(theme_values, DAWN) if theme_values and is_colorful(
            (theme_values or {}).get("ACCENT", "")
        ) else DAWN
    else:
        palette = MONO

    if glass_alpha is not None:
        palette = replace(palette, glass_alpha=max(0.35, min(0.95, float(glass_alpha))))
    if radius is not None:
        palette = replace(palette, radius=max(0, min(28, int(radius))))
    return palette


def build_css(palette: Palette) -> str:
    """Return the GTK 3 CSS for the glass window and its controls."""
    g = GLASS
    alpha = palette.glass_alpha
    radius = palette.radius
    panel_radius = g.PANEL
    fg_line = rgba(palette.fg, g.LINE_ALPHA)
    hover = rgba(palette.fg, g.HOVER_ALPHA)
    selected = rgba(palette.accent, g.SELECTED_ALPHA)
    track = rgba(palette.fg, g.LINE_ALPHA)
    window_bg = rgba(palette.bg, alpha)
    panel_bg = rgba(palette.surface, min(g.SHELL_ALPHA_END, alpha + 0.02))
    top_bg = rgba(palette.surface_alt, alpha)
    overlay_bg = rgba(palette.surface_alt, g.OVERLAY_ALPHA)
    return f"""
/* AngelVD glass window ({palette.name}) - generated by angel_colors.build_css */
window.angelvd {{
  background-color: {window_bg};
  border-radius: {radius}px;
  border: 1px solid {fg_line};
}}
window.angelvd.fullscreen {{
  background-color: #000000;
  border-radius: 0px;
  border: none;
}}
window.angelvd .video-surface {{
  background-color: #000000;
}}
window.angelvd .glass-panel {{
  background-color: {panel_bg};
  border-radius: {panel_radius}px;
  border: 1px solid {fg_line};
  padding: {g.SM}px {g.MD}px;
}}
window.angelvd .top-bar {{
  background-color: {top_bg};
  padding: {g.SM}px {g.MD}px;
}}
window.angelvd .playlist-panel {{
  background-color: {panel_bg};
  border-radius: {panel_radius}px;
  border: 1px solid {fg_line};
  padding: {g.SM}px;
}}
window.angelvd label {{
  color: {palette.fg};
  font-family: {g.FONT_STACK};
  font-size: {g.FONT_BODY}px;
  text-shadow: none;
}}
window.angelvd label.dim {{
  color: {palette.dim};
}}
window.angelvd label.accent {{
  color: {palette.accent};
}}
window.angelvd label.toast {{
  background-color: {overlay_bg};
  border-radius: {g.WINDOW}px;
  border: 1px solid {rgba(palette.err, 0.45)};
  padding: {g.SM}px {g.LG}px;
  font-size: {g.FONT_CAPTION}px;
}}
window.angelvd button {{
  background-image: none;
  background-color: transparent;
  color: {palette.fg};
  border: none;
  border-radius: {g.CONTROL}px;
  box-shadow: none;
  text-shadow: none;
  padding: {g.XS}px {g.SM}px;
  min-height: 0;
  min-width: 0;
  font-family: {g.FONT_STACK};
}}
window.angelvd button:hover {{
  background-color: {hover};
  color: {palette.accent};
}}
window.angelvd button:active {{
  background-color: {selected};
}}
window.angelvd button.primary {{
  color: {palette.accent};
  font-size: {g.FONT_TITLE}px;
}}
window.angelvd scale {{
  padding: 0;
  margin: 0;
}}
window.angelvd scale trough {{
  background-color: {track};
  min-height: {g.XS}px;
  border-radius: {g.XS}px;
  border: none;
}}
window.angelvd scale highlight {{
  background-color: {palette.accent};
  border-radius: {g.XS}px;
}}
window.angelvd scale slider {{
  background-color: {palette.fg};
  border: 1px solid {rgba(palette.accent, g.ACCENT_BORDER_ALPHA)};
  min-width: {g.MD}px;
  min-height: {g.MD}px;
  border-radius: {g.CONTROL}px;
  margin: -5px;
  box-shadow: none;
}}
window.angelvd list {{
  background-color: transparent;
  color: {palette.fg};
}}
window.angelvd list row {{
  background-color: transparent;
  border-radius: {g.CONTROL}px;
  padding: {g.XS}px {g.SM}px;
}}
window.angelvd list row:selected,
window.angelvd list row:hover {{
  background-color: {selected};
}}
window.angelvd scrolledwindow {{
  border: none;
}}
window.angelvd scrollbar {{
  background-color: transparent;
  border: none;
}}
window.angelvd popover {{
  background-color: {overlay_bg};
  border: 1px solid {fg_line};
  border-radius: {g.WINDOW}px;
  padding: {g.SM}px;
}}
window.angelvd popover button {{
  border-radius: {g.CONTROL}px;
  padding: {g.XS}px {g.MD}px;
}}
window.angelvd entry {{
  background-color: {overlay_bg};
  color: {palette.fg};
  border: 1px solid {fg_line};
  border-radius: {g.CONTROL}px;
  padding: {g.XS}px {g.SM}px;
}}
window.angelvd separator {{
  background-color: {fg_line};
  min-height: 1px;
  margin: {g.XS}px 0;
}}
"""
