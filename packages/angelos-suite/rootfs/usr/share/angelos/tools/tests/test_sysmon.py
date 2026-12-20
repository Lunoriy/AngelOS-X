#!/usr/bin/env python3
"""Offline tests for the AngelOS! system monitor (fake /proc and /sys trees).

Run: python3 packages/angelos-suite/rootfs/usr/share/angelos/tools/tests/test_sysmon.py -v
"""

from __future__ import annotations

import io
import json
import os
import signal
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace

TESTS_DIR = Path(__file__).resolve().parent
TOOLS_DIR = TESTS_DIR.parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import sysmon  # noqa: E402


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def make_process_stat(pid: int, name: str, utime: int, stime: int,
                      rss_pages: int = 0) -> str:
    fields = ["0"] * 52
    fields[0] = str(pid)
    fields[1] = f"({name})"
    fields[2] = "S"
    fields[3] = "1"
    fields[13] = str(utime)
    fields[14] = str(stime)
    fields[23] = str(rss_pages)
    return " ".join(fields) + "\n"


def add_process(proc: Path, pid: int, name: str, utime: int, stime: int,
                rss_kb: int, uid: int = 1000) -> None:
    write(proc / str(pid) / "stat",
          make_process_stat(pid, name, utime, stime, rss_kb // 4))
    write(proc / str(pid) / "status",
          f"Name:\t{name}\nVmRSS:\t{rss_kb} kB\n"
          f"Uid:\t{uid}\t{uid}\t{uid}\t{uid}\n")


class FakeTree:
    def __init__(self, base: Path):
        self.base = base
        self.proc = base / "proc"
        self.sys = base / "sys"
        self.proc.mkdir(parents=True, exist_ok=True)
        self.sys.mkdir(parents=True, exist_ok=True)

    def cpu_stat(self, total: tuple[int, ...], cores: dict[int, tuple[int, ...]]) -> None:
        lines = ["cpu " + " ".join(str(v) for v in total)]
        for index in sorted(cores):
            lines.append(f"cpu{index} " + " ".join(str(v) for v in cores[index]))
        write(self.proc / "stat", "\n".join(lines) + "\n")

    def meminfo(self, total_kb: int, available_kb: int,
                swap_total_kb: int = 0, swap_free_kb: int = 0) -> None:
        write(self.proc / "meminfo",
              f"MemTotal:       {total_kb} kB\n"
              f"MemFree:        {available_kb} kB\n"
              f"MemAvailable:   {available_kb} kB\n"
              f"SwapTotal:      {swap_total_kb} kB\n"
              f"SwapFree:       {swap_free_kb} kB\n")


class CpuTests(unittest.TestCase):
    def test_parse_and_delta_usage(self):
        text = ("cpu  100 0 50 850 0 0 0 0 0 0\n"
                "cpu0 50 0 25 425 0 0 0 0 0 0\n"
                "cpu1 50 0 25 425 0 0 0 0 0 0\n")
        total, cores = sysmon.parse_cpu_stat(text)
        self.assertEqual(total, (100, 0, 50, 850, 0, 0, 0, 0))
        self.assertEqual(sorted(cores), [0, 1])
        self.assertEqual(sysmon.cpu_usage(total, (200, 0, 100, 1700, 0, 0, 0, 0)), 15.0)
        self.assertEqual(sysmon.cpu_usage(total, total), 0.0)

    def test_collector_cpu_total_and_per_core(self):
        with tempfile.TemporaryDirectory() as tmp:
            tree = FakeTree(Path(tmp))
            tree.cpu_stat((100, 0, 50, 850, 0, 0, 0, 0),
                          {0: (50, 0, 25, 425, 0, 0, 0, 0),
                           1: (50, 0, 25, 425, 0, 0, 0, 0)})
            tree.meminfo(1000, 500)
            write(tree.proc / "uptime", "10.0 0.0\n")
            clock = iter([100.0, 102.0, 104.0])
            monitor = sysmon.SysMon(tree.proc, tree.sys, top_n=3,
                                    clock=lambda: next(clock))
            first = monitor.collect()
            self.assertEqual(first.cpu.percent, 0.0)
            tree.cpu_stat((200, 0, 100, 1700, 0, 0, 0, 0),
                          {0: (100, 0, 50, 850, 0, 0, 0, 0),
                           1: (100, 0, 50, 850, 0, 0, 0, 0)})
            second = monitor.collect()
            self.assertEqual(second.cpu.percent, 15.0)
            self.assertEqual(second.cpu.count, 2)
            self.assertEqual(second.cpu.per_core, (15.0, 15.0))


class MemoryTests(unittest.TestCase):
    def test_meminfo_used_and_swap(self):
        info = sysmon.parse_meminfo(
            "MemTotal:       16000000 kB\n"
            "MemAvailable:    6000000 kB\n"
            "SwapTotal:       4000000 kB\n"
            "SwapFree:        3000000 kB\n")
        self.assertEqual(info.total_kb, 16000000)
        self.assertEqual(info.used_kb, 10000000)
        self.assertEqual(info.percent, 62.5)
        self.assertEqual(info.swap_used_kb, 1000000)
        self.assertEqual(info.swap_percent, 25.0)

    def test_meminfo_without_available_fallback(self):
        info = sysmon.parse_meminfo(
            "MemTotal:       1000 kB\n"
            "MemFree:         100 kB\n"
            "Buffers:         100 kB\n"
            "Cached:          300 kB\n")
        self.assertEqual(info.used_kb, 500)
        self.assertEqual(info.percent, 50.0)
        self.assertEqual(info.swap_total_kb, 0)
        self.assertEqual(info.swap_percent, 0.0)

    def test_empty_meminfo(self):
        info = sysmon.parse_meminfo("")
        self.assertEqual(info.total_kb, 0)
        self.assertEqual(info.percent, 0.0)


class TemperatureTests(unittest.TestCase):
    def test_hwmon_and_thermal_zones(self):
        with tempfile.TemporaryDirectory() as tmp:
            tree = FakeTree(Path(tmp))
            hwmon = tree.sys / "class" / "hwmon" / "hwmon0"
            write(hwmon / "name", "coretemp\n")
            write(hwmon / "temp1_input", "45000\n")
            write(hwmon / "temp1_label", "Package id 0\n")
            write(hwmon / "temp2_input", "41000\n")
            write(hwmon / "temp3_input", "not a number\n")
            zone = tree.sys / "class" / "thermal" / "thermal_zone0"
            write(zone / "type", "acpitz\n")
            write(zone / "temp", "38500\n")
            temps = sysmon.read_temperatures(tree.sys)
            by_label = {temp.label: temp.celsius for temp in temps}
            self.assertEqual(len(temps), 3)
            self.assertEqual(by_label["Package id 0"], 45.0)
            self.assertEqual(by_label["coretemp"], 41.0)
            self.assertEqual(by_label["acpitz"], 38.5)
            self.assertEqual(sysmon.hottest_temperature(temps).celsius, 45.0)

    def test_no_sensors_is_empty_not_an_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            tree = FakeTree(Path(tmp))
            self.assertEqual(sysmon.read_temperatures(tree.sys), [])
            self.assertIsNone(sysmon.hottest_temperature([]))


class BatteryTests(unittest.TestCase):
    def test_battery_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            tree = FakeTree(Path(tmp))
            write(tree.sys / "class" / "power_supply" / "AC" / "type", "Mains\n")
            self.assertIsNone(sysmon.read_battery(tree.sys))

    def test_battery_present(self):
        with tempfile.TemporaryDirectory() as tmp:
            tree = FakeTree(Path(tmp))
            bat = tree.sys / "class" / "power_supply" / "BAT0"
            write(bat / "type", "Battery\n")
            write(bat / "capacity", "78\n")
            write(bat / "status", "Discharging\n")
            write(bat / "energy_now", "50000000\n")
            write(bat / "energy_full", "100000000\n")
            write(bat / "power_now", "10000000\n")
            info = sysmon.read_battery(tree.sys)
            self.assertIsNotNone(info)
            self.assertEqual(info.name, "BAT0")
            self.assertEqual(info.percent, 78)
            self.assertFalse(info.charging)
            self.assertEqual(info.time_remaining_min, 300)


class DiskTests(unittest.TestCase):
    def test_disks_from_mounts(self):
        with tempfile.TemporaryDirectory() as tmp:
            tree = FakeTree(Path(tmp))
            write(tree.proc / "mounts",
                  "proc /proc proc rw 0 0\n"
                  "/dev/sda1 / ext4 rw 0 0\n"
                  "/dev/sda1 /home ext4 rw 0 0\n"
                  "/dev/loop0 /snap squashfs ro 0 0\n")
            stats = {"/": SimpleNamespace(f_frsize=4096, f_blocks=1000,
                                         f_bfree=250, f_bavail=200),
                     "/home": OSError("missing")}

            def fake_statvfs(path):
                value = stats.get(path, OSError("missing"))
                if isinstance(value, OSError):
                    raise value
                return value

            disks = sysmon.read_disks(tree.proc, fake_statvfs)
            self.assertEqual(len(disks), 1)
            self.assertEqual(disks[0].mount, "/")
            self.assertEqual(disks[0].fstype, "ext4")
            self.assertEqual(disks[0].percent, 75.0)


class ProcessTests(unittest.TestCase):
    def _tree(self, tmp: str) -> FakeTree:
        tree = FakeTree(Path(tmp))
        tree.cpu_stat((100, 0, 50, 850, 0, 0, 0, 0),
                      {0: (100, 0, 50, 850, 0, 0, 0, 0)})
        tree.meminfo(16000000, 6000000)
        write(tree.proc / "uptime", "100.0 100.0\n")
        add_process(tree.proc, 10, "alpha", 100, 0, 300000, uid=1000)
        add_process(tree.proc, 20, "beta", 900, 0, 100000, uid=0)
        add_process(tree.proc, 30, "gamma", 500, 0, 200000, uid=1001)
        return tree

    def test_process_lists_sorted_and_limited(self):
        with tempfile.TemporaryDirectory() as tmp:
            tree = self._tree(tmp)
            clock = iter([10.0, 12.0])
            monitor = sysmon.SysMon(tree.proc, tree.sys, top_n=2,
                                    clock=lambda: next(clock))
            snapshot = monitor.collect()
            self.assertEqual([p.pid for p in snapshot.top_memory], [10, 30])
            self.assertEqual([p.pid for p in snapshot.top_cpu], [20, 30])
            self.assertTrue(all(isinstance(p.cpu_percent, float)
                                for p in snapshot.top_cpu))
            self.assertEqual(snapshot.top_memory[0].rss_kb, 300000)
            self.assertEqual(snapshot.top_memory[0].user,
                             sysmon._user_name(1000))

    def test_top_helpers_order(self):
        procs = [
            sysmon.ProcessInfo(1, "a", rss_kb=10, cpu_percent=5.0),
            sysmon.ProcessInfo(2, "b", rss_kb=30, cpu_percent=1.0),
            sysmon.ProcessInfo(3, "c", rss_kb=20, cpu_percent=9.0),
        ]
        self.assertEqual([p.pid for p in sysmon.top_by_memory(procs, 2)], [2, 3])
        self.assertEqual([p.pid for p in sysmon.top_by_cpu(procs, 2)], [3, 1])


class ThresholdTests(unittest.TestCase):
    def test_temperature_fires_once_per_exceedance(self):
        watcher = sysmon.ThresholdWatcher(temp_limit=90, ram_limit=90)
        hot = [sysmon.Temperature("cpu", 95.0)]
        first = watcher.update(50.0, hot)
        self.assertEqual(len(first), 1)
        self.assertIn("temperature", first[0].lower())
        self.assertEqual(watcher.update(50.0, hot), [])
        self.assertEqual(watcher.update(50.0, [sysmon.Temperature("cpu", 80.0)]), [])
        again = watcher.update(50.0, [sysmon.Temperature("cpu", 91.0)])
        self.assertEqual(len(again), 1)

    def test_memory_fires_once_per_exceedance(self):
        watcher = sysmon.ThresholdWatcher(temp_limit=90, ram_limit=90)
        first = watcher.update(91.0, [])
        self.assertEqual(len(first), 1)
        self.assertIn("memory", first[0].lower())
        self.assertEqual(watcher.update(95.0, []), [])
        self.assertEqual(watcher.update(89.0, []), [])
        self.assertEqual(len(watcher.update(92.0, [])), 1)

    def test_both_thresholds_at_once(self):
        watcher = sysmon.ThresholdWatcher()
        messages = watcher.update(95.0, [sysmon.Temperature("cpu", 95.0)])
        self.assertEqual(len(messages), 2)
        self.assertTrue(any("temperature" in m.lower() for m in messages))
        self.assertTrue(any("memory" in m.lower() for m in messages))


class KillGuardTests(unittest.TestCase):
    def test_pid1_and_own_pid_refused(self):
        self.assertFalse(sysmon.kill_allowed(1)[0])
        self.assertIn("PID 1", sysmon.kill_allowed(1)[1])
        self.assertFalse(sysmon.kill_allowed(0)[0])
        own = os.getpid()
        allowed, reason = sysmon.kill_allowed(own, self_pid=own)
        self.assertFalse(allowed)
        self.assertIn("own process", reason)
        allowed, reason = sysmon.kill_allowed(4242, self_pid=own)
        self.assertTrue(allowed)
        self.assertEqual(reason, "")

    def test_signal_process_never_signals_pid1_or_self(self):
        calls: list[tuple[int, int]] = []

        def killer(pid, sig):
            calls.append((pid, sig))

        own = os.getpid()
        ok, message = sysmon.signal_process(1, signal.SIGTERM, killer=killer)
        self.assertFalse(ok)
        self.assertIn("PID 1", message)
        ok, message = sysmon.signal_process(own, signal.SIGTERM, killer=killer)
        self.assertFalse(ok)
        self.assertIn("own process", message)
        self.assertEqual(calls, [])

        ok, message = sysmon.signal_process(4242, signal.SIGTERM,
                                            self_pid=own, killer=killer)
        self.assertTrue(ok)
        self.assertIn("SIGTERM", message)
        ok, message = sysmon.signal_process(4242, signal.SIGKILL,
                                            self_pid=own, killer=killer)
        self.assertTrue(ok)
        self.assertIn("SIGKILL", message)
        self.assertEqual(calls, [(4242, signal.SIGTERM), (4242, signal.SIGKILL)])


class EnvironmentAndCliTests(unittest.TestCase):
    def test_env_root_override_and_cli_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            tree = FakeTree(Path(tmp))
            tree.cpu_stat((100, 0, 50, 850, 0, 0, 0, 0),
                          {0: (100, 0, 50, 850, 0, 0, 0, 0)})
            tree.meminfo(16000000, 6000000, 4000000, 3000000)
            write(tree.proc / "uptime", "100.0 100.0\n")
            write(tree.proc / "mounts", "")
            hwmon = tree.sys / "class" / "hwmon" / "hwmon0"
            write(hwmon / "name", "coretemp\n")
            write(hwmon / "temp1_input", "42000\n")
            add_process(tree.proc, 10, "alpha", 100, 0, 300000)
            env = {
                **os.environ,
                "ANGELOS_PROC_ROOT": str(tree.proc),
                "ANGELOS_SYS_ROOT": str(tree.sys),
                "ANGELOS_SYSMON_DIR": str(TOOLS_DIR),
            }
            wrapper = TOOLS_DIR.parents[3] / "usr" / "local" / "bin" / "angel-sysmon"
            if wrapper.is_file():
                result = subprocess.run(
                    [sys.executable, str(wrapper), "--once", "--json", "--top", "1"],
                    env=env, capture_output=True, text=True, timeout=30)
                self.assertEqual(result.returncode, 0, result.stderr)
                data = json.loads(result.stdout)
            else:
                old_proc = os.environ.get("ANGELOS_PROC_ROOT")
                old_sys = os.environ.get("ANGELOS_SYS_ROOT")
                os.environ["ANGELOS_PROC_ROOT"] = str(tree.proc)
                os.environ["ANGELOS_SYS_ROOT"] = str(tree.sys)
                try:
                    buffer = io.StringIO()
                    with redirect_stdout(buffer):
                        rc = sysmon.main(["--once", "--json", "--top", "1"])
                finally:
                    if old_proc is None:
                        os.environ.pop("ANGELOS_PROC_ROOT", None)
                    else:
                        os.environ["ANGELOS_PROC_ROOT"] = old_proc
                    if old_sys is None:
                        os.environ.pop("ANGELOS_SYS_ROOT", None)
                    else:
                        os.environ["ANGELOS_SYS_ROOT"] = old_sys
                self.assertEqual(rc, 0)
                data = json.loads(buffer.getvalue())
            self.assertEqual(data["memory"]["percent"], 62.5)
            self.assertEqual(data["temperatures"][0]["celsius"], 42.0)
            self.assertEqual(len(data["top_memory"]), 1)
            self.assertEqual(len(data["top_cpu"]), 1)
            self.assertEqual(data["top_memory"][0]["name"], "alpha")
            self.assertEqual(data["battery"], None)

    def test_format_snapshot_text(self):
        snapshot = sysmon.Snapshot(
            timestamp=0.0,
            cpu=sysmon.CpuInfo(percent=12.5, per_core=(10.0, 15.0)),
            memory=sysmon.MemoryInfo(total_kb=16 * 1048576, used_kb=8 * 1048576,
                                     available_kb=8 * 1048576, percent=50.0),
            temperatures=(),
            battery=None,
            network=(sysmon.NetifInfo("eth0", "up", True),),
            disks=(),
            top_memory=(sysmon.ProcessInfo(1, "init", rss_kb=1024, cpu_percent=0.5),),
            top_cpu=(sysmon.ProcessInfo(1, "init", rss_kb=1024, cpu_percent=0.5),),
        )
        text = sysmon.format_snapshot(snapshot, 5)
        self.assertIn("CPU", text)
        self.assertIn("RAM", text)
        self.assertIn("no sensors", text)
        self.assertIn("Battery  none", text)
        self.assertIn("Top 5 processes by RAM", text)
        self.assertIn("init", text)


if __name__ == "__main__":
    unittest.main()
