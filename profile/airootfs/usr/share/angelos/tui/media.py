"""AngelPlayer – Medienplayer im AngelOS-Preset-Design.

VLC-Umbau für ein Terminal-System: Bibliothek, Playlist, Transport, Spulen,
Lautstärke, Wiederholen und Zufallswiedergabe. Die Wiedergabe läuft über mpv
mit JSON-IPC; Video öffnet ein mpv-Fenster, Audio bleibt im Hintergrund.
"""

from __future__ import annotations

import curses
import json
import os
import random
import socket
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

import ui
from system import have

AUDIO_EXT = {
    ".mp3", ".flac", ".ogg", ".oga", ".opus", ".m4a", ".aac", ".wav", ".wma",
    ".aiff", ".aif", ".alac", ".ape", ".mka",
}
VIDEO_EXT = {
    ".mp4", ".m4v", ".mkv", ".webm", ".avi", ".mov", ".ogv", ".ts", ".m2ts",
    ".mpg", ".mpeg", ".wmv", ".flv", ".3gp", ".vob",
}
MEDIA_EXT = AUDIO_EXT | VIDEO_EXT


@dataclass
class Track:
    path: Path

    @property
    def title(self) -> str:
        return self.path.stem.replace("_", " ").strip() or self.path.name

    @property
    def is_video(self) -> bool:
        return self.path.suffix.lower() in VIDEO_EXT

    @property
    def kind(self) -> str:
        return "Video" if self.is_video else "Audio"

    def __str__(self) -> str:
        return self.title


@dataclass
class Entry:
    name: str
    path: Path
    is_dir: bool
    is_up: bool = False


def scan_folder(folder: Path, depth: int = 4, limit: int = 4000) -> list[Track]:
    folder = folder.expanduser()
    found: list[Track] = []
    stack: list[tuple[Path, int]] = [(folder, 0)]
    while stack:
        current, level = stack.pop()
        try:
            entries = sorted(current.iterdir(), key=lambda item: (not item.is_dir(), item.name.lower()))
        except OSError:
            continue
        for entry in entries:
            if entry.name.startswith("."):
                continue
            try:
                if entry.is_dir():
                    if level < depth:
                        stack.append((entry, level + 1))
                elif entry.suffix.lower() in MEDIA_EXT:
                    found.append(Track(entry))
                    if len(found) >= limit:
                        return sorted(found, key=lambda track: track.title.lower())
            except OSError:
                continue
    return sorted(found, key=lambda track: track.title.lower())


def default_folder() -> Path:
    home = Path.home()
    for candidate in (home / "Music", home / "Musik", home / "Videos", home / "Downloads"):
        if candidate.is_dir():
            return candidate
    return home


class Browser:
    def __init__(self, folder: Path | None = None):
        self.folder = (folder or default_folder()).expanduser()
        self.entries: list[Entry] = []
        self.selected = 0
        self.offset = 0
        self.load(self.folder)

    def load(self, folder: Path, select: Path | None = None):
        folder = folder.expanduser()
        try:
            folder = folder.resolve()
        except OSError:
            pass
        if folder.is_file():
            folder = folder.parent
        entries: list[Entry] = []
        if folder.parent != folder:
            entries.append(Entry("..", folder.parent, True, True))
        dirs: list[Entry] = []
        files: list[Entry] = []
        try:
            children = sorted(folder.iterdir(), key=lambda item: (not item.is_dir(), item.name.lower()))
        except OSError:
            children = []
        for child in children:
            if child.name.startswith("."):
                continue
            try:
                if child.is_dir():
                    dirs.append(Entry(child.name, child, True))
                elif child.suffix.lower() in MEDIA_EXT:
                    files.append(Entry(child.name, child, False))
            except OSError:
                continue
        self.folder = folder
        self.entries = entries + dirs + files
        if select:
            for index, entry in enumerate(self.entries):
                if entry.path == select:
                    self.selected = index
                    break
            else:
                self.selected = 0
        else:
            self.selected = 0
        self.offset = 0

    def current(self) -> Entry | None:
        if 0 <= self.selected < len(self.entries):
            return self.entries[self.selected]
        return None

    def move(self, delta: int):
        if not self.entries:
            return
        self.selected = max(0, min(len(self.entries) - 1, self.selected + delta))


class MpvPlayer:
    def __init__(self):
        self.process: subprocess.Popen | None = None
        self.sock_path: Path | None = None
        self.sock: socket.socket | None = None
        self.buffer = b""
        self.request_id = 0
        self.error = ""
        self.current: Path | None = None
        self.duration: float | None = None
        self.position: float = 0.0
        self.paused = True
        self.volume = 70
        self.muted = False
        self.title = ""
        self._playing = False
        self.loaded_at = 0.0

    # -- IPC -------------------------------------------------------------
    def start(self) -> bool:
        if not have("mpv"):
            self.error = "mpv ist nicht installiert (pacman -S mpv)."
            return False
        runtime = Path(os.environ.get("XDG_RUNTIME_DIR", tempfile.gettempdir()))
        try:
            runtime.mkdir(parents=True, exist_ok=True)
        except OSError:
            runtime = Path(tempfile.mkdtemp(prefix="angel-media-"))
        self.sock_path = runtime / f"angel-media-{os.getpid()}.sock"
        try:
            self.sock_path.unlink()
        except OSError:
            pass
        args = [
            "mpv", "--idle=yes", "--no-terminal", "--really-quiet",
            f"--input-ipc-server={self.sock_path}", "--volume=70",
            "--force-window=no", "--keep-open=no", "--no-osc", "--no-osd-bar",
            "--audio-display=no", "--title=AngelPlayer",
        ]
        try:
            self.process = subprocess.Popen(
                args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, env={**os.environ, "LC_ALL": "C"},
            )
        except OSError as exc:
            self.error = f"mpv konnte nicht gestartet werden: {exc}"
            return False
        deadline = time.time() + 3.0
        while time.time() < deadline:
            if self.process.poll() is not None:
                self.error = "mpv wurde beendet."
                return False
            if self.sock_path.exists():
                try:
                    self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                    self.sock.settimeout(1.0)
                    self.sock.connect(str(self.sock_path))
                    self.sock.settimeout(1.0)
                    return True
                except OSError:
                    try:
                        self.sock.close()
                    except OSError:
                        pass
                    self.sock = None
            time.sleep(0.05)
        self.error = "mpv-IPC ist nicht erreichbar."
        return False

    def _readline(self) -> str | None:
        while b"\n" not in self.buffer:
            try:
                chunk = self.sock.recv(65536) if self.sock else b""
            except socket.timeout:
                return None
            except OSError:
                return None
            if not chunk:
                return None
            self.buffer += chunk
        line, self.buffer = self.buffer.split(b"\n", 1)
        return line.decode("utf-8", "replace")

    def command(self, command: list, timeout: float = 1.2):
        if not self.sock:
            return None
        self.request_id += 1
        request_id = self.request_id
        payload = json.dumps({"command": command, "request_id": request_id}) + "\n"
        try:
            self.sock.sendall(payload.encode("utf-8"))
        except OSError:
            return None
        deadline = time.time() + timeout
        while time.time() < deadline:
            line = self._readline()
            if line is None:
                if time.time() >= deadline:
                    break
                continue
            try:
                data = json.loads(line)
            except ValueError:
                continue
            if data.get("request_id") == request_id:
                return data
        return None

    def get(self, prop: str, default=None):
        data = self.command(["get_property", prop], timeout=0.6)
        if not data or data.get("error") not in (None, "success"):
            return default
        return data.get("data", default)

    def set(self, prop: str, value):
        self.command(["set_property", prop, value], timeout=0.6)

    # -- Wiedergabe -------------------------------------------------------
    def load(self, path: Path, autoplay: bool = True) -> bool:
        self.current = path
        self.title = path.stem.replace("_", " ").strip() or path.name
        self.loaded_at = time.time()
        self.position = 0.0
        self.duration = None
        self.paused = not autoplay
        self._playing = autoplay
        data = self.command(["loadfile", str(path), "replace"], timeout=2.0)
        if not data or data.get("error") not in (None, "success"):
            self.error = f"mpv konnte {path.name} nicht laden."
            return False
        if autoplay:
            self.set("pause", False)
        return True

    def poll(self) -> bool:
        """Aktualisiert den Zustand; True, wenn die Datei zu Ende ist."""
        if not self.process or self.process.poll() is not None:
            self.error = "mpv läuft nicht mehr."
            return False
        position = self.get("time-pos")
        duration = self.get("duration")
        if isinstance(position, (int, float)):
            self.position = float(position)
        if isinstance(duration, (int, float)):
            self.duration = float(duration)
        paused = self.get("pause")
        if isinstance(paused, bool):
            self.paused = paused
        volume = self.get("volume")
        if isinstance(volume, (int, float)):
            self.volume = int(round(volume))
        muted = self.get("mute")
        if isinstance(muted, bool):
            self.muted = muted
        if self._playing and time.time() - self.loaded_at > 0.8 and self.get("idle-active", False):
            self._playing = False
            return True
        if self.get("eof-reached", False):
            self._playing = False
            return True
        return False

    def toggle_pause(self):
        self.command(["cycle", "pause"], timeout=0.7)

    def stop(self):
        self.command(["stop"], timeout=0.7)
        self._playing = False
        self.current = None
        self.title = ""
        self.paused = True
        self.position = 0.0
        self.duration = None

    def seek(self, delta: float):
        self.command(["seek", delta, "relative"], timeout=0.7)

    def set_volume(self, value: int):
        value = max(0, min(130, value))
        self.volume = value
        self.set("volume", value)

    def toggle_mute(self):
        self.command(["cycle", "mute"], timeout=0.7)
        self.muted = bool(self.get("mute", False))

    def alive(self) -> bool:
        return bool(self.process and self.process.poll() is None)

    def shutdown(self):
        if self.sock:
            try:
                self.command(["quit"], timeout=0.5)
            except Exception:
                pass
            try:
                self.sock.close()
            except OSError:
                pass
        if self.process and self.process.poll() is None:
            try:
                self.process.terminate()
                self.process.wait(timeout=1.5)
            except (OSError, subprocess.TimeoutExpired):
                try:
                    self.process.kill()
                except OSError:
                    pass
        if self.sock_path:
            try:
                self.sock_path.unlink()
            except OSError:
                pass


class MediaApp:
    def __init__(self, screen: ui.Screen):
        self.screen = screen
        self.player = MpvPlayer()
        self.browser = Browser()
        self.playlist: list[Track] = []
        self.current = -1
        self.active = "browser"
        self.repeat = "off"
        self.shuffle = False
        self.status = ""
        self.status_until = 0.0
        self.running = True

    # -- Hilfen -----------------------------------------------------------
    def notify(self, text: str, seconds: float = 3.0):
        self.status = text
        self.status_until = time.time() + seconds

    def current_track(self) -> Track | None:
        if 0 <= self.current < len(self.playlist):
            return self.playlist[self.current]
        return None

    def add_track(self, track: Track) -> int:
        for index, existing in enumerate(self.playlist):
            if existing.path == track.path:
                return index
        self.playlist.append(track)
        return len(self.playlist) - 1

    def add_folder(self, folder: Path) -> int:
        tracks = scan_folder(folder)
        added = 0
        for track in tracks:
            before = len(self.playlist)
            self.add_track(track)
            if len(self.playlist) > before:
                added += 1
        self.notify(f"{added} Titel aus {folder.name} hinzugefügt")
        return len(self.playlist)

    def play_index(self, index: int):
        if not (0 <= index < len(self.playlist)):
            return
        track = self.playlist[index]
        self.current = index
        if not self.player.load(track.path):
            self.notify(self.player.error or "Wiedergabe fehlgeschlagen", 5)
            return
        self.notify(f"▶ {track.title}")

    def next_index(self, auto: bool = False) -> int | None:
        if not self.playlist:
            return None
        if self.repeat == "one" and auto and self.current >= 0:
            return self.current
        if self.shuffle and len(self.playlist) > 1:
            choices = [index for index in range(len(self.playlist)) if index != self.current]
            return random.choice(choices)
        index = self.current + 1
        if index >= len(self.playlist):
            if self.repeat == "all":
                return 0
            return None
        return index

    def prev_index(self) -> int | None:
        if not self.playlist:
            return None
        if self.shuffle and len(self.playlist) > 1:
            choices = [index for index in range(len(self.playlist)) if index != self.current]
            return random.choice(choices)
        index = self.current - 1
        if index < 0:
            return len(self.playlist) - 1 if self.repeat == "all" else 0
        return index

    def next_track(self, auto: bool = False):
        index = self.next_index(auto)
        if index is None:
            self.player.stop()
            self.current = -1
            self.notify("Ende der Playlist")
            return
        self.play_index(index)

    def prev_track(self):
        index = self.prev_index()
        if index is not None:
            self.play_index(index)

    # -- Zeichnen ---------------------------------------------------------
    def draw(self):
        screen = self.screen
        screen.begin()
        state = "■"
        if self.player.current:
            state = "⏸" if self.player.paused else "▶"
        status = f"{state}  {self.player.volume}%"
        if self.player.muted:
            status += "  mute"
        screen.header("ANGELPLAYER", "VLC-Umbau · mpv", status)

        now_height = 5
        now_y = max(4, screen.h - 7)
        panes_height = max(3, now_y - 2)
        if screen.w >= 82 and panes_height >= 6:
            left_width = max(30, int(screen.w * 0.36))
            self.draw_browser(2, 0, panes_height, left_width)
            self.draw_playlist(2, left_width, panes_height, screen.w - left_width)
        elif self.active == "browser":
            self.draw_browser(2, 0, panes_height, screen.w)
        else:
            self.draw_playlist(2, 0, panes_height, screen.w)

        self.draw_now(now_y, 0, now_height, screen.w)
        hints = "↑↓ · Tab · Enter Öffnen · Leertaste Pause · ←→ Spulen · +/- Vol · ? · q"
        if self.status and time.time() < self.status_until:
            hints = self.status
        screen.footer(hints)
        screen.end()

    def draw_browser(self, y: int, x: int, height: int, width: int):
        screen = self.screen
        title = "[ Bibliothek ]" if self.active == "browser" else "Bibliothek"
        screen.panel(y, x, height, width, ui.clip(title, width - 6))
        path_text = ui.clip(str(self.browser.folder).replace(str(Path.home()), "~"), width - 4)
        screen.put(y + 1, x + 2, f"{ui.icon('folder')} {path_text}", "muted", width - 4)
        self.browser.selected = max(0, min(len(self.browser.entries) - 1, self.browser.selected))
        visible = max(1, height - 3)
        if self.browser.selected < self.browser.offset:
            self.browser.offset = self.browser.selected
        elif self.browser.selected >= self.browser.offset + visible:
            self.browser.offset = self.browser.selected - visible + 1
        if not self.browser.entries:
            screen.put(y + 2, x + 2, "Keine Medien in diesem Ordner.", "dim", width - 4)
        for row in range(visible):
            index = self.browser.offset + row
            if index >= len(self.browser.entries):
                break
            entry = self.browser.entries[index]
            selected = index == self.browser.selected
            if entry.is_up:
                glyph, size = "..", ""
                name = "Übergeordneter Ordner"
            elif entry.is_dir:
                glyph, size = ui.icon("folder"), ""
                name = entry.name
            else:
                glyph = ui.icon("media")
                try:
                    size = ui.human_size(entry.path.stat().st_size)
                except OSError:
                    size = ""
                name = entry.path.stem.replace("_", " ")
            prefix = "❯" if selected else " "
            text = f"{prefix} {glyph} {name}"
            detail = f"{size:>8}" if size else ""
            available = width - 4
            line = ui.pad(ui.clip(text, max(1, available - len(detail) - 1)), max(1, available - len(detail) - 1))
            line += detail
            screen.put(y + 2 + row, x + 2, ui.pad(line, available), "reverse" if selected else "text", available)

    def draw_playlist(self, y: int, x: int, height: int, width: int):
        screen = self.screen
        title = f"[ Playlist · {len(self.playlist)} ]" if self.active == "playlist" else f"Playlist · {len(self.playlist)}"
        screen.panel(y, x, height, width, ui.clip(title, width - 6))
        visible = max(1, height - 2)
        if self.current >= 0 and not self.playlist:
            self.current = -1
        if not self.playlist:
            screen.put(y + 2, x + 2, "Noch keine Titel. Links eine Datei mit Enter öffnen", "dim", width - 3)
            screen.put(y + 3, x + 2, "oder mit a den ganzen Ordner hinzufügen.", "dim", width - 3)
            return
        selected = self.current if self.active == "browser" else getattr(self, "playlist_selected", self.current)
        if self.active == "playlist":
            self.playlist_selected = getattr(self, "playlist_selected", max(0, self.current))
            self.playlist_selected = max(0, min(len(self.playlist) - 1, self.playlist_selected))
            selected = self.playlist_selected
        else:
            selected = self.current
        offset = max(0, min(selected - visible // 2, len(self.playlist) - visible))
        for row in range(visible):
            index = offset + row
            if index >= len(self.playlist):
                break
            track = self.playlist[index]
            is_current = index == self.current
            is_selected = index == selected and self.active == "playlist"
            marker = "▶" if is_current else " "
            kind = ui.icon("play") if not track.is_video else "▣"
            text = f"{marker} {index + 1:02d} {kind} {track.title}"
            meta = f"{track.kind:<5} {track.path.suffix.upper():<5}"
            available = width - 4
            line = ui.clip(text, max(1, available - len(meta) - 1)) + " " * max(0, available - ui.text_width(ui.clip(text, max(1, available - len(meta) - 1))) - len(meta)) + meta
            attr = "reverse" if is_selected else ("strong" if is_current else "text")
            screen.put(y + 1 + row, x + 2, ui.pad(line, available), attr, available)

    def draw_now(self, y: int, x: int, height: int, width: int):
        screen = self.screen
        screen.panel(y, x, height, width, "Wiedergabe")
        track = self.current_track()
        if track and self.player.current:
            state = "⏸" if self.player.paused else "▶"
            title = self.player.title or track.title
            header = f"{state} {title}"
            right = f"{self.player.volume}%"
            if self.player.muted:
                right = "mute"
            screen.put(y + 1, x + 2, ui.clip(header, width - 14), "strong", width - 14)
            screen.put(y + 1, x + width - len(right) - 2, right, "muted")
            duration = self.player.duration or 0
            position = min(self.player.position, duration) if duration else self.player.position
            pct = (position / duration * 100) if duration else 0
            progress = ui.bar(pct, max(10, width - 24))
            line = f"{ui.format_time(position)} {progress} {ui.format_time(duration)}"
            screen.put(y + 2, x + 2, line, "text", width - 4)
            mode = {"off": "↻ aus", "all": "↻ alle", "one": "↻ eins"}[self.repeat]
            if self.shuffle:
                mode += "  ⇄ zufall"
            screen.put(y + 3, x + 2, mode, "dim", width - 4)
            screen.put(y + 3, x + width - 12, track.kind, "dim")
        else:
            screen.put(y + 1, x + 2, "Nichts in Wiedergabe", "dim", width - 4)
            screen.put(y + 2, x + 2, "Enter spielt eine Datei, a fügt den Ordner hinzu.", "dim", width - 4)
            mode = {"off": "↻ aus", "all": "↻ alle", "one": "↻ eins"}[self.repeat]
            if self.shuffle:
                mode += "  ⇄ zufall"
            screen.put(y + 3, x + 2, mode, "dim", width - 4)

    # -- Aktionen ---------------------------------------------------------
    def help(self):
        self.screen.message(
            "AngelPlayer – Hilfe",
            [
                "Bibliothek: ↑↓ wählen, Enter Ordner öffnen oder Datei abspielen.",
                "a fügt die gewählte Datei/den Ordner hinzu, o öffnet einen Pfad.",
                "Playlist: Tab wechselt, Enter spielt, d entfernt, c leert.",
                "Leertaste/p Pause, s Stopp, n/b nächster/vorheriger Titel.",
                "←/→ 10 s zurück/vor, Shift+←/→ 60 s, +/- Lautstärke, m stumm.",
                "r wiederholt (aus/alle/eins), z Zufall, R Bibliothek neu laden.",
                "Video öffnet ein mpv-Fenster; SUPER+Tab holt das Terminal zurück.",
                "q beendet, Q beendet sofort.",
            ],
        )

    def info(self):
        track = self.current_track()
        if not track:
            self.notify("Keine Datei gewählt")
            return
        try:
            size = ui.human_size(track.path.stat().st_size)
        except OSError:
            size = "?"
        self.screen.message(
            "Titelinformationen",
            [
                f"Titel: {track.title}",
                f"Datei: {track.path}",
                f"Typ: {track.kind} ({track.path.suffix.lstrip('.').upper()})",
                f"Größe: {size}",
            ],
        )

    def handle(self, ch: int):
        screen = self.screen
        if ch == -1:
            return True
        if ch in (ord("q"),):
            if self.player.current:
                if not screen.confirm("Wiedergabe beenden und AngelPlayer schließen?"):
                    return True
            return False
        if ch == ord("Q"):
            return False
        if ch == ord("?"):
            self.help()
            return True
        if ch in (curses.KEY_RESIZE,):
            return True
        if ch in (ord("\t"), ord("h"), ord("l")):
            self.active = "playlist" if self.active == "browser" else "browser"
            if self.active == "playlist":
                self.playlist_selected = max(0, self.current)
            return True
        if ch == ord("1"):
            self.active = "browser"
            return True
        if ch == ord("2"):
            self.active = "playlist"
            self.playlist_selected = max(0, self.current)
            return True

        if ch in (curses.KEY_UP, ord("k")):
            if self.active == "browser":
                self.browser.move(-1)
            else:
                self.playlist_selected = max(0, getattr(self, "playlist_selected", 0) - 1)
            return True
        if ch in (curses.KEY_DOWN, ord("j")):
            if self.active == "browser":
                self.browser.move(1)
            else:
                self.playlist_selected = min(max(0, len(self.playlist) - 1), getattr(self, "playlist_selected", 0) + 1)
            return True
        if ch in (curses.KEY_HOME, ord("g")):
            if self.active == "browser":
                self.browser.selected = 0
            else:
                self.playlist_selected = 0
            return True
        if ch in (curses.KEY_END, ord("G")):
            if self.active == "browser":
                self.browser.selected = max(0, len(self.browser.entries) - 1)
            else:
                self.playlist_selected = max(0, len(self.playlist) - 1)
            return True

        if ch in (10, 13, curses.KEY_ENTER):
            if self.active == "browser":
                entry = self.browser.current()
                if entry is None:
                    return True
                if entry.is_dir:
                    self.browser.load(entry.path)
                    return True
                index = self.add_track(Track(entry.path))
                self.play_index(index)
            else:
                index = getattr(self, "playlist_selected", self.current)
                self.play_index(index)
            return True

        if ch == ord("o"):
            path = screen.prompt("Pfad öffnen", initial=str(self.browser.folder), hint="Ordner oder Mediendatei")
            if path:
                self.browser.load(Path(path).expanduser())
            return True
        if ch == ord("R"):
            self.browser.load(self.browser.folder)
            self.notify("Bibliothek neu geladen")
            return True
        if ch == ord("a"):
            entry = self.browser.current()
            if entry is None:
                return True
            if entry.is_dir:
                self.add_folder(entry.path)
                self.browser.load(entry.path)
            else:
                self.add_track(Track(entry.path))
                self.notify(f"{entry.name} zur Playlist hinzugefügt")
            return True
        if ch == ord("A"):
            self.add_folder(self.browser.folder)
            return True
        if ch == ord("d"):
            if self.active == "playlist" and self.playlist:
                index = getattr(self, "playlist_selected", 0)
                track = self.playlist[index]
                if index == self.current:
                    self.player.stop()
                    self.current = -1
                elif index < self.current:
                    self.current -= 1
                self.playlist.pop(index)
                self.playlist_selected = max(0, min(index, len(self.playlist) - 1))
                self.notify(f"{track.title} entfernt")
            else:
                self.notify("Playlist-Fenster mit Tab wählen")
            return True
        if ch == ord("c"):
            if self.playlist and screen.confirm("Playlist wirklich leeren?", danger=True):
                self.player.stop()
                self.playlist.clear()
                self.current = -1
                self.notify("Playlist geleert")
            return True

        if ch in (ord("p"), ord(" ")):
            if self.player.current:
                self.player.toggle_pause()
            elif self.playlist:
                self.play_index(max(0, getattr(self, "playlist_selected", 0)))
            return True
        if ch == ord("s"):
            self.player.stop()
            self.current = -1
            self.notify("Wiedergabe gestoppt")
            return True
        if ch == ord("n"):
            self.next_track()
            return True
        if ch == ord("b"):
            self.prev_track()
            return True
        if ch in (curses.KEY_LEFT,):
            self.player.seek(-10)
            return True
        if ch in (curses.KEY_RIGHT,):
            self.player.seek(10)
            return True
        if ch in (curses.KEY_SLEFT,):
            self.player.seek(-60)
            return True
        if ch in (curses.KEY_SRIGHT,):
            self.player.seek(60)
            return True
        if ch in (ord("+"), ord("=")):
            self.player.set_volume(self.player.volume + 5)
            self.notify(f"Lautstärke {self.player.volume}%")
            return True
        if ch in (ord("-"), ord("_")):
            self.player.set_volume(self.player.volume - 5)
            self.notify(f"Lautstärke {self.player.volume}%")
            return True
        if ch == ord("m"):
            self.player.toggle_mute()
            self.notify("Stumm" if self.player.muted else "Ton an")
            return True
        if ch == ord("r"):
            order = ["off", "all", "one"]
            self.repeat = order[(order.index(self.repeat) + 1) % len(order)]
            self.notify(f"Wiederholen: {self.repeat}")
            return True
        if ch == ord("z"):
            self.shuffle = not self.shuffle
            self.notify("Zufallswiedergabe an" if self.shuffle else "Zufallswiedergabe aus")
            return True
        if ch == ord("i"):
            self.info()
            return True
        return True

    def tick(self):
        if self.player.current and self.player.alive():
            ended = self.player.poll()
            if ended:
                self.next_track(auto=True)
        if self.status and time.time() >= self.status_until:
            self.status = ""

    def run(self):
        if not self.player.start():
            self.screen.message("Medienplayer", self.player.error or "mpv fehlt.", "error")
            return 1
        try:
            while self.running:
                self.draw()
                ch = self.screen.getch()
                if ch == -1:
                    self.tick()
                    continue
                if not self.handle(ch):
                    break
        finally:
            self.player.shutdown()
        return 0


def selftest() -> int:
    with tempfile.TemporaryDirectory(prefix="angel-media-test-") as tmp:
        root = Path(tmp)
        (root / "sub").mkdir()
        (root / "a.mp3").write_bytes(b"x")
        (root / "b.mkv").write_bytes(b"x")
        (root / "note.txt").write_text("x", encoding="utf-8")
        (root / "sub" / "c.flac").write_bytes(b"x")
        tracks = scan_folder(root)
        assert len(tracks) == 3, tracks
        assert {track.path.name for track in tracks} == {"a.mp3", "b.mkv", "c.flac"}
        assert sum(1 for track in tracks if track.is_video) == 1
        browser = Browser(root)
        assert browser.folder == root
        assert any(entry.name == "a.mp3" for entry in browser.entries)
        assert ui.format_time(65) == "01:05"
        assert ui.format_time(3661) == "1:01:01"
        assert ui.bar(50, 10) == "\u2588\u2588\u2588\u2588\u2588\u2591\u2591\u2591\u2591\u2591"
    print("angel-media selftest: ok")
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--selftest" in argv:
        return selftest()
    if "--help" in argv or "-h" in argv:
        print("AngelPlayer – VLC-Umbau für AngelOS!")
        print("Aufruf: angel media   (TUI; mpv wird automatisch gestartet)")
        print("Optionen: --selftest  Prüfroutinen ohne Terminal")
        return 0
    try:
        curses.wrapper(lambda stdscr: MediaApp(ui.Screen(stdscr)).run())
    except KeyboardInterrupt:
        return 130
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
