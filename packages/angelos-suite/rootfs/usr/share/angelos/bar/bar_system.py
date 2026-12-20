"""AngelOS! Bar - system probes and command execution.

Every external call goes through a runner function and every file read through
a reader function so tests can inject stubs (see tests/test_bar.py).
"""

from __future__ import annotations

import glob
import os
import shutil
import subprocess
from pathlib import Path

import bar_model as model
import bar_netbt as netbt
import monitors as monitor_util
from bar_model import (
    BatteryState, BluetoothState, BrightnessState, NetworkState, PowerProfileState,
    StatusState, VolumeState,
)

BASE_ENV = {**os.environ, "LC_ALL": "C", "LANG": "C"}


def default_runner(args: list[str], timeout: float = 3.0) -> tuple[int, str, str]:
    """Run a command and return (returncode, stdout, stderr)."""
    try:
        proc = subprocess.run(args, capture_output=True, text=True, timeout=timeout, env=BASE_ENV)
        return proc.returncode, proc.stdout or "", proc.stderr or ""
    except FileNotFoundError:
        return 127, "", f"{args[0]}: not installed"
    except subprocess.TimeoutExpired:
        return 124, "", f"{args[0]}: timeout"
    except OSError as exc:
        return 126, "", str(exc)


def spawn_detached(args: list[str]) -> bool:
    """Start a command in its own session without waiting for it."""
    try:
        subprocess.Popen(args, env=BASE_ENV, start_new_session=True,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         stdin=subprocess.DEVNULL)
        return True
    except (OSError, ValueError):
        return False


def default_reader(path: str) -> str:
    try:
        return Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


class SystemProbe:
    """Collects desktop status from NetworkManager, BlueZ, PipeWire and sysfs."""

    def __init__(self, runner=default_runner, reader=default_reader,
                 have=shutil.which, spawn=spawn_detached,
                 lister=glob.glob,
                 power_supply_glob: str = "/sys/class/power_supply/BAT*"):
        self._run = runner
        self._read = reader
        self._have = have
        self._spawn = spawn
        self._glob = lister
        self._power_supply_glob = power_supply_glob
        self.last_error = ""

    # --- commands ---------------------------------------------------------

    def execute(self, args: list[str], timeout: float = 4.0) -> bool:
        if not args:
            return False
        rc, _, err = self._run(args, timeout)
        self.last_error = "" if rc == 0 else err.strip()
        return rc == 0

    def launch(self, args: list[str]) -> bool:
        if not args:
            return False
        return bool(self._spawn(args))

    # --- probes -----------------------------------------------------------

    def monitors(self) -> list:
        """Outputs from `hyprctl -j monitors`; empty list when unavailable."""
        if not self._have("hyprctl"):
            return []
        rc, out, _ = self._run(["hyprctl", "-j", "monitors"], 3.0)
        if rc != 0:
            return []
        return monitor_util.load().parse_monitors(out)

    def probe_network(self) -> NetworkState:
        if not self._have("nmcli"):
            return NetworkState()
        rc, out, _ = self._run(["nmcli", "-t", "-f", "DEVICE,TYPE,STATE,CONNECTION",
                                "device", "status"])
        if rc != 0:
            return NetworkState()
        return model.parse_nmcli_devices(out)

    def wifi_enabled(self) -> bool:
        if not self._have("nmcli"):
            return False
        rc, out, _ = self._run(["nmcli", "radio", "wifi"])
        return rc == 0 and model.parse_radio_state(out)

    def bluetooth_enabled(self) -> bool:
        rc, out, _ = self._run(["bluetoothctl", "show"])
        return rc == 0 and model.parse_bluetooth_show(out)

    def _bt_audio_info(self, mac: str) -> tuple[str, int | None, bool]:
        if not self._have("pactl"):
            return "", None, False
        rc, out, _ = self._run(["pactl", "list", "cards"])
        if rc != 0:
            return "", None, False
        card = netbt.find_bt_card(netbt.parse_pactl_cards(out), mac)
        if card is None:
            return "", None, False
        volume: int | None = None
        muted = False
        if self._have("wpctl"):
            rc, out, _ = self._run(["wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@"])
            if rc == 0:
                volume, muted = netbt.parse_wpctl_volume(out)
        return card.active_profile, volume, muted

    def probe_bluetooth(self) -> BluetoothState:
        if not self._have("bluetoothctl"):
            return BluetoothState()
        rc, out, _ = self._run(["bluetoothctl", "show"])
        powered = rc == 0 and model.parse_bluetooth_show(out)
        connected = ""
        profile = ""
        volume: int | None = None
        muted = False
        if powered:
            rc2, out2, _ = self._run(["bluetoothctl", "devices", "Connected"])
            if rc2 == 0:
                found = netbt.parse_bt_devices(out2)
                if found:
                    mac, name = found[0]
                    connected = name or mac
                    profile, volume, muted = self._bt_audio_info(mac)
                else:
                    connected = model.parse_bluetooth_connected(out2)
        return BluetoothState(powered=powered, connected=connected,
                              profile=profile, volume=volume, muted=muted)

    def probe_volume(self) -> VolumeState:
        if not self._have("wpctl"):
            return VolumeState()
        rc, out, _ = self._run(["wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@"])
        if rc != 0:
            return VolumeState()
        percent, muted = model.parse_wpctl_volume(out)
        return VolumeState(percent=percent, muted=muted)

    def battery_paths(self) -> list[str]:
        return sorted(path for path in self._glob(self._power_supply_glob)
                      if self._read(os.path.join(path, "type")).strip().lower() == "battery")

    def probe_battery(self) -> BatteryState:
        for base in self.battery_paths():
            capacity = self._read(os.path.join(base, "capacity"))
            status = self._read(os.path.join(base, "status"))
            state = model.parse_battery(capacity, status)
            if not state.present:
                continue
            minutes = model.battery_time_minutes(
                status,
                self._read(os.path.join(base, "energy_now")),
                self._read(os.path.join(base, "energy_full")),
                self._read(os.path.join(base, "power_now")),
                self._read(os.path.join(base, "charge_now")),
                self._read(os.path.join(base, "charge_full")),
                self._read(os.path.join(base, "current_now")),
            )
            return BatteryState(percent=state.percent, charging=state.charging,
                                time_remaining_min=minutes)
        return BatteryState()

    def probe_brightness(self) -> BrightnessState:
        if not self._have("brightnessctl"):
            return BrightnessState()
        rc, out, _ = self._run(["brightnessctl", "-m"])
        if rc != 0:
            return BrightnessState()
        return BrightnessState(percent=model.parse_brightnessctl(out))

    def probe_power_profile(self) -> PowerProfileState:
        if not self._have("powerprofilesctl"):
            return PowerProfileState()
        if self._have("systemctl"):
            rc, out, _ = self._run(["systemctl", "is-active", "power-profiles-daemon"])
            if rc != 0 or out.strip() != "active":
                return PowerProfileState()
        rc, out, _ = self._run(["powerprofilesctl", "list"])
        if rc != 0:
            return PowerProfileState()
        choices, active = model.parse_powerprofiles_list(out)
        if not choices:
            return PowerProfileState()
        rc2, active_out, _ = self._run(["powerprofilesctl", "get"])
        if rc2 == 0:
            current = active_out.strip()
            if current in choices:
                active = current
        return PowerProfileState(available=True, active=active, choices=choices)

    def set_power_profile(self, profile: str) -> tuple[bool, str]:
        command = model.command_power_profile(profile)
        if not command:
            return False, f"Unknown power profile: {profile}"
        if not self._have("powerprofilesctl"):
            return False, "powerprofilesctl is not installed"
        ok = self.execute(command, timeout=6.0)
        if ok:
            return True, f"Power profile set to {model.power_profile_label(profile)}"
        return False, self.last_error or "powerprofilesctl failed"

    def probe_status(self) -> StatusState:
        return StatusState(
            network=self.probe_network(),
            bluetooth=self.probe_bluetooth(),
            volume=self.probe_volume(),
            battery=self.probe_battery(),
            brightness=self.probe_brightness(),
        )

    def probe_info(self) -> dict[str, str]:
        load1, load5, load15 = model.parse_loadavg(self._read("/proc/loadavg"))
        _, total_kb, mem_pct = model.parse_meminfo(self._read("/proc/meminfo"))
        uptime = model.parse_uptime(self._read("/proc/uptime"))
        return {
            "load": f"{load1:.2f}  {load5:.2f}  {load15:.2f}",
            "memory": f"{mem_pct}% of {total_kb // 1024 // 1024} GiB" if total_kb else "--",
            "uptime": model.format_uptime(uptime),
        }

    def workspaces(self) -> tuple[list[int], int]:
        if not self._have("hyprctl"):
            return [], 0
        rc1, out1, _ = self._run(["hyprctl", "-j", "workspaces"])
        rc2, out2, _ = self._run(["hyprctl", "-j", "activeworkspace"])
        if rc1 != 0:
            return [], 0
        return model.parse_hypr_workspaces(out1, out2 if rc2 == 0 else "{}")


def read_theme(env: dict[str, str] | None = None, themes_dir: str | Path = "/usr/share/angelos/themes"):
    """Load settings and resolve the current bar palette."""
    import bar_theme

    settings = bar_theme.load_settings(env)
    return bar_theme.resolve_theme(settings=settings, themes_dir=themes_dir, env=env)


def brightness_file(env: dict[str, str] | None = None) -> Path:
    import bar_theme

    return bar_theme.config_home(env) / "angelos" / "brightness"


def load_saved_brightness(env: dict[str, str] | None = None) -> int | None:
    """Read the last brightness percentage saved by the bar."""
    try:
        text = brightness_file(env).read_text(encoding="utf-8").strip()
    except OSError:
        return None
    try:
        value = int(text)
    except ValueError:
        return None
    if 1 <= value <= 100:
        return value
    return None


def save_brightness(percent: int, env: dict[str, str] | None = None) -> bool:
    """Persist the brightness percentage so the next start can restore it."""
    value = max(1, min(100, int(percent)))
    path = brightness_file(env)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"{value}\n", encoding="utf-8")
        return True
    except OSError:
        return False


def set_color_mode(mode: str, env: dict[str, str] | None = None) -> bool:
    """Persist COLOR_MODE in ~/.config/angelos/settings.conf."""
    import bar_theme

    path = bar_theme.settings_path(env)
    value = bar_theme.normalize_mode(mode)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else [
            "# AngelOS! user settings"]
        out: list[str] = []
        replaced = False
        for line in lines:
            if line.startswith("COLOR_MODE="):
                out.append(f"COLOR_MODE={value}")
                replaced = True
            else:
                out.append(line)
        if not replaced:
            out.append(f"COLOR_MODE={value}")
        path.write_text("\n".join(out).rstrip() + "\n", encoding="utf-8")
        return True
    except OSError:
        return False
