"""AngelOS color modes and palette resolution.

One theme object with two definitions:
  color -> Dawn (dark, colored, uniform across prompt, ls, tree, Wingline, kitty)
  mono  -> Black-Grayscale-White (only black, gray, white; results stay visible)

Selection: ANGELOS_COLOR_MODE env > ~/.config/angelos/settings.conf > /etc/angelos/terminal.conf.
Depth:     truecolor > 256 > 16 > none, with NO_COLOR / TERM=dumb disabling color.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

DAWN = {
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

MONO = {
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

THEMES = {"color": DAWN, "mono": MONO}

# Nearest ANSI-256 and ANSI-16 approximations per role.
ANSI256 = {
    "dawn": {"bg": 233, "track": 238, "fg": 255, "dim": 103, "sky": 117,
             "halo": 230, "ok": 115, "warn": 222, "err": 210},
    "mono": {"bg": 16, "track": 236, "fg": 255, "dim": 245, "sky": 250,
             "halo": 231, "ok": 231, "warn": 250, "err": 231},
}
ANSI16 = {
    "dawn": {"bg": 40, "track": 90, "fg": 97, "dim": 90, "sky": 96,
             "halo": 97, "ok": 92, "warn": 93, "err": 91},
    "mono": {"bg": 40, "track": 90, "fg": 97, "dim": 90, "sky": 37,
             "halo": 97, "ok": 97, "warn": 37, "err": 97},
}
# Public mode names (color/mono); "dawn" is the internal palette key.
ANSI256["color"] = ANSI256["dawn"]
ANSI16["color"] = ANSI16["dawn"]


COLOR_ALIASES = {"color", "colour", "dawn"}


def normalize_mode(value: str | None) -> str:
    """Normalize a non-empty mode value.

    color/colour/dawn -> color; every other non-empty value (including unknown
    values) -> mono. Empty input falls back to the default color mode.
    """
    v = (value or "").strip().lower()
    if not v:
        return "color"
    if v in COLOR_ALIASES:
        return "color"
    return "mono"


def _parse_nonempty(value: str | None) -> str | None:
    v = (value or "").strip().lower()
    if not v:
        return None
    return "color" if v in COLOR_ALIASES else "mono"


def _conf_paths(env: dict[str, str] | None = None) -> tuple[str, str]:
    env = os.environ if env is None else env
    home = env.get("HOME", "")
    user = env.get("ANGEL_THEME_USER_CONF")
    if not user:
        config_home = env.get("XDG_CONFIG_HOME") or os.path.join(home, ".config")
        user = os.path.join(config_home, "angelos", "settings.conf")
    system = env.get("ANGEL_THEME_SYSTEM_CONF") or "/etc/angelos/terminal.conf"
    return user, system


def _read_setting(path: str, key: str) -> str:
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                line = line.rstrip("\r\n")
                if not line or line.lstrip().startswith("#") or "=" not in line:
                    continue
                k, value = line.split("=", 1)
                if k.strip() != key:
                    continue
                value = value.strip().strip('"')
                return value
    except OSError:
        pass
    return ""


def _read_settings(env: dict[str, str] | None = None) -> dict[str, str]:
    """Return effective settings: first non-empty value wins, user over system."""
    user, system = _conf_paths(env)
    cfg: dict[str, str] = {}
    for path in (system, user):
        try:
            with open(path, encoding="utf-8", errors="replace") as fh:
                for line in fh:
                    line = line.rstrip("\r\n")
                    if not line or line.lstrip().startswith("#") or "=" not in line:
                        continue
                    key, value = line.split("=", 1)
                    key = key.strip()
                    value = value.strip().strip('"')
                    if value:
                        cfg[key] = value
        except OSError:
            continue
    return cfg


def resolve_mode(env: dict[str, str] | None = None) -> str:
    """Resolve the color mode.

    Precedence: ANGELOS_COLOR_MODE (non-empty env) > COLOR_MODE in
    ~/.config/angelos/settings.conf > COLOR_MODE in /etc/angelos/terminal.conf.
    An empty value falls through; missing files/keys default to color.
    Unknown non-empty values resolve to mono.
    """
    env = os.environ if env is None else env
    parsed = _parse_nonempty(env.get("ANGELOS_COLOR_MODE"))
    if parsed is not None:
        return parsed
    user, system = _conf_paths(env)
    parsed = _parse_nonempty(_read_setting(user, "COLOR_MODE"))
    if parsed is not None:
        return parsed
    parsed = _parse_nonempty(_read_setting(system, "COLOR_MODE"))
    if parsed is not None:
        return parsed
    return "color"


def palette(mode: str) -> dict[str, str]:
    return dict(THEMES[normalize_mode(mode)])


def resolve_depth(env: dict[str, str] | None = None, tty: bool = True) -> str:
    env = os.environ if env is None else env
    if not tty or env.get("NO_COLOR") is not None:
        return "none"
    term = env.get("TERM", "")
    if term in {"", "dumb"}:
        return "none"
    forced = env.get("ANGELOS_COLOR_DEPTH", "").strip().lower()
    if forced in {"truecolor", "24bit", "256", "16", "none"}:
        return {"24bit": "truecolor"}.get(forced, forced)
    if env.get("COLORTERM", "").lower() in {"truecolor", "24bit"}:
        return "truecolor"
    if "256color" in term:
        return "256"
    return "16"


def supports_unicode(env: dict[str, str] | None = None, stream=None) -> bool:
    env = os.environ if env is None else env
    if env.get("ANGELOS_ASCII"):
        return False
    enc = getattr(stream or os.sys.stdout, "encoding", "") or env.get("LC_ALL", "") or env.get("LANG", "")
    enc = enc.lower()
    if not enc or "utf" in enc:
        return True
    return False


@dataclass(frozen=True)
class Style:
    mode: str
    depth: str
    palette: dict[str, str]

    @classmethod
    def create(cls, tty: bool = True, mode: str | None = None, depth: str | None = None) -> "Style":
        m = normalize_mode(mode) if mode else resolve_mode()
        d = depth if depth is not None else resolve_depth(tty=tty)
        return cls(m, d, palette(m))

    def fg(self, role: str, bold: bool = False) -> str:
        if self.depth == "none":
            return "\x1b[1m" if bold else ""
        role = role if role in self.palette else "fg"
        if self.depth == "truecolor":
            h = self.palette[role].lstrip("#")
            r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
            seq = f"38;2;{r};{g};{b}"
        elif self.depth == "256":
            seq = f"38;5;{ANSI256[self.mode][role]}"
        else:
            seq = str(ANSI16[self.mode][role])
        return f"\x1b[{seq}{';1' if bold else ''}m"

    def reset(self) -> str:
        return "\x1b[0m" if self.depth != "none" else ""

    def paint(self, role: str, text: str, bold: bool = False) -> str:
        return f"{self.fg(role, bold)}{text}{self.reset()}"


def hex_to_rgb(value: str) -> tuple[float, float, float]:
    h = value.lstrip("#")
    return tuple(int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4))  # type: ignore[return-value]


def _srgb_to_linear(c: float) -> float:
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def _linear_to_srgb(c: float) -> float:
    c = max(0.0, min(1.0, c))
    return c * 12.92 if c <= 0.0031308 else 1.055 * (c ** (1 / 2.4)) - 0.055


def mix_linear(a: tuple[float, float, float], b: tuple[float, float, float], t: float) -> tuple[float, float, float]:
    """Blend two sRGB colors in linear light."""
    t = max(0.0, min(1.0, t))
    out = []
    for ca, cb in zip(a, b):
        la, lb = _srgb_to_linear(ca), _srgb_to_linear(cb)
        out.append(_linear_to_srgb(la + (lb - la) * t))
    return tuple(out)  # type: ignore[return-value]


def rgb_to_xterm256(rgb: tuple[float, float, float]) -> int:
    r, g, b = (int(round(c * 255)) for c in rgb)
    # Grayscale ramp.
    if r == g == b:
        if r < 8:
            return 16
        if r > 248:
            return 231
        return 232 + int(round((r - 8) / 10))
    levels = (0, 95, 135, 175, 215, 255)
    ri = min(range(6), key=lambda i: abs(levels[i] - r))
    gi = min(range(6), key=lambda i: abs(levels[i] - g))
    bi = min(range(6), key=lambda i: abs(levels[i] - b))
    return 16 + 36 * ri + 6 * gi + bi
