"""Bluetooth manager in the AngelOS preset design.

Uses BlueZ via bluetoothctl: adapter state, scanning, pairing, connecting,
trust, removal and battery level. Pairing runs a dedicated KeyboardDisplay
agent in a PTY so passkey and PIN prompts can be answered in the UI.
Pairing, trust and connect each wait for their real result before reporting.
"""

from __future__ import annotations

import concurrent.futures
import curses
import os
import pty
import re
import select
import subprocess
import sys
import threading
import time
from dataclasses import dataclass

import ui
from system import Privileged, have, run, service_active, service_enabled, strip_ansi


@dataclass
class Device:
    mac: str
    name: str = ""
    icon: str = ""
    paired: bool = False
    trusted: bool = False
    connected: bool = False
    blocked: bool = False
    battery: int | None = None
    rssi: int | None = None

    @property
    def display(self) -> str:
        return self.name or self.mac

    @property
    def kind(self) -> str:
        mapping = {
            "audio-card": "audio",
            "audio-headset": "headset",
            "audio-headphones": "headset",
            "input-keyboard": "keyboard",
            "input-mouse": "mouse",
            "phone": "phone",
            "computer": "computer",
        }
        return mapping.get(self.icon, "bt")

    @property
    def badges(self) -> str:
        flags = []
        if self.connected:
            flags.append("connected")
        if self.paired:
            flags.append("paired")
        if self.trusted:
            flags.append("trusted")
        if self.blocked:
            flags.append("blocked")
        if self.battery is not None:
            flags.append(f"{self.battery}%")
        return " · ".join(flags)


def parse_show(text: str) -> dict[str, str]:
    values: dict[str, str] = {}
    for line in text.splitlines():
        controller = re.match(r"\s*Controller\s+([0-9A-Fa-f:]{17})", line)
        if controller:
            values["Controller"] = controller.group(1)
            continue
        if ":" in line and not line.lstrip().startswith("Device "):
            key, value = line.split(":", 1)
            key = key.strip()
            if key:
                values[key] = value.strip()
    return values


def parse_devices(text: str) -> list[tuple[str, str]]:
    devices = []
    for line in text.splitlines():
        parts = line.strip().split(" ", 2)
        if len(parts) >= 2 and parts[0] == "Device":
            mac = parts[1]
            name = parts[2] if len(parts) > 2 else ""
            if re.match(r"^([0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}$", mac):
                devices.append((mac.upper(), name))
    return devices


def parse_info(text: str, mac: str, fallback: str = "") -> Device:
    values = parse_show(text)
    battery = None
    raw_battery = values.get("Battery Percentage", "")
    match = re.search(r"\((\d+)\)", raw_battery)
    if match:
        battery = int(match.group(1))
    else:
        match = re.search(r"0x([0-9A-Fa-f]+)", raw_battery)
        if match:
            battery = min(100, int(match.group(1), 16))
    return Device(
        mac=mac.upper(),
        name=values.get("Alias") or values.get("Name") or fallback,
        icon=values.get("Icon", ""),
        paired=values.get("Paired", "no") == "yes",
        trusted=values.get("Trusted", "no") == "yes",
        connected=values.get("Connected", "no") == "yes",
        blocked=values.get("Blocked", "no") == "yes",
        battery=battery,
    )


def list_devices() -> tuple[dict[str, str], list[Device], str]:
    rc, show, err = run(["bluetoothctl", "show"], timeout=4)
    adapter = parse_show(show) if rc == 0 else {}
    if rc != 0:
        return adapter, [], (err or show).strip()
    rc, out, err = run(["bluetoothctl", "devices"], timeout=4)
    if rc != 0:
        return adapter, [], (err or out).strip()
    base = parse_devices(out)
    devices: list[Device] = []

    def load(item: tuple[str, str]) -> Device:
        mac, name = item
        rc_info, info, _ = run(["bluetoothctl", "info", mac], timeout=4)
        return parse_info(info, mac, name) if rc_info == 0 else Device(mac=mac, name=name)

    if base:
        with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
            devices = list(pool.map(load, base))
    devices.sort(key=lambda dev: (not dev.connected, not dev.paired, dev.display.lower()))
    return adapter, devices, ""


def _clean_error(buffer: str, fallback: str) -> str:
    lines = [line.strip() for line in buffer.splitlines() if line.strip()]
    for line in reversed(lines):
        if re.search(r"(Failed|Error|error|not available|No such device|Rejected|Refused|not found)", line):
            return line
    return lines[-1] if lines else fallback


def pair_session(screen: ui.Screen, mac: str, name: str) -> tuple[bool, str]:
    """Pair via an interactive bluetoothctl agent in a PTY and wait for results."""
    master, slave = pty.openpty()
    try:
        process = subprocess.Popen(
            ["bluetoothctl"], stdin=slave, stdout=slave, stderr=slave,
            close_fds=True, env={**os.environ, "LC_ALL": "C", "LANG": "C"},
        )
    except OSError as exc:
        os.close(master)
        os.close(slave)
        return False, f"Could not start bluetoothctl: {exc}"
    os.close(slave)

    def send(text: str):
        try:
            os.write(master, (text + "\n").encode("utf-8"))
        except OSError:
            pass

    buffer = ""

    def read_chunk(timeout: float) -> bool:
        nonlocal buffer
        ready, _, _ = select.select([master], [], [], timeout)
        if not ready:
            return True
        try:
            chunk = os.read(master, 8192).decode("utf-8", "replace")
        except OSError:
            return False
        if not chunk:
            return False
        buffer += strip_ansi(chunk)
        if len(buffer) > 12000:
            buffer = buffer[-8000:]
        return True

    def answer_prompts() -> bool:
        """Handles interactive passkey/PIN prompts. Returns False if cancelled."""
        nonlocal buffer
        match = re.search(r"Confirm passkey\s+(\d+)", buffer)
        if match:
            code = match.group(1)
            accepted = screen.confirm(
                f"Confirm passkey {code} for \"{name}\"?\n"
                "The code must match on both devices.",
            )
            send("yes" if accepted else "no")
            buffer = ""
            return accepted
        if re.search(r"Request confirmation", buffer):
            accepted = screen.confirm(f"Confirm pairing with \"{name}\"?")
            send("yes" if accepted else "no")
            buffer = ""
            return accepted
        if re.search(r"Enter PIN code", buffer):
            pin = screen.prompt("PIN code", secret=True, hint="PIN of the device")
            if pin is None:
                send("cancel")
                return False
            send(pin)
            buffer = ""
            return True
        if re.search(r"Authorize service|Accept pairing", buffer):
            send("yes")
            buffer = ""
        return True

    def wait_for(success_patterns: tuple[str, ...], fail_pattern: str, timeout: float,
                 prompts: bool = False) -> tuple[str, str]:
        """Wait for one of the success patterns or a failure line."""
        nonlocal buffer
        deadline = time.time() + timeout
        while time.time() < deadline:
            if not read_chunk(0.25):
                break
            if prompts and not answer_prompts():
                return "cancelled", "Cancelled"
            if any(pattern in buffer for pattern in success_patterns):
                return "ok", ""
            if re.search(fail_pattern, buffer):
                return "fail", _clean_error(buffer, "Operation failed")
            if process.poll() is not None:
                break
        if any(pattern in buffer for pattern in success_patterns):
            return "ok", ""
        if re.search(fail_pattern, buffer):
            return "fail", _clean_error(buffer, "Operation failed")
        return "timeout", ""

    send("agent KeyboardDisplay")
    read_chunk(0.15)
    send("default-agent")
    read_chunk(0.15)
    send(f"pair {mac}")

    success = False
    message = ""
    try:
        state, detail = wait_for(
            success_patterns=("Pairing successful", f"Device {mac} paired"),
            fail_pattern=r"(Failed to pair|AuthenticationFailed|Authentication Rejected|Failed to connect|Device .* not available)",
            timeout=75,
            prompts=True,
        )
        if state == "ok":
            success = True
            # Wait for trust to actually finish before connecting.
            buffer = ""
            send(f"trust {mac}")
            trust_state, trust_detail = wait_for(
                success_patterns=(f"Device {mac} Trusted: yes", "trust succeeded"),
                fail_pattern=r"(Failed|org\.bluez\.Error|not available|No such device)",
                timeout=15,
            )
            # Wait for connect to actually finish; do not quit early.
            buffer = ""
            send(f"connect {mac}")
            connect_state, connect_detail = wait_for(
                success_patterns=("Connection successful", f"Device {mac} Connected: yes"),
                fail_pattern=r"(Failed to connect|org\.bluez\.Error|Connection attempt failed|not available|No such device)",
                timeout=30,
            )
            notes = []
            if trust_state != "ok":
                notes.append(f"trust failed: {trust_detail or 'timed out'}")
            if connect_state != "ok":
                notes.append(f"connect failed: {connect_detail or 'timed out'}")
            if notes:
                message = f"Paired, but " + "; ".join(notes)
            else:
                message = "Pairing successful"
        elif state == "cancelled":
            message = "Cancelled"
        elif state == "fail":
            message = detail or "Pairing failed"
        else:
            message = "Pairing timed out"
    finally:
        send("quit")
        try:
            process.wait(timeout=1.0)
        except subprocess.TimeoutExpired:
            process.terminate()
        try:
            os.close(master)
        except OSError:
            pass
    return success, message


class BluetoothApp:
    def __init__(self, screen: ui.Screen):
        self.screen = screen
        self.priv = Privileged(screen)
        self.adapter: dict[str, str] = {}
        self.devices: list[Device] = []
        self.selected = 0
        self.offset = 0
        self.error = ""
        self.status = ""
        self.status_until = 0.0
        self.scan_thread: threading.Thread | None = None
        self.scanning = False
        self.scan_result = ""
        self.service_ok = service_active("bluetooth")
        self.service_on_boot = service_enabled("bluetooth")
        self.refresh()

    def notify(self, text: str, seconds: float = 4.0):
        self.status = text
        self.status_until = time.time() + seconds

    def refresh(self):
        if not have("bluetoothctl"):
            self.error = "bluetoothctl is missing (pacman -S bluez bluez-utils)."
            return
        self.service_ok = service_active("bluetooth")
        self.service_on_boot = service_enabled("bluetooth")
        self.adapter, self.devices, self.error = list_devices()
        if self.selected >= len(self.devices):
            self.selected = max(0, len(self.devices) - 1)

    def current(self) -> Device | None:
        if 0 <= self.selected < len(self.devices):
            return self.devices[self.selected]
        return None

    def power(self) -> bool:
        return self.adapter.get("Powered") == "yes"

    def discoverable(self) -> bool:
        return self.adapter.get("Discovering") == "yes"

    def draw(self):
        screen = self.screen
        screen.begin()
        power = "ON" if self.power() else "OFF"
        status = f"Bluetooth {power}"
        if self.scanning:
            status += " · scanning"
        if not self.service_ok:
            status += " · service stopped"
        screen.header("BLUETOOTH", "BlueZ · Devices", status)

        adapter_name = self.adapter.get("Alias") or self.adapter.get("Name") or "no adapter"
        mac = self.adapter.get("Controller", "")
        line = f"{ui.icon('bt')} {adapter_name}"
        if mac:
            line += f"  {mac}"
        screen.put(2, 1, line, "strong", screen.w - 2)
        if self.error:
            screen.put(3, 1, ui.clip(self.error, screen.w - 2), "warn")
        elif not self.service_ok:
            screen.put(3, 1, "bluetooth.service is not active - press e to start the service.", "warn", screen.w - 2)
        elif not self.service_on_boot:
            screen.put(3, 1, "bluetooth.service is not enabled for boot - press e to enable it.", "warn", screen.w - 2)
        elif not self.devices:
            screen.put(3, 1, "No devices found. Press s to scan.", "dim", screen.w - 2)

        detail_height = 6
        detail_y = max(8, screen.h - 3 - detail_height)
        list_y = 4
        list_height = max(4, detail_y - list_y)
        self.draw_devices(list_y, 0, list_height, screen.w)
        self.draw_detail(detail_y, 0, detail_height, screen.w)
        hints = "s Scan · Enter Pair · c Connect · t Trust · r Remove · o Power · ? · q"
        if self.status and time.time() < self.status_until:
            hints = self.status
        screen.footer(hints)
        screen.end()

    def draw_devices(self, y: int, x: int, height: int, width: int):
        screen = self.screen
        screen.panel(y, x, height, width, f"Devices · {len(self.devices)}")
        visible = max(1, height - 2)
        if self.selected < self.offset:
            self.offset = self.selected
        elif self.selected >= self.offset + visible:
            self.offset = self.selected - visible + 1
        for row in range(visible):
            index = self.offset + row
            if index >= len(self.devices):
                break
            device = self.devices[index]
            selected = index == self.selected
            glyph = device.kind
            mark = ui.icon(glyph if glyph in ("headset", "keyboard", "mouse", "phone", "computer", "audio") else "bt")
            state = "●" if device.connected else ("○" if device.paired else "·")
            name = ui.clip(device.display, max(1, width - 36))
            line = f"{'❯' if selected else ' '} {state} {mark} {name}"
            meta = device.badges
            if meta:
                available = width - 4
                line = ui.pad(line, max(1, available - ui.text_width(meta) - 1)) + meta
            screen.put(y + 1 + row, x + 2, ui.pad(line, width - 4), "reverse" if selected else "text", width - 4)

    def draw_detail(self, y: int, x: int, height: int, width: int):
        screen = self.screen
        device = self.current()
        screen.panel(y, x, height, width, "Details")
        if not device:
            screen.put(y + 2, x + 2, "No device selected.", "dim", width - 4)
            return
        screen.put(y + 1, x + 2, f"{ui.icon('bt')} {device.display}", "strong", width - 4)
        screen.put(y + 2, x + 2, f"MAC {device.mac}", "muted", width - 4)
        flags = []
        flags.append("connected" if device.connected else "not connected")
        flags.append("paired" if device.paired else "not paired")
        flags.append("trusted" if device.trusted else "not trusted")
        if device.battery is not None:
            flags.append(f"battery {device.battery}%")
        screen.put(y + 3, x + 2, ui.clip(" · ".join(flags), width - 4), "text", width - 4)
        screen.put(y + 4, x + 2, "Enter connect · p pair · c connect/disconnect · t trust · r remove", "dim", width - 4)

    def start_scan(self):
        if not self.service_ok:
            self.notify("bluetooth.service is not active - press e to start it", 6)
            return
        if not self.power():
            self.notify("Bluetooth is off - press o to turn it on")
            return
        if self.scanning:
            self.notify("Scan already running")
            return
        self.scanning = True
        self.scan_result = ""
        self.notify("Scanning for devices ...", 12)

        def worker():
            rc, out, err = run(["bluetoothctl", "--timeout", "8", "scan", "on"], timeout=14)
            self.scan_result = (err or out).strip()
            self.scanning = False

        self.scan_thread = threading.Thread(target=worker, daemon=True)
        self.scan_thread.start()

    def tick(self):
        if self.status and time.time() >= self.status_until:
            self.status = ""
        if self.scan_thread and not self.scanning:
            self.scan_thread = None
            self.refresh()
            if self.error:
                self.notify(self.error, 6)
            else:
                self.notify(f"Scan finished · {len(self.devices)} devices")
        if not self.service_ok and time.time() % 5 < 0.3:
            self.service_ok = service_active("bluetooth")

    def connect(self, device: Device | None = None):
        device = device or self.current()
        if not device:
            self.notify("No device selected")
            return
        if not self.power():
            self.notify("Bluetooth is off - press o to turn it on")
            return
        if device.connected:
            rc, out, err = self.priv.run(["bluetoothctl", "disconnect", device.mac], timeout=20)
            self.notify("Disconnected" if rc == 0 else (err or out or "Disconnect failed").strip().splitlines()[-1], 6)
        else:
            rc, out, err = self.priv.run(["bluetoothctl", "connect", device.mac], timeout=30)
            if rc == 0:
                self.notify(f"{device.display} connected")
            else:
                self.notify((err or out or "Connection failed").strip().splitlines()[-1], 8)
        self.refresh()

    def pair(self, device: Device | None = None):
        device = device or self.current()
        if not device:
            self.notify("No device selected")
            return
        if not self.power():
            self.notify("Bluetooth is off - press o to turn it on")
            return
        success, message = pair_session(self.screen, device.mac, device.display)
        self.notify(message, 10)
        self.refresh()

    def trust(self, device: Device | None = None):
        device = device or self.current()
        if not device:
            self.notify("No device selected")
            return
        command = "untrust" if device.trusted else "trust"
        rc, out, err = self.priv.run(["bluetoothctl", command, device.mac])
        self.notify("Trust updated" if rc == 0 else (err or out or "Could not update trust").strip().splitlines()[-1], 5)
        self.refresh()

    def remove(self, device: Device | None = None):
        device = device or self.current()
        if not device:
            self.notify("No device selected")
            return
        if not self.screen.confirm(f"Remove device `{device.display}`?", danger=True):
            return
        rc, out, err = self.priv.run(["bluetoothctl", "remove", device.mac])
        self.notify("Device removed" if rc == 0 else (err or out or "Remove failed").strip().splitlines()[-1], 6)
        self.refresh()

    def toggle_power(self):
        if not self.service_ok:
            self.notify("bluetooth.service is not active - press e to start it", 6)
            return
        target = "off" if self.power() else "on"
        rc, out, err = self.priv.run(["bluetoothctl", "power", target], timeout=15)
        self.notify(f"Bluetooth {target}" if rc == 0 else (err or out or "Could not change power").strip().splitlines()[-1], 6)
        self.refresh()

    def start_service(self):
        rc, out, err = self.priv.root(["systemctl", "enable", "--now", "bluetooth.service"], timeout=30)
        if rc == 0:
            rc, out, err = self.priv.run(["bluetoothctl", "power", "on"], timeout=15)
        self.notify("bluetooth.service started" if rc == 0 else (err or out or "Could not start bluetooth.service").strip().splitlines()[-1], 8)
        self.refresh()

    def help(self):
        self.screen.message(
            "Bluetooth - Help",
            [
                "s starts an 8-second scan; the list refreshes when it ends.",
                "Enter or p pairs a device (passkey/PIN prompts appear here).",
                "c connects or disconnects, t toggles trust, r removes a device.",
                "o turns the adapter on/off, e enables and starts the bluetooth service.",
                "R reloads adapter and devices. q quits the app.",
            ],
        )

    def handle(self, ch: int) -> bool:
        if ch == -1:
            return True
        if ch in (ord("q"),):
            return False
        if ch == ord("?"):
            self.help()
            return True
        if ch == ord("R"):
            self.refresh()
            self.notify("Reloaded")
            return True
        if ch in (curses.KEY_UP, ord("k")):
            self.selected = max(0, self.selected - 1)
            return True
        if ch in (curses.KEY_DOWN, ord("j")):
            self.selected = min(max(0, len(self.devices) - 1), self.selected + 1)
            return True
        if ch == ord("s"):
            self.start_scan()
            return True
        if ch in (10, 13, curses.KEY_ENTER):
            device = self.current()
            if device and device.paired:
                self.connect(device)
            else:
                self.pair(device)
            return True
        if ch == ord("p"):
            self.pair()
            return True
        if ch == ord("c"):
            self.connect()
            return True
        if ch == ord("t"):
            self.trust()
            return True
        if ch == ord("r"):
            self.remove()
            return True
        if ch == ord("o"):
            self.toggle_power()
            return True
        if ch == ord("e"):
            self.start_service()
            return True
        return True

    def run(self) -> int:
        if not have("bluetoothctl"):
            self.screen.message("Bluetooth", "bluetoothctl is missing. Install bluez and bluez-utils.", "error")
            return 1
        while True:
            self.draw()
            ch = self.screen.getch()
            if ch == -1:
                self.tick()
                continue
            if not self.handle(ch):
                break
        return 0


def selftest() -> int:
    show = """
Controller 00:11:22:33:44:55 (Public)
        Name: angelos
        Alias: AngelOS
        Powered: yes
        Discovering: no
"""
    assert parse_show(show)["Powered"] == "yes"
    assert parse_show(show)["Controller"] == "00:11:22:33:44:55"
    devices = parse_devices("Device AA:BB:CC:DD:EE:FF Headphones\nDevice 11:22:33:44:55:66 Keyboard\n")
    assert devices == [("AA:BB:CC:DD:EE:FF", "Headphones"), ("11:22:33:44:55:66", "Keyboard")]
    info = """
Device AA:BB:CC:DD:EE:FF (Public)
        Alias: Headphones
        Icon: audio-headset
        Paired: yes
        Trusted: yes
        Connected: yes
        Battery Percentage: 0x64 (100)
"""
    device = parse_info(info, "AA:BB:CC:DD:EE:FF")
    assert device.display == "Headphones"
    assert device.paired and device.trusted and device.connected
    assert device.battery == 100
    assert device.kind == "headset"
    print("angel-bt selftest: ok")
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--selftest" in argv:
        return selftest()
    if "--help" in argv or "-h" in argv:
        print("AngelOS! Bluetooth Manager")
        print("Usage: angel bt   (TUI; requires bluez + bluez-utils)")
        print("Options: --selftest")
        return 0
    try:
        curses.wrapper(lambda stdscr: BluetoothApp(ui.Screen(stdscr)).run())
    except KeyboardInterrupt:
        return 130
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
