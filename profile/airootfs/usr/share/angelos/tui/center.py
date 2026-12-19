"""Control center - entry point for the five AngelOS terminal apps."""

from __future__ import annotations

import curses
import os
import subprocess
import sys
import time
from dataclasses import dataclass

import ui
from system import angel_command, read_release


@dataclass
class AppEntry:
    name: str
    command: str
    icon: str
    description: str


APPS = [
    AppEntry("Media Player", "media", "media",
             "AngelPlayer · VLC rebuild: library, playlist, seeking, volume."),
    AppEntry("Bluetooth", "bt", "bt",
             "Scan, pair, connect and trust BlueZ devices, battery level."),
    AppEntry("Network", "net", "wifi",
             "Wi-Fi and LAN through NetworkManager; IP, gateway and DNS."),
    AppEntry("Audio", "audio", "audio",
             "PipeWire: control outputs, inputs and streams, choose default."),
    AppEntry("Settings", "settings", "settings",
             "Theme, transparency, update channel, preset and system."),
]


class CenterApp:
    def __init__(self, screen: ui.Screen):
        self.screen = screen
        self.selected = 0
        self.release = read_release()
        self.status = ""
        self.status_until = 0.0

    def notify(self, text: str, seconds: float = 5.0):
        self.status = text
        self.status_until = time.time() + seconds

    def draw(self):
        screen = self.screen
        screen.begin()
        screen.header(
            "CONTROL CENTER", "AngelOS! · Terminal Apps",
            f"{self.release.get('ANGELOS_VERSION', '1.0')} {self.release.get('ANGELOS_CODENAME', 'Auriel')}",
        )
        screen.put(2, 1, "Five tools, one design: black/white, transparent, no mouse.", "muted", screen.w - 2)
        body_y = 4
        body_height = max(6, screen.h - 7)
        if screen.w >= 86:
            left = max(38, int(screen.w * 0.46))
            self.draw_list(body_y, 0, body_height, left)
            self.draw_preview(body_y, left, body_height, screen.w - left)
        else:
            list_height = max(6, body_height - 5)
            self.draw_list(body_y, 0, list_height, screen.w)
            self.draw_preview(body_y + list_height, 0, 5, screen.w)
        hints = "↑↓ Select · Enter Launch · Tab Apps · ? · q"
        if self.status and time.time() < self.status_until:
            hints = self.status
        screen.footer(hints)
        screen.end()

    def draw_list(self, y: int, x: int, height: int, width: int):
        screen = self.screen
        screen.panel(y, x, height, width, "Apps")
        visible = max(1, height - 2)
        offset = max(0, min(self.selected - visible // 2, len(APPS) - visible))
        for row in range(visible):
            index = offset + row
            if index >= len(APPS):
                break
            app = APPS[index]
            selected = index == self.selected
            text = f"{'❯' if selected else ' '} {ui.icon(app.icon)}  {app.name}"
            screen.put(y + 1 + row, x + 2, ui.pad(text, width - 4), "reverse" if selected else "text", width - 4)
        screen.put(y + height - 2, x + 2, "Tip: angel <app> starts the app directly", "dim", width - 4)

    def draw_preview(self, y: int, x: int, height: int, width: int):
        screen = self.screen
        screen.panel(y, x, height, width, "Description")
        app = APPS[self.selected]
        screen.put(y + 1, x + 2, f"{ui.icon(app.icon)} {app.name}", "strong", width - 4)
        desc_top = y + 2 if height < 7 else y + 3
        available = max(1, height - (desc_top - y) - 1)
        for index, line in enumerate(ui.wrap_text(app.description, width - 4)[:available]):
            screen.put(desc_top + index, x + 2, line, "text", width - 4)
        screen.put(y + height - 2, x + 2, f"Command: angel {app.command}", "muted", width - 4)

    def launch(self):
        app = APPS[self.selected]
        command = [angel_command(), app.command]
        self.screen.suspend()
        try:
            subprocess.call(command)
        except OSError as exc:
            self.screen.resume()
            self.screen.message("Launch", f"Could not start {app.name}:\n{exc}", "error")
            return
        self.screen.resume()
        self.notify(f"{app.name} closed")

    def help(self):
        self.screen.message(
            "Control Center",
            [
                "↑↓ selects an app, Enter starts it in the current terminal.",
                "When the app ends, the control center returns.",
                "Direct: angel media · angel bt · angel net · angel audio · angel settings.",
            ],
        )

    def handle(self, ch: int) -> bool:
        if ch == -1:
            return True
        if ch == ord("q"):
            return False
        if ch == ord("?"):
            self.help()
            return True
        if ch in (curses.KEY_UP, ord("k")):
            self.selected = max(0, self.selected - 1)
            return True
        if ch in (curses.KEY_DOWN, ord("j"), ord("\t")):
            self.selected = (self.selected + 1) % len(APPS)
            return True
        if ch in (10, 13, curses.KEY_ENTER):
            self.launch()
            return True
        return True

    def tick(self):
        if self.status and time.time() >= self.status_until:
            self.status = ""

    def run(self) -> int:
        while True:
            self.draw()
            ch = self.screen.getch()
            if ch == -1:
                self.tick()
                continue
            if not self.handle(ch):
                break
        return 0


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--help" in argv or "-h" in argv:
        print("AngelOS! Control Center")
        print("Usage: angel center")
        return 0
    try:
        curses.wrapper(lambda stdscr: CenterApp(ui.Screen(stdscr)).run())
    except KeyboardInterrupt:
        return 130
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
