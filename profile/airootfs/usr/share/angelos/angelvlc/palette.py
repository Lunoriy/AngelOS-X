"""AngelOS VLC palette: Mono (the AngelOS signature) and Dawn (color).

The CSS builder is pure Python so it can be checked without GTK. The default
palette is Mono (black, gray and white). ``--palette auto`` follows the
AngelOS color mode (COLOR_MODE in settings.conf / terminal.conf or
ANGELOS_COLOR_MODE in the environment).
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, replace
from pathlib import Path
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
/* AngelOS VLC glass window ({palette.name}) - generated by palette.build_css */
window.angelvlc {{
  background-color: {window_bg};
  border-radius: {radius}px;
  border: 1px solid {fg_line};
}}
window.angelvlc .glass-panel {{
  background-color: {panel_bg};
  border-radius: {inner}px;
  border: 1px solid {fg_line};
  padding: 8px 14px;
}}
window.angelvlc .top-bar {{
  background-color: {top_bg};
  padding: 6px 12px;
}}
window.angelvlc .control-bar {{
  padding: 8px 14px;
}}
window.angelvlc .now-playing {{
  background-color: {panel_bg};
  border-radius: {radius}px;
  border: 1px solid {fg_line};
  padding: 24px 32px;
}}
window.angelvlc .playlist-panel {{
  background-color: {panel_bg};
  border-radius: {inner}px;
  border: 1px solid {fg_line};
  padding: 8px;
}}
window.angelvlc label {{
  color: {palette.fg};
  font-family: "JetBrainsMono Nerd Font", "Symbols Nerd Font", "Noto Color Emoji", monospace;
  font-size: 10.5pt;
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
  letter-spacing: 1px;
}}
window.angelvlc label.now-glyph {{
  color: {palette.accent};
  font-size: 34pt;
}}
window.angelvlc label.now-title {{
  font-size: 16pt;
  font-weight: bold;
}}
window.angelvlc label.now-state {{
  color: {palette.accent2};
}}
window.angelvlc label.toast {{
  background-color: {rgba(palette.surface_alt, 0.92)};
  border-radius: {inner}px;
  border: 1px solid {rgba(palette.err, 0.45)};
  padding: 8px 16px;
}}
window.angelvlc button {{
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
window.angelvlc button:hover {{
  background-color: {hover};
  color: {palette.accent};
}}
window.angelvlc button:active {{
  background-color: {rgba(palette.accent, 0.22)};
}}
window.angelvlc button.primary {{
  color: {palette.accent};
  font-size: 12pt;
}}
window.angelvlc button.active {{
  background-color: {rgba(palette.accent, 0.18)};
  color: {palette.accent};
}}
window.angelvlc scale {{
  padding: 0;
  margin: 0;
}}
window.angelvlc scale trough {{
  background-color: {track};
  min-height: 4px;
  border-radius: 2px;
  border: none;
}}
window.angelvlc scale highlight {{
  background-color: {palette.accent};
  border-radius: 2px;
}}
window.angelvlc scale slider {{
  background-color: {palette.fg};
  border: 1px solid {rgba(palette.accent, 0.85)};
  min-width: 12px;
  min-height: 12px;
  border-radius: 7px;
  margin: -5px;
  box-shadow: none;
}}
window.angelvlc list {{
  background-color: transparent;
  color: {palette.fg};
}}
window.angelvlc list row {{
  background-color: transparent;
  border-radius: 8px;
  padding: 4px 8px;
}}
window.angelvlc list row:selected,
window.angelvlc list row:hover {{
  background-color: {rgba(palette.accent, 0.18)};
}}
window.angelvlc scrolledwindow {{
  border: none;
}}
window.angelvlc scrollbar {{
  background-color: transparent;
  border: none;
}}
window.angelvlc entry {{
  background-color: {rgba(palette.surface_alt, 0.9)};
  color: {palette.fg};
  border: 1px solid {fg_line};
  border-radius: 8px;
  padding: 6px 10px;
}}
"""
