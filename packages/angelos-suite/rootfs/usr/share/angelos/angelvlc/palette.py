"""AngelOS VLC palette: Mono (the AngelOS signature) and Dawn (color).

The CSS builder is pure Python so it can be checked without GTK. The default
palette is Mono (black, gray and white). ``--palette auto`` follows the
AngelOS color mode (COLOR_MODE in settings.conf / terminal.conf or
ANGELOS_COLOR_MODE in the environment).
"""

from __future__ import annotations

import os
import importlib.util
import re
from dataclasses import dataclass, replace
from pathlib import Path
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


# Mono: black, gray and white only - the AngelOS signature look.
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

# Dawn: the colorful AngelOS preset palette.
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

THEMES: dict[str, Palette] = {"dawn": DAWN, "mono": MONO}
PALETTES = THEMES

ALIASES = {
    "auto": "auto",
    "dawn": "dawn",
    "color": "dawn",
    "colour": "dawn",
    "colorful": "dawn",
    "colourful": "dawn",
    "light": "dawn",
    "mono": "mono",
    "monochrome": "mono",
    "gray": "mono",
    "grey": "mono",
    "grayscale": "mono",
    "greyscale": "mono",
    "dark": "mono",
}


def hex_to_rgb(value: str) -> tuple[int, int, int]:
    """Return ``(r, g, b)`` for ``#rrggbb`` or ``rrggbb``; fall back to black."""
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


def normalize_mode(mode: str | None) -> str:
    key = (mode or "mono").strip().lower()
    return ALIASES.get(key, "mono")


def _read_kv(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError):
        return values
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip().upper()] = value.strip().strip('"').strip("'")
    return values


def angelos_color_mode(env: Mapping[str, str] | None = None) -> str:
    """Resolve the AngelOS color mode like hypr/conf/theme.lua does.

    Unknown values count as ``mono``; a missing value defaults to ``color``
    (Dawn), matching the rest of the desktop session.
    """
    source = os.environ if env is None else env
    raw = source.get("ANGELOS_COLOR_MODE", "")
    if not raw:
        home = source.get("HOME") or str(Path.home())
        config_home = source.get("XDG_CONFIG_HOME") or f"{home}/.config"
        raw = _read_kv(Path(config_home) / "angelos" / "settings.conf").get("COLOR_MODE", "")
    if not raw:
        system_conf = source.get("ANGEL_THEME_SYSTEM_CONF") or "/etc/angelos/terminal.conf"
        raw = _read_kv(Path(system_conf)).get("COLOR_MODE", "")
    value = raw.strip().lower()
    if not value:
        return "color"
    if value in ("color", "colour", "dawn"):
        return "color"
    return "mono"


def resolve_palette(
    mode: str | None = "mono",
    *,
    env: Mapping[str, str] | None = None,
    glass_alpha: float | None = None,
    radius: int | None = None,
) -> Palette:
    """Pick the palette for ``mode`` (default ``mono``, ``auto``, ``dawn``, ``mono``)."""
    wanted = normalize_mode(mode)
    if wanted == "auto":
        wanted = "dawn" if angelos_color_mode(env) == "color" else "mono"
    palette = DAWN if wanted == "dawn" else MONO
    if glass_alpha is not None:
        palette = replace(palette, glass_alpha=max(0.35, min(0.95, float(glass_alpha))))
    if radius is not None:
        palette = replace(palette, radius=max(0, min(28, int(radius))))
    return palette


def build_css(palette: Palette) -> str:
    """Return the GTK 3 CSS for the AngelOS VLC glass window and controls."""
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
/* AngelOS VLC glass window ({palette.name}) - generated by palette.build_css */
window.angelvlc {{
  background-color: {window_bg};
  border-radius: {radius}px;
  border: 1px solid {fg_line};
}}
window.angelvlc .glass-panel {{
  background-color: {panel_bg};
  border-radius: {panel_radius}px;
  border: 1px solid {fg_line};
  padding: {g.SM}px {g.MD}px;
}}
window.angelvlc .top-bar {{
  background-color: {top_bg};
  padding: {g.SM}px {g.MD}px;
}}
window.angelvlc .control-bar {{
  padding: {g.SM}px {g.MD}px;
}}
window.angelvlc .now-playing {{
  background-color: {panel_bg};
  border-radius: {panel_radius}px;
  border: 1px solid {fg_line};
  padding: {g.LG}px;
}}
window.angelvlc .playlist-panel {{
  background-color: {panel_bg};
  border-radius: {panel_radius}px;
  border: 1px solid {fg_line};
  padding: {g.SM}px;
}}
window.angelvlc label {{
  color: {palette.fg};
  font-family: {g.FONT_STACK};
  font-size: {g.FONT_BODY}px;
  text-shadow: none;
}}
window.angelvlc label.dim {{
  color: {palette.dim};
}}
window.angelvlc label.accent {{
  color: {palette.accent};
}}
window.angelvlc label.brand {{
  color: {palette.accent};
  font-weight: bold;
  font-size: {g.FONT_CAPTION}px;
  letter-spacing: 1px;
}}
window.angelvlc label.now-glyph {{
  color: {palette.accent};
  font-size: {g.FONT_DISPLAY}px;
}}
window.angelvlc label.now-title {{
  font-size: {g.FONT_DISPLAY}px;
  font-weight: bold;
}}
window.angelvlc label.now-state {{
  color: {palette.accent2};
}}
window.angelvlc label.toast {{
  background-color: {overlay_bg};
  border-radius: {g.WINDOW}px;
  border: 1px solid {rgba(palette.err, 0.45)};
  padding: {g.SM}px {g.LG}px;
  font-size: {g.FONT_CAPTION}px;
}}
window.angelvlc button {{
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
window.angelvlc button:hover {{
  background-color: {hover};
  color: {palette.accent};
}}
window.angelvlc button:active {{
  background-color: {selected};
}}
window.angelvlc button.primary {{
  color: {palette.accent};
  font-size: {g.FONT_TITLE}px;
}}
window.angelvlc button.active {{
  background-color: {selected};
  color: {palette.accent};
}}
window.angelvlc scale {{
  padding: 0;
  margin: 0;
}}
window.angelvlc scale trough {{
  background-color: {track};
  min-height: {g.XS}px;
  border-radius: {g.XS}px;
  border: none;
}}
window.angelvlc scale highlight {{
  background-color: {palette.accent};
  border-radius: {g.XS}px;
}}
window.angelvlc scale slider {{
  background-color: {palette.fg};
  border: 1px solid {rgba(palette.accent, g.ACCENT_BORDER_ALPHA)};
  min-width: {g.MD}px;
  min-height: {g.MD}px;
  border-radius: {g.CONTROL}px;
  margin: -5px;
  box-shadow: none;
}}
window.angelvlc list {{
  background-color: transparent;
  color: {palette.fg};
}}
window.angelvlc list row {{
  background-color: transparent;
  border-radius: {g.CONTROL}px;
  padding: {g.XS}px {g.SM}px;
}}
window.angelvlc list row:selected,
window.angelvlc list row:hover {{
  background-color: {selected};
}}
window.angelvlc scrolledwindow {{
  border: none;
}}
window.angelvlc scrollbar {{
  background-color: transparent;
  border: none;
}}
window.angelvlc entry {{
  background-color: {overlay_bg};
  color: {palette.fg};
  border: 1px solid {fg_line};
  border-radius: {g.CONTROL}px;
  padding: {g.XS}px {g.SM}px;
}}
"""
