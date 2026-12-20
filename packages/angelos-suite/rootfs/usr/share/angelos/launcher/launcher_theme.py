"""AngelOS! Launcher - palette and GTK CSS (no GTK import).

Follows the AngelOS! color modes:

  color -> Dawn from angel_colors.py; a non-preset theme with a theme.conf
           overrides the palette.
  mono  -> Black-Grayscale-White from angel_colors.py.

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

NAMESPACE = "angelos-launcher"


def _load_angel_glass():
    """Load the shared glass scale from ../angel_glass.py if present."""
    candidate = Path(__file__).resolve().parent.parent / "angel_glass.py"
    if not candidate.is_file():
        return None
    try:
        spec = importlib.util.spec_from_file_location("angel_launcher_glass", candidate)
        if spec is None or spec.loader is None:
            return None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    except Exception:
        return None


class _GlassFallback:
    """Mirrors angel_glass.py when the launcher is copied without it."""

    SHELL_ALPHA, SHELL_ALPHA_END, OVERLAY_ALPHA, SURFACE_BASE = 0.82, 0.86, 0.92, 0.60
    MUTED_ALPHA, SLIDER_RING_ALPHA = 0.55, 0.85
    TILE_ALPHA, HOVER_ALPHA, SELECTED_ALPHA = 0.06, 0.08, 0.12
    LINE_ALPHA, LINE_STRONG_ALPHA, SECONDARY_ALPHA = 0.16, 0.26, 0.86
    ACCENT_BORDER_ALPHA, DANGER_ALPHA, SCROLL_ALPHA = 0.70, 0.30, 0.25
    WINDOW, CONTROL, PANEL, PILL = 12, 8, 22, 999
    XS, SM, MD, LG = 4, 8, 12, 16
    FONT_CAPTION, FONT_BODY, FONT_TITLE, FONT_DISPLAY = 12, 13, 14, 16
    FAST_MS, BASE_MS, SLOW_MS = 120, 160, 200
    FONT_STACK = ('"JetBrainsMono Nerd Font", "Noto Sans", "Noto Sans Symbols2", '
                  '"Noto Color Emoji", sans-serif')
    SHADOW = "0 8px 24px rgba(0,0,0,0.40)"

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
FONT_STACK = GLASS.FONT_STACK


def _load_angel_colors():
    """Load the shared theme object from ../shell/angel_colors.py if present."""
    candidate = Path(__file__).resolve().parent.parent / "shell" / "angel_colors.py"
    if not candidate.is_file():
        return None
    try:
        spec = importlib.util.spec_from_file_location("angel_launcher_colors", candidate)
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
    if env.get("XDG_CONFIG_HOME"):
        return Path(env["XDG_CONFIG_HOME"])
    home = env.get("HOME", "")
    if home:
        return Path(home) / ".config"
    return Path("/etc")


def load_settings(env: dict[str, str] | None = None,
                  etc_dir: Path | str = "/etc/angelos") -> dict[str, str]:
    env = os.environ if env is None else env
    etc = Path(etc_dir)
    merged: dict[str, str] = {}
    for path in (etc / "boot.conf", etc / "terminal.conf",
                 config_home(env) / "angelos" / "settings.conf"):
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
    """Resolve the palette. Mono always wins over any theme."""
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
        base.update(load_theme_palette(resolved_theme, themes_dir))
    return Palette(
        mode="color", theme=resolved_theme,
        bg=base["bg"], fg=base["fg"], dim=base["dim"],
        accent=base.get("accent", DAWN["sky"]),
        accent2=base.get("accent2", DAWN["halo"]),
        ok=base.get("ok", DAWN["ok"]), warn=base.get("warn", DAWN["warn"]),
        err=base.get("err", DAWN["err"]),
    )


def gtk_css(palette: Palette, scale: float = 1.0) -> str:
    """Build the GTK3 stylesheet for the launcher panel."""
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
    tile = p.rgba(p.fg, g.TILE_ALPHA)
    tile_hover = p.rgba(p.fg, g.HOVER_ALPHA)
    danger = p.rgba(p.err, g.DANGER_ALPHA)
    return f"""
* {{
  font-family: {FONT_STACK};
  font-size: {px(g.FONT_BODY)}px;
  text-shadow: none;
}}
window, window.background, .launcher-root {{
  background-color: transparent;
  background-image: none;
}}
.launcher-panel {{
  background-color: {surface};
  background-image: {surface_image};
  border: 1px solid {border_strong};
  border-radius: {px(g.PANEL)}px;
  box-shadow: {g.SHADOW};
  padding: {px(g.LG)}px;
  color: {fg};
}}
.launcher-title {{
  font-size: {px(g.FONT_CAPTION)}px;
  font-weight: bold;
  color: {dim};
  letter-spacing: 1px;
}}
.search-entry {{
  background-color: {overlay};
  color: {fg};
  border: 1px solid {border};
  border-radius: {px(g.CONTROL)}px;
  padding: {px(g.SM)}px {px(g.LG)}px;
  min-height: 22px;
  caret-color: {accent};
}}
.search-entry:focus {{
  border-color: {accent_border};
  box-shadow: 0 0 0 2px {accent_soft};
}}
.result-list {{
  background-color: transparent;
  border: none;
}}
.result-row {{
  background-color: transparent;
  border: 1px solid transparent;
  border-radius: {px(g.CONTROL)}px;
  padding: {px(g.SM)}px {px(g.MD)}px;
  margin: 0;
}}
.result-row:hover {{
  background-color: {tile_hover};
  border-color: {border};
}}
.result-row:selected, .result-row.selected {{
  background-color: {accent_soft};
  border-color: {accent_border};
}}
.result-row.command-row {{
  border-color: {border};
  background-color: {tile};
}}
.row-glyph {{
  font-size: {px(g.FONT_DISPLAY)}px;
  color: {accent};
  min-width: 26px;
}}
.row-name {{
  font-weight: bold;
  color: {fg};
}}
.row-sub {{
  font-size: {px(g.FONT_CAPTION)}px;
  color: {dim};
}}
.preview {{
  background-color: {overlay};
  border: 1px solid {border};
  border-radius: {px(g.WINDOW)}px;
  padding: {px(g.MD)}px {px(g.LG)}px;
}}
.preview-title {{
  font-weight: bold;
  color: {fg};
}}
.preview-exec {{
  font-size: {px(g.FONT_CAPTION)}px;
  color: {fg_soft};
}}
.preview-meta {{
  font-size: {px(g.FONT_CAPTION)}px;
  color: {dim};
}}
.hint {{
  font-size: {px(g.FONT_CAPTION)}px;
  color: {dim};
}}
.hint-danger {{
  font-size: {px(g.FONT_CAPTION)}px;
  color: {p.rgba(p.err, 1.0)};
  background-color: {danger};
  border-radius: {px(g.CONTROL)}px;
  padding: {px(g.XS)}px {px(g.SM)}px;
}}
.empty {{
  color: {dim};
  padding: {px(g.LG)}px;
}}
{g.feedback_css(accent_border)}
.section-title {{
  font-size: {px(g.FONT_CAPTION)}px;
  font-weight: bold;
  color: {dim};
  letter-spacing: 1px;
  padding: {px(g.SM)}px {px(g.LG)}px {px(g.XS)}px;
}}
.file-notice {{
  font-size: {px(g.FONT_CAPTION)}px;
  color: {dim};
  padding: {px(g.XS)}px {px(g.LG)}px;
}}
"""
