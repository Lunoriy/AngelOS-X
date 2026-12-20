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
FONT_STACK = '"JetBrainsMono Nerd Font", "Noto Sans", "Noto Sans Symbols2", sans-serif'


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
    """Build the GTK3 stylesheet for the launcher panel.

    Sizes follow the focused monitor scale (bar_metrics) instead of fixed px.
    """
    p = palette
    m = monitor_util.load().bar_metrics(scale)
    glass = p.rgba(p.bg, 0.62)
    panel = p.rgba(p.bg, 0.72)
    border = p.rgba(p.fg, 0.16)
    border_strong = p.rgba(p.fg, 0.26)
    fg = p.rgba(p.fg, 0.94)
    fg_soft = p.rgba(p.fg, 0.72)
    dim = p.rgba(p.dim, 1.0)
    accent = p.rgba(p.accent, 1.0)
    accent_soft = p.rgba(p.accent, 0.26)
    accent_border = p.rgba(p.accent, 0.70)
    tile = p.rgba(p.fg, 0.07)
    tile_hover = p.rgba(p.fg, 0.14)
    danger = p.rgba(p.err, 0.30)
    shadow = "rgba(0,0,0,0.45)"
    return f"""
* {{
  font-family: {FONT_STACK};
  font-size: {m.font_size}px;
  text-shadow: none;
}}
window, window.background, .launcher-root {{
  background-color: transparent;
  background-image: none;
}}
.launcher-panel {{
  background-color: {glass};
  border: 1px solid {border_strong};
  border-radius: {m.px(22)}px;
  box-shadow: 0 14px 40px {shadow};
  padding: {m.px(18)}px;
  color: {fg};
}}
.launcher-title {{
  font-size: {m.row_font}px;
  font-weight: bold;
  color: {dim};
  letter-spacing: 1px;
}}
.search-entry {{
  background-color: {panel};
  background-image: none;
  color: {fg};
  border: 1px solid {border};
  border-radius: {m.px(14)}px;
  padding: {m.px(9)}px {m.px(14)}px;
  min-height: {m.px(22)}px;
  caret-color: {accent};
}}
.search-entry:focus {{
  border-color: {accent_border};
  box-shadow: 0 0 0 {m.px(3)}px {accent_soft};
}}
.result-list {{
  background-color: transparent;
  border: none;
}}
.result-row {{
  background-color: transparent;
  border: 1px solid transparent;
  border-radius: {m.px(12)}px;
  padding: {m.px(6)}px {m.px(10)}px;
  margin: {m.px(1)}px 0;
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
  font-size: {m.px(16)}px;
  color: {accent};
  min-width: {m.px(26)}px;
}}
.row-name {{
  font-weight: bold;
  color: {fg};
}}
.row-sub {{
  font-size: {m.small_font}px;
  color: {dim};
}}
.preview {{
  background-color: {panel};
  border: 1px solid {border};
  border-radius: {m.px(16)}px;
  padding: {m.px(10)}px {m.px(14)}px;
}}
.preview-title {{
  font-weight: bold;
  color: {fg};
}}
.preview-exec {{
  font-size: {m.row_font}px;
  color: {fg_soft};
}}
.preview-meta {{
  font-size: {m.small_font}px;
  color: {dim};
}}
.hint {{
  font-size: {m.small_font}px;
  color: {dim};
}}
.hint-danger {{
  font-size: {m.small_font}px;
  color: {p.rgba(p.err, 1.0)};
  background-color: {danger};
  border-radius: {m.px(8)}px;
  padding: {m.px(2)}px {m.px(8)}px;
}}
.empty {{
  color: {dim};
  padding: {m.px(18)}px;
}}
.section-title {{
  font-size: {m.small_font}px;
  font-weight: bold;
  color: {dim};
  letter-spacing: 1px;
  padding: {m.px(8)}px {m.px(10)}px {m.px(2)}px;
}}
.file-notice {{
  font-size: {m.small_font}px;
  color: {dim};
  padding: {m.px(4)}px {m.px(10)}px;
}}
"""
