#!/usr/bin/env python3
"""AngelOS! system monitor (`angel top`, `angel-sysmon`).

Reads CPU, memory, temperatures, battery, network, disk usage and the top
processes directly from /proc and /sys with the Python standard library only.
No psutil or other third-party modules are needed.

The proc and sys roots can be replaced for tests through the environment
variables ANGELOS_PROC_ROOT and ANGELOS_SYS_ROOT, or through the proc_dir and
sys_dir arguments of SysMon.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import signal
import sys
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path

VERSION = "1.0"
TEMP_WARN_C = 90.0
RAM_WARN_PERCENT = 90.0
DEFAULT_TOP = 10
DEFAULT_INTERVAL = 2.0

CPU_FIELDS = 8  # user nice system idle iowait irq softirq steal
REAL_FILESYSTEMS = {
    "ext2", "ext3", "ext4", "btrfs", "xfs", "vfat", "exfat", "ntfs",
    "ntfs3", "f2fs", "fuseblk", "jfs", "reiserfs", "zfs",
}


def proc_root() -> Path:
    return Path(os.environ.get("ANGELOS_PROC_ROOT") or "/proc")


def sys_root() -> Path:
    return Path(os.environ.get("ANGELOS_SYS_ROOT") or "/sys")


def read_text(path: Path | str) -> str:
    try:
        return Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


# --- CPU -------------------------------------------------------------------

def parse_cpu_stat(text: str) -> tuple[tuple[int, ...] | None, dict[int, tuple[int, ...]]]:
    """Parse /proc/stat into (total times, {core index: times})."""
    total: tuple[int, ...] | None = None
    cores: dict[int, tuple[int, ...]] = {}
    for line in (text or "").splitlines():
        parts = line.split()
        if not parts:
            continue
        name = parts[0]
        if name == "cpu":
            total = _cpu_values(parts[1:])
        elif name.startswith("cpu") and name[3:].isdigit():
            cores[int(name[3:])] = _cpu_values(parts[1:])
    return total, cores


def _cpu_values(parts: list[str]) -> tuple[int, ...]:
    values: list[int] = []
    for index in range(CPU_FIELDS):
        try:
            values.append(int(parts[index]))
        except (IndexError, ValueError):
            values.append(0)
    return tuple(values)


def _cpu_busy_total(values: tuple[int, ...] | None) -> tuple[int, int]:
    if not values:
        return 0, 0
    padded = list(values) + [0] * (CPU_FIELDS - len(values))
    idle_all = padded[3] + padded[4]
    total = sum(padded[:CPU_FIELDS])
    return total - idle_all, total


def cpu_usage(before: tuple[int, ...] | None, after: tuple[int, ...] | None) -> float:
    """Usage percentage between two /proc/stat samples."""
    before_busy, before_total = _cpu_busy_total(before)
    after_busy, after_total = _cpu_busy_total(after)
    delta_total = after_total - before_total
    delta_busy = after_busy - before_busy
    if delta_total <= 0:
        return 0.0
    percent = delta_busy * 100.0 / delta_total
    return round(max(0.0, min(100.0, percent)), 1)


@dataclass(frozen=True)
class CpuInfo:
    percent: float = 0.0
    per_core: tuple[float, ...] = ()

    @property
    def count(self) -> int:
        return len(self.per_core)


def compute_cpu(before: tuple[tuple[int, ...] | None, dict[int, tuple[int, ...]]],
                after: tuple[tuple[int, ...] | None, dict[int, tuple[int, ...]]]) -> CpuInfo:
    total = cpu_usage(before[0], after[0])
    per_core = []
    for index in sorted(after[1]):
        per_core.append(cpu_usage(before[1].get(index), after[1][index]))
    return CpuInfo(percent=total, per_core=tuple(per_core))


# --- Memory ----------------------------------------------------------------

@dataclass(frozen=True)
class MemoryInfo:
    total_kb: int = 0
    used_kb: int = 0
    available_kb: int = 0
    percent: float = 0.0
    swap_total_kb: int = 0
    swap_used_kb: int = 0
    swap_percent: float = 0.0


def parse_meminfo(text: str) -> MemoryInfo:
    values: dict[str, int] = {}
    for line in (text or "").splitlines():
        key, _, rest = line.partition(":")
        match = re.search(r"([0-9]+)", rest)
        if match:
            values[key.strip()] = int(match.group(1))
    total = values.get("MemTotal", 0)
    if total <= 0:
        return MemoryInfo()
    available = values.get("MemAvailable")
    if available is None:
        available = (values.get("MemFree", 0) + values.get("Buffers", 0)
                     + values.get("Cached", 0))
    available = max(0, min(total, available))
    used = total - available
    percent = round(used * 100.0 / total, 1)
    swap_total = values.get("SwapTotal", 0)
    swap_free = values.get("SwapFree", 0)
    swap_used = max(0, swap_total - swap_free)
    swap_percent = round(swap_used * 100.0 / swap_total, 1) if swap_total > 0 else 0.0
    return MemoryInfo(total_kb=total, used_kb=used, available_kb=available,
                      percent=percent, swap_total_kb=swap_total,
                      swap_used_kb=swap_used, swap_percent=swap_percent)


# --- Temperatures ----------------------------------------------------------

@dataclass(frozen=True)
class Temperature:
    label: str
    celsius: float


def _normalize_temperature(raw: float) -> float | None:
    if raw >= 1000.0:
        raw = raw / 1000.0
    if raw < -40.0 or raw > 200.0:
        return None
    return round(raw, 1)


def _read_temperature_file(path: Path) -> float | None:
    text = read_text(path).strip()
    if not text:
        return None
    try:
        value = float(text.split()[0])
    except (ValueError, IndexError):
        return None
    return _normalize_temperature(value)


def read_temperatures(sys_dir: Path | str | None = None) -> list[Temperature]:
    """Read hwmon and thermal_zone sensors; returns [] when none are readable."""
    root = Path(sys_dir) if sys_dir is not None else sys_root()
    found: list[Temperature] = []
    hwmon_root = root / "class" / "hwmon"
    try:
        hwmon_dirs = sorted(hwmon_root.glob("hwmon*"))
    except OSError:
        hwmon_dirs = []
    for entry in hwmon_dirs:
        if not entry.is_dir():
            continue
        chip = read_text(entry / "name").strip() or entry.name
        inputs = sorted(entry.glob("temp*_input"))
        for input_path in inputs:
            match = re.match(r"temp(\d+)_input$", input_path.name)
            if not match:
                continue
            celsius = _read_temperature_file(input_path)
            if celsius is None:
                continue
            label = read_text(entry / f"temp{match.group(1)}_label").strip() or chip
            found.append(Temperature(label=label, celsius=celsius))
    thermal_root = root / "class" / "thermal"
    try:
        thermal_zones = sorted(thermal_root.glob("thermal_zone*"))
    except OSError:
        thermal_zones = []
    for zone in thermal_zones:
        if not zone.is_dir():
            continue
        celsius = _read_temperature_file(zone / "temp")
        if celsius is None:
            continue
        label = read_text(zone / "type").strip() or zone.name
        found.append(Temperature(label=label, celsius=celsius))
    found.sort(key=lambda item: (item.label.lower(), item.celsius))
    return found


def hottest_temperature(temperatures: list[Temperature] | tuple[Temperature, ...]) -> Temperature | None:
    if not temperatures:
        return None
    return max(temperatures, key=lambda item: item.celsius)


# --- Battery ---------------------------------------------------------------

@dataclass(frozen=True)
class BatteryInfo:
    name: str
    percent: int | None = None
    status: str = ""
    charging: bool = False
    time_remaining_min: int | None = None


def _positive_float(text: str) -> float | None:
    try:
        value = float((text or "").strip())
    except ValueError:
        return None
    return value if value > 0 else None


def _battery_minutes(status: str, values: dict[str, str]) -> int | None:
    status = status.lower()
    if status == "full":
        return 0
    if status not in {"charging", "discharging"}:
        return None
    now = _positive_float(values.get("energy_now", ""))
    full = _positive_float(values.get("energy_full", ""))
    rate = _positive_float(values.get("power_now", ""))
    if now is None or rate is None or (status == "charging" and (full is None or full <= now)):
        now = _positive_float(values.get("charge_now", ""))
        full = _positive_float(values.get("charge_full", ""))
        rate = _positive_float(values.get("current_now", ""))
    if now is None or full is None or rate is None:
        return None
    if status == "discharging":
        now = min(now, full)
        minutes = now / rate * 60.0
    else:
        minutes = max(0.0, full - now) / rate * 60.0
    return max(0, int(round(minutes)))


def read_battery(sys_dir: Path | str | None = None) -> BatteryInfo | None:
    root = Path(sys_dir) if sys_dir is not None else sys_root()
    supply = root / "class" / "power_supply"
    try:
        entries = sorted(supply.iterdir())
    except OSError:
        return None
    for entry in entries:
        if not entry.is_dir():
            continue
        kind = read_text(entry / "type").strip().lower()
        if kind != "battery":
            continue
        capacity_text = read_text(entry / "capacity").strip()
        match = re.search(r"([0-9]{1,3})", capacity_text)
        percent = max(0, min(100, int(match.group(1)))) if match else None
        status = read_text(entry / "status").strip()
        status_lower = status.lower()
        charging = status_lower in {"charging", "full"}
        values = {
            key: read_text(entry / key)
            for key in ("energy_now", "energy_full", "power_now",
                        "charge_now", "charge_full", "current_now")
        }
        minutes = _battery_minutes(status_lower, values)
        return BatteryInfo(name=entry.name, percent=percent, status=status,
                           charging=charging, time_remaining_min=minutes)
    return None


# --- Network ---------------------------------------------------------------

@dataclass(frozen=True)
class NetifInfo:
    name: str
    state: str = "unknown"
    carrier: bool = False


def read_network(sys_dir: Path | str | None = None) -> list[NetifInfo]:
    root = Path(sys_dir) if sys_dir is not None else sys_root()
    net_root = root / "class" / "net"
    try:
        entries = sorted(net_root.iterdir())
    except OSError:
        return []
    result: list[NetifInfo] = []
    for entry in entries:
        if not entry.is_dir() or entry.name == "lo":
            continue
        state = read_text(entry / "operstate").strip() or "unknown"
        carrier = read_text(entry / "carrier").strip() == "1"
        result.append(NetifInfo(name=entry.name, state=state, carrier=carrier))
    return result


# --- Disks -----------------------------------------------------------------

@dataclass(frozen=True)
class DiskInfo:
    mount: str
    device: str
    fstype: str
    total_bytes: int = 0
    used_bytes: int = 0
    percent: float = 0.0


def _unescape_mount(text: str) -> str:
    return re.sub(r"\\([0-7]{3})", lambda m: chr(int(m.group(1), 8)), text)


def read_mounts(proc_dir: Path | str | None = None) -> list[tuple[str, str, str]]:
    root = Path(proc_dir) if proc_dir is not None else proc_root()
    text = read_text(root / "mounts")
    mounts: list[tuple[str, str, str]] = []
    for line in text.splitlines():
        parts = line.split()
        if len(parts) < 3:
            continue
        device, mount, fstype = parts[0], _unescape_mount(parts[1]), parts[2]
        mounts.append((device, mount, fstype))
    return mounts


def read_disks(proc_dir: Path | str | None = None, statvfs_fn=None) -> list[DiskInfo]:
    statvfs_fn = statvfs_fn or os.statvfs
    result: list[DiskInfo] = []
    seen: set[str] = set()
    for device, mount, fstype in read_mounts(proc_dir):
        if fstype not in REAL_FILESYSTEMS or mount in seen:
            continue
        if device.startswith("/dev/loop"):
            continue
        seen.add(mount)
        try:
            stats = statvfs_fn(mount)
        except OSError:
            continue
        try:
            block_size = getattr(stats, "f_frsize", 0) or getattr(stats, "f_bsize", 0)
            total = int(stats.f_blocks) * int(block_size)
            free = int(stats.f_bfree) * int(block_size)
            if total <= 0:
                continue
            used = max(0, total - free)
            percent = round(used * 100.0 / total, 1)
        except (TypeError, ValueError, AttributeError):
            continue
        result.append(DiskInfo(mount=mount, device=device, fstype=fstype,
                               total_bytes=total, used_bytes=used, percent=percent))
    return result


# --- Processes -------------------------------------------------------------

@dataclass(frozen=True)
class ProcessInfo:
    pid: int
    name: str
    rss_kb: int = 0
    cpu_percent: float = 0.0
    user: str = ""
    ticks: int = field(default=0, repr=False, compare=False)


def _clock_ticks() -> int:
    try:
        value = int(os.sysconf("SC_CLK_TCK"))
        return value if value > 0 else 100
    except (ValueError, OSError, AttributeError):
        return 100


def _page_size() -> int:
    try:
        value = int(os.sysconf("SC_PAGE_SIZE"))
        return value if value > 0 else 4096
    except (ValueError, OSError, AttributeError):
        return 4096


def _user_name(uid: int) -> str:
    try:
        import pwd
        return pwd.getpwuid(uid).pw_name
    except (KeyError, ImportError, OSError):
        return str(uid)


def parse_process_stat(text: str) -> tuple[int, str, int, int, int] | None:
    """Return (pid, comm, utime, stime, rss_pages) from /proc/<pid>/stat."""
    if not text:
        return None
    open_index = text.find("(")
    close_index = text.rfind(")")
    if open_index < 0 or close_index <= open_index:
        return None
    try:
        pid = int(text[:open_index].strip())
    except ValueError:
        return None
    name = text[open_index + 1:close_index]
    rest = text[close_index + 2:].split()
    try:
        utime = int(rest[11])
        stime = int(rest[12])
        rss_pages = int(rest[21])
    except (IndexError, ValueError):
        return None
    return pid, name, utime, stime, max(0, rss_pages)


def read_processes(proc_dir: Path | str | None = None,
                   previous_ticks: dict[int, int] | None = None,
                   delta_seconds: float | None = None,
                   uptime: float = 0.0) -> tuple[list[ProcessInfo], dict[int, int]]:
    root = Path(proc_dir) if proc_dir is not None else proc_root()
    tck = _clock_ticks()
    page_kb = _page_size() // 1024
    previous_ticks = previous_ticks or {}
    processes: list[ProcessInfo] = []
    ticks_map: dict[int, int] = {}
    try:
        entries = list(root.iterdir())
    except OSError:
        return processes, ticks_map
    for entry in entries:
        if not entry.is_dir() or not entry.name.isdigit():
            continue
        parsed = parse_process_stat(read_text(entry / "stat"))
        if parsed is None:
            continue
        pid, name, utime, stime, rss_pages = parsed
        ticks = utime + stime
        rss_kb = rss_pages * page_kb
        user = ""
        status_text = read_text(entry / "status")
        for line in status_text.splitlines():
            if line.startswith("VmRSS:"):
                match = re.search(r"([0-9]+)", line)
                if match:
                    rss_kb = int(match.group(1))
            elif line.startswith("Uid:"):
                parts = line.split()
                if len(parts) >= 2:
                    try:
                        user = _user_name(int(parts[1]))
                    except ValueError:
                        user = parts[1]
        if previous_ticks and delta_seconds and delta_seconds > 0 and pid in previous_ticks:
            cpu_percent = (ticks - previous_ticks[pid]) / tck / delta_seconds * 100.0
        elif uptime > 0:
            cpu_percent = ticks / tck / uptime * 100.0
        else:
            cpu_percent = 0.0
        cpu_percent = round(max(0.0, cpu_percent), 1)
        processes.append(ProcessInfo(pid=pid, name=name, rss_kb=rss_kb,
                                     cpu_percent=cpu_percent, user=user, ticks=ticks))
        ticks_map[pid] = ticks
    return processes, ticks_map


def top_by_memory(processes: list[ProcessInfo], limit: int = DEFAULT_TOP) -> list[ProcessInfo]:
    ordered = sorted(processes, key=lambda proc: (-proc.rss_kb, -proc.cpu_percent, proc.pid))
    return ordered[:max(0, int(limit))]


def top_by_cpu(processes: list[ProcessInfo], limit: int = DEFAULT_TOP) -> list[ProcessInfo]:
    ordered = sorted(processes, key=lambda proc: (-proc.cpu_percent, -proc.rss_kb, proc.pid))
    return ordered[:max(0, int(limit))]


# --- Warnings --------------------------------------------------------------

class ThresholdWatcher:
    """Emit one warning per threshold crossing, not on every sample."""

    def __init__(self, temp_limit: float = TEMP_WARN_C,
                 ram_limit: float = RAM_WARN_PERCENT):
        self.temp_limit = float(temp_limit)
        self.ram_limit = float(ram_limit)
        self._temp_active = False
        self._ram_active = False

    def update(self, memory_percent: float,
               temperatures: list[Temperature] | tuple[Temperature, ...]) -> list[str]:
        messages: list[str] = []
        hottest = hottest_temperature(temperatures)
        if hottest is not None and hottest.celsius > self.temp_limit:
            if not self._temp_active:
                self._temp_active = True
                messages.append(
                    f"High temperature: {hottest.celsius:.0f} C is above "
                    f"{self.temp_limit:.0f} C ({hottest.label}).")
        else:
            self._temp_active = False
        if memory_percent > self.ram_limit:
            if not self._ram_active:
                self._ram_active = True
                messages.append(
                    f"High memory use: {memory_percent:.0f}% RAM used, above "
                    f"{self.ram_limit:.0f}%.")
        else:
            self._ram_active = False
        return messages


# --- Snapshot --------------------------------------------------------------

@dataclass(frozen=True)
class Snapshot:
    timestamp: float
    cpu: CpuInfo = field(default_factory=CpuInfo)
    memory: MemoryInfo = field(default_factory=MemoryInfo)
    temperatures: tuple[Temperature, ...] = ()
    battery: BatteryInfo | None = None
    network: tuple[NetifInfo, ...] = ()
    disks: tuple[DiskInfo, ...] = ()
    top_memory: tuple[ProcessInfo, ...] = ()
    top_cpu: tuple[ProcessInfo, ...] = ()
    alerts: tuple[str, ...] = ()


class SysMon:
    """Collects one system snapshot per collect() call from /proc and /sys."""

    def __init__(self, proc_dir: Path | str | None = None,
                 sys_dir: Path | str | None = None,
                 top_n: int = DEFAULT_TOP,
                 clock=time.monotonic,
                 statvfs_fn=None,
                 temp_limit: float = TEMP_WARN_C,
                 ram_limit: float = RAM_WARN_PERCENT):
        self.proc_dir = Path(proc_dir) if proc_dir is not None else proc_root()
        self.sys_dir = Path(sys_dir) if sys_dir is not None else sys_root()
        self.top_n = max(1, int(top_n))
        self._clock = clock
        self._statvfs = statvfs_fn or os.statvfs
        self._prev_cpu = None
        self._prev_ticks: dict[int, int] = {}
        self._prev_time: float | None = None
        self.watcher = ThresholdWatcher(temp_limit=temp_limit, ram_limit=ram_limit)

    def collect(self) -> Snapshot:
        now = self._clock()
        cpu_text = read_text(self.proc_dir / "stat")
        cpu_sample = parse_cpu_stat(cpu_text)
        cpu = compute_cpu(self._prev_cpu, cpu_sample) if self._prev_cpu else CpuInfo()
        self._prev_cpu = cpu_sample

        memory = parse_meminfo(read_text(self.proc_dir / "meminfo"))
        temperatures = tuple(read_temperatures(self.sys_dir))
        battery = read_battery(self.sys_dir)
        network = tuple(read_network(self.sys_dir))
        disks = tuple(read_disks(self.proc_dir, self._statvfs))

        uptime_text = read_text(self.proc_dir / "uptime").split()
        try:
            uptime = float(uptime_text[0])
        except (IndexError, ValueError):
            uptime = 0.0
        delta = None
        if self._prev_time is not None:
            delta = max(0.0, now - self._prev_time)
        processes, ticks_map = read_processes(
            self.proc_dir, previous_ticks=self._prev_ticks,
            delta_seconds=delta, uptime=uptime)
        self._prev_ticks = ticks_map
        self._prev_time = now

        top_memory = tuple(top_by_memory(processes, self.top_n))
        top_cpu = tuple(top_by_cpu(processes, self.top_n))
        alerts = tuple(self.watcher.update(memory.percent, temperatures))
        return Snapshot(
            timestamp=time.time(), cpu=cpu, memory=memory,
            temperatures=temperatures, battery=battery, network=network,
            disks=disks, top_memory=top_memory, top_cpu=top_cpu, alerts=alerts)


def snapshot_to_dict(snapshot: Snapshot) -> dict:
    data = asdict(snapshot)
    for key in ("top_memory", "top_cpu"):
        for item in data.get(key, []):
            item.pop("ticks", None)
    return data


# --- Process termination guard ---------------------------------------------

def kill_refusal(pid: int, self_pid: int | None = None) -> str:
    """Return an English refusal reason, or '' when the PID may be signalled."""
    try:
        pid_int = int(pid)
    except (TypeError, ValueError):
        return "Invalid PID."
    if pid_int <= 0:
        return "Invalid PID."
    if pid_int == 1:
        return "Refusing to stop PID 1."
    if self_pid is None:
        self_pid = os.getpid()
    if pid_int == int(self_pid):
        return "Refusing to stop this monitor's own process."
    return ""


def kill_allowed(pid: int, self_pid: int | None = None) -> tuple[bool, str]:
    reason = kill_refusal(pid, self_pid=self_pid)
    return (not reason), reason


def signal_process(pid: int, sig: int = signal.SIGTERM,
                   self_pid: int | None = None,
                   killer=os.kill) -> tuple[bool, str]:
    reason = kill_refusal(pid, self_pid=self_pid)
    if reason:
        return False, reason
    try:
        killer(int(pid), sig)
    except ProcessLookupError:
        return False, f"Process {pid} does not exist."
    except PermissionError:
        return False, f"Not allowed to signal process {pid}."
    except OSError as exc:
        return False, f"Could not signal process {pid}: {exc}"
    try:
        name = signal.Signals(sig).name
    except ValueError:
        name = str(sig)
    return True, f"Sent {name} to process {pid}."


def pid_alive(pid: int) -> bool:
    try:
        os.kill(int(pid), 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


# --- Text output -----------------------------------------------------------

def _bar(percent: float, width: int = 20) -> str:
    value = max(0.0, min(100.0, float(percent)))
    filled = int(round(value * width / 100.0))
    return "#" * filled + "-" * (width - filled)


def _gib(kb: int) -> float:
    return kb / (1024.0 * 1024.0)


def _gib_bytes(value: int) -> float:
    return value / (1024.0 ** 3)


def _format_duration(minutes: int | None) -> str:
    if minutes is None:
        return ""
    hours, mins = divmod(max(0, int(minutes)), 60)
    return f"{hours}h {mins:02d}m" if hours else f"{mins}m"


def _format_temperature(temp: Temperature) -> str:
    return f"{temp.celsius:.0f} C ({temp.label})"


def format_snapshot(snapshot: Snapshot, top_n: int | None = None) -> str:
    lines: list[str] = []
    stamp = datetime.fromtimestamp(snapshot.timestamp).strftime("%H:%M:%S")
    lines.append(f"AngelOS! System Monitor   {stamp}")
    cpu = snapshot.cpu
    lines.append(f"CPU   {cpu.percent:5.1f}% [{_bar(cpu.percent)}]  {cpu.count} cores")
    if cpu.per_core:
        cores = " ".join(f"{value:.0f}%" for value in cpu.per_core)
        lines.append(f"Cores {cores}")
    mem = snapshot.memory
    if mem.total_kb > 0:
        lines.append(
            f"RAM   {mem.percent:5.1f}% [{_bar(mem.percent)}]  "
            f"{_gib(mem.used_kb):.1f} / {_gib(mem.total_kb):.1f} GiB")
    else:
        lines.append("RAM   --")
    if mem.swap_total_kb > 0:
        lines.append(
            f"Swap  {mem.swap_percent:5.1f}%  {_gib(mem.swap_used_kb):.1f} / "
            f"{_gib(mem.swap_total_kb):.1f} GiB")
    else:
        lines.append("Swap  --")
    if snapshot.temperatures:
        temps = ", ".join(_format_temperature(temp) for temp in snapshot.temperatures)
        lines.append(f"Temp  {temps}")
    else:
        lines.append("Temp  no sensors")
    battery = snapshot.battery
    if battery is None:
        lines.append("Battery  none")
    else:
        parts = []
        if battery.percent is not None:
            parts.append(f"{battery.percent}%")
        if battery.status:
            parts.append(battery.status.lower())
        if battery.time_remaining_min is not None and battery.time_remaining_min > 0:
            rest = _format_duration(battery.time_remaining_min)
            parts.append(f"{rest} to full" if battery.charging else f"{rest} left")
        lines.append("Battery  " + (", ".join(parts) if parts else "unknown"))
    if snapshot.network:
        nets = ", ".join(f"{net.name}: {net.state}" for net in snapshot.network)
        lines.append(f"Network  {nets}")
    else:
        lines.append("Network  none")
    if snapshot.disks:
        for disk in snapshot.disks:
            lines.append(
                f"Disk  {disk.mount:<8} {disk.percent:5.1f}% used  "
                f"{_gib_bytes(disk.used_bytes):.1f} / "
                f"{_gib_bytes(disk.total_bytes):.1f} GiB  ({disk.fstype})")
    else:
        lines.append("Disk  none")
    limit = top_n if top_n is not None else max(len(snapshot.top_memory), len(snapshot.top_cpu))
    lines.append("")
    lines.append(f"Top {limit} processes by RAM:")
    lines.append(f"  {'PID':>7}  {'RSS MiB':>8}  {'CPU%':>6}  {'USER':<10}  NAME")
    for proc in snapshot.top_memory[:limit]:
        lines.append(
            f"  {proc.pid:>7}  {proc.rss_kb / 1024.0:>8.1f}  {proc.cpu_percent:>6.1f}  "
            f"{proc.user[:10]:<10}  {proc.name}")
    lines.append("")
    lines.append(f"Top {limit} processes by CPU:")
    lines.append(f"  {'PID':>7}  {'CPU%':>6}  {'RSS MiB':>8}  {'USER':<10}  NAME")
    for proc in snapshot.top_cpu[:limit]:
        lines.append(
            f"  {proc.pid:>7}  {proc.cpu_percent:>6.1f}  {proc.rss_kb / 1024.0:>8.1f}  "
            f"{proc.user[:10]:<10}  {proc.name}")
    if snapshot.alerts:
        lines.append("")
        for message in snapshot.alerts:
            lines.append(f"WARNING: {message}")
    return "\n".join(lines)


# --- Command line ----------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="angel top",
        description="AngelOS! system monitor (reads /proc and /sys, no extra packages).",
    )
    parser.add_argument("--json", action="store_true",
                        help="print one snapshot as JSON and exit")
    parser.add_argument("--once", action="store_true",
                        help="print one snapshot and exit")
    parser.add_argument("--interval", type=float, default=DEFAULT_INTERVAL, metavar="N",
                        help=f"seconds between updates (default: {DEFAULT_INTERVAL:g})")
    parser.add_argument("--top", type=int, default=DEFAULT_TOP, metavar="N",
                        help=f"number of processes per list (default: {DEFAULT_TOP})")
    parser.add_argument("--version", action="version", version=f"angel-sysmon {VERSION}")
    return parser


def sample_once(monitor: SysMon, delay: float = 0.2) -> Snapshot:
    """Two samples give a real CPU percentage for --once and --json."""
    if delay > 0:
        monitor.collect()
        time.sleep(delay)
    return monitor.collect()


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(sys.argv[1:] if argv is None else argv)
    if args.interval <= 0:
        parser.error("--interval must be greater than 0")
    if args.top < 1:
        parser.error("--top must be at least 1")
    monitor = SysMon(top_n=args.top)
    try:
        if args.json:
            snapshot = sample_once(monitor)
            print(json.dumps(snapshot_to_dict(snapshot), indent=2))
            return 0
        if args.once:
            snapshot = sample_once(monitor)
            print(format_snapshot(snapshot, args.top))
            return 0
        while True:
            snapshot = sample_once(monitor, delay=0.0)
            if sys.stdout.isatty():
                sys.stdout.write("\033[H\033[2J")
            print(format_snapshot(snapshot, args.top))
            sys.stdout.flush()
            time.sleep(args.interval)
    except KeyboardInterrupt:
        print()
        return 0
    except BrokenPipeError:
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
