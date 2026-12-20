"""Shared player palettes and GTK 3 controls. No display required."""

import re
from dataclasses import dataclass

import angel_glass as g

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
    glass_alpha: float = g.SURFACE
    radius: int = g.WINDOW


def _palette(name, roles):
    return Palette(
        name=name, bg=roles["bg"], surface=roles["track"], surface_alt=roles["bg"],
        accent=roles["sky"], accent2=roles["halo"], fg=roles["fg"], dim=roles["dim"],
        ok=roles["ok"], warn=roles["warn"], err=roles["err"],
    )


DAWN = _palette("dawn", g.DAWN)
MONO = _palette("mono", g.MONO)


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


def player_css(palette: Palette, name: str) -> str:
    """Return the GTK 3 CSS for the glass window and its controls."""
    alpha = palette.glass_alpha
    radius = palette.radius
    inner = max(0, radius - g.XS)
    fg_line = rgba(palette.fg, g.LINE)
    hover = rgba(palette.fg, g.HOVER)
    track = rgba(palette.fg, g.EDGE)
    # The controller has nested panes. AngelVD places controls directly on video.
    window_bg = rgba(palette.bg, alpha)
    panel_bg = rgba(palette.bg, alpha) if name == "angelvd" else rgba(palette.fg, g.TILE)
    return f"""
window.{name} {{
  background-image: none;
  background-color: {window_bg};
  border-radius: {radius}px;
  border: 1px solid {fg_line};
}}
window.angelvd.fullscreen {{
  background-color: {g.MONO["bg"]};
  border-radius: 0px;
  border: none;
}}
window.angelvd .video-surface {{
  background-color: {g.MONO["bg"]};
}}
window.{name} .glass-panel {{
  background-color: {panel_bg};
  border-radius: {inner}px;
  border: 1px solid {fg_line};
  padding: {g.SM}px {g.MD}px;
}}
window.{name} .top-bar {{
  padding: {g.XS}px {g.MD}px;
}}
window.{name} .now-playing {{
  padding: 24px 32px;
}}
window.{name} .playlist-panel {{
  background-color: {panel_bg};
  border-radius: {inner}px;
  border: 1px solid {fg_line};
  padding: 8px;
}}
window.{name} label {{
  color: {palette.fg};
  font-family: {g.FONT_STACK};
  font-size: {g.BODY}px;
  text-shadow: none;
}}
window.{name} label.dim {{
  color: {rgba(palette.fg, g.SECONDARY)};
}}
window.{name} label.accent {{
  color: {palette.accent};
}}
window.{name} label.brand {{
  color: {palette.accent};
  font-weight: bold;
  letter-spacing: 1px;
}}
window.{name} label.now-glyph {{
  color: {palette.accent};
  font-size: 44px;
}}
window.{name} label.now-title {{
  font-size: 20px;
  font-weight: bold;
}}
window.{name} label.now-state {{
  color: {palette.accent2};
}}
window.{name} label.toast {{
  background-color: {rgba(palette.bg, g.OVERLAY)};
  border-radius: {inner}px;
  border: 1px solid {rgba(palette.err, 0.45)};
  padding: 8px 16px;
}}
window.{name} button {{
  background-image: none;
  background-color: transparent;
  color: {palette.fg};
  border: none;
  border-radius: {g.PILL}px;
  box-shadow: none;
  text-shadow: none;
  padding: {g.XS}px {g.SM}px;
  min-height: 0;
  min-width: 0;
  font-family: {g.FONT_STACK};
}}
window.{name} button:hover {{
  background-color: {hover};
  color: {palette.accent};
}}
window.{name} button.active, window.{name} button:active {{
  background-color: {rgba(palette.accent, g.SELECTED)};
}}
window.{name} button.primary {{
  color: {palette.accent};
  font-size: {g.ICON}px;
}}
window.{name} scale {{
  padding: 0;
  margin: 0;
}}
window.{name} scale trough {{
  background-color: {track};
  min-height: 4px;
  border-radius: 2px;
  border: none;
}}
window.{name} scale highlight {{
  background-color: {palette.accent};
  border-radius: 2px;
}}
window.{name} scale slider {{
  background-color: {palette.fg};
  border: 1px solid {rgba(palette.accent, 0.85)};
  min-width: 12px;
  min-height: 12px;
  border-radius: {g.CONTROL}px;
  margin: -5px;
  box-shadow: none;
}}
window.{name} list {{
  background-color: transparent;
  color: {palette.fg};
}}
window.{name} list row {{
  background-color: transparent;
  border-radius: {g.CONTROL}px;
  padding: 4px 8px;
}}
window.{name} list row:hover {{
  background-color: {hover};
}}
window.{name} list row:selected {{
  box-shadow: inset 2px 0 {palette.accent};
  background-color: {rgba(palette.accent, g.SELECTED)};
}}
window.{name} scrolledwindow {{
  border: none;
}}
window.{name} scrollbar {{
  background-color: transparent;
  border: none;
}}
window.{name} popover {{
  background-color: {rgba(palette.bg, g.OVERLAY)};
  border: 1px solid {fg_line};
  border-radius: {inner}px;
  padding: 6px;
}}
window.{name} popover button {{
  border-radius: {g.CONTROL}px;
  padding: {g.XS}px {g.MD}px;
}}
window.{name} entry {{
  background-color: {rgba(palette.bg, g.SURFACE)};
  color: {palette.fg};
  border: 1px solid {fg_line};
  border-radius: {g.CONTROL}px;
  padding: {g.XS}px {g.MD}px;
}}
window.{name} separator {{
  background-color: {fg_line};
  min-height: 1px;
  margin: 4px 0;
}}
{g.feedback(palette.accent)}
"""
