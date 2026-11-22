"""Netzwerk-Manager im AngelOS-Preset-Design.

NetworkManager über nmcli: WLAN suchen und verbinden, LAN-Schnittstellen
steuern, gespeicherte Verbindungen verwalten und Adressen/Gateway/DNS anzeigen.
Schreibende Aktionen eskalieren nur bei fehlender Berechtigung nach sudo.
"""

from __future__ import annotations

import curses
import sys
import time
from dataclasses import dataclass

import ui
from system import Privileged, have, run, split_colon


@dataclass
class Wifi:
    ssid: str
    signal: int
    security: str
    active: bool
    saved: bool = False


@dataclass
class NetDevice:
    name: str
    kind: str
    state: str
    connection: str

    @property
    def is_wifi(self) -> bool:
        return self.kind == "wifi"

    @property
    def is_ethernet(self) -> bool:
        return self.kind == "ethernet"

    @property
    def connected(self) -> bool:
        return self.state.startswith("connected")


@dataclass
class SavedConnection:
    name: str
    uuid: str
    kind: str
    device: str


def parse_device_status(text: str) -> list[NetDevice]:
    devices = []
    for line in text.splitlines():
        parts = split_colon(line)
        if len(parts) < 4:
            continue
        name, kind, state, connection = parts[0], parts[1], parts[2], ":".join(parts[3:])
        if name:
            devices.append(NetDevice(name, kind, state, connection))
    return devices


def parse_wifi(text: str) -> list[Wifi]:
    found: dict[str, Wifi] = {}
    for line in text.splitlines():
        parts = split_colon(line)
        if len(parts) < 4:
            continue
        in_use, ssid, signal, security = parts[0], parts[1], parts[2], ":".join(parts[3:])
        try:
            strength = int(signal)
        except ValueError:
            strength = 0
        if not ssid:
            ssid = "(versteckt)"
        active = in_use.strip() == "*"
        current = found.get(ssid)
        if current is None or active or strength > current.signal:
            found[ssid] = Wifi(ssid, strength, security or "--", active)
    return sorted(found.values(), key=lambda wifi: (not wifi.active, -wifi.signal, wifi.ssid.lower()))


def parse_connections(text: str) -> list[SavedConnection]:
    connections = []
    for line in text.splitlines():
        parts = split_colon(line)
        if len(parts) < 4:
            continue
        connections.append(SavedConnection(parts[0], parts[1], parts[2], parts[3]))
    return connections


def parse_detail(text: str) -> dict[str, list[str]]:
    values: dict[str, list[str]] = {}
    for line in text.splitlines():
        parts = split_colon(line)
        if len(parts) < 2:
            continue
        key = parts[0].split("[", 1)[0]
        value = ":".join(parts[1:]).strip()
        values.setdefault(key, []).append(value)
    return values


class NetworkApp:
    def __init__(self, screen: ui.Screen):
        self.screen = screen
        self.priv = Privileged(screen)
        self.tab = "wlan"
        self.devices: list[NetDevice] = []
        self.wifi: list[Wifi] = []
        self.saved: list[SavedConnection] = []
        self.wifi_radio = "unbekannt"
        self.connectivity = "unbekannt"
        self.selected = 0
        self.offset = 0
        self.error = ""
        self.status = ""
        self.status_until = 0.0
        self.last_status_poll = 0.0
        self.detail: dict[str, list[str]] = {}
        self.detail_device = ""
        self.refresh()

    def notify(self, text: str, seconds: float = 4.0):
        self.status = text
        self.status_until = time.time() + seconds

    # -- Daten ------------------------------------------------------------
    def wifi_device(self) -> NetDevice | None:
        return next((device for device in self.devices if device.is_wifi), None)

    def ethernet_devices(self) -> list[NetDevice]:
        return [device for device in self.devices if device.is_ethernet]

    def current_wifi(self) -> Wifi | None:
        if 0 <= self.selected < len(self.wifi):
            return self.wifi[self.selected]
        return None

    def current_device(self) -> NetDevice | None:
        devices = self.devices if self.tab == "lan" else [device for device in self.devices if device.is_wifi]
        if 0 <= self.selected < len(devices):
            return devices[self.selected]
        return devices[0] if devices else None

    def saved_for(self, ssid: str) -> SavedConnection | None:
        return next((connection for connection in self.saved if connection.name == ssid and "wireless" in connection.kind), None)

    def refresh(self, keep_selection: bool = True):
        if not have("nmcli"):
            self.error = "nmcli fehlt. Installiere networkmanager."
            return
        old = self.selected
        rc, radio, _ = run(["nmcli", "radio", "wifi"], timeout=4)
        self.wifi_radio = radio.strip() or "unbekannt"
        rc, connectivity, _ = run(["nmcli", "networking", "connectivity"], timeout=4)
        self.connectivity = connectivity.strip() or "unbekannt"
        rc, out, err = run(["nmcli", "-t", "-f", "DEVICE,TYPE,STATE,CONNECTION", "device", "status"], timeout=6)
        if rc == 0:
            self.devices = parse_device_status(out)
        else:
            self.error = (err or out).strip()
        rc, out, _ = run(["nmcli", "-t", "-f", "NAME,UUID,TYPE,DEVICE", "connection", "show"], timeout=6)
        if rc == 0:
            self.saved = parse_connections(out)
        rc, out, _ = run(["nmcli", "-t", "-f", "IN-USE,SSID,SIGNAL,SECURITY", "device", "wifi", "list"], timeout=10)
        if rc == 0:
            self.wifi = parse_wifi(out)
            for wifi in self.wifi:
                wifi.saved = self.saved_for(wifi.ssid) is not None
        if keep_selection:
            self.selected = old
        self.clamp()
        self.load_detail()

    def clamp(self):
        items = self.wifi if self.tab == "wlan" else self.ethernet_devices()
        self.selected = max(0, min(len(items) - 1, self.selected)) if items else 0

    def load_detail(self):
        device = self.current_device()
        if not device:
            self.detail = {}
            self.detail_device = ""
            return
        rc, out, _ = run([
            "nmcli", "-t", "-f",
            "GENERAL.DEVICE,GENERAL.TYPE,GENERAL.STATE,GENERAL.CONNECTION,GENERAL.HWADDR,IP4.ADDRESS,IP4.GATEWAY,IP4.DNS,IP6.ADDRESS",
            "device", "show", device.name,
        ], timeout=6)
        self.detail = parse_detail(out) if rc == 0 else {}
        self.detail_device = device.name

    # -- Aktionen ---------------------------------------------------------
    def connect_wifi(self, wifi: Wifi | None = None, hidden: bool = False, ssid: str | None = None, password: str | None = None):
        wifi = wifi or self.current_wifi()
        if ssid is None and wifi is not None:
            ssid = wifi.ssid
        if not ssid:
            self.notify("Keine SSID gewählt")
            return
        saved = self.saved_for(ssid)
        if saved and not hidden and password is None:
            rc, out, err = self.priv.run(["nmcli", "connection", "up", saved.name], timeout=35)
            self.notify(f"Verbunden mit {ssid}" if rc == 0 else (err or out or "Verbindung fehlgeschlagen"), 8)
            self.refresh()
            return
        if password is None and wifi is not None and wifi.security not in ("--", ""):
            password = self.screen.prompt(f"WLAN-Passwort für {ssid}", secret=True)
            if password is None:
                return
        args = ["nmcli", "--ask", "device", "wifi", "connect", ssid]
        if hidden:
            args += ["hidden", "yes"]
        rc, out, err = self.priv.run(args, timeout=40,
                                      input_text=(password + "\n") if password else None)
        if rc != 0 and password is not None:
            fallback = ["nmcli", "device", "wifi", "connect", ssid, "password", password]
            if hidden:
                fallback += ["hidden", "yes"]
            rc2, out2, err2 = self.priv.run(fallback, timeout=40)
            if rc2 == 0:
                rc, out, err = rc2, out2, err2
        self.notify(f"Verbunden mit {ssid}" if rc == 0 else (err or out or "Verbindung fehlgeschlagen").strip().splitlines()[-1], 8)
        self.refresh()

    def disconnect(self):
        device = self.current_device()
        if not device:
            self.notify("Kein Gerät gewählt")
            return
        rc, out, err = self.priv.run(["nmcli", "device", "disconnect", device.name], timeout=20)
        self.notify("Getrennt" if rc == 0 else (err or out or "Trennen fehlgeschlagen"), 6)
        self.refresh()

    def toggle_wifi(self):
        target = "off" if self.wifi_radio == "enabled" else "on"
        rc, out, err = self.priv.run(["nmcli", "radio", "wifi", target], timeout=15)
        self.notify(f"WLAN {target}" if rc == 0 else (err or out or "Fehler"), 6)
        self.refresh()

    def rescan(self):
        rc, out, err = self.priv.run(["nmcli", "device", "wifi", "rescan"], timeout=20)
        if rc == 0:
            self.notify("WLAN-Suche gestartet")
        else:
            self.notify((err or out or "Suche fehlgeschlagen"), 6)
        self.refresh()

    def saved_menu(self):
        if not self.saved:
            self.notify("Keine gespeicherten Verbindungen")
            return
        names = [f"{connection.name}  ({connection.kind})" for connection in self.saved]
        index = self.screen.choose("Gespeicherte Verbindungen", names)
        if index is None:
            return
        connection = self.saved[index]
        rc, out, err = self.priv.run(["nmcli", "connection", "up", connection.name], timeout=35)
        self.notify(f"{connection.name} aktiviert" if rc == 0 else (err or out or "Fehler"), 8)
        self.refresh()

    def forget(self):
        wifi = self.current_wifi() if self.tab == "wlan" else None
        connection = self.saved_for(wifi.ssid) if wifi else None
        if not connection and self.tab == "wlan":
            self.notify("Keine gespeicherte Verbindung für dieses Netz")
            return
        if not connection:
            self.notify("Nur im WLAN-Reiter verfügbar")
            return
        if not self.screen.confirm(f"Gespeicherte Verbindung „{connection.name}“ löschen?", danger=True):
            return
        rc, out, err = self.priv.run(["nmcli", "connection", "delete", connection.uuid], timeout=20)
        self.notify("Verbindung gelöscht" if rc == 0 else (err or out or "Löschen fehlgeschlagen"), 6)
        self.refresh()

    def hidden_network(self):
        ssid = self.screen.prompt("SSID des versteckten Netzes", hint="Name des WLANs")
        if not ssid:
            return
        password = self.screen.prompt(f"WLAN-Passwort für {ssid}", secret=True)
        if password is None:
            return
        self.connect_wifi(hidden=True, ssid=ssid, password=password)

    def show_details(self):
        device = self.current_device()
        if not device:
            self.screen.message("Details", "Kein Gerät gewählt.", "warn")
            return
        self.load_detail()
        values = self.detail
        lines = [
            f"Gerät: {device.name} ({device.kind})",
            f"Status: {device.state}",
            f"Verbindung: {device.connection or '–'}",
        ]
        for key, title in (
            ("IP4.ADDRESS", "IPv4"),
            ("IP4.GATEWAY", "Gateway"),
            ("IP4.DNS", "DNS"),
            ("IP6.ADDRESS", "IPv6"),
        ):
            if key in values:
                lines.append(f"{title}: {', '.join(values[key])}")
        if "GENERAL.HWADDR" in values:
            lines.append(f"MAC: {values['GENERAL.HWADDR'][0]}")
        self.screen.message(f"Netzwerk · {device.name}", lines)

    def help(self):
        self.screen.message(
            "Netzwerk – Hilfe",
            [
                "1 WLAN, 2 LAN, 3 Details; Tab wechselt die Reiter.",
                "Enter verbindet das gewählte Netz/Gerät, d trennt die Verbindung.",
                "s zeigt gespeicherte Verbindungen, f löscht die gewählte.",
                "w schaltet WLAN ein/aus, r startet eine neue WLAN-Suche.",
                "h verbindet ein verstecktes WLAN (SSID und Passwort werden abgefragt).",
                "R liest alles neu ein. Der Status oben zeigt Konnektivität und Funkstatus.",
            ],
        )

    # -- Zeichnen ---------------------------------------------------------
    def draw(self):
        screen = self.screen
        screen.begin()
        radio = "AN" if self.wifi_radio == "enabled" else "AUS"
        screen.header("NETZWERK", "NetworkManager · WLAN/LAN", f"{self.connectivity} · WLAN {radio}")
        tabs = [("wlan", "WLAN"), ("lan", "LAN"), ("details", "Details")]
        x = 1
        for key, title in tabs:
            attr = "reverse" if self.tab == key else "muted"
            text = f" {title} "
            screen.put(2, x, text, attr)
            x += ui.text_width(text) + 1
        if self.error:
            screen.put(3, 1, ui.clip(self.error, screen.w - 2), "warn")
        body_y = 4
        body_height = max(5, screen.h - 9)
        if self.tab == "wlan":
            self.draw_wifi(body_y, 0, body_height, screen.w)
        elif self.tab == "lan":
            self.draw_lan(body_y, 0, body_height, screen.w)
        else:
            self.draw_details(body_y, 0, body_height, screen.w)
        self.draw_status(screen.h - 5, 0, 3, screen.w)
        hints = "1/2/3 · Enter Verbinden · d Trennen · s Gespeichert · w WLAN · r Suche · ? · q"
        if self.status and time.time() < self.status_until:
            hints = self.status
        screen.footer(hints)
        screen.end()

    def draw_wifi(self, y: int, x: int, height: int, width: int):
        screen = self.screen
        screen.panel(y, x, height, width, f"WLAN · {len(self.wifi)} Netze")
        visible = max(1, height - 2)
        if self.selected < self.offset:
            self.offset = self.selected
        elif self.selected >= self.offset + visible:
            self.offset = self.selected - visible + 1
        if not self.wifi:
            screen.put(y + 2, x + 2, "Keine Netze gefunden. r startet eine Suche.", "dim", width - 4)
        for row in range(visible):
            index = self.offset + row
            if index >= len(self.wifi):
                break
            wifi = self.wifi[index]
            selected = index == self.selected
            lock = ui.icon("lock") if wifi.security not in ("--", "") else " "
            marker = "*" if wifi.active else " "
            signal = ui.bar(wifi.signal, 8)
            text = f"{'❯' if selected else ' '} {marker} {lock} {ui.clip(wifi.ssid, max(1, width - 36))}"
            meta = f"{signal} {wifi.signal:3d}%  {wifi.security}"
            if wifi.saved:
                meta += "  ✓"
            available = width - 4
            line = ui.pad(text, max(1, available - ui.text_width(meta) - 1)) + meta
            screen.put(y + 1 + row, x + 2, ui.pad(line, available), "reverse" if selected else "text", available)

    def draw_lan(self, y: int, x: int, height: int, width: int):
        screen = self.screen
        devices = self.ethernet_devices()
        screen.panel(y, x, height, width, f"LAN · {len(devices)} Schnittstellen")
        if not devices:
            screen.put(y + 2, x + 2, "Keine Ethernet-Schnittstelle gefunden.", "dim", width - 4)
        visible = max(1, height - 2)
        for row in range(visible):
            if row >= len(devices):
                break
            device = devices[row]
            selected = row == self.selected
            state = "●" if device.connected else "○"
            text = f"{'❯' if selected else ' '} {state} {ui.icon('lan')} {device.name}"
            meta = f"{device.state:<12} {device.connection or '–'}"
            available = width - 4
            line = ui.pad(text, max(1, available - ui.text_width(meta) - 1)) + meta
            screen.put(y + 1 + row, x + 2, ui.pad(line, available), "reverse" if selected else "text", available)

    def draw_details(self, y: int, x: int, height: int, width: int):
        screen = self.screen
        screen.panel(y, x, height, width, f"Details · {self.detail_device or 'kein Gerät'}")
        device = self.current_device()
        lines: list[str] = []
        if device:
            lines.append(f"{ui.icon('lan')} {device.name}  ({device.kind})")
            lines.append(f"Status: {device.state}   Verbindung: {device.connection or '–'}")
            for key, title in (("IP4.ADDRESS", "IPv4"), ("IP4.GATEWAY", "Gateway"), ("IP4.DNS", "DNS"), ("IP6.ADDRESS", "IPv6")):
                if key in self.detail:
                    lines.append(f"{title}: {', '.join(self.detail[key])}")
            if "GENERAL.HWADDR" in self.detail:
                lines.append(f"MAC: {self.detail['GENERAL.HWADDR'][0]}")
        if not lines:
            lines.append("Kein Gerät gewählt.")
        for row, line in enumerate(lines[: max(1, height - 2)]):
            screen.put(y + 1 + row, x + 2, ui.clip(line, width - 4), "text" if row else "strong", width - 4)

    def draw_status(self, y: int, x: int, height: int, width: int):
        screen = self.screen
        screen.panel(y, x, height, width, "Status")
        active = [device for device in self.devices if device.connected]
        parts = []
        for device in active:
            parts.append(f"{device.name}: {device.connection or device.state}")
        text = "  ·  ".join(parts) if parts else "Keine aktive Verbindung"
        screen.put(y + 1, x + 2, ui.clip(text, width - 4), "muted", width - 4)

    # -- Eingabe ----------------------------------------------------------
    def handle(self, ch: int) -> bool:
        if ch == -1:
            return True
        if ch == ord("q"):
            return False
        if ch == ord("?"):
            self.help()
            return True
        if ch in (ord("1"),):
            self.tab = "wlan"
            self.selected = 0
            self.load_detail()
            return True
        if ch in (ord("2"),):
            self.tab = "lan"
            self.selected = 0
            self.load_detail()
            return True
        if ch in (ord("3"),):
            self.tab = "details"
            self.load_detail()
            return True
        if ch == ord("\t"):
            order = ["wlan", "lan", "details"]
            self.tab = order[(order.index(self.tab) + 1) % len(order)]
            self.selected = 0
            self.load_detail()
            return True
        if ch in (curses.KEY_UP, ord("k")):
            self.selected = max(0, self.selected - 1)
            if self.tab != "details":
                self.load_detail()
            return True
        if ch in (curses.KEY_DOWN, ord("j")):
            items = self.wifi if self.tab == "wlan" else self.ethernet_devices()
            self.selected = min(max(0, len(items) - 1), self.selected + 1)
            if self.tab != "details":
                self.load_detail()
            return True
        if ch in (10, 13, curses.KEY_ENTER):
            if self.tab == "wlan":
                wifi = self.current_wifi()
                if wifi and wifi.active:
                    self.show_details()
                else:
                    self.connect_wifi(wifi)
            elif self.tab == "lan":
                device = self.current_device()
                if device and device.connected:
                    self.show_details()
                elif device:
                    rc, out, err = self.priv.run(["nmcli", "device", "connect", device.name], timeout=30)
                    self.notify("Verbunden" if rc == 0 else (err or out or "Fehler"), 8)
                    self.refresh()
            else:
                self.show_details()
            return True
        if ch == ord("d"):
            self.disconnect()
            return True
        if ch == ord("w"):
            self.toggle_wifi()
            return True
        if ch == ord("r"):
            self.rescan()
            return True
        if ch == ord("s"):
            self.saved_menu()
            return True
        if ch == ord("f"):
            self.forget()
            return True
        if ch == ord("h"):
            self.hidden_network()
            return True
        if ch == ord("R"):
            self.refresh()
            self.notify("Aktualisiert")
            return True
        return True

    def tick(self):
        if self.status and time.time() >= self.status_until:
            self.status = ""
        now = time.time()
        if now - self.last_status_poll > 4:
            self.last_status_poll = now
            rc, radio, _ = run(["nmcli", "radio", "wifi"], timeout=2)
            if rc == 0:
                self.wifi_radio = radio.strip() or self.wifi_radio
            rc, connectivity, _ = run(["nmcli", "networking", "connectivity"], timeout=2)
            if rc == 0:
                self.connectivity = connectivity.strip() or self.connectivity

    def run(self) -> int:
        if not have("nmcli"):
            self.screen.message("Netzwerk", "nmcli fehlt. Installiere networkmanager.", "error")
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
    status = "wlan0:wifi:connected:MeinNetz\neth0:ethernet:disconnected:\n"
    devices = parse_device_status(status)
    assert len(devices) == 2
    assert devices[0].is_wifi and devices[0].connected
    assert devices[1].is_ethernet and not devices[1].connected
    wifi = parse_wifi("*:MeinNetz:82:WPA2\n :Anderes:40:WPA3\n:MeinNetz:30:WPA2\n")
    assert len(wifi) == 2
    assert wifi[0].ssid == "MeinNetz" and wifi[0].active and wifi[0].signal == 82
    connections = parse_connections("MeinNetz:1234-5678:802-11-wireless:wlan0\n")
    assert connections[0].name == "MeinNetz"
    detail = parse_detail("IP4.ADDRESS[1]:192.168.1.20/24\nIP4.GATEWAY:192.168.1.1\n")
    assert detail["IP4.ADDRESS"] == ["192.168.1.20/24"]
    assert detail["IP4.GATEWAY"] == ["192.168.1.1"]
    print("angel-net selftest: ok")
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--selftest" in argv:
        return selftest()
    if "--help" in argv or "-h" in argv:
        print("AngelOS! Netzwerk-Manager")
        print("Aufruf: angel net   (TUI; benötigt networkmanager/nmcli)")
        print("Optionen: --selftest")
        return 0
    try:
        curses.wrapper(lambda stdscr: NetworkApp(ui.Screen(stdscr)).run())
    except KeyboardInterrupt:
        return 130
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
