"""AngelOS! Bar - palette and CSS resolution for the top bar and control center.

The bar follows the color mode of the rest of AngelOS!:

  color -> Dawn (dark, colored). The built-in "preset" theme uses the Dawn
           palette from angel_colors.py. Any other theme from
           /usr/share/angelos/themes overrides the palette with its theme.conf.
  mono  -> Black-Grayscale-White from angel_colors.py (no color at all).

Selection: ANGELOS_COLOR_MODE env > ~/.config/angelos/settings.conf >
/etc/angelos/terminal.conf, identical to angel_colors.resolve_mode().
"""

from __future__ import annotations

import importlib.util
import os
from dataclasses import dataclass
from pathlib import Path
try:
    import monitors as monitor_util
except ModuleNotFoundError:
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import monitors as monitor_util

# Fallbacks mirror angel_colors.py so this module also works standalone.
FALLBACK_DAWN = {
    "bg": "#10131A",
    "track": "#2A3040",
    "fg": "#E6EAF2",
    "dim": "#8A93A8",
    "sky": "#8EC5FF",
    "halo": "#FFF1CC",
    "ok": "#8FE3B0",
    "warn": "#FFD28A",
    "err": "#FF8FA3",
}

FALLBACK_MONO = {
    "bg": "#000000",
    "track": "#333333",
    "fg": "#F2F2F2",
    "dim": "#8C8C8C",
    "sky": "#D8D8D8",
    "halo": "#FFFFFF",
    "ok": "#FFFFFF",
    "warn": "#C4C4C4",
    "err": "#FFFFFF",
}

def _load_angel_glass():
    """Load the shared glass scale from ../angel_glass.py if present."""
    candidate = Path(__file__).resolve().parent.parent / "angel_glass.py"
    if not candidate.is_file():
        return None
    try:
        spec = importlib.util.spec_from_file_location("angel_bar_glass", candidate)
        if spec is None or spec.loader is None:
            return None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    except Exception:
        return None


class _GlassFallback:
    """Mirrors angel_glass.py when the bar is copied without the shared file."""

    SHELL_ALPHA, SHELL_ALPHA_END, OVERLAY_ALPHA, SURFACE_BASE = 0.82, 0.86, 0.92, 0.60
    MUTED_ALPHA, SLIDER_RING_ALPHA = 0.55, 0.85
    TILE_ALPHA, HOVER_ALPHA, SELECTED_ALPHA = 0.06, 0.08, 0.12
    LINE_ALPHA, LINE_STRONG_ALPHA, SECONDARY_ALPHA = 0.16, 0.26, 0.86
    ACCENT_BORDER_ALPHA, DANGER_ALPHA, SCROLL_ALPHA = 0.70, 0.30, 0.25
    WINDOW, CONTROL, PANEL, PILL = 12, 8, 22, 999
    XS, SM, MD, LG = 4, 8, 12, 16
    FONT_CAPTION, FONT_BODY, FONT_TITLE, FONT_DISPLAY = 12, 13, 14, 16
    FAST_MS, BASE_MS, SLOW_MS = 120, 160, 200
    BAR_HEIGHT, BAR_MARGIN = 30, 4
    BAR_EXCLUSIVE_ZONE = BAR_HEIGHT + BAR_MARGIN * 2
    FONT_STACK = ('"JetBrainsMono Nerd Font", "Noto Sans", "Noto Sans Symbols2", '
                  '"Noto Color Emoji", sans-serif')
    SHADOW = "0 8px 24px rgba(0,0,0,0.40)"
    SHADOW_COMPACT = "0 4px 12px rgba(0,0,0,0.40)"

    @staticmethod
    def rgba(color, alpha):
        clean = (color or "").strip().lstrip("#")
        if len(clean) == 3:
            clean = "".join(ch * 2 for ch in clean)
        try:
            red, green, blue = int(clean[0:2], 16), int(clean[2:4], 16), int(clean[4:6], 16)
        except (ValueError, IndexError):
            red, green, blue = 255, 255, 255
        return f"rgba({red},{green},{blue},{max(0.0, min(1.0, float(alpha))):.3f})"

    @classmethod
    @classmethod
    def glass_alpha(cls):
        return cls.SURFACE_BASE

    @classmethod
    def tint(cls, color, base_alpha=SURFACE_BASE):
        def layer(effective):
            return max(0.0, min(1.0, (effective - base_alpha) / (1.0 - base_alpha))) if base_alpha < 1.0 else 1.0
        top = cls.rgba(color, layer(cls.SHELL_ALPHA))
        bottom = cls.rgba(color, layer(cls.SHELL_ALPHA_END))
        return f"linear-gradient(to bottom, {top}, {bottom})"


GLASS = _load_angel_glass() or _GlassFallback
BAR_HEIGHT = GLASS.BAR_HEIGHT
BAR_MARGIN = GLASS.BAR_MARGIN
# Exclusive zone: top margin + bar height + bottom gap. Windows start below it.
BAR_EXCLUSIVE_ZONE = GLASS.BAR_EXCLUSIVE_ZONE

NAMESPACE_BAR = "angelos-bar"
NAMESPACE_CONTROL = "angelos-control"
NAMESPACE_CALENDAR = "angelos-calendar"

FONT_STACK = GLASS.FONT_STACK

def _load_angel_colors():
    """Load the shared theme object from ../shell/angel_colors.py if present."""
    here = Path(__file__).resolve().parent
    candidate = here.parent / "shell" / "angel_colors.py"
    if not candidate.is_file():
        return None
    try:
        spec = importlib.util.spec_from_file_location("angel_bar_angel_colors", candidate)
        if spec is None or spec.loader is None:
            return None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    except Exception:
        return None


_COLORS = _load_angel_colors()
DAWN = dict(getattr(_COLORS, "DAWN", FALLBACK_DAWN))
MONO = dict(getattr(_COLORS, "MONO", FALLBACK_MONO))


def normalize_mode(value: str | None) -> str:
    if _COLORS is not None and hasattr(_COLORS, "normalize_mode"):
        return _COLORS.normalize_mode(value)
    v = (value or "").strip().lower()
    if v in {"mono", "bw", "gray", "grayscale", "black-grayscale-white",
             "black_grayscale_white", "blackgrayscalewhite"}:
        return "mono"
    return "color"


def read_kv(path: Path | str) -> dict[str, str]:
    """Read a KEY=VALUE file. Quotes around values are stripped."""
    values: dict[str, str] = {}
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            for line in handle:
                line = line.rstrip("\r\n").strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, value = line.split("=", 1)
                values[key.strip()] = value.strip().strip('"')
    except OSError:
        pass
    return values


def config_home(env: dict[str, str] | None = None) -> Path:
    env = os.environ if env is None else env
    home = env.get("HOME", "")
    if env.get("XDG_CONFIG_HOME"):
        return Path(env["XDG_CONFIG_HOME"])
    if home:
        return Path(home) / ".config"
    return Path("/etc")


def settings_path(env: dict[str, str] | None = None) -> Path:
    return config_home(env) / "angelos" / "settings.conf"


def load_settings(env: dict[str, str] | None = None,
                  etc_dir: Path | str = "/etc/angelos") -> dict[str, str]:
    """Merge system defaults and user overrides. User settings win."""
    etc = Path(etc_dir)
    merged: dict[str, str] = {}
    for path in (etc / "boot.conf", etc / "terminal.conf", settings_path(env)):
        merged.update(read_kv(path))
    return merged


def resolve_mode(env: dict[str, str] | None = None,
                 settings: dict[str, str] | None = None) -> str:
    env = os.environ if env is None else env
    forced = env.get("ANGELOS_COLOR_MODE", "").strip()
    if forced:
        return normalize_mode(forced)
    if settings is None:
        settings = load_settings(env)
    return normalize_mode(settings.get("COLOR_MODE", "color"))


def load_theme_palette(name: str, themes_dir: Path | str) -> dict[str, str]:
    """Read /usr/share/angelos/themes/<name>/theme.conf into role names."""
    conf = read_kv(Path(themes_dir) / name / "theme.conf")
    if not conf:
        return {}
    mapping = {
        "accent": conf.get("ACCENT"),
        "accent2": conf.get("ACCENT2"),
        "bg": conf.get("BG"),
        "fg": conf.get("FG"),
        "dim": conf.get("DIM"),
        "ok": conf.get("OK"),
        "warn": conf.get("WARN"),
        "err": conf.get("ERR"),
    }
    return {key: value for key, value in mapping.items() if value}


def bar_enabled(env: dict[str, str] | None = None,
                settings: dict[str, str] | None = None) -> bool:
    if (env or os.environ).get("ANGELOS_BAR", "").strip().lower() in {"0", "off", "false", "no"}:
        return False
    if settings is None:
        settings = load_settings(env)
    return settings.get("BAR", "on").strip().lower() not in {"0", "off", "false", "no"}


def bar_monitor_setting(env: dict[str, str] | None = None,
                        settings: dict[str, str] | None = None) -> str:
    """BAR_MONITOR: primary (default), all, focused or an output name."""
    env = os.environ if env is None else env
    forced = env.get("ANGELOS_BAR_MONITOR", "").strip()
    if forced:
        return forced
    if settings is None:
        settings = load_settings(env)
    value = (settings.get("BAR_MONITOR") or "").strip()
    return value or monitor_util.load().BAR_MONITOR_DEFAULT


def bar_enabled(env: dict[str, str] | None = None,
                settings: dict[str, str] | None = None) -> bool:
    if (env or os.environ).get("ANGELOS_BAR", "").strip().lower() in {"0", "off", "false", "no"}:
        return False
    if settings is None:
        settings = load_settings(env)
    return settings.get("BAR", "on").strip().lower() not in {"0", "off", "false", "no"}

@dataclass(frozen=True)
class Palette:
    mode: str
    theme: str
    bg: str
    fg: str
    dim: str
    accent: str
    accent2: str
    ok: str
    warn: str
    err: str

    def rgb(self, value: str) -> tuple[int, int, int]:
        clean = value.strip().lstrip("#")
        if len(clean) == 3:
            clean = "".join(ch * 2 for ch in clean)
        try:
            return int(clean[0:2], 16), int(clean[2:4], 16), int(clean[4:6], 16)
        except (ValueError, IndexError):
            return 255, 255, 255

    def rgba(self, value: str, alpha: float) -> str:
        r, g, b = self.rgb(value)
        return f"rgba({r},{g},{b},{max(0.0, min(1.0, alpha)):.3f})"

    def as_dict(self) -> dict[str, str]:
        return {
            "mode": self.mode, "theme": self.theme, "bg": self.bg, "fg": self.fg,
            "dim": self.dim, "accent": self.accent, "accent2": self.accent2,
            "ok": self.ok, "warn": self.warn, "err": self.err,
        }


def resolve_theme(mode: str | None = None, theme_name: str | None = None,
                  themes_dir: Path | str = "/usr/share/angelos/themes",
                  settings: dict[str, str] | None = None,
                  env: dict[str, str] | None = None) -> Palette:
    """Resolve the palette for the bar.

    mono always uses MONO. color uses Dawn; a non-preset theme with a
    theme.conf overrides the Dawn values with that theme's palette.
    """
    if settings is None:
        settings = load_settings(env) if (env is not None or mode is None or theme_name is None) else {}
    resolved_mode = normalize_mode(mode) if mode is not None else resolve_mode(env, settings)
    resolved_theme = theme_name or settings.get("THEME", "preset") or "preset"

    if resolved_mode == "mono":
        return Palette(
            mode="mono", theme=resolved_theme,
            bg=MONO["bg"], fg=MONO["fg"], dim=MONO["dim"], accent=MONO["sky"],
            accent2=MONO["halo"], ok=MONO["ok"], warn=MONO["warn"], err=MONO["err"],
        )

    base = dict(DAWN)
    if resolved_theme != "preset":
        override = load_theme_palette(resolved_theme, themes_dir)
        base.update(override)
    return Palette(
        mode="color", theme=resolved_theme,
        bg=base["bg"], fg=base["fg"], dim=base["dim"],
        accent=base.get("accent", DAWN["sky"]),
        accent2=base.get("accent2", DAWN["halo"]),
        ok=base.get("ok", DAWN["ok"]), warn=base.get("warn", DAWN["warn"]),
        err=base.get("err", DAWN["err"]),
    )


def gtk_css(palette: Palette, scale: float = 1.0) -> str:
    """Build the GTK3 stylesheet for bar, control center and calendar."""
    m = monitor_util.load().bar_metrics(scale)
    px = m.px
    p = palette
    g = GLASS
    alpha = g.glass_alpha() if hasattr(g, "glass_alpha") else g.SURFACE_BASE
    surface = p.rgba(p.bg, alpha)
    surface_image = g.tint(p.bg, alpha)
    overlay = p.rgba(p.bg, g.OVERLAY_ALPHA)
    border = p.rgba(p.fg, g.LINE_ALPHA)
    border_strong = p.rgba(p.fg, g.LINE_STRONG_ALPHA)
    fg = p.rgba(p.fg, 1.0)
    fg_soft = p.rgba(p.fg, g.SECONDARY_ALPHA)
    dim = p.rgba(p.dim, 1.0)
    accent = p.rgba(p.accent, 1.0)
    accent_soft = p.rgba(p.accent, g.SELECTED_ALPHA)
    accent_border = p.rgba(p.accent, g.ACCENT_BORDER_ALPHA)
    hover = p.rgba(p.fg, g.HOVER_ALPHA)
    tile = p.rgba(p.fg, g.TILE_ALPHA)
    tile_hover = p.rgba(p.fg, g.HOVER_ALPHA)
    tile_active = p.rgba(p.accent, g.SELECTED_ALPHA)
    danger = p.rgba(p.err, g.DANGER_ALPHA)
    track = p.rgba(p.fg, g.LINE_ALPHA)
    scroll = p.rgba(p.fg, g.SCROLL_ALPHA)
    return f"""
* {{
  font-family: {FONT_STACK};
  font-size: {px(g.FONT_BODY)}px;
  text-shadow: none;
}}
window, window.background, .overlay-root {{
  background-color: transparent;
  background-image: none;
}}
.bar-box {{
  background-color: {surface};
  background-image: {surface_image};
  border: 1px solid {border};
  border-radius: {g.PILL}px;
  box-shadow: {g.SHADOW_COMPACT};
}}
.bar-btn, .ws-btn {{
  background-image: none;
  background-color: transparent;
  border: 1px solid transparent;
  box-shadow: none;
  text-shadow: none;
  color: {fg};
  padding: {px(g.XS)}px {px(g.SM)}px;
  margin: 0 {px(g.XS)}px;
  border-radius: {px(g.CONTROL)}px;
  min-height: 0;
  min-width: 0;
}}
.bar-btn:hover, .ws-btn:hover {{
  background-color: {hover};
  border-color: {border};
}}
.ws-btn {{
  padding: {px(g.XS)}px {px(g.SM)}px;
  color: {fg_soft};
}}
.ws-btn.active {{
  background-color: {accent_soft};
  border-color: {accent_border};
  color: {accent};
  font-weight: bold;
}}
.ws-btn.occupied {{
  color: {fg};
}}
.clock-btn {{
  padding: {px(g.XS)}px {px(g.LG)}px;
}}
.clock-time {{
  font-weight: bold;
  color: {fg};
}}
.clock-date {{
  color: {dim};
  font-size: {px(g.FONT_CAPTION)}px;
}}
.status-btn {{
  padding: {px(g.XS)}px {px(g.SM)}px;
  color: {fg};
}}
.status-btn.off {{
  color: {dim};
}}
.status-btn.alert {{
  color: {p.rgba(p.warn, 1.0)};
}}
.status-btn.critical {{
  color: {p.rgba(p.err, 1.0)};
}}
.panel {{
  background-color: {surface};
  background-image: {surface_image};
  border: 1px solid {border_strong};
  border-radius: {px(g.PANEL)}px;
  box-shadow: {g.SHADOW};
  padding: {px(g.LG)}px;
  color: {fg};
}}
.panel-title {{
  font-size: {px(g.FONT_TITLE)}px;
  font-weight: bold;
  color: {fg};
}}
.section-title {{
  font-size: {px(g.FONT_CAPTION)}px;
  font-weight: bold;
  color: {dim};
}}
.dim {{
  color: {dim};
}}
.dim-soft {{
  color: {fg_soft};
}}
.tile {{
  background-image: none;
  background-color: {tile};
  border: 1px solid {border};
  border-radius: {px(g.WINDOW)}px;
  box-shadow: none;
  text-shadow: none;
  color: {fg};
  padding: {px(g.SM)}px {px(g.MD)}px;
  min-height: 0;
}}
.tile:hover {{
  background-color: {tile_hover};
}}
.tile.active {{
  background-color: {tile_active};
  border-color: {accent_border};
  color: {accent};
}}
.tile.danger:hover {{
  background-color: {danger};
}}
.tile.net-row {{
  padding: {px(g.XS)}px {px(g.SM)}px;
  font-size: {px(g.FONT_CAPTION)}px;
}}
entry {{
  background-image: none;
  background-color: {tile};
  border: 1px solid {border};
  border-radius: {px(g.CONTROL)}px;
  box-shadow: none;
  text-shadow: none;
  color: {fg};
  padding: {px(g.XS)}px {px(g.SM)}px;
  min-height: 0;
}}
entry:focus {{
  border-color: {accent_border};
  background-color: {tile_hover};
}}
menu, popover, dialog {{
  background-color: {overlay};
  border: 1px solid {border_strong};
  border-radius: {px(g.WINDOW)}px;
  box-shadow: {g.SHADOW};
  color: {fg};
  padding: {px(g.SM)}px;
}}
.pill {{
  background-color: {tile};
  border: 1px solid {border};
  border-radius: {g.PILL}px;
  padding: 0 {px(g.SM)}px;
  color: {dim};
  font-size: {px(g.FONT_CAPTION)}px;
}}
.error-text {{
  color: {p.rgba(p.err, 1.0)};
}}
.ok-text {{
  color: {p.rgba(p.ok, 1.0)};
}}
.warn-text {{
  color: {p.rgba(p.warn, 1.0)};
}}
.notif {{
  background-color: {tile};
  border: 1px solid {border};
  border-radius: {px(g.WINDOW)}px;
  padding: {px(g.SM)}px {px(g.MD)}px;
}}
.notif-summary {{
  font-weight: bold;
  color: {fg};
}}
.notif-app {{
  color: {dim};
  font-size: {px(g.FONT_CAPTION)}px;
}}
.notif-body {{
  color: {fg_soft};
  font-size: {px(g.FONT_BODY)}px;
}}
.notif-close {{
  padding: 0 {px(g.SM)}px;
  margin: 0;
  min-height: 0;
  min-width: 0;
  color: {dim};
}}
.notif-close:hover {{
  color: {fg};
}}
scale {{
  padding: 0;
}}
scale trough {{
  background-color: {track};
  border: none;
  border-radius: {px(g.XS)}px;
  min-height: 6px;
}}
scale highlight {{
  background-color: {accent};
  border-radius: {px(g.XS)}px;
  min-height: 6px;
}}
scale slider {{
  background-image: none;
  background-color: {accent};
  border: 2px solid {p.rgba(p.bg, g.SLIDER_RING_ALPHA)};
  border-radius: {px(g.CONTROL)}px;
  min-width: {px(g.MD)}px;
  min-height: {px(g.MD)}px;
  margin: -5px;
  box-shadow: none;
}}
.day-head {{
  color: {dim};
  font-size: {px(g.FONT_CAPTION)}px;
  font-weight: bold;
}}
.day-cell {{
  background-image: none;
  background-color: transparent;
  border: 1px solid transparent;
  box-shadow: none;
  text-shadow: none;
  color: {fg};
  padding: {px(g.XS)}px;
  min-height: 0;
  min-width: 0;
  border-radius: {px(g.CONTROL)}px;
}}
.day-cell.other {{
  color: {p.rgba(p.dim, g.MUTED_ALPHA)};
}}
.day-cell.today {{
  background-color: {accent_soft};
  border-color: {accent_border};
  color: {accent};
  font-weight: bold;
}}
.day-cell:hover {{
  background-color: {hover};
}}
.nav-btn {{
  padding: {px(g.XS)}px {px(g.SM)}px;
}}
sep {{
  background-color: {border};
  min-height: 1px;
}}
scrollbar {{
  background-color: transparent;
  border: none;
}}
scrollbar slider {{
  background-color: {scroll};
  border-radius: {px(g.XS)}px;
  min-width: {px(g.XS)}px;
}}
{g.feedback_css(accent_border)}
"""

def inline_style(palette: Palette) -> str:
    """Short single-line style used by --print-theme for quick inspection."""
    p = palette
    return (f"mode={p.mode} theme={p.theme} bg={p.bg} fg={p.fg} dim={p.dim} "
            f"accent={p.accent} accent2={p.accent2} ok={p.ok} warn={p.warn} err={p.err}")
