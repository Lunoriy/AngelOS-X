"""AngelOS! - monitor layout helpers (pure logic, no GTK import at import time).

Parses ``hyprctl monitors -j`` output, selects the focused or primary monitor,
computes per-monitor bar metrics from the real scale factor and builds the
Hyprland Lua monitor commands for a second display (extended or mirrored).

Every external call goes through a runner so tests can inject fake
``hyprctl monitors -j`` answers (see tests/test_monitors.py).
"""

from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass

BASE_BAR_HEIGHT = 30
BASE_BAR_MARGIN = 6
BASE_FONT_SIZE = 13
BASE_SMALL_FONT = 11
BASE_TITLE_FONT = 14
BASE_ROW_FONT = 12

MIN_SCALE = 0.5
MAX_SCALE = 4.0

BAR_MONITOR_DEFAULT = "primary"


@dataclass(frozen=True)
class Monitor:
    """One output as reported by Hyprland (width/height are physical pixels)."""

    name: str
    id: int = 0
    width: int = 1920
    height: int = 1080
    scale: float = 1.0
    x: int = 0
    y: int = 0
    focused: bool = False
    disabled: bool = False

    @property
    def logical_width(self) -> float:
        return self.width / self.scale if self.scale > 0 else float(self.width)

    @property
    def logical_height(self) -> float:
        return self.height / self.scale if self.scale > 0 else float(self.height)

    def center(self) -> tuple[int, int]:
        """Centre of the output in Hyprland's logical layout coordinates."""
        return (
            int(round(self.x + self.logical_width / 2)),
            int(round(self.y + self.logical_height / 2)),
        )


@dataclass(frozen=True)
class BarMetrics:
    """Pixel metrics derived from a monitor scale factor (base 1.0)."""

    scale: float
    bar_height: int
    margin: int
    exclusive_zone: int
    font_size: int
    small_font: int
    title_font: int
    row_font: int

    def px(self, base: float) -> int:
        return _scale_px(base, self.scale)


def _scale_px(base: float, scale: float) -> int:
    return max(1, int(base * scale + 0.5))


def clamp_scale(value) -> float:
    """Return a usable scale factor; bad, missing or non-positive values are 1.0."""
    try:
        scale = float(value)
    except (TypeError, ValueError):
        return 1.0
    if scale != scale or scale <= 0:  # NaN or not positive
        return 1.0
    if scale == float("inf"):
        return MAX_SCALE
    return max(MIN_SCALE, min(MAX_SCALE, scale))


def _to_int(value, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def parse_monitors(text: str) -> list[Monitor]:
    """Parse ``hyprctl -j monitors``. Bad or empty input returns an empty list."""
    try:
        data = json.loads(text or "")
    except (ValueError, TypeError):
        return []
    if not isinstance(data, list):
        return []
    monitors: list[Monitor] = []
    for item in data:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or item.get("description") or "").strip()
        if not name:
            continue
        width = _to_int(item.get("width"), 0)
        height = _to_int(item.get("height"), 0)
        monitors.append(Monitor(
            name=name,
            id=_to_int(item.get("id"), len(monitors)),
            width=width if width > 0 else 1920,
            height=height if height > 0 else 1080,
            scale=clamp_scale(item.get("scale", 1.0)),
            x=_to_int(item.get("x"), 0),
            y=_to_int(item.get("y"), 0),
            focused=bool(item.get("focused", False)),
            disabled=bool(item.get("disabled", False)),
        ))
    return monitors


def enabled_monitors(monitors: list[Monitor]) -> list[Monitor]:
    return [monitor for monitor in monitors if not monitor.disabled]


def primary_monitor(monitors: list[Monitor]) -> Monitor | None:
    """Primary output: enabled and lowest id (Hyprland reports it first)."""
    active = enabled_monitors(monitors)
    if not active:
        return None
    return min(active, key=lambda monitor: monitor.id)


def focused_monitor(monitors: list[Monitor]) -> Monitor | None:
    """Focused output, falling back to the primary output (or None)."""
    for monitor in monitors:
        if monitor.focused and not monitor.disabled:
            return monitor
    return primary_monitor(monitors)


def select_bar_monitors(monitors: list[Monitor], setting: str | None) -> list[Monitor]:
    """Pick the outputs that should run a bar.

    setting: "primary" (default), "all", "focused", or an output name.
    An unknown name falls back to the primary output. No monitors -> [].
    """
    active = enabled_monitors(monitors)
    if not active:
        return []
    value = (setting or BAR_MONITOR_DEFAULT).strip()
    low = value.lower()
    if low in {"all", "*", "every"}:
        return active
    if low == "focused":
        focused = focused_monitor(monitors)
        return [focused] if focused is not None else [primary_monitor(monitors)]
    if low in {"", "primary", "main", "default"}:
        primary = primary_monitor(monitors)
        return [primary] if primary is not None else []
    for monitor in active:
        if monitor.name.lower() == low:
            return [monitor]
    primary = primary_monitor(monitors)
    return [primary] if primary is not None else []


def bar_metrics(scale) -> BarMetrics:
    """Bar height, margins and fonts from the real output scale, not fixed px."""
    factor = clamp_scale(scale)
    bar_height = _scale_px(BASE_BAR_HEIGHT, factor)
    margin = _scale_px(BASE_BAR_MARGIN, factor)
    return BarMetrics(
        scale=factor,
        bar_height=bar_height,
        margin=margin,
        exclusive_zone=bar_height + margin * 2,
        font_size=_scale_px(BASE_FONT_SIZE, factor),
        small_font=_scale_px(BASE_SMALL_FONT, factor),
        title_font=_scale_px(BASE_TITLE_FONT, factor),
        row_font=_scale_px(BASE_ROW_FONT, factor),
    )


# --- Hyprland runtime queries and monitor layout ---------------------------

def run_command(args: list[str], timeout: float = 2.0) -> tuple[int, str, str]:
    """Run a command and return (returncode, stdout, stderr). Never raises."""
    try:
        proc = subprocess.run(
            args, capture_output=True, text=True, timeout=timeout,
            env={**__import__("os").environ, "LC_ALL": "C", "LANG": "C"},
        )
        return proc.returncode, proc.stdout or "", proc.stderr or ""
    except FileNotFoundError:
        return 127, "", f"{args[0]}: not installed"
    except subprocess.TimeoutExpired:
        return 124, "", f"{args[0]}: timeout"
    except OSError as exc:
        return 126, "", str(exc)


def query_hyprctl_monitors(runner=run_command) -> list[Monitor]:
    """Ask Hyprland for its monitors. Missing hyprctl or bad output -> []."""
    if runner is None:
        runner = run_command
    try:
        rc, out, _err = runner(["hyprctl", "-j", "monitors"], 2.0)
    except Exception:
        return []
    if rc != 0:
        return []
    return parse_monitors(out)


def format_scale(scale: float) -> str:
    value = clamp_scale(scale)
    if value == int(value):
        return str(int(value))
    return f"{value:g}"


def lua_monitor_call(monitor: Monitor, layout: str = "extended",
                     primary: Monitor | None = None) -> str:
    """Build the ``hl.monitor({...})`` Lua call for one secondary output."""
    if layout == "mirror" and primary is not None and primary.name != monitor.name:
        return (
            'hl.monitor({ output = "%s", mode = "preferred", position = "auto", '
            'scale = %s, mirror = "%s" })'
            % (monitor.name, format_scale(monitor.scale), primary.name)
        )
    position = "auto-right" if layout != "mirror" else "auto"
    return (
        'hl.monitor({ output = "%s", mode = "preferred", position = "%s", scale = %s })'
        % (monitor.name, position, format_scale(monitor.scale))
    )


def monitor_apply_commands(monitors: list[Monitor], layout: str = "extended") -> list[list[str]]:
    """Commands for the extra monitors. 0 or 1 monitor -> [] (nothing to do).

    Hyprland 0.55+ uses the Lua config parser, so the legacy
    ``hyprctl keyword monitor`` fails; ``hyprctl eval`` is used instead.
    """
    active = enabled_monitors(monitors)
    if len(active) < 2:
        return []
    primary = primary_monitor(active)
    if primary is None:
        return []
    kind = (layout or "extended").strip().lower()
    commands: list[list[str]] = []
    for monitor in active:
        if monitor.name == primary.name:
            continue
        commands.append(["hyprctl", "eval", lua_monitor_call(monitor, kind, primary)])
    return commands


def apply_layout(monitors: list[Monitor], layout: str = "extended", runner=run_command) -> int:
    """Apply the monitor layout. Returns the number of commands that succeeded."""
    if runner is None:
        runner = run_command
    applied = 0
    for command in monitor_apply_commands(monitors, layout):
        try:
            rc, _out, _err = runner(command, 5.0)
        except Exception:
            rc = 1
        if rc == 0:
            applied += 1
    return applied


# --- GTK helpers (functions take Gdk so this module imports no GTK) --------

def gdk_monitor_for_display(Gdk, monitor: Monitor | None):
    """Map a Hyprland monitor to the GDK monitor at the same logical centre."""
    if Gdk is None or monitor is None:
        return None
    display = Gdk.Display.get_default()
    if display is None:
        return None
    center_x, center_y = monitor.center()
    try:
        return display.get_monitor_at_point(center_x, center_y)
    except Exception:
        return None


def move_window_to_monitor(window, Gdk, monitor: Monitor | None,
                           size: tuple[int, int] | None = None) -> bool:
    """Move a floating window to the logical centre of the given monitor."""
    gdk_monitor = gdk_monitor_for_display(Gdk, monitor)
    if gdk_monitor is None or window is None:
        return False
    try:
        geometry = gdk_monitor.get_geometry()
        width, height = size if size is not None else window.get_size()
        x = int(geometry.x + max(0, (geometry.width - width) // 2))
        y = int(geometry.y + max(0, (geometry.height - height) // 2))
        window.move(x, y)
        return True
    except Exception:
        return False
