"""Audio-Manager im AngelOS-Preset-Design.

PipeWire/WirePlumber über wpctl: Ausgabegeräte, Eingabegeräte und Streams mit
Lautstärke, Stummschaltung und Standardgerät. Keine grafische Toolkit-
Abhängigkeit, nur Terminal und PipeWire.
"""

from __future__ import annotations

import concurrent.futures
import curses
import re
import sys
import time
from dataclasses import dataclass

import ui
from system import have, run

_LINE = re.compile(r"^\s*(?:[│├└─]\s*)*(\*)?\s*(\d+)\.\s+(.*?)\s*$")
_VOLUME = re.compile(r"\[vol:\s*([0-9.]+)\s*\]")
_MUTED = re.compile(r"\[MUTED\]")


@dataclass
class AudioNode:
    node_id: int
    name: str
    kind: str
    volume: float = 1.0
    muted: bool = False
    default: bool = False

    @property
    def percent(self) -> int:
        return int(round(self.volume * 100))


def parse_status(text: str) -> tuple[list[AudioNode], list[AudioNode], list[AudioNode]]:
    sinks: list[AudioNode] = []
    sources: list[AudioNode] = []
    streams: list[AudioNode] = []
    section = ""
    in_audio = False
    stream_parent = ""

    for raw in text.splitlines():
        line = raw.rstrip()
        stripped = line.strip(" │├└─")
        if stripped == "Audio":
            in_audio = True
            continue
        if stripped in ("Video", "Settings") and in_audio:
            break
        if not in_audio:
            continue
        if stripped in ("Sinks:", "Sources:", "Streams:", "Devices:", "Filters:"):
            section = stripped[:-1]
            stream_parent = ""
            continue
        match = _LINE.match(line)
        if not match or section not in ("Sinks", "Sources", "Streams"):
            continue
        star, raw_id, rest = match.group(1), match.group(2), match.group(3)
        volume_match = _VOLUME.search(rest)
        volume = float(volume_match.group(1)) if volume_match else 0.0
        name = _VOLUME.sub("", rest).strip()
        muted = bool(_MUTED.search(rest))
        if section == "Streams":
            if not volume_match:
                stream_parent = name
                continue
            node_name = f"{stream_parent} · {name}" if stream_parent else name
            node = AudioNode(int(raw_id), node_name, "Stream", volume, muted, False)
            streams.append(node)
        else:
            if not name:
                continue
            if not volume_match:
                volume = 1.0
            node = AudioNode(int(raw_id), name, section[:-1].lower(), volume, muted, bool(star))
            (sinks if section == "Sinks" else sources).append(node)
    return sinks, sources, streams


def get_volume(node_id: int) -> tuple[float | None, bool | None]:
    rc, out, _ = run(["wpctl", "get-volume", str(node_id)], timeout=2)
    if rc != 0:
        return None, None
    match = re.search(r"Volume:\s*([0-9.]+)", out)
    volume = float(match.group(1)) if match else None
    return volume, "[MUTED]" in out


class AudioApp:
    def __init__(self, screen: ui.Screen):
        self.screen = screen
        self.sinks: list[AudioNode] = []
        self.sources: list[AudioNode] = []
        self.streams: list[AudioNode] = []
        self.tab = "sinks"
        self.selected = 0
        self.offset = 0
        self.error = ""
        self.status = ""
        self.status_until = 0.0
        self.refresh()

    def notify(self, text: str, seconds: float = 3.0):
        self.status = text
        self.status_until = time.time() + seconds

    def nodes(self) -> list[AudioNode]:
        return {"sinks": self.sinks, "sources": self.sources, "streams": self.streams}[self.tab]

    def current(self) -> AudioNode | None:
        nodes = self.nodes()
        if 0 <= self.selected < len(nodes):
            return nodes[self.selected]
        return None

    def refresh(self):
        if not have("wpctl"):
            self.error = "wpctl fehlt. Installiere pipewire und wireplumber."
            return
        rc, out, err = run(["wpctl", "status"], timeout=6)
        if rc != 0:
            self.error = (err or out).strip() or "PipeWire ist nicht erreichbar."
            return
        self.error = ""
        self.sinks, self.sources, self.streams = parse_status(out)
        all_nodes = self.sinks + self.sources + self.streams
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(lambda node: get_volume(node.node_id), all_nodes))
        for node, (volume, muted) in zip(all_nodes, results):
            if volume is not None:
                node.volume = volume
            if muted is not None:
                node.muted = muted
        self.selected = max(0, min(len(self.nodes()) - 1, self.selected)) if self.nodes() else 0

    def default_node(self, kind: str) -> AudioNode | None:
        nodes = self.sinks if kind == "sink" else self.sources
        return next((node for node in nodes if node.default), nodes[0] if nodes else None)

    def set_default(self):
        node = self.current()
        if not node or node.kind == "Stream":
            self.notify("Streams haben kein Standardgerät")
            return
        rc, out, err = run(["wpctl", "set-default", str(node.node_id)], timeout=3)
        if rc == 0:
            self.notify(f"Standard: {node.name}", 4)
        else:
            self.notify((err or out or "Fehler").strip(), 4)
        self.refresh()

    def change_volume(self, delta: float):
        node = self.current()
        if not node:
            return
        amount = f"{abs(int(round(delta * 100)))}%{'+' if delta > 0 else '-'}"
        rc, out, err = run(["wpctl", "set-volume", str(node.node_id), amount], timeout=3)
        if rc == 0:
            self.notify(f"Lautstärke {node.percent}%")
        else:
            self.notify((err or out or "Fehler").strip(), 4)
        self.refresh()

    def set_volume(self, value: float):
        node = self.current()
        if not node:
            return
        rc, out, err = run(["wpctl", "set-volume", str(node.node_id), f"{value:.2f}"], timeout=3)
        if rc == 0:
            self.notify(f"Lautstärke {int(round(value * 100))}%")
        else:
            self.notify((err or out or "Fehler").strip(), 4)
        self.refresh()

    def toggle_mute(self):
        node = self.current()
        if not node:
            return
        rc, out, err = run(["wpctl", "set-mute", str(node.node_id), "toggle"], timeout=3)
        if rc == 0:
            self.notify("Stumm" if not node.muted else "Ton an")
        else:
            self.notify((err or out or "Fehler").strip(), 4)
        self.refresh()

    def help(self):
        self.screen.message(
            "Audio – Hilfe",
            [
                "1 Ausgabe, 2 Eingabe, 3 Streams; Tab wechselt die Bereiche.",
                "Enter setzt das gewählte Gerät als Standard.",
                "+/- ändert die Lautstärke um 5 %, 0 setzt 100 %, 5 setzt 50 %.",
                "m schaltet stumm/laut, r liest PipeWire neu ein.",
                "Streams sind einzelne Anwendungen; dort gilt dieselbe Steuerung.",
            ],
        )

    def draw(self):
        screen = self.screen
        sink = self.default_node("sink")
        source = self.default_node("source")
        volume = "--"
        if sink:
            volume = f"{sink.percent}%"
            if sink.muted:
                volume += " stumm"
        screen.begin()
        screen.header("AUDIO", "PipeWire · WirePlumber", f"Ausgabe {volume}")
        tabs = [("sinks", "Ausgabe"), ("sources", "Eingabe"), ("streams", "Streams")]
        x = 1
        for key, title in tabs:
            text = f" {title} "
            screen.put(2, x, text, "reverse" if self.tab == key else "muted")
            x += ui.text_width(text) + 1
        if sink:
            screen.put(3, 1, f"{ui.icon('volume')} Standard-Ausgabe: {ui.clip(sink.name, 60)}", "muted", screen.w - 2)
        if source:
            screen.put(4, 1, f"{ui.icon('audio')} Standard-Eingabe: {ui.clip(source.name, 60)}", "muted", screen.w - 2)
        if self.error:
            screen.put(5, 1, ui.clip(self.error, screen.w - 2), "warn")
        body_y = 6
        body_height = max(5, screen.h - 11)
        self.draw_nodes(body_y, 0, body_height, screen.w)
        self.draw_detail(screen.h - 5, 0, 3, screen.w)
        hints = "1/2/3 · Enter Standard · +/- Vol · m Stumm · 0/5 100/50 % · ? · q"
        if self.status and time.time() < self.status_until:
            hints = self.status
        screen.footer(hints)
        screen.end()

    def draw_nodes(self, y: int, x: int, height: int, width: int):
        screen = self.screen
        nodes = self.nodes()
        titles = {"sinks": "Ausgabegeräte", "sources": "Eingabegeräte", "streams": "Streams"}
        screen.panel(y, x, height, width, f"{titles[self.tab]} · {len(nodes)}")
        visible = max(1, height - 2)
        if self.selected < self.offset:
            self.offset = self.selected
        elif self.selected >= self.offset + visible:
            self.offset = self.selected - visible + 1
        if not nodes:
            screen.put(y + 2, x + 2, "Keine Geräte in diesem Bereich.", "dim", width - 4)
        for row in range(visible):
            index = self.offset + row
            if index >= len(nodes):
                break
            node = nodes[index]
            selected = index == self.selected
            marker = "*" if node.default else " "
            glyph = ui.icon("volume") if node.kind != "Stream" else ui.icon("media")
            mute = " stumm" if node.muted else ""
            name = ui.clip(node.name, max(1, width - 38))
            bar = ui.bar(node.percent, 10)
            text = f"{'❯' if selected else ' '} {marker} {glyph} {name}"
            meta = f"{bar} {node.percent:3d}%{mute}"
            available = width - 4
            line = ui.pad(text, max(1, available - ui.text_width(meta) - 1)) + meta
            screen.put(y + 1 + row, x + 2, ui.pad(line, available), "reverse" if selected else "text", available)

    def draw_detail(self, y: int, x: int, height: int, width: int):
        screen = self.screen
        node = self.current()
        screen.panel(y, x, height, width, "Auswahl")
        if not node:
            screen.put(y + 1, x + 2, "Kein Eintrag gewählt.", "dim", width - 4)
            return
        state = "Standard" if node.default else ("Stream" if node.kind == "Stream" else "Gerät")
        mute = " · stumm" if node.muted else ""
        screen.put(y + 1, x + 2,
                   f"ID {node.node_id} · {state} · {node.percent}%{mute} · {ui.clip(node.name, width - 40)}",
                   "muted", width - 4)

    def handle(self, ch: int) -> bool:
        if ch == -1:
            return True
        if ch == ord("q"):
            return False
        if ch == ord("?"):
            self.help()
            return True
        if ch == ord("1"):
            self.tab = "sinks"
            self.selected = 0
            return True
        if ch == ord("2"):
            self.tab = "sources"
            self.selected = 0
            return True
        if ch == ord("3"):
            self.tab = "streams"
            self.selected = 0
            return True
        if ch == ord("\t"):
            order = ["sinks", "sources", "streams"]
            self.tab = order[(order.index(self.tab) + 1) % len(order)]
            self.selected = 0
            return True
        if ch in (curses.KEY_UP, ord("k")):
            self.selected = max(0, self.selected - 1)
            return True
        if ch in (curses.KEY_DOWN, ord("j")):
            self.selected = min(max(0, len(self.nodes()) - 1), self.selected + 1)
            return True
        if ch in (10, 13, curses.KEY_ENTER):
            self.set_default()
            return True
        if ch in (ord("+"), ord("=")):
            self.change_volume(0.05)
            return True
        if ch in (ord("-"), ord("_")):
            self.change_volume(-0.05)
            return True
        if ch == ord("m"):
            self.toggle_mute()
            return True
        if ch == ord("0"):
            self.set_volume(1.0)
            return True
        if ch == ord("5"):
            self.set_volume(0.5)
            return True
        if ch == ord("r"):
            self.refresh()
            self.notify("Aktualisiert")
            return True
        return True

    def tick(self):
        if self.status and time.time() >= self.status_until:
            self.status = ""

    def run(self) -> int:
        if not have("wpctl"):
            self.screen.message("Audio", "wpctl fehlt. Installiere pipewire und wireplumber.", "error")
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
    sample = """
Audio
 ├─ Devices:
 │      41. Built-in Audio                      [alsa]
 │
 ├─ Sinks:
 │  *   48. Built-in Audio Analog Stereo        [vol: 0.50]
 │      49. USB-Kopfhörer                       [vol: 0.80]
 │
 ├─ Sources:
 │  *   50. Built-in Audio Analog Stereo        [vol: 1.00]
 │
 ├─ Filters:
 │
 └─ Streams:
        55. Firefox
             56. output_FR                        [vol: 1.00]
             57. output_FL                        [vol: 0.60]

Video
 └─ Devices:
"""
    sinks, sources, streams = parse_status(sample)
    assert len(sinks) == 2 and len(sources) == 1 and len(streams) == 2, (sinks, sources, streams)
    assert sinks[0].default and sinks[0].percent == 50
    assert sinks[1].name == "USB-Kopfhörer"
    assert streams[0].name == "Firefox · output_FR"
    assert streams[1].percent == 60
    print("angel-audio selftest: ok")
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--selftest" in argv:
        return selftest()
    if "--help" in argv or "-h" in argv:
        print("AngelOS! Audio-Manager")
        print("Aufruf: angel audio   (TUI; benötigt pipewire + wireplumber)")
        print("Optionen: --selftest")
        return 0
    try:
        curses.wrapper(lambda stdscr: AudioApp(ui.Screen(stdscr)).run())
    except KeyboardInterrupt:
        return 130
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
