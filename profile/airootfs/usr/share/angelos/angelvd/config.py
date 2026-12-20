"""Configuration for AngelVD.

Reads ``~/.config/angelvd/config.conf`` (falling back to the skel file) and
the AngelOS user settings ``~/.config/angelos/settings.conf``. All keys are
plain ``KEY=value`` lines; unknown keys are ignored.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Mapping

DEFAULT_CONFIG_DIR = Path("/etc/skel/.config/angelvd")
THEME_DIR = Path("/usr/share/angelos/themes")

DEFAULTS: dict[str, str] = {
    "PALETTE": "auto",
    "OVERLAY_TIMEOUT": "2.5",
    "SEEK_STEP": "5",
    "VOLUME_STEP": "5",
    "GLASS_ALPHA": "0.72",
    "CORNER_RADIUS": "16",
    "VOLUME": "80",
    "SPEED": "1.0",
}


@dataclass(frozen=True)
class Settings:
    palette: str = "auto"
    overlay_timeout: float = 2.5
    seek_step: float = 5.0
    volume_step: int = 5
    glass_alpha: float = 0.72
    corner_radius: int = 16
    volume: int = 80
    speed: float = 1.0
    theme_name: str = "preset"


def clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def parse_kv(text: str) -> dict[str, str]:
    """Parse ``KEY=value`` lines; comments start with ``#``."""
    values: dict[str, str] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip().upper()
        value = value.strip().strip('"').strip("'")
        if key:
            values[key] = value
    return values


def read_kv_file(path: Path) -> dict[str, str]:
    try:
        return parse_kv(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError):
        return {}


def parse_int(value: str | None, default: int, low: int, high: int) -> int:
    try:
        number = int(float(value)) if value is not None else default
    except (TypeError, ValueError, OverflowError):
        number = default
    return int(clamp(number, low, high))


def parse_float(value: str | None, default: float, low: float, high: float) -> float:
    try:
        number = float(value) if value is not None else default
    except (TypeError, ValueError, OverflowError):
        number = default
    if number != number:  # NaN
        number = default
    return float(clamp(number, low, high))


def _config_home(env: Mapping[str, str] | None = None) -> Path:
    source = os.environ if env is None else env
    base = source.get("XDG_CONFIG_HOME")
    if base:
        return Path(base)
    home = source.get("HOME")
    return Path(home) / ".config" if home else Path.home() / ".config"


def config_paths(env: Mapping[str, str] | None = None) -> list[Path]:
    """User config first, skel config as fallback."""
    return [_config_home(env) / "angelvd" / "config.conf", DEFAULT_CONFIG_DIR / "config.conf"]


def settings_path(env: Mapping[str, str] | None = None) -> Path:
    return _config_home(env) / "angelos" / "settings.conf"


def load_theme_values(theme_name: str, theme_dir: Path = THEME_DIR) -> dict[str, str]:
    """Return the ``theme.conf`` of the active AngelOS theme, if readable."""
    safe_name = (theme_name or "").strip()
    if not safe_name or "/" in safe_name or "\\" in safe_name or ".." in safe_name:
        return {}
    return read_kv_file(theme_dir / safe_name / "theme.conf")


def load_settings(
    env: Mapping[str, str] | None = None,
    *,
    config_paths_override: list[Path] | None = None,
    angelos_settings_path: Path | None = None,
) -> Settings:
    """Merge defaults, config files, AngelOS settings and environment."""
    merged = dict(DEFAULTS)
    paths = config_paths(env) if config_paths_override is None else config_paths_override
    # Skel/default first, user file last so the user wins.
    for path in reversed(paths):
        merged.update(read_kv_file(path))

    source = os.environ if env is None else env
    angelos_path = settings_path(env) if angelos_settings_path is None else angelos_settings_path
    angelos = read_kv_file(angelos_path)
    if "ANGELVD_VOLUME" in angelos:
        merged["VOLUME"] = angelos["ANGELVD_VOLUME"]
    if "ANGELVD_SPEED" in angelos:
        merged["SPEED"] = angelos["ANGELVD_SPEED"]
    if "ANGELVD_PALETTE" in angelos:
        merged["PALETTE"] = angelos["ANGELVD_PALETTE"]
    if "GLASS_ALPHA" in angelos:
        merged["GLASS_ALPHA"] = angelos["GLASS_ALPHA"]

    for env_key, key in (
        ("ANGELVD_VOLUME", "VOLUME"),
        ("ANGELVD_SPEED", "SPEED"),
        ("ANGELVD_PALETTE", "PALETTE"),
    ):
        if source.get(env_key):
            merged[key] = source[env_key]

    return Settings(
        palette=(merged.get("PALETTE") or "auto").strip().lower(),
        overlay_timeout=parse_float(merged.get("OVERLAY_TIMEOUT"), 2.5, 0.5, 30.0),
        seek_step=parse_float(merged.get("SEEK_STEP"), 5.0, 1.0, 120.0),
        volume_step=parse_int(merged.get("VOLUME_STEP"), 5, 1, 25),
        glass_alpha=parse_float(merged.get("GLASS_ALPHA"), 0.72, 0.35, 0.95),
        corner_radius=parse_int(merged.get("CORNER_RADIUS"), 16, 0, 28),
        volume=parse_int(merged.get("VOLUME"), 80, 0, 100),
        speed=parse_float(merged.get("SPEED"), 1.0, 0.25, 4.0),
        theme_name=(angelos.get("THEME") or "preset").strip() or "preset",
    )


def with_overrides(settings: Settings, **values) -> Settings:
    """Small helper for CLI flags."""
    return replace(settings, **{key: value for key, value in values.items() if value is not None})
