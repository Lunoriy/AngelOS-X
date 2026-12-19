"""AngelVD theme object: Dawn (color) and Mono (black/gray/white).

The palettes follow the AngelOS theme files in ``/usr/share/angelos/themes``.
``resolve_palette`` picks Mono or Dawn and merges colors from the active
desktop theme when that theme is colorful. The CSS builder in this module is
pure Python so it can be checked without GTK.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from typing import Mapping

_HEX_RE = re.compile(r"^#?([0-9a-fA-F]{6})$")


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
    glass_alpha: float = 0.72
    radius: int = 16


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
    alpha = palette.glass_alpha
    radius = palette.radius
    inner = max(4, radius - 4)
    fg_line = rgba(palette.fg, 0.16)
    hover = rgba(palette.fg, 0.12)
    track = rgba(palette.fg, 0.18)
    window_bg = rgba(palette.bg, min(0.94, 0.55 + alpha * 0.35))
    panel_bg = rgba(palette.surface, alpha)
    top_bg = rgba(palette.surface_alt, max(0.35, alpha - 0.12))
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
  border-radius: {inner}px;
  border: 1px solid {fg_line};
  padding: 8px 14px;
}}
window.angelvd .top-bar {{
  background-color: {top_bg};
  padding: 6px 12px;
}}
window.angelvd .playlist-panel {{
  background-color: {panel_bg};
  border-radius: {inner}px;
  border: 1px solid {fg_line};
  padding: 8px;
}}
window.angelvd label {{
  color: {palette.fg};
  font-family: "JetBrainsMono Nerd Font", "Symbols Nerd Font", "Noto Color Emoji", monospace;
  font-size: 10.5pt;
  text-shadow: none;
}}
window.angelvd label.dim {{
  color: {palette.dim};
}}
window.angelvd label.accent {{
  color: {palette.accent};
}}
window.angelvd label.toast {{
  background-color: {rgba(palette.surface_alt, 0.92)};
  border-radius: {inner}px;
  border: 1px solid {rgba(palette.err, 0.45)};
  padding: 8px 16px;
}}
window.angelvd button {{
  background-image: none;
  background-color: transparent;
  color: {palette.fg};
  border: none;
  border-radius: 999px;
  box-shadow: none;
  text-shadow: none;
  padding: 4px 10px;
  min-height: 0;
  min-width: 0;
  font-family: "JetBrainsMono Nerd Font", "Symbols Nerd Font", "Noto Color Emoji", monospace;
}}
window.angelvd button:hover {{
  background-color: {hover};
  color: {palette.accent};
}}
window.angelvd button:active {{
  background-color: {rgba(palette.accent, 0.22)};
}}
window.angelvd button.primary {{
  color: {palette.accent};
  font-size: 12pt;
}}
window.angelvd scale {{
  padding: 0;
  margin: 0;
}}
window.angelvd scale trough {{
  background-color: {track};
  min-height: 4px;
  border-radius: 2px;
  border: none;
}}
window.angelvd scale highlight {{
  background-color: {palette.accent};
  border-radius: 2px;
}}
window.angelvd scale slider {{
  background-color: {palette.fg};
  border: 1px solid {rgba(palette.accent, 0.85)};
  min-width: 12px;
  min-height: 12px;
  border-radius: 7px;
  margin: -5px;
  box-shadow: none;
}}
window.angelvd list {{
  background-color: transparent;
  color: {palette.fg};
}}
window.angelvd list row {{
  background-color: transparent;
  border-radius: 8px;
  padding: 4px 8px;
}}
window.angelvd list row:selected,
window.angelvd list row:hover {{
  background-color: {rgba(palette.accent, 0.18)};
}}
window.angelvd scrolledwindow {{
  border: none;
}}
window.angelvd scrollbar {{
  background-color: transparent;
  border: none;
}}
window.angelvd popover {{
  background-color: {rgba(palette.surface_alt, 0.96)};
  border: 1px solid {fg_line};
  border-radius: {inner}px;
  padding: 6px;
}}
window.angelvd popover button {{
  border-radius: 8px;
  padding: 6px 12px;
}}
window.angelvd entry {{
  background-color: {rgba(palette.surface_alt, 0.9)};
  color: {palette.fg};
  border: 1px solid {fg_line};
  border-radius: 8px;
  padding: 6px 10px;
}}
window.angelvd separator {{
  background-color: {fg_line};
  min-height: 1px;
  margin: 4px 0;
}}
"""
