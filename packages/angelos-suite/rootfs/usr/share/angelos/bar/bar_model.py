"""AngelOS! Bar - pure formatting, parsing and state logic.

No GTK, no D-Bus and no subprocess calls live here so every rule can be
tested with plain Python and stubs (see tests/test_bar.py).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime

WEEKDAYS_SHORT = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
WEEKDAYS_LONG = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
MONTHS = [
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
]

# Nerd Font glyphs (JetBrainsMono Nerd Font is shipped with AngelOS!).
ICONS = {
    "wifi": "\uf1eb",
    "wifi-off": "\uf1eb",
    "lan": "\uf0e8",
    "network-off": "\uf127",
    "bt-on": "\uf293",
    "bt-off": "\uf293",
    "volume": "\uf028",
    "volume-mute": "\uf026",
    "battery-full": "\uf240",
    "battery-three": "\uf241",
    "battery-half": "\uf242",
    "battery-quarter": "\uf243",
    "battery-empty": "\uf244",
    "bolt": "\uf0e7",
    "power": "\uf011",
    "suspend": "\uf186",
    "lock": "\uf023",
    "logout": "\uf08b",
    "restart": "\uf021",
    "settings": "\uf013",
    "wifi-gear": "\uf1eb",
    "bt-gear": "\uf293",
    "audio": "\uf130",
    "brightness": "\uf185",
    "bell": "\uf0f3",
    "bell-off": "\uf0a2",
    "chevron-left": "\uf053",
    "chevron-right": "\uf054",
    "calendar": "\uf073",
    "cpu": "\uf2db",
    "memory": "\uf1c0",
    "clock": "\uf017",
    "close": "\uf00d",
}


# --- Clock and calendar ----------------------------------------------------

def format_clock(moment: datetime, seconds: bool = False, hour12: bool = False) -> str:
    if hour12:
        text = moment.strftime("%I:%M:%S" if seconds else "%I:%M")
        return text[1:] if text.startswith("0") else text
    return moment.strftime("%H:%M:%S" if seconds else "%H:%M")


def format_date(moment: datetime, style: str = "short") -> str:
    """Date for the bar: 'Sat, 19 Dec', long or ISO 8601."""
    if style == "iso":
        return moment.strftime("%Y-%m-%d")
    if style == "long":
        return format_long_date(moment)
    return f"{WEEKDAYS_SHORT[moment.weekday()]}, {moment.day} {MONTHS[moment.month - 1][:3]}"


def format_long_date(moment: datetime) -> str:
    """Long English date without relying on the system locale."""
    return (f"{WEEKDAYS_LONG[moment.weekday()]}, {moment.day} "
            f"{MONTHS[moment.month - 1]} {moment.year}")


def bar_clock_hour12(settings: dict[str, str]) -> bool:
    return str(settings.get("BAR_TIME_FORMAT", "24h")).strip().lower() == "12h"


def bar_date_style(settings: dict[str, str]) -> str:
    style = str(settings.get("BAR_DATE_FORMAT", "short")).strip().lower()
    return style if style in {"short", "long", "iso"} else "short"


def format_time_ago(timestamp: float, now: float) -> str:
    delta = max(0, int(now - timestamp))
    if delta < 45:
        return "now"
    if delta < 3600:
        return f"{max(1, delta // 60)}m"
    if delta < 86400:
        return f"{delta // 3600}h"
    return f"{delta // 86400}d"


def shift_month(year: int, month: int, delta: int) -> tuple[int, int]:
    index = (year * 12 + (month - 1)) + delta
    return index // 12, index % 12 + 1


def month_grid(year: int, month: int) -> list[list[int]]:
    """Calendar grid, Monday first. 0 marks a cell outside the month."""
    first = datetime(year, month, 1)
    leading = first.weekday()
    if month == 12:
        days = 31
    else:
        days = (datetime(year, month + 1, 1) - first).days
    cells: list[int] = [0] * leading + list(range(1, days + 1))
    while len(cells) % 7:
        cells.append(0)
    return [cells[i:i + 7] for i in range(0, len(cells), 7)]


def month_title(year: int, month: int) -> str:
    return f"{MONTHS[month - 1]} {year}"


# --- Raw command parsers ---------------------------------------------------

def parse_nmcli_devices(text: str) -> "NetworkState":
    """Parse `nmcli -t -f DEVICE,TYPE,STATE,CONNECTION device status`."""
    devices = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        parts = line.split(":")
        if len(parts) < 3:
            continue
        device, kind, state = parts[0], parts[1], parts[2]
        connection = parts[3] if len(parts) > 3 else ""
        connected = state.startswith("connected") and not state.startswith("disconnected")
        devices.append((device, kind, state, connection, connected))

    for device, kind, state, connection, connected in devices:
        if connected and kind == "wifi":
            return NetworkState(kind="wifi", connected=True, name=connection or device, available=True)
    for device, kind, state, connection, connected in devices:
        if connected and kind in {"ethernet", "802-3-ethernet"}:
            return NetworkState(kind="lan", connected=True, name=connection or device, available=True)
    has_wifi = any(kind == "wifi" for _, kind, _, _, _ in devices)
    if has_wifi:
        return NetworkState(kind="wifi", connected=False, name="", available=True)
    if devices:
        return NetworkState(kind="lan", connected=False, name="", available=True)
    return NetworkState(kind="none", connected=False, name="", available=False)


def parse_radio_state(text: str) -> bool:
    return text.strip().lower() == "enabled"


def parse_wpctl_volume(text: str) -> tuple[int | None, bool]:
    """Parse `wpctl get-volume @DEFAULT_AUDIO_SINK@` -> (percent, muted)."""
    match = re.search(r"Volume:\s*([0-9]+(?:\.[0-9]+)?)", text)
    if not match:
        return None, False
    percent = int(round(float(match.group(1)) * 100))
    percent = max(0, min(100, percent))
    return percent, "[MUTED]" in text.upper()


def parse_bluetooth_show(text: str) -> bool:
    for line in text.splitlines():
        key, _, value = line.partition(":")
        if key.strip().lower() == "powered":
            return value.strip().lower() in {"yes", "true", "on", "1"}
    return False


def parse_bluetooth_connected(text: str) -> str:
    """Parse `bluetoothctl devices Connected` -> name of the first device."""
    for line in text.splitlines():
        line = line.strip()
        if not line.startswith("Device "):
            continue
        parts = line.split(" ", 2)
        if len(parts) == 3 and parts[2].strip():
            return parts[2].strip()
    return ""


def bt_profile_label(profile: str) -> str:
    """Short English label for a PipeWire/BlueZ card profile name."""
    name = (profile or "").strip().lower().replace("_", "-")
    if name.startswith("a2dp-sink"):
        return "A2DP"
    if name.startswith("a2dp-source"):
        return "A2DP source"
    if name.startswith("headset-head-unit") or name in ("hsp-hfp", "headset"):
        return "HSP/HFP"
    if name == "off":
        return "Off"
    return profile.strip() if profile else ""


def parse_battery(capacity_text: str, status_text: str = "") -> "BatteryState":
    match = re.search(r"([0-9]{1,3})", capacity_text or "")
    if not match:
        return BatteryState(percent=None, charging=False)
    percent = max(0, min(100, int(match.group(1))))
    charging = status_text.strip().lower() in {"charging", "full"}
    return BatteryState(percent=percent, charging=charging)


def _positive_float(text: str) -> float | None:
    try:
        value = float((text or "").strip())
    except ValueError:
        return None
    return value if value > 0 else None


def battery_time_minutes(status_text: str, energy_now_text: str = "",
                         energy_full_text: str = "", power_now_text: str = "",
                         charge_now_text: str = "", charge_full_text: str = "",
                         current_now_text: str = "") -> int | None:
    """Return minutes until empty or full from sysfs energy/charge values."""
    status = (status_text or "").strip().lower()
    if status == "full":
        return 0
    charging = status == "charging"
    discharging = status == "discharging"
    if not (charging or discharging):
        return None
    now = _positive_float(energy_now_text)
    full = _positive_float(energy_full_text)
    rate = _positive_float(power_now_text)
    if now is None or rate is None or (charging and (full is None or full <= now)):
        now = _positive_float(charge_now_text)
        full = _positive_float(charge_full_text)
        rate = _positive_float(current_now_text)
    if now is None or full is None or rate is None:
        return None
    if discharging:
        if now > full:
            now = full
        minutes = now / rate * 60.0
    else:
        minutes = max(0.0, full - now) / rate * 60.0
    return max(0, int(round(minutes)))


def format_battery_time(minutes: int | None) -> str:
    if minutes is None:
        return ""
    total = max(0, int(minutes))
    hours, mins = divmod(total, 60)
    if hours:
        return f"{hours}h {mins:02d}m"
    return f"{mins}m"


def battery_summary(battery: "BatteryState") -> str:
    """Short text for tooltips and the control center, e.g. '78%, discharging, 2h 10m left'."""
    if not battery.present or battery.percent is None:
        return ""
    if battery.charging:
        state = "full" if battery.time_remaining_min == 0 else "charging"
    else:
        state = "discharging"
    parts = [f"{battery.percent}%", state]
    if battery.time_remaining_min is not None and battery.time_remaining_min > 0:
        rest = format_battery_time(battery.time_remaining_min)
        parts.append(f"{rest} to full" if battery.charging else f"{rest} left")
    return ", ".join(parts)


def parse_brightnessctl(text: str) -> int | None:
    """Parse `brightnessctl -m` -> 'device,class,current,max,42%'."""
    for line in reversed(text.strip().splitlines()):
        if not line.strip():
            continue
        last = line.split(",")[-1].strip()
        match = re.search(r"([0-9]{1,3})%", last)
        if match:
            return max(0, min(100, int(match.group(1))))
    return None


def parse_loadavg(text: str) -> tuple[float, float, float]:
    parts = text.split()
    try:
        return float(parts[0]), float(parts[1]), float(parts[2])
    except (IndexError, ValueError):
        return 0.0, 0.0, 0.0


def parse_meminfo(text: str) -> tuple[int, int, int]:
    """Return (used_kb, total_kb, used_percent) from /proc/meminfo."""
    values: dict[str, int] = {}
    for line in text.splitlines():
        key, _, rest = line.partition(":")
        match = re.search(r"([0-9]+)", rest)
        if match:
            values[key.strip()] = int(match.group(1))
    total = values.get("MemTotal", 0)
    if total <= 0:
        return 0, 0, 0
    available = values.get("MemAvailable")
    if available is None:
        available = values.get("MemFree", 0) + values.get("Buffers", 0) + values.get("Cached", 0)
    used = max(0, total - available)
    return used, total, int(round(used * 100 / total))


def parse_uptime(text: str) -> float:
    try:
        return float(text.split()[0])
    except (IndexError, ValueError):
        return 0.0


def format_uptime(seconds: float) -> str:
    total = max(0, int(seconds))
    days, rest = divmod(total, 86400)
    hours, rest = divmod(rest, 3600)
    minutes = rest // 60
    if days:
        return f"{days}d {hours}h"
    if hours:
        return f"{hours}h {minutes}m"
    return f"{minutes}m"


def parse_hypr_workspaces(workspaces_json: str, active_json: str) -> tuple[list[int], int]:
    """Return (workspace ids, active id) from hyprctl -j output."""
    ids: set[int] = set()
    try:
        data = json.loads(workspaces_json)
        for item in data if isinstance(data, list) else []:
            wid = item.get("id") if isinstance(item, dict) else None
            if isinstance(wid, int) and wid > 0:
                ids.add(wid)
    except (ValueError, TypeError):
        pass
    active = 0
    try:
        data = json.loads(active_json)
        if isinstance(data, dict) and isinstance(data.get("id"), int):
            active = data["id"]
    except (ValueError, TypeError):
        pass
    if active > 0:
        ids.add(active)
    if not ids:
        return list(range(1, 6)), 0
    return sorted(ids), active


# --- Status model ----------------------------------------------------------

@dataclass(frozen=True)
class NetworkState:
    kind: str = "none"          # wifi | lan | none
    connected: bool = False
    name: str = ""
    available: bool = False


@dataclass(frozen=True)
class BluetoothState:
    powered: bool = False
    connected: str = ""
    profile: str = ""
    volume: int | None = None
    muted: bool = False


@dataclass(frozen=True)
class VolumeState:
    percent: int | None = None
    muted: bool = False


@dataclass(frozen=True)
class BatteryState:
    percent: int | None = None
    charging: bool = False
    time_remaining_min: int | None = None

    @property
    def present(self) -> bool:
        return self.percent is not None


@dataclass(frozen=True)
class BatteryAlert:
    key: str
    percent: int
    message: str


class BatteryWarning:
    """Emit one low-battery alert per threshold until the battery charges or recovers."""

    def __init__(self, low: int = 20, critical: int = 10):
        self.low = max(1, min(99, int(low)))
        self.critical = max(1, min(self.low, int(critical)))
        self._fired: set[str] = set()

    def update(self, battery: BatteryState) -> BatteryAlert | None:
        if not battery.present or battery.percent is None:
            self._fired.clear()
            return None
        if battery.charging or battery.percent > self.low:
            self._fired.clear()
            return None
        if battery.percent <= self.critical and "critical" not in self._fired:
            self._fired.update({"low", "critical"})
            return BatteryAlert(
                "critical", battery.percent,
                f"Battery critical: {battery.percent}%. Connect the charger now.")
        if "low" not in self._fired:
            self._fired.add("low")
            return BatteryAlert(
                "low", battery.percent,
                f"Battery low: {battery.percent}%. Connect the charger.")
        return None


def battery_thresholds(settings: dict[str, str]) -> tuple[int, int]:
    """Return (warn, critical) thresholds from settings.conf."""
    def _int(key: str, default: int) -> int:
        try:
            return int(str(settings.get(key, default)).strip())
        except (TypeError, ValueError):
            return default

    low = max(1, min(99, _int("BATTERY_WARN_THRESHOLD", 20)))
    critical = max(1, min(low, _int("BATTERY_CRITICAL_THRESHOLD", 10)))
    return low, critical


@dataclass(frozen=True)
class PowerProfileState:
    available: bool = False
    active: str = ""
    choices: tuple[str, ...] = ()


POWER_PROFILE_CHOICES = [
    ("power-saver", "Saver"),
    ("balanced", "Balanced"),
    ("performance", "Performance"),
]


def parse_powerprofiles_list(text: str) -> tuple[tuple[str, ...], str]:
    """Parse `powerprofilesctl list` -> (choices in fixed order, active profile)."""
    known = [key for key, _ in POWER_PROFILE_CHOICES]
    found: list[str] = []
    active = ""
    for line in (text or "").splitlines():
        stripped = line.strip()
        if not stripped.endswith(":"):
            continue
        is_active = stripped.startswith("*")
        name = stripped.lstrip("*").strip().rstrip(":").strip()
        if name in known:
            if name not in found:
                found.append(name)
            if is_active:
                active = name
    return tuple(key for key in known if key in found), active


def power_profile_label(profile: str) -> str:
    for key, label in POWER_PROFILE_CHOICES:
        if key == profile:
            return label
    return profile


@dataclass(frozen=True)
class BrightnessState:
    percent: int | None = None

    @property
    def available(self) -> bool:
        return self.percent is not None


@dataclass(frozen=True)
class StatusState:
    network: NetworkState = field(default_factory=NetworkState)
    bluetooth: BluetoothState = field(default_factory=BluetoothState)
    volume: VolumeState = field(default_factory=VolumeState)
    battery: BatteryState = field(default_factory=BatteryState)
    brightness: BrightnessState = field(default_factory=BrightnessState)


@dataclass(frozen=True)
class StatusItem:
    id: str
    icon: str
    text: str
    tooltip: str
    active: bool = True
    level: str = "normal"       # normal | off | alert | critical


def _battery_icon(percent: int, charging: bool) -> str:
    if charging:
        return ICONS["bolt"]
    if percent >= 90:
        return ICONS["battery-full"]
    if percent >= 60:
        return ICONS["battery-three"]
    if percent >= 35:
        return ICONS["battery-half"]
    if percent >= 15:
        return ICONS["battery-quarter"]
    return ICONS["battery-empty"]


def status_items(state: StatusState) -> list[StatusItem]:
    """Build the right-hand status icons in display order."""
    items: list[StatusItem] = []

    net = state.network
    if net.kind == "wifi" and net.connected:
        items.append(StatusItem("network", ICONS["wifi"], net.name or "Wi-Fi",
                                f"Wi-Fi: {net.name}" if net.name else "Wi-Fi: connected", True))
    elif net.kind == "lan" and net.connected:
        items.append(StatusItem("network", ICONS["lan"], net.name or "Wired",
                                f"Wired: {net.name}" if net.name else "Wired: connected", True))
    elif net.kind == "wifi":
        items.append(StatusItem("network", ICONS["wifi-off"], "Offline",
                                "Wi-Fi: not connected", False, "off"))
    else:
        items.append(StatusItem("network", ICONS["network-off"], "Offline",
                                "Network: not connected", False, "off"))

    bt = state.bluetooth
    if bt.powered:
        label = bt.connected or "On"
        if bt.connected:
            if bt.profile:
                label += f" · {bt_profile_label(bt.profile)}"
            if bt.volume is not None:
                label += " · Muted" if bt.muted else f" · {bt.volume}%"
        tooltip = f"Bluetooth: {label}" if bt.connected else "Bluetooth: on"
        items.append(StatusItem("bluetooth", ICONS["bt-on"], label, tooltip, True))
    else:
        items.append(StatusItem("bluetooth", ICONS["bt-off"], "Off",
                                "Bluetooth: off", False, "off"))

    vol = state.volume
    if vol.percent is None:
        items.append(StatusItem("volume", ICONS["volume-mute"], "--",
                                "Volume: sink not available", False, "off"))
    elif vol.muted:
        items.append(StatusItem("volume", ICONS["volume-mute"], "Muted",
                                "Volume: muted", False, "off"))
    else:
        items.append(StatusItem("volume", ICONS["volume"], f"{vol.percent}%",
                                f"Volume: {vol.percent}%", True))

    bat = state.battery
    if bat.present and bat.percent is not None:
        level = "normal"
        if bat.percent <= 10:
            level = "critical"
        elif bat.percent <= 20 and not bat.charging:
            level = "alert"
        text = f"{bat.percent}%"
        tip = f"Battery: {battery_summary(bat)}"
        items.append(StatusItem("battery", _battery_icon(bat.percent, bat.charging),
                                text, tip, True, level))

    return items


def status_summary(state: StatusState) -> str:
    """Plain-text status line, used by --print-status and logs."""
    parts = []
    for item in status_items(state):
        parts.append(f"{item.id}={item.text}")
    if state.brightness.available:
        parts.append(f"brightness={state.brightness.percent}%")
    return " ".join(parts)


# --- Notifications ---------------------------------------------------------

@dataclass
class Notification:
    id: int
    app: str
    summary: str
    body: str = ""
    urgency: int = 1
    app_icon: str = ""
    timestamp: float = 0.0


class NotificationCenter:
    """In-process store behind the org.freedesktop.Notifications service."""

    def __init__(self, limit: int = 50):
        self.limit = limit
        self._items: list[Notification] = []
        self._next_id = 1

    def notify(self, app: str, summary: str, body: str = "", urgency: int = 1,
               replaces_id: int = 0, timestamp: float = 0.0,
               app_icon: str = "") -> int:
        replaced = self._take(replaces_id) if replaces_id else None
        nid = replaces_id if replaced is not None else self._next_id
        if replaced is None and not replaces_id:
            self._next_id += 1
        elif replaced is None:
            # Unknown replace id: keep it as the new id but advance the counter.
            nid = self._next_id
            self._next_id += 1
        urgency = max(0, min(2, int(urgency)))
        item = Notification(nid, app or "Application", summary or "", body or "",
                            urgency, app_icon or "", timestamp)
        self._items.insert(0, item)
        del self._items[self.limit:]
        return nid

    def _take(self, nid: int) -> Notification | None:
        for index, item in enumerate(self._items):
            if item.id == nid:
                return self._items.pop(index)
        return None

    def close(self, nid: int) -> bool:
        return self._take(nid) is not None

    def clear(self) -> None:
        self._items.clear()

    def items(self) -> list[Notification]:
        return list(self._items)

    def count(self) -> int:
        return len(self._items)


# --- Menu / overlay state --------------------------------------------------

class MenuState:
    """Tracks which overlay is visible. Only one overlay is open at a time."""

    def __init__(self) -> None:
        self.open: str | None = None

    def toggle(self, name: str) -> str | None:
        self.open = None if self.open == name else name
        return self.open

    def show(self, name: str) -> None:
        self.open = name

    def close(self) -> None:
        self.open = None

    def escape(self) -> bool:
        """Close the open overlay. Returns True when something was closed."""
        if self.open is None:
            return False
        self.open = None
        return True

    def is_open(self, name: str) -> bool:
        return self.open == name


# --- Commands (pure builders, executed by bar_system) ----------------------

POWER_ACTIONS = [
    ("lock", "Lock", "lock"),
    ("logout", "Log out", "logout"),
    ("suspend", "Suspend", "suspend"),
    ("reboot", "Restart", "restart"),
    ("shutdown", "Power off", "power"),
]

POWER_PROMPTS = {
    "lock": "Lock the screen?",
    "logout": "Log out of this session?",
    "suspend": "Suspend the computer?",
    "reboot": "Restart the computer?",
    "shutdown": "Power off the computer?",
}


def power_prompt(action: str) -> str:
    return POWER_PROMPTS.get(action, "Continue?")


def power_label(action: str) -> str:
    for key, label, _icon in POWER_ACTIONS:
        if key == action:
            return label
    return action


class PowerConfirmation:
    """Two-step guard for session/power actions. A command only leaves after confirm()."""

    def __init__(self) -> None:
        self.pending: str | None = None

    def request(self, action: str) -> str:
        """Remember the action and return its prompt; run nothing."""
        if not command_power(action):
            self.pending = None
            return ""
        self.pending = action
        return power_prompt(action)

    def cancel(self) -> None:
        self.pending = None

    def confirm(self, action: str | None = None) -> list[str]:
        """Return the command for the pending action, or [] when nothing matches."""
        if self.pending is None:
            return []
        if action is not None and action != self.pending:
            return []
        command = command_power(self.pending)
        self.pending = None
        return command

TUI_ACTIONS = [
    ("settings", "Settings", "settings", "settings"),
    ("network", "Network", "wifi-gear", "net"),
    ("bluetooth", "Bluetooth", "bt-gear", "bt"),
    ("audio", "Audio", "audio", "audio"),
]

VOLUME_STEP = 5


def command_wifi(enabled: bool) -> list[str]:
    return ["nmcli", "radio", "wifi", "on" if enabled else "off"]


def command_bluetooth(enabled: bool) -> list[str]:
    return ["bluetoothctl", "power", "on" if enabled else "off"]


def command_volume(percent: int) -> list[str]:
    value = max(0, min(100, int(percent)))
    return ["wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", f"{value}%"]


def command_mute_toggle() -> list[str]:
    return ["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "toggle"]


def command_brightness(percent: int) -> list[str]:
    value = max(1, min(100, int(percent)))
    return ["brightnessctl", "set", f"{value}%"]


def command_power_profile(profile: str) -> list[str]:
    if profile not in {key for key, _label in POWER_PROFILE_CHOICES}:
        return []
    return ["powerprofilesctl", "set", profile]


def command_power(action: str) -> list[str]:
    return {
        "lock": ["loginctl", "lock-session"],
        "logout": ["hyprctl", "dispatch", "exit"],
        "suspend": ["systemctl", "suspend"],
        "reboot": ["systemctl", "reboot"],
        "shutdown": ["systemctl", "poweroff"],
    }.get(action, [])


TUI_TITLES = {
    "settings": "AngelOS! Settings",
    "net": "AngelOS! Network",
    "bt": "AngelOS! Bluetooth",
    "audio": "AngelOS! Audio",
    "center": "AngelOS! Control Center",
}


def command_open_tui(app: str) -> list[str]:
    """Open one of the existing TUI apps in kitty (same pattern as keybinds)."""
    title = TUI_TITLES.get(app, f"AngelOS! {app}")
    return ["kitty", "--class", "angel-portal", "--title", title, "-e", "angel", app]


def command_workspace(workspace: int) -> list[str]:
    return ["hyprctl", "dispatch", "workspace", str(int(workspace))]
