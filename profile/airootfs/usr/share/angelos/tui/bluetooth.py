"""Bluetooth-Manager im AngelOS-Preset-Design.

Nutzt BlueZ über bluetoothctl: Adapterstatus, Suche, Koppeln, Verbinden,
Vertrauen, Entfernen und Akkustand. Das Koppeln läuft über einen eigenen
KeyboardDisplay-Agent in einer PTY, damit Passkey- und PIN-Abfragen direkt in
der Oberfläche beantwortet werden können.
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
from system import Privileged, have, run, service_active, strip_ansi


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
            flags.append("verbunden")
        if self.paired:
            flags.append("gekoppelt")
        if self.trusted:
            flags.append("vertraut")
        if self.blocked:
            flags.append("blockiert")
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


def pair_session(screen: ui.Screen, mac: str, name: str) -> tuple[bool, str]:
    """Koppelt über einen interaktiven bluetoothctl-Agent in einer PTY."""
    master, slave = pty.openpty()
    try:
        process = subprocess.Popen(
            ["bluetoothctl"], stdin=slave, stdout=slave, stderr=slave,
            close_fds=True, env={**os.environ, "LC_ALL": "C", "LANG": "C"},
        )
    except OSError as exc:
        os.close(master)
        os.close(slave)
        return False, f"bluetoothctl konnte nicht gestartet werden: {exc}"
    os.close(slave)

    def send(text: str):
        try:
            os.write(master, (text + "\n").encode("utf-8"))
        except OSError:
            pass

    send("agent KeyboardDisplay")
    time.sleep(0.15)
    send("default-agent")
    time.sleep(0.15)
    send(f"pair {mac}")

    buffer = ""
    deadline = time.time() + 75
    success = False
    message = ""
    try:
        while time.time() < deadline:
            ready, _, _ = select.select([master], [], [], 0.25)
            if ready:
                try:
                    chunk = os.read(master, 8192).decode("utf-8", "replace")
                except OSError:
                    break
                if not chunk:
                    break
                buffer += strip_ansi(chunk)
                if len(buffer) > 12000:
                    buffer = buffer[-8000:]

                if "Pairing successful" in buffer or "Device " + mac + " paired" in buffer:
                    success = True
                    buffer = ""
                    break
                if re.search(r"(Failed to pair|AuthenticationFailed|Authentication Rejected|Failed to connect|Device .* not available)", buffer):
                    message = buffer.strip().splitlines()[-1] if buffer.strip() else "Koppeln fehlgeschlagen"
                    break

                match = re.search(r"Confirm passkey\s+(\d+)", buffer)
                if match:
                    code = match.group(1)
                    accepted = screen.confirm(
                        f"Passkey {code} für „{name}“ bestätigen?\n"
                        "Der Code muss auf beiden Geräten übereinstimmen.",
                    )
                    send("yes" if accepted else "no")
                    buffer = ""
                    continue
                if re.search(r"Request confirmation", buffer):
                    accepted = screen.confirm(f"Kopplung mit „{name}“ bestätigen?")
                    send("yes" if accepted else "no")
                    buffer = ""
                    continue
                if re.search(r"Enter PIN code", buffer):
                    pin = screen.prompt("PIN-Code", secret=True, hint="PIN des Geräts")
                    if pin is None:
                        send("cancel")
                        message = "Abgebrochen"
                        break
                    send(pin)
                    buffer = ""
                    continue
                if re.search(r"Authorize service|Accept pairing", buffer):
                    send("yes")
                    buffer = ""
                    continue
            if process.poll() is not None:
                break
        if success:
            send(f"trust {mac}")
            time.sleep(0.2)
            send(f"connect {mac}")
            time.sleep(0.4)
            message = "Koppeln erfolgreich"
        elif not message:
            message = "Zeitüberschreitung beim Koppeln"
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
        self.refresh()

    def notify(self, text: str, seconds: float = 4.0):
        self.status = text
        self.status_until = time.time() + seconds

    def refresh(self):
        if not have("bluetoothctl"):
            self.error = "bluetoothctl fehlt (pacman -S bluez bluez-utils)."
            return
        self.service_ok = service_active("bluetooth")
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
        power = "AN" if self.power() else "AUS"
        status = f"Bluetooth {power}"
        if self.scanning:
            status += " · Suche läuft"
        if not self.service_ok:
            status += " · Dienst aus"
        screen.header("BLUETOOTH", "BlueZ · Geräte", status)

        adapter_name = self.adapter.get("Alias") or self.adapter.get("Name") or "kein Adapter"
        mac = self.adapter.get("Controller", "")
        line = f"{ui.icon('bt')} {adapter_name}"
        if mac:
            line += f"  {mac}"
        screen.put(2, 1, line, "strong", screen.w - 2)
        if self.error:
            screen.put(3, 1, ui.clip(self.error, screen.w - 2), "warn")
        elif not self.service_ok:
            screen.put(3, 1, "bluetooth.service ist nicht aktiv – e startet den Dienst.", "warn", screen.w - 2)
        elif not self.devices:
            screen.put(3, 1, "Keine Geräte gefunden. s startet die Suche.", "dim", screen.w - 2)

        detail_height = 6
        detail_y = max(8, screen.h - 3 - detail_height)
        list_y = 4
        list_height = max(4, detail_y - list_y)
        self.draw_devices(list_y, 0, list_height, screen.w)
        self.draw_detail(detail_y, 0, detail_height, screen.w)
        hints = "s Suche · Enter Koppeln · c Verbinden · t Vertrauen · r Entfernen · ? · q"
        if self.status and time.time() < self.status_until:
            hints = self.status
        screen.footer(hints)
        screen.end()

    def draw_devices(self, y: int, x: int, height: int, width: int):
        screen = self.screen
        screen.panel(y, x, height, width, f"Geräte · {len(self.devices)}")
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
            screen.put(y + 2, x + 2, "Kein Gerät gewählt.", "dim", width - 4)
            return
        screen.put(y + 1, x + 2, f"{ui.icon('bt')} {device.display}", "strong", width - 4)
        screen.put(y + 2, x + 2, f"MAC {device.mac}", "muted", width - 4)
        flags = []
        flags.append("verbunden" if device.connected else "nicht verbunden")
        flags.append("gekoppelt" if device.paired else "nicht gekoppelt")
        flags.append("vertraut" if device.trusted else "nicht vertraut")
        if device.battery is not None:
            flags.append(f"Akku {device.battery}%")
        screen.put(y + 3, x + 2, ui.clip(" · ".join(flags), width - 4), "text", width - 4)
        screen.put(y + 4, x + 2, "Enter verbinden · p koppeln · t vertrauen · r entfernen", "dim", width - 4)

    def start_scan(self):
        if not self.power():
            self.notify("Bluetooth ist aus – o schaltet ein")
            return
        if self.scanning:
            self.notify("Suche läuft bereits")
            return
        self.scanning = True
        self.scan_result = ""
        self.notify("Suche nach Geräten …", 12)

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
                self.notify(f"Suche beendet · {len(self.devices)} Geräte")
        if not self.service_ok and time.time() % 5 < 0.3:
            self.service_ok = service_active("bluetooth")

    def connect(self, device: Device | None = None):
        device = device or self.current()
        if not device:
            return
        if device.connected:
            rc, out, err = self.priv.run(["bluetoothctl", "disconnect", device.mac])
            self.notify("Verbindung getrennt" if rc == 0 else (err or out or "Fehler"), 6)
        else:
            rc, out, err = self.priv.run(["bluetoothctl", "connect", device.mac], timeout=30)
            if rc == 0:
                self.notify(f"{device.display} verbunden")
            else:
                self.notify((err or out or "Verbindung fehlgeschlagen").strip().splitlines()[-1], 8)
        self.refresh()

    def pair(self, device: Device | None = None):
        device = device or self.current()
        if not device:
            return
        if not self.power():
            self.notify("Bluetooth ist aus – o schaltet ein")
            return
        success, message = pair_session(self.screen, device.mac, device.display)
        self.notify(message, 8)
        self.refresh()

    def trust(self, device: Device | None = None):
        device = device or self.current()
        if not device:
            return
        command = "untrust" if device.trusted else "trust"
        rc, out, err = self.priv.run(["bluetoothctl", command, device.mac])
        self.notify("Vertrauen geändert" if rc == 0 else (err or out or "Fehler"), 5)
        self.refresh()

    def remove(self, device: Device | None = None):
        device = device or self.current()
        if not device:
            return
        if not self.screen.confirm(f"Gerät „{device.display}“ wirklich entfernen?", danger=True):
            return
        rc, out, err = self.priv.run(["bluetoothctl", "remove", device.mac])
        self.notify("Gerät entfernt" if rc == 0 else (err or out or "Fehler"), 6)
        self.refresh()

    def toggle_power(self):
        target = "off" if self.power() else "on"
        rc, out, err = self.priv.run(["bluetoothctl", "power", target], timeout=15)
        self.notify(f"Bluetooth {target}" if rc == 0 else (err or out or "Fehler"), 6)
        self.refresh()

    def start_service(self):
        rc, out, err = self.priv.root(["systemctl", "enable", "--now", "bluetooth.service"], timeout=30)
        self.notify("bluetooth.service gestartet" if rc == 0 else (err or out or "Fehler"), 8)
        self.refresh()

    def help(self):
        self.screen.message(
            "Bluetooth – Hilfe",
            [
                "s startet eine 8-Sekunden-Suche; die Liste aktualisiert sich danach.",
                "Enter oder p koppelt ein Gerät (Passkey/PIN werden hier abgefragt).",
                "c verbindet oder trennt, t setzt Vertrauen, r entfernt ein Gerät.",
                "o schaltet den Adapter ein/aus, e startet den bluetooth-Dienst.",
                "R liest Adapter und Geräte neu ein. q beendet die App.",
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
            self.notify("Aktualisiert")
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
            self.screen.message("Bluetooth", "bluetoothctl fehlt. Installiere bluez und bluez-utils.", "error")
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
    devices = parse_devices("Device AA:BB:CC:DD:EE:FF Kopfhörer\nDevice 11:22:33:44:55:66 Tastatur\n")
    assert devices == [("AA:BB:CC:DD:EE:FF", "Kopfhörer"), ("11:22:33:44:55:66", "Tastatur")]
    info = """
Device AA:BB:CC:DD:EE:FF (Public)
        Alias: Kopfhörer
        Icon: audio-headset
        Paired: yes
        Trusted: yes
        Connected: yes
        Battery Percentage: 0x64 (100)
"""
    device = parse_info(info, "AA:BB:CC:DD:EE:FF")
    assert device.display == "Kopfhörer"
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
        print("AngelOS! Bluetooth-Manager")
        print("Aufruf: angel bt   (TUI; benötigt bluez + bluez-utils)")
        print("Optionen: --selftest")
        return 0
    try:
        curses.wrapper(lambda stdscr: BluetoothApp(ui.Screen(stdscr)).run())
    except KeyboardInterrupt:
        return 130
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
