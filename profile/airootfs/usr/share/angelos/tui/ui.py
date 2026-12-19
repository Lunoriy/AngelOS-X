"""Shared terminal interface for the AngelOS! apps.

Design: black/white, light grayscale (xterm 245-255), no custom background
colors. The background stays visible in a transparent terminal or over video.
Nerd Font icons are optional and fall back to text labels automatically
(ANGELOS_ICONS=0).
"""

from __future__ import annotations

import curses
import importlib.util
import sys
import locale
import os
import unicodedata


# Mono fallback values (xterm 256-color indexes) when angel_colors.py is unavailable.
GRAY_DIM = 245
GRAY_MUTED = 248
GRAY_TEXT = 252
GRAY_STRONG = 255


def _load_colors_module():
    here = os.path.dirname(os.path.abspath(__file__))
    candidates = [
        os.environ.get("ANGEL_COLORS_PY"),
        "/usr/share/angelos/shell/angel_colors.py",
        os.path.join(os.path.dirname(here), "shell", "angel_colors.py"),
    ]
    for path in candidates:
        if not path or not os.path.isfile(path):
            continue
        try:
            spec = importlib.util.spec_from_file_location("angelos_colors", path)
            module = importlib.util.module_from_spec(spec)
            sys.modules["angelos_colors"] = module
            spec.loader.exec_module(module)
            if hasattr(module, "Style") and hasattr(module, "ANSI256"):
                return module
        except Exception:
            continue
    return None


def theme_roles():
    """Return (mode, role -> 256-color index) for the active color mode."""
    module = _load_colors_module()
    if module is not None:
        try:
            style = module.Style.create(tty=True)
            mode = style.mode
            table = module.ANSI256[mode]
            return mode, {
                "strong": table["sky"],
                "text": table["fg"],
                "muted": table["dim"],
                "dim": table["dim"],
            }
        except Exception:
            pass
    return "mono", {
        "strong": GRAY_STRONG,
        "text": GRAY_TEXT,
        "muted": GRAY_MUTED,
        "dim": GRAY_DIM,
    }

ICONS = {
    "logo": "\u2726",
    "media": "\uf001",
    "play": "\uf04b",
    "pause": "\uf04c",
    "stop": "\uf04d",
    "next": "\uf051",
    "prev": "\uf048",
    "volume": "\uf028",
    "mute": "\uf026",
    "bt": "\uf293",
    "wifi": "\uf1eb",
    "lan": "\uf0e8",
    "network": "\uf0ac",
    "audio": "\uf130",
    "headset": "\uf025",
    "keyboard": "\uf11c",
    "mouse": "\uf245",
    "phone": "\uf10b",
    "computer": "\uf109",
    "settings": "\uf013",
    "folder": "\uf07b",
    "file": "\uf15b",
    "search": "\uf002",
    "refresh": "\uf021",
    "power": "\uf011",
    "trash": "\uf1f8",
    "check": "\uf00c",
    "lock": "\uf023",
    "key": "\uf084",
    "clock": "\uf017",
    "user": "\uf007",
    "cpu": "\uf2db",
    "ram": "\uf1c0",
    "disk": "\uf0a0",
    "globe": "\uf0ac",
    "info": "\uf05a",
    "warn": "\uf071",
    "error": "\uf00d",
    "exit": "\uf08b",
}
ASCII = {
    "logo": "*",
    "media": "MUS",
    "play": ">",
    "pause": "||",
    "stop": "#",
    "next": ">>",
    "prev": "<<",
    "volume": "VOL",
    "mute": "MUTE",
    "bt": "BT",
    "wifi": "WIFI",
    "lan": "LAN",
    "network": "NET",
    "audio": "AUDIO",
    "headset": "HS",
    "keyboard": "KB",
    "mouse": "MS",
    "phone": "PH",
    "computer": "PC",
    "settings": "CFG",
    "folder": "DIR",
    "file": "FILE",
    "search": "?",
    "refresh": "R",
    "power": "ON",
    "trash": "X",
    "check": "OK",
    "lock": "LOCK",
    "key": "KEY",
    "clock": "T",
    "user": "U",
    "cpu": "CPU",
    "ram": "RAM",
    "disk": "DISK",
    "globe": "IP",
    "info": "i",
    "warn": "!",
    "error": "x",
    "exit": "Q",
}


def icons_enabled() -> bool:
    return os.environ.get("ANGELOS_ICONS", "1") != "0"


def icon(name: str) -> str:
    if icons_enabled():
        return ICONS.get(name, "\u2726")
    return ASCII.get(name, name)


def label(name: str, text: str = "") -> str:
    glyph = icon(name)
    return f"{glyph} {text}".rstrip()


def text_width(text: str) -> int:
    width = 0
    for char in text:
        if unicodedata.combining(char):
            continue
        width += 2 if unicodedata.east_asian_width(char) in "WF" else 1
    return width


def clip(text: str, width: int) -> str:
    if width <= 0:
        return ""
    out = []
    used = 0
    for char in text:
        char_width = 0 if unicodedata.combining(char) else (
            2 if unicodedata.east_asian_width(char) in "WF" else 1
        )
        if used + char_width > width:
            break
        out.append(char)
        used += char_width
    return "".join(out)


def pad(text: str, width: int, align: str = "left") -> str:
    text = clip(text, width)
    space = width - text_width(text)
    if space <= 0:
        return text
    if align == "right":
        return " " * space + text
    if align == "center":
        left = space // 2
        return " " * left + text + " " * (space - left)
    return text + " " * space


def wrap_text(text: str, width: int) -> list[str]:
    lines: list[str] = []
    for raw in str(text).splitlines() or [""]:
        words = raw.split()
        if not words:
            lines.append("")
            continue
        current = ""
        for word in words:
            if not current:
                current = word
            elif text_width(current) + 1 + text_width(word) <= width:
                current += " " + word
            else:
                lines.append(current)
                current = word
        if current:
            lines.append(current)
    return lines


def human_size(num: int) -> str:
    value = float(num)
    for unit in ("B", "K", "M", "G", "T"):
        if value < 1024 or unit == "T":
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{num} B"


def format_time(seconds: float | None) -> str:
    if seconds is None or seconds < 0:
        return "--:--"
    total = int(seconds)
    hours, rest = divmod(total, 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


def bar(percent: float, width: int = 12) -> str:
    percent = max(0.0, min(100.0, percent))
    filled = int(round(percent * width / 100.0))
    return "\u2588" * filled + "\u2591" * (width - filled)


class Palette:
    """Mode-aware color pairs without a background colour (transparent)."""

    def __init__(self):
        self.enabled = curses.has_colors()
        self.use_256 = False
        self.mode, self.roles = theme_roles()
        if self.enabled:
            try:
                curses.use_default_colors()
                self.use_256 = curses.COLORS >= 256
            except curses.error:
                self.use_256 = False
        self._pairs: dict[int, int] = {}
        if self.use_256:
            indexes = list(dict.fromkeys(self.roles.values()))
            for index, value in enumerate(indexes, start=1):
                try:
                    curses.init_pair(index, value, -1)
                    self._pairs[value] = curses.color_pair(index)
                except curses.error:
                    pass

    def attr(self, name: str, extra: int = 0) -> int:
        if name in self.roles:
            base = self._pairs.get(self.roles[name], 0)
            if name == "dim":
                base |= curses.A_DIM
        elif name == "reverse":
            base = curses.A_REVERSE | curses.A_BOLD
        elif name == "bold":
            base = curses.A_BOLD
        else:
            base = 0
        return base | extra


class Screen:
    def __init__(self, stdscr):
        self.stdscr = stdscr
        self.palette = Palette()
        self.h = 0
        self.w = 0
        self.resize()
        try:
            curses.curs_set(0)
        except curses.error:
            pass
        stdscr.keypad(True)
        stdscr.timeout(250)
        self.body_top = 2
        self.body_bottom = max(3, self.h - 2)

    # -- Basic drawing ----------------------------------------------------
    def resize(self):
        self.h, self.w = self.stdscr.getmaxyx()
        self.body_top = 2
        self.body_bottom = max(3, self.h - 2)

    def attr(self, name: str, extra: int = 0) -> int:
        return self.palette.attr(name, extra)

    def put(self, y: int, x: int, text: str, attr: str = "text", maxw: int | None = None):
        if y < 0 or y >= self.h or x >= self.w or not text:
            return
        if x < 0:
            text = clip(text, max(0, text_width(text) + x))
            x = 0
        limit = self.w - x
        if maxw is not None:
            limit = min(limit, maxw)
        if limit <= 0:
            return
        text = clip(text, limit)
        if not text:
            return
        try:
            self.stdscr.addstr(y, x, text, self.attr(attr))
        except curses.error:
            pass

    def fill(self, y: int, x: int, width: int, char: str = " ", attr: str = "text"):
        if width > 0:
            self.put(y, x, char * width, attr)

    def hline(self, y: int, x: int, width: int, char: str = "\u2500", attr: str = "dim"):
        self.fill(y, x, width, char, attr)

    def panel(self, y: int, x: int, height: int, width: int, title: str = ""):
        if height < 3 or width < 4:
            return
        top = "\u250c"
        if title:
            top += "\u2500 " + title + " "
        top += "\u2500" * max(0, width - text_width(top) - 1) + "\u2510"
        self.put(y, x, top, "dim")
        self.put(y + height - 1, x, "\u2514" + "\u2500" * (width - 2) + "\u2518", "dim")
        for row in range(1, height - 1):
            self.put(y + row, x, "\u2502", "dim")
            self.put(y + row, x + width - 1, "\u2502", "dim")

    # -- Frame ------------------------------------------------------------
    def header(self, title: str, subtitle: str = "", status: str = ""):
        self.resize()
        left = f"{icon('logo')} {title}"
        self.put(0, 1, left, "strong")
        x = 1 + text_width(left)
        if subtitle and x < self.w - 2:
            self.put(0, x + 2, "\u00b7 " + subtitle, "muted", self.w - x - 3)
        if status:
            self.put(0, max(0, self.w - text_width(status) - 2), status, "muted")
        self.hline(1, 0, self.w, "\u2500", "dim")

    def footer(self, hints: str):
        self.resize()
        self.hline(max(0, self.h - 2), 0, self.w, "\u2500", "dim")
        self.put(self.h - 1, 1, hints, "dim", self.w - 2)

    def begin(self):
        self.stdscr.erase()
        self.resize()

    def end(self):
        try:
            self.stdscr.refresh()
        except curses.error:
            pass

    def getch(self) -> int:
        try:
            return self.stdscr.getch()
        except curses.error:
            return -1

    def get_wch(self):
        try:
            return self.stdscr.get_wch()
        except curses.error:
            return -1

    def nodelay(self, enabled: bool):
        self.stdscr.nodelay(enabled)
        self.stdscr.timeout(0 if enabled else 250)

    def suspend(self):
        try:
            curses.def_prog_mode()
            curses.endwin()
        except curses.error:
            pass

    def resume(self):
        try:
            curses.reset_prog_mode()
            self.stdscr.refresh()
            curses.curs_set(0)
            self.stdscr.keypad(True)
            self.stdscr.timeout(250)
        except curses.error:
            pass

    # -- Dialogs ----------------------------------------------------------
    def _modal_rect(self, want_h: int, want_w: int) -> tuple[int, int, int, int]:
        height = max(4, min(self.h - 2, want_h))
        width = max(30, min(self.w - 2, want_w))
        y = max(1, (self.h - height) // 2)
        x = max(1, (self.w - width) // 2)
        return y, x, height, width

    def message(self, title: str, text: str | list[str], kind: str = "info", wait: bool = True):
        lines: list[str] = []
        width = max(30, min(self.w - 8, 78))
        body = text if isinstance(text, list) else [text]
        for part in body:
            lines.extend(wrap_text(part, width - 4))
        height = min(self.h - 2, len(lines) + 5)
        y, x, height, width = self._modal_rect(height, width + 4)
        self.panel(y, x, height, width, "")
        glyph = {"info": icon("info"), "error": icon("error"), "warn": icon("warn"), "ok": icon("check")}.get(kind, icon("info"))
        self.put(y + 1, x + 2, f"{glyph} {title}", "strong", width - 4)
        for index, line in enumerate(lines[: height - 4]):
            self.put(y + 2 + index, x + 2, line, "text", width - 4)
        self.put(y + height - 2, x + 2, "Enter / Esc to close", "dim", width - 4)
        self.end()
        if wait:
            while True:
                ch = self.getch()
                if ch in (10, 13, 27, curses.KEY_ENTER, ord("q"), ord(" ")):
                    break

    def confirm(self, question: str, danger: bool = False, yes: str = "Yes", no: str = "No") -> bool:
        width = max(40, min(self.w - 6, 74))
        lines = wrap_text(question, width - 4)
        height = len(lines) + 6
        y, x, height, width = self._modal_rect(height, width)
        selected = 0 if not danger else 1
        while True:
            self.panel(y, x, height, width, "")
            self.put(y + 1, x + 2, f"{icon('warn')} Confirmation", "strong", width - 4)
            for index, line in enumerate(lines):
                self.put(y + 2 + index, x + 2, line, "text", width - 4)
            buttons = [f"[ {yes} ]", f"[ {no} ]"]
            bx = x + 2
            by = y + height - 3
            for index, button in enumerate(buttons):
                attr = "reverse" if index == selected else "muted"
                self.put(by, bx, button, attr)
                bx += text_width(button) + 2
            self.put(y + height - 2, x + 2, "\u2190\u2192 choose · Enter confirm · Esc cancel", "dim", width - 4)
            self.end()
            ch = self.getch()
            if ch in (curses.KEY_LEFT, curses.KEY_RIGHT, ord("h"), ord("l"), ord("\t")):
                selected = 1 - selected
            elif ch in (ord("j"), ord("J"), ord("y"), ord("Y")):
                if not danger:
                    return True
                selected = 0
            elif ch in (ord("n"), ord("N")):
                if danger:
                    return False
                selected = 1
            elif ch in (10, 13, curses.KEY_ENTER):
                return selected == 0
            elif ch == 27:
                return False

    def prompt(self, title: str, initial: str = "", secret: bool = False, hint: str = "") -> str | None:
        value = list(initial)
        pos = len(value)
        width = max(38, min(self.w - 6, 76))
        height = 7 if hint else 6
        y, x, height, width = self._modal_rect(height, width)
        try:
            curses.curs_set(1)
        except curses.error:
            pass
        self.stdscr.timeout(-1)
        try:
            while True:
                self.panel(y, x, height, width, "")
                self.put(y + 1, x + 2, f"{icon('key')} {title}", "strong", width - 4)
                field_width = width - 6
                shown = "\u2022" * len(value) if secret else "".join(value)
                shown = shown[-field_width:]
                if not shown:
                    self.put(y + 3, x + 3, hint or "Input ...", "dim", field_width)
                else:
                    self.put(y + 3, x + 3, shown, "text", field_width)
                self.put(y + height - 2, x + 3, "Enter apply · Esc cancel", "dim", width - 6)
                cursor_x = x + 3 + min(text_width("".join(value[-field_width:]) if not secret else "\u2022" * len(value[-field_width:])), field_width - 1)
                try:
                    self.stdscr.move(y + 3, cursor_x)
                except curses.error:
                    pass
                self.end()
                ch = self.get_wch()
                if isinstance(ch, str):
                    if ch in ("\n", "\r"):
                        return "".join(value)
                    if ch == "\x1b":
                        return None
                    if ch in ("\x7f", "\b"):
                        if pos > 0:
                            pos -= 1
                            value.pop(pos)
                    elif ch == "\x15":
                        value.clear()
                        pos = 0
                    elif ch == "\x17":
                        while pos > 0 and value[pos - 1].isspace():
                            pos -= 1
                            value.pop(pos)
                        while pos > 0 and not value[pos - 1].isspace():
                            pos -= 1
                            value.pop(pos)
                    elif ch.isprintable():
                        value.insert(pos, ch)
                        pos += 1
                    continue
                if ch in (10, 13, curses.KEY_ENTER):
                    return "".join(value)
                if ch == 27:
                    return None
                if ch in (curses.KEY_BACKSPACE, 8, 127):
                    if pos > 0:
                        pos -= 1
                        value.pop(pos)
                elif ch == curses.KEY_DC:
                    if pos < len(value):
                        value.pop(pos)
                elif ch == curses.KEY_LEFT:
                    pos = max(0, pos - 1)
                elif ch == curses.KEY_RIGHT:
                    pos = min(len(value), pos + 1)
                elif ch == curses.KEY_HOME:
                    pos = 0
                elif ch == curses.KEY_END:
                    pos = len(value)
                elif ch == curses.KEY_RESIZE:
                    self.resize()
                    return self.prompt(title, "".join(value), secret, hint)
                elif ch == curses.KEY_UP:
                    continue
        finally:
            try:
                curses.curs_set(0)
            except curses.error:
                pass
            self.stdscr.timeout(250)

    def choose(self, title: str, items: list[str], current: int = 0, descriptions: list[str] | None = None) -> int | None:
        if not items:
            self.message(title, "No entries available.", "warn")
            return None
        selected = max(0, min(current, len(items) - 1))
        offset = 0
        width = max(44, min(self.w - 4, 84))
        height = max(7, min(self.h - 2, len(items) + 5))
        y, x, height, width = self._modal_rect(height, width)
        while True:
            visible = height - 4
            if selected < offset:
                offset = selected
            elif selected >= offset + visible:
                offset = selected - visible + 1
            self.panel(y, x, height, width, "")
            self.put(y + 1, x + 2, f"{icon('settings')} {title}", "strong", width - 4)
            for row in range(visible):
                index = offset + row
                if index >= len(items):
                    break
                marker = "\u276f" if index == selected else " "
                text = f"{marker} {items[index]}"
                attr = "reverse" if index == selected else "text"
                self.put(y + 2 + row, x + 2, pad(text, width - 4), attr, width - 4)
                if descriptions and index < len(descriptions) and descriptions[index]:
                    self.put(y + 2 + row, x + 2 + 2 + text_width(items[index]) + 2,
                            clip(descriptions[index], max(0, width - 8 - text_width(items[index]))), "dim")
            self.put(y + height - 2, x + 2, "\u2191\u2193 choose · Enter apply · Esc cancel", "dim", width - 4)
            self.end()
            ch = self.getch()
            if ch == -1:
                continue
            if ch in (curses.KEY_UP, ord("k")):
                selected = max(0, selected - 1)
            elif ch in (curses.KEY_DOWN, ord("j")):
                selected = min(len(items) - 1, selected + 1)
            elif ch in (curses.KEY_PPAGE,):
                selected = max(0, selected - visible)
            elif ch in (curses.KEY_NPAGE,):
                selected = min(len(items) - 1, selected + visible)
            elif ch in (10, 13, curses.KEY_ENTER):
                return selected
            elif ch == 27:
                return None

    def busy(self, text: str):
        y = self.h // 2
        message = f" {text} "
        self.put(y, max(0, (self.w - text_width(message)) // 2), message, "reverse")
        self.end()

    def scale(self, label: str, value: int, total: int, selected: bool = False) -> str:
        pct = 0 if total <= 0 else int(round(value * 100 / total))
        return f"{label}: {bar(pct, 14)} {pct:3d}%"


def set_escdelay():
    os.environ.setdefault("ESCDELAY", "25")
    try:
        locale.setlocale(locale.LC_ALL, "")
    except locale.Error:
        pass


set_escdelay()
