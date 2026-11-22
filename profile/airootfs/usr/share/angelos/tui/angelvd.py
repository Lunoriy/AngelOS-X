"""AngelVD – Video- und Audio-Wiedergabe über libVLC für AngelOS!.

AngelVD ruft VLC nicht als externes Programm auf. Die Wiedergabe-Engine wird
direkt über die libVLC-C-API geladen (ctypes); dadurch bleiben Oberfläche,
Tastatursteuerung und AngelOS!-Integration vollständig in AngelVD.

Unterstützt werden lokale Dateien und Netzwerk-URLs (HTTP/HTTPS sowie weitere
VLC-kompatible Protokolle), Pause, Spulen, Lautstärke, Geschwindigkeit,
Vollbild, Untertitel und Audio-/Videospuren. Video öffnet im grafischen Modus
ein eigenes libVLC-Fenster; der Terminal-/Audio-Modus verzichtet darauf.
"""

from __future__ import annotations

import argparse
import ctypes
import ctypes.util
import curses
import os
import re
import signal
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

import ui
from system import read_settings

APP_NAME = "ANGELVD"
LOG_TAG = "angelvd"
DEFAULT_VOLUME = 80
DEFAULT_RATE = 1.0
MIN_RATE = 0.25
MAX_RATE = 4.0

STATE_NOTHING = 0
STATE_OPENING = 1
STATE_BUFFERING = 2
STATE_PLAYING = 3
STATE_PAUSED = 4
STATE_STOPPED = 5
STATE_ENDED = 6
STATE_ERROR = 7

STATE_LABELS = {
    STATE_NOTHING: "Bereit",
    STATE_OPENING: "Öffnet",
    STATE_BUFFERING: "Puffert",
    STATE_PLAYING: "Wiedergabe",
    STATE_PAUSED: "Pause",
    STATE_STOPPED: "Gestoppt",
    STATE_ENDED: "Ende",
    STATE_ERROR: "Fehler",
}

TRACK_KINDS = ("video", "audio", "subtitle")
TRACK_LABELS = {"video": "Video", "audio": "Audio", "subtitle": "Untertitel"}

_URL_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*://")


def is_url(value: str) -> bool:
    """True für MRLs wie http://, https://, rtsp:// und file://."""
    return bool(_URL_RE.match(value.strip()))


def clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _clamp_int(value: int, low: int, high: int) -> int:
    return max(low, min(high, value))


def source_label(source: str) -> str:
    """Verkürzt lokale Pfade für die Anzeige, ohne die Quelle zu verändern."""
    if is_url(source):
        return source
    home = str(Path.home())
    if source == home:
        return "~"
    if source.startswith(home + os.sep):
        return "~" + source[len(home):]
    return source


def safe_source(source: str) -> str:
    """Protokolliert keine Zugangsdaten oder Query-Token aus URLs."""
    if not is_url(source):
        return Path(source).name or source
    try:
        parts = urlsplit(source)
        host = parts.hostname or ""
        if parts.port:
            host += f":{parts.port}"
        return f"{parts.scheme}://{host}{parts.path}"
    except ValueError:
        return "URL"


def expand_local(path: str) -> Path:
    return Path(os.path.expandvars(os.path.expanduser(path.strip())))


def format_time(seconds: float | None) -> str:
    return ui.format_time(seconds)


def _parse_int(value: str | None, default: int, low: int, high: int) -> int:
    try:
        return _clamp_int(int(float(value if value is not None else default)), low, high)
    except (TypeError, ValueError, OverflowError):
        return default


def _parse_rate(value: str | None) -> float:
    try:
        number = float(value if value is not None else DEFAULT_RATE)
    except (TypeError, ValueError):
        number = DEFAULT_RATE
    return round(clamp(number, MIN_RATE, MAX_RATE), 2)


# ---------------------------------------------------------------------------
# libVLC-Bindings
# ---------------------------------------------------------------------------


class VlcError(RuntimeError):
    """Fehler beim Laden oder Bedienen der libVLC-Engine."""


class TrackDescription(ctypes.Structure):
    pass


TrackDescription._fields_ = [
    ("i_id", ctypes.c_int),
    ("psz_name", ctypes.c_char_p),
    ("p_next", ctypes.POINTER(TrackDescription)),
]


@dataclass(frozen=True)
class Track:
    kind: str
    track_id: int
    name: str


def _library_candidates():
    override = os.environ.get("ANGELOS_LIBVLC", "").strip()
    if override:
        yield override
    found = ctypes.util.find_library("vlc")
    if found:
        yield found
    for name in ("libvlc.so.5", "libvlc.so"):
        yield name


def load_libvlc():
    """Lädt libvlc; die offizielle Arch-Paketierung liefert libvlc.so.5."""
    errors: list[str] = []
    seen: set[str] = set()
    for candidate in _library_candidates():
        if candidate in seen:
            continue
        seen.add(candidate)
        try:
            return ctypes.CDLL(candidate)
        except OSError as exc:
            errors.append(f"{candidate}: {exc}")
    detail = "; ".join(errors[-3:]) if errors else "keine Bibliothek gefunden"
    raise VlcError(
        "libVLC konnte nicht geladen werden. Installiere libvlc, "
        "vlc-plugins-base, vlc-plugins-extra und vlc-plugins-video-output. "
        f"Details: {detail}"
    )


def _bind(lib, name: str, restype, argtypes, optional: bool = False):
    try:
        function = getattr(lib, name)
    except AttributeError:
        if optional:
            return None
        raise VlcError(f"libVLC-Symbol fehlt: {name}")
    function.restype = restype
    function.argtypes = argtypes
    return function


class VlcEngine:
    """Kleine, bewusst begrenzte libVLC-3-Anbindung für AngelVD."""

    def __init__(
        self,
        *,
        audio_only: bool = False,
        volume: int = DEFAULT_VOLUME,
        rate: float = DEFAULT_RATE,
        fullscreen: bool = False,
    ):
        self.lib = load_libvlc()
        self._bind_functions()
        self.audio_only = audio_only
        self.volume = _clamp_int(volume, 0, 100)
        self.rate = round(clamp(float(rate), MIN_RATE, MAX_RATE), 2)
        self.muted = False
        self.fullscreen = bool(fullscreen and not audio_only)
        self._closed = False
        self._media = None
        self._title = ""
        self.source = ""
        self.source_is_url = False
        self.subtitle: str | None = None
        self._subtitle_applied = False
        self._volume_dirty = True
        self._rate_dirty = True
        self._fullscreen_pending = bool(fullscreen and not audio_only)

        args = [
            "angelvd",
            "--no-video-title-show",
            "--no-osd",
            "--quiet",
            "--video-title=AngelVD",
            "--network-caching=1500",
        ]
        if audio_only:
            args.extend(("--no-video", "--vout=dummy"))
        self._argv = (ctypes.c_char_p * len(args))(*[arg.encode("utf-8") for arg in args])
        self.instance = self.lib.libvlc_new(len(args), self._argv)
        if not self.instance:
            raise VlcError(f"libVLC konnte nicht initialisiert werden: {self.error()}")

        self.player = self.lib.libvlc_media_player_new(self.instance)
        if not self.player:
            self.lib.libvlc_release(self.instance)
            self.instance = None
            raise VlcError(f"libVLC-Mediaplayer konnte nicht erstellt werden: {self.error()}")

    def _bind_functions(self):
        lib = self.lib
        void = None
        c_int = ctypes.c_int
        c_void_p = ctypes.c_void_p
        c_char_p = ctypes.c_char_p
        c_int64 = ctypes.c_int64

        _bind(lib, "libvlc_new", c_void_p, [c_int, ctypes.POINTER(c_char_p)])
        _bind(lib, "libvlc_release", void, [c_void_p])
        _bind(lib, "libvlc_errmsg", c_char_p, [])
        _bind(lib, "libvlc_free", void, [c_void_p])
        _bind(lib, "libvlc_media_new_path", c_void_p, [c_void_p, c_char_p])
        _bind(lib, "libvlc_media_new_location", c_void_p, [c_void_p, c_char_p])
        _bind(lib, "libvlc_media_release", void, [c_void_p])
        _bind(lib, "libvlc_media_add_option", void, [c_void_p, c_char_p])
        _bind(lib, "libvlc_media_get_meta", c_void_p, [c_void_p, c_int])
        _bind(lib, "libvlc_media_player_new", c_void_p, [c_void_p])
        _bind(lib, "libvlc_media_player_set_media", void, [c_void_p, c_void_p])
        _bind(lib, "libvlc_media_player_release", void, [c_void_p])
        _bind(lib, "libvlc_media_player_play", c_int, [c_void_p])
        _bind(lib, "libvlc_media_player_set_pause", void, [c_void_p, c_int])
        _bind(lib, "libvlc_media_player_stop", void, [c_void_p])
        _bind(lib, "libvlc_media_player_get_state", c_int, [c_void_p])
        _bind(lib, "libvlc_media_player_is_playing", c_int, [c_void_p])
        _bind(lib, "libvlc_media_player_get_time", c_int64, [c_void_p])
        _bind(lib, "libvlc_media_player_set_time", void, [c_void_p, c_int64])
        _bind(lib, "libvlc_media_player_get_length", c_int64, [c_void_p])
        _bind(lib, "libvlc_media_player_get_position", ctypes.c_float, [c_void_p])
        _bind(lib, "libvlc_media_player_set_position", void, [c_void_p, ctypes.c_float])
        _bind(lib, "libvlc_audio_get_volume", c_int, [c_void_p])
        _bind(lib, "libvlc_audio_set_volume", c_int, [c_void_p, c_int])
        _bind(lib, "libvlc_audio_set_mute", void, [c_void_p, c_int])
        _bind(lib, "libvlc_media_player_set_rate", c_int, [c_void_p, ctypes.c_float])
        _bind(lib, "libvlc_media_player_get_rate", ctypes.c_float, [c_void_p])
        _bind(lib, "libvlc_set_fullscreen", void, [c_void_p, c_int])
        _bind(lib, "libvlc_get_fullscreen", c_int, [c_void_p])
        _bind(lib, "libvlc_toggle_fullscreen", void, [c_void_p])
        _bind(lib, "libvlc_video_set_subtitle_file", c_int, [c_void_p, c_char_p], optional=True)
        _bind(lib, "libvlc_video_get_spu_count", c_int, [c_void_p])
        _bind(lib, "libvlc_video_get_spu_description", ctypes.POINTER(TrackDescription), [c_void_p])
        _bind(lib, "libvlc_video_set_spu", c_int, [c_void_p, c_int])
        _bind(lib, "libvlc_video_get_spu", c_int, [c_void_p])
        _bind(lib, "libvlc_audio_get_track_count", c_int, [c_void_p])
        _bind(lib, "libvlc_audio_get_track_description", ctypes.POINTER(TrackDescription), [c_void_p])
        _bind(lib, "libvlc_audio_set_track", c_int, [c_void_p, c_int])
        _bind(lib, "libvlc_audio_get_track", c_int, [c_void_p])
        _bind(lib, "libvlc_video_get_track_count", c_int, [c_void_p])
        _bind(lib, "libvlc_video_get_track_description", ctypes.POINTER(TrackDescription), [c_void_p])
        _bind(lib, "libvlc_video_set_track", c_int, [c_void_p, c_int])
        _bind(lib, "libvlc_video_get_track", c_int, [c_void_p])
        _bind(
            lib,
            "libvlc_track_description_list_release",
            void,
            [ctypes.POINTER(TrackDescription)],
        )

    # -- Fehler und Zustand ------------------------------------------------
    def error(self) -> str:
        try:
            message = self.lib.libvlc_errmsg()
        except Exception:
            message = None
        if not message:
            return "unbekannter libVLC-Fehler"
        return message.decode("utf-8", "replace")

    @property
    def state(self) -> int:
        if not self.player:
            return STATE_NOTHING
        return int(self.lib.libvlc_media_player_get_state(self.player))

    @property
    def playing(self) -> bool:
        return self.state == STATE_PLAYING

    @property
    def paused(self) -> bool:
        return self.state == STATE_PAUSED

    @property
    def time_s(self) -> float:
        milliseconds = int(self.lib.libvlc_media_player_get_time(self.player))
        return max(0.0, milliseconds / 1000.0) if milliseconds >= 0 else 0.0

    @property
    def length_s(self) -> float | None:
        milliseconds = int(self.lib.libvlc_media_player_get_length(self.player))
        return milliseconds / 1000.0 if milliseconds > 0 else None

    @property
    def title(self) -> str:
        return self._title or source_label(self.source)

    @property
    def fullscreen_active(self) -> bool:
        try:
            return bool(self.lib.libvlc_get_fullscreen(self.player))
        except Exception:
            return self.fullscreen

    # -- Medien ------------------------------------------------------------
    def open(self, source: str, subtitle: str | None = None) -> None:
        if self._closed:
            raise VlcError("Die libVLC-Engine ist bereits geschlossen.")
        source = source.strip()
        if not source:
            raise VlcError("Keine Medienquelle angegeben.")
        self.source = source
        self.source_is_url = is_url(source)
        self.subtitle = None

        if self.source_is_url:
            media = self.lib.libvlc_media_new_location(
                self.instance, source.encode("utf-8")
            )
        else:
            path = expand_local(source)
            try:
                path = path.resolve()
            except (OSError, RuntimeError):
                pass
            if not path.exists():
                raise VlcError(f"Datei nicht gefunden: {path}")
            if not path.is_file():
                raise VlcError(f"Keine Mediendatei: {path}")
            self.source = str(path)
            media = self.lib.libvlc_media_new_path(
                self.instance, str(path).encode("utf-8")
            )
        if not media:
            raise VlcError(f"Medienquelle konnte nicht geöffnet werden: {self.error()}")

        if subtitle:
            subtitle_path = expand_local(subtitle)
            try:
                subtitle_path = subtitle_path.resolve()
            except (OSError, RuntimeError):
                pass
            if not subtitle_path.is_file():
                self.lib.libvlc_media_release(media)
                raise VlcError(f"Untertiteldatei nicht gefunden: {subtitle_path}")
            self.subtitle = str(subtitle_path)
            option = f":sub-file={self.subtitle}".encode("utf-8")
            self.lib.libvlc_media_add_option(media, option)

        if self._media:
            self.lib.libvlc_media_release(self._media)
        self._media = media
        self.lib.libvlc_media_player_set_media(self.player, media)
        self._title = self._read_title()
        self._subtitle_applied = False

    def _read_title(self) -> str:
        if not self._media:
            return ""
        pointer = self.lib.libvlc_media_get_meta(self._media, 0)
        if not pointer:
            return ""
        try:
            value = ctypes.string_at(pointer).decode("utf-8", "replace").strip()
        finally:
            self.lib.libvlc_free(pointer)
        return value

    def play(self) -> None:
        result = int(self.lib.libvlc_media_player_play(self.player))
        if result != 0:
            raise VlcError(f"Wiedergabe konnte nicht gestartet werden: {self.error()}")

    # -- Transport ---------------------------------------------------------
    def toggle_pause(self) -> bool:
        state = self.state
        if state == STATE_PLAYING:
            self.lib.libvlc_media_player_set_pause(self.player, 1)
            return True
        if state == STATE_PAUSED:
            self.lib.libvlc_media_player_set_pause(self.player, 0)
            return True
        return False

    def seek_relative(self, seconds: float) -> bool:
        length = self.length_s
        target = self.time_s + seconds
        if target < 0:
            target = 0.0
        if length is not None:
            target = min(target, max(0.0, length - 0.25))
        self.lib.libvlc_media_player_set_time(self.player, int(target * 1000))
        return True

    def set_volume(self, value: int) -> bool:
        self.volume = _clamp_int(value, 0, 100)
        result = int(self.lib.libvlc_audio_set_volume(self.player, self.volume))
        self._volume_dirty = result != 0
        return result == 0

    def set_rate(self, value: float) -> bool:
        self.rate = round(clamp(float(value), MIN_RATE, MAX_RATE), 2)
        result = int(self.lib.libvlc_media_player_set_rate(self.player, self.rate))
        self._rate_dirty = result != 0
        return result == 0

    def toggle_mute(self) -> bool:
        self.muted = not self.muted
        self.lib.libvlc_audio_set_mute(self.player, 1 if self.muted else 0)
        return self.muted

    def set_fullscreen(self, enabled: bool) -> None:
        if self.audio_only:
            return
        self.lib.libvlc_set_fullscreen(self.player, 1 if enabled else 0)
        self.fullscreen = bool(enabled)
        self._fullscreen_pending = False

    def toggle_fullscreen(self) -> bool:
        if self.audio_only:
            return False
        self.lib.libvlc_toggle_fullscreen(self.player)
        self.fullscreen = not self.fullscreen
        self._fullscreen_pending = False
        return self.fullscreen

    def apply_pending(self) -> None:
        state = self.state
        if state in (STATE_OPENING, STATE_BUFFERING, STATE_PLAYING, STATE_PAUSED):
            if self._volume_dirty:
                self.set_volume(self.volume)
            if self._rate_dirty:
                self.set_rate(self.rate)
            if self.subtitle and not self._subtitle_applied:
                function = getattr(self.lib, "libvlc_video_set_subtitle_file", None)
                if function is not None:
                    self._subtitle_applied = bool(
                        function(self.player, self.subtitle.encode("utf-8"))
                    )
        if self._fullscreen_pending and state in (STATE_PLAYING, STATE_PAUSED):
            self.set_fullscreen(True)

    # -- Spuren ------------------------------------------------------------
    def _track_function(self, kind: str):
        if kind == "audio":
            return self.lib.libvlc_audio_get_track_description
        if kind == "video":
            return self.lib.libvlc_video_get_track_description
        if kind == "subtitle":
            return self.lib.libvlc_video_get_spu_description
        raise ValueError(kind)

    def _track_count_function(self, kind: str):
        if kind == "audio":
            return self.lib.libvlc_audio_get_track_count
        if kind == "video":
            return self.lib.libvlc_video_get_track_count
        if kind == "subtitle":
            return self.lib.libvlc_video_get_spu_count
        raise ValueError(kind)

    def tracks(self, kind: str) -> list[Track]:
        count = int(self._track_count_function(kind)(self.player))
        if count <= 0:
            return []
        head = self._track_function(kind)(self.player)
        if not head:
            return []
        result: list[Track] = []
        try:
            node = head
            while node:
                item = node.contents
                track_id = int(item.i_id)
                name = item.psz_name.decode("utf-8", "replace") if item.psz_name else ""
                result.append(Track(kind, track_id, name or f"Spur {track_id}"))
                node = item.p_next
        finally:
            self.lib.libvlc_track_description_list_release(head)
        return result

    def current_track(self, kind: str) -> int:
        if kind == "audio":
            return int(self.lib.libvlc_audio_get_track(self.player))
        if kind == "video":
            return int(self.lib.libvlc_video_get_track(self.player))
        if kind == "subtitle":
            return int(self.lib.libvlc_video_get_spu(self.player))
        raise ValueError(kind)

    def select_track(self, kind: str, track_id: int) -> bool:
        if kind == "audio":
            result = self.lib.libvlc_audio_set_track(self.player, track_id)
        elif kind == "video":
            result = self.lib.libvlc_video_set_track(self.player, track_id)
        elif kind == "subtitle":
            result = self.lib.libvlc_video_set_spu(self.player, track_id)
        else:
            raise ValueError(kind)
        return int(result) == 0

    # -- Aufräumen ---------------------------------------------------------
    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            if self.player:
                self.lib.libvlc_media_player_stop(self.player)
        except Exception:
            pass
        try:
            if self.player:
                self.lib.libvlc_media_player_release(self.player)
        except Exception:
            pass
        self.player = None
        try:
            if self._media:
                self.lib.libvlc_media_release(self._media)
        except Exception:
            pass
        self._media = None
        try:
            if self.instance:
                self.lib.libvlc_release(self.instance)
        except Exception:
            pass
        self.instance = None


# ---------------------------------------------------------------------------
# Prozesssteuerung: eine Wiedergabe pro Benutzer, angelVD stop
# ---------------------------------------------------------------------------


def _runtime_dir() -> Path:
    base = os.environ.get("XDG_RUNTIME_DIR")
    if base:
        path = Path(base) / "angelos"
    else:
        path = Path(tempfile.gettempdir()) / f"angelos-{os.getuid()}"
    try:
        path.mkdir(parents=True, exist_ok=True, mode=0o700)
        return path
    except OSError:
        fallback = Path(tempfile.gettempdir()) / f"angelos-{os.getuid()}"
        fallback.mkdir(parents=True, exist_ok=True, mode=0o700)
        return fallback


def pid_path() -> Path:
    return _runtime_dir() / "angelvd.pid"


def _read_pid(path: Path) -> int | None:
    try:
        return int(path.read_text(encoding="ascii").strip())
    except (OSError, ValueError):
        return None


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return False
    except OSError:
        return False
    try:
        stat = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8", errors="replace")
        fields = stat.split()
        if len(fields) > 2 and fields[2] == "Z":
            return False
    except OSError:
        pass
    return True


def _is_angelvd_process(pid: int) -> bool:
    try:
        raw = Path(f"/proc/{pid}/cmdline").read_bytes()
    except OSError:
        return False
    command = raw.replace(b"\0", b" ").decode("utf-8", "replace").lower()
    return "angelvd" in command


def acquire_pidfile() -> Path:
    path = pid_path()
    for _ in range(3):
        try:
            descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            with os.fdopen(descriptor, "w", encoding="ascii") as handle:
                handle.write(f"{os.getpid()}\n")
            return path
        except FileExistsError:
            pid = _read_pid(path)
            if pid and pid != os.getpid() and _pid_alive(pid) and _is_angelvd_process(pid):
                raise VlcError(f"AngelVD läuft bereits (PID {pid}). Stop: angelVD stop")
            try:
                path.unlink()
            except FileNotFoundError:
                pass
            except OSError as exc:
                raise VlcError(f"PID-Datei nicht entfernbar: {path}: {exc}") from exc
        except OSError as exc:
            raise VlcError(f"PID-Datei nicht schreibbar: {path}: {exc}") from exc
    raise VlcError("AngelVD konnte keine eindeutige PID-Datei anlegen.")


def release_pidfile(path: Path | None) -> None:
    if path is None:
        return
    try:
        if _read_pid(path) == os.getpid():
            path.unlink()
    except OSError:
        pass


def stop_running() -> int:
    path = pid_path()
    pid = _read_pid(path)
    if not pid or not _pid_alive(pid) or not _is_angelvd_process(pid):
        try:
            path.unlink()
        except OSError:
            pass
        print("AngelVD läuft nicht.")
        return 0
    try:
        os.kill(pid, signal.SIGTERM)
    except OSError as exc:
        print(f"angelVD: Stop fehlgeschlagen: {exc}", file=sys.stderr)
        return 1
    deadline = time.time() + 2.5
    while time.time() < deadline:
        if not _pid_alive(pid):
            try:
                path.unlink()
            except OSError:
                pass
            print(f"AngelVD beendet (PID {pid}).")
            return 0
        time.sleep(0.1)
    print(f"Stop angefordert (PID {pid}); der Prozess reagiert noch nicht.", file=sys.stderr)
    return 1


def log_event(message: str) -> None:
    try:
        subprocess.run(
            ["logger", "-t", LOG_TAG, "--", message],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=1.0,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        pass


# ---------------------------------------------------------------------------
# TUI
# ---------------------------------------------------------------------------


class AngelVDApp:
    def __init__(
        self,
        screen: ui.Screen,
        engine: VlcEngine,
        *,
        mode_label: str,
        audio_only: bool,
    ):
        self.screen = screen
        self.engine = engine
        self.mode_label = mode_label
        self.audio_only = audio_only
        self.running = True
        self.error = ""
        self.ended = False
        self.state = engine.state
        self.position = engine.time_s
        self.duration = engine.length_s
        self.status = ""
        self.status_until = 0.0
        self.help_visible = False
        self.track_cache: dict[str, list[Track]] = {kind: [] for kind in TRACK_KINDS}
        self.track_current: dict[str, int] = {kind: -1 for kind in TRACK_KINDS}
        self._tracks_at = 0.0
        self.refresh_tracks()

    def notify(self, text: str, seconds: float = 3.5) -> None:
        self.status = text
        self.status_until = time.time() + seconds

    def state_label(self) -> str:
        return STATE_LABELS.get(self.state, "Bereit")

    def refresh_tracks(self) -> None:
        try:
            for kind in TRACK_KINDS:
                self.track_cache[kind] = self.engine.tracks(kind)
                self.track_current[kind] = self.engine.current_track(kind)
        except VlcError:
            return
        self._tracks_at = time.time()

    def track_label(self, kind: str) -> str:
        tracks = self.track_cache.get(kind, [])
        if not tracks:
            return "—"
        current = self.track_current.get(kind, -1)
        selected = next((track for track in tracks if track.track_id == current), None)
        if selected is None:
            name = "aus" if current < 0 else f"Spur {current}"
        else:
            name = selected.name
            if name.strip().lower() in ("disable", "disabled", "none"):
                name = "aus"
        return f"{name} · {len(tracks)}"

    def draw_source(self, y: int, height: int, width: int) -> None:
        screen = self.screen
        screen.panel(y, 0, height, width, "Quelle")
        screen.put(
            y + 1, 2, f"{ui.icon('media')} {source_label(self.engine.source)}",
            "text", width - 4,
        )
        screen.put(y + 2, 2, f"{ui.icon('play')} {self.mode_label}", "muted", width - 4)
        if height > 4:
            engine_line = "libVLC · HTTP/HTTPS · lokale Dateien"
            if self.engine.subtitle:
                engine_line += f" · Untertitel: {Path(self.engine.subtitle).name}"
            screen.put(y + 3, 2, engine_line, "dim", width - 4)

    def draw_player(self, y: int, height: int, width: int) -> None:
        screen = self.screen
        screen.panel(y, 0, height, width, "Wiedergabe")
        title = ui.clip(self.engine.title, width - 4)
        screen.put(y + 1, 2, title, "strong", width - 4)
        state = self.state_label()
        if self.state == STATE_PAUSED:
            state = ui.icon("pause") + " Pause"
        elif self.state == STATE_PLAYING:
            state = ui.icon("play") + " Wiedergabe"
        elif self.state == STATE_ERROR:
            state = ui.icon("error") + " Fehler"
        screen.put(y + 2, 2, state, "muted", width - 4)
        if height <= 4:
            return

        duration = self.duration
        position = self.position
        if duration is not None:
            percent = 100.0 * min(position, duration) / duration
            bar_width = max(8, min(42, width - 30))
            progress = (
                f"{format_time(position)} {ui.bar(percent, bar_width)} "
                f"{format_time(duration)}"
            )
        else:
            progress = f"{format_time(position)} {ui.bar(0, max(8, min(42, width - 30)))} Live/Stream"
        screen.put(y + 3, 2, progress, "text", width - 4)

        if height >= 6:
            volume = f"{self.engine.volume}%"
            if self.engine.muted:
                volume = "stumm"
            fullscreen = "—" if self.audio_only else ("an" if self.engine.fullscreen else "aus")
            line = (
                f"{ui.icon('volume')} {volume}  ·  Tempo {self.engine.rate:g}x  ·  "
                f"Vollbild {fullscreen}"
            )
            screen.put(y + 4, 2, line, "muted", width - 4)
        if height >= 7 and self.engine.subtitle:
            screen.put(
                y + 5, 2, f"Untertiteldatei: {source_label(self.engine.subtitle)}",
                "dim", width - 4,
            )

    def draw_tracks(self, y: int, height: int, width: int) -> None:
        screen = self.screen
        screen.panel(y, 0, height, width, "Spuren")
        visible = max(1, height - 2)
        for index, kind in enumerate(TRACK_KINDS[:visible]):
            screen.put(
                y + 1 + index, 2, f"{TRACK_LABELS[kind]}: {self.track_label(kind)}",
                "text", width - 4,
            )
        if height > 5:
            screen.put(
                y + height - 2, 2,
                "s/a/v wechselt Untertitel/Audio/Video",
                "dim", width - 4,
            )

    def draw_help(self) -> None:
        screen = self.screen
        lines = [
            "Leertaste / p   Pause oder fortsetzen",
            "← / →          10 Sekunden zurück oder vor",
            "+ / -          Lautstärke ändern",
            "m              Stumm schalten",
            "f              Vollbild (nur Video)",
            "s              Untertitelspur wechseln",
            "a              Audiospur wechseln",
            "v              Videospur wechseln",
            "r / R          langsamer / schneller",
            "i              Quelle und Modus anzeigen",
            "q              Wiedergabe beenden",
            "",
            "Terminal-Modus gibt Audio ohne Videofenster wieder.",
            "Für sichtbares Video den grafischen Modus (Standard) verwenden.",
            "Das Videofenster hat den Titel AngelVD; mit SUPER+Tab",
            "zurück zum Terminal wechseln, um die Tasten zu nutzen.",
        ]
        width = max(42, min(screen.w - 6, 78))
        height = max(6, min(screen.h - 4, len(lines) + 4))
        y = max(1, (screen.h - height) // 2)
        x = max(1, (screen.w - width) // 2)
        screen.panel(y, x, height, width, "Hilfe")
        for index, line in enumerate(lines[: height - 3]):
            screen.put(y + 1 + index, x + 2, line, "text", width - 4)
        screen.put(y + height - 2, x + 2, "? / Esc schließen", "dim", width - 4)

    def draw(self) -> None:
        screen = self.screen
        screen.begin()
        state = self.state_label()
        status = f"{state} · {self.engine.volume}%"
        if self.engine.muted:
            status += " · stumm"
        screen.header(APP_NAME, "libVLC · Video & Audio", status)

        source_height = 4 if screen.h < 24 else 5
        tracks_height = 4 if screen.h < 24 else 5
        player_y = 2 + source_height
        player_height = max(5, screen.h - 2 - player_y - tracks_height - 1)
        tracks_y = player_y + player_height

        self.draw_source(2, source_height, screen.w)
        self.draw_player(player_y, player_height, screen.w)
        if tracks_y + tracks_height <= screen.h - 2:
            self.draw_tracks(tracks_y, tracks_height, screen.w)

        hints = (
            "Leertaste Pause · ←→ Spulen · +/- Vol · f Vollbild · "
            "s/a/v Spuren · r/R Tempo · ? · q"
        )
        if self.help_visible:
            hints = "? / Esc schließen · q Stop"
        elif self.status and time.time() < self.status_until:
            hints = self.status
        screen.footer(hints)
        if self.help_visible:
            self.draw_help()
        screen.end()

    def cycle_track(self, kind: str) -> None:
        self.refresh_tracks()
        tracks = self.track_cache.get(kind, [])
        if not tracks:
            self.notify(f"Keine {TRACK_LABELS[kind]}-Spuren verfügbar")
            return
        current = self.track_current.get(kind, -1)
        index = next(
            (position for position, track in enumerate(tracks) if track.track_id == current),
            -1,
        )
        next_index = 0 if index < 0 else (index + 1) % len(tracks)
        track = tracks[next_index]
        if self.engine.select_track(kind, track.track_id):
            self.refresh_tracks()
            name = track.name
            if name.strip().lower() in ("disable", "disabled", "none"):
                name = "aus"
            self.notify(f"{TRACK_LABELS[kind]}: {name}")
        else:
            self.notify(f"{TRACK_LABELS[kind]}-Spur konnte nicht gewechselt werden")

    def change_volume(self, delta: int) -> None:
        value = _clamp_int(self.engine.volume + delta, 0, 100)
        if self.engine.set_volume(value):
            self.notify(f"Lautstärke {value}%")
        else:
            self.notify("Lautstärke wird übernommen, sobald Audio aktiv ist")

    def change_rate(self, delta: float) -> None:
        value = round(clamp(self.engine.rate + delta, MIN_RATE, MAX_RATE), 2)
        if self.engine.set_rate(value):
            self.notify(f"Tempo {value:g}x")
        else:
            self.notify("Tempo wird übernommen, sobald die Wiedergabe läuft")

    def handle(self, ch: int) -> bool:
        if ch == -1:
            return True
        if self.help_visible:
            if ch in (27, ord("?")):
                self.help_visible = False
            elif ch in (ord("q"), ord("Q")):
                return False
            return True
        if ch in (ord("q"), ord("Q")):
            return False
        if ch == ord("?"):
            self.help_visible = True
            return True
        if ch == curses.KEY_RESIZE:
            return True
        if ch in (ord("p"), ord(" ")):
            was_playing = self.engine.playing
            if self.engine.toggle_pause():
                self.notify("Pause" if was_playing else "Wiedergabe")
            else:
                self.notify("Noch keine Wiedergabe")
            return True
        if ch == curses.KEY_LEFT:
            self.notify("10 s zurück" if self.engine.seek_relative(-10) else "Spulen nicht möglich")
            return True
        if ch == curses.KEY_RIGHT:
            self.notify("10 s vor" if self.engine.seek_relative(10) else "Spulen nicht möglich")
            return True
        if ch in (ord("+"), ord("=")):
            self.change_volume(5)
            return True
        if ch in (ord("-"), ord("_")):
            self.change_volume(-5)
            return True
        if ch == ord("m"):
            self.notify("Stumm" if self.engine.toggle_mute() else "Ton an")
            return True
        if ch == ord("f"):
            if self.audio_only:
                self.notify("Vollbild ist im Audio-/Terminal-Modus nicht verfügbar")
            else:
                self.notify("Vollbild an" if self.engine.toggle_fullscreen() else "Vollbild aus")
            return True
        if ch == ord("s"):
            self.cycle_track("subtitle")
            return True
        if ch == ord("a"):
            self.cycle_track("audio")
            return True
        if ch == ord("v"):
            self.cycle_track("video")
            return True
        if ch == ord("r"):
            self.change_rate(-0.1)
            return True
        if ch == ord("R"):
            self.change_rate(0.1)
            return True
        if ch == ord("i"):
            self.notify(f"{source_label(self.engine.source)} · {self.mode_label}", 5)
            return True
        return True

    def tick(self) -> None:
        try:
            self.engine.apply_pending()
            self.state = self.engine.state
            if self.state == STATE_ERROR:
                self.error = f"libVLC-Wiedergabefehler: {self.engine.error()}"
                self.running = False
                return
            if self.state == STATE_ENDED:
                self.ended = True
                self.running = False
                return
            self.position = self.engine.time_s
            self.duration = self.engine.length_s
            if time.time() - self._tracks_at >= 1.0:
                self.refresh_tracks()
        except VlcError as exc:
            self.error = str(exc)
            self.running = False
        if self.status and time.time() >= self.status_until:
            self.status = ""

    def run(self) -> int:
        while self.running:
            self.tick()
            if not self.running:
                break
            self.draw()
            ch = self.screen.getch()
            if ch == -1:
                continue
            if not self.handle(ch):
                break
        return 0


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="angelVD",
        description="AngelVD – Video und Audio über die libVLC-Engine abspielen.",
        epilog=(
            "Beispiele: angelVD https://example.com/video.mp4 · "
            "angelVD --audio https://example.com/music.mp3 · "
            "angelVD --fullscreen ~/Videos/movie.mp4 · angelVD stop"
        ),
    )
    parser.add_argument("source", nargs="?", help="URL oder lokale Mediendatei")
    parser.add_argument("--audio", action="store_true", help="nur Audio, kein Videofenster")
    parser.add_argument("--terminal", action="store_true", help="Terminal-Modus: Audio ohne Videofenster")
    parser.add_argument("--fullscreen", action="store_true", help="Video im Vollbild starten")
    parser.add_argument("--subtitle", metavar="DATEI", help="externe Untertiteldatei")
    parser.add_argument("--volume", type=int, metavar="0-100", help="Startlautstärke")
    parser.add_argument("--speed", type=float, metavar="0.25-4", help="Wiedergabegeschwindigkeit")
    parser.add_argument("--version", action="version", version="AngelVD 1.0 (libVLC)")
    return parser


def selftest() -> int:
    assert is_url("https://example.com/video.mp4")
    assert is_url("http://example.com/music.mp3")
    assert is_url("file:///tmp/test.mp4")
    assert not is_url("/tmp/test.mp4")
    assert not is_url("~/Videos/test.mp4")
    assert source_label("/home/angel/Videos/test.mp4").startswith("~") or source_label(
        "/home/angel/Videos/test.mp4"
    ) == "/home/angel/Videos/test.mp4"
    assert safe_source("https://user:secret@example.com/a.mp4?token=abc") == (
        "https://example.com/a.mp4"
    )
    assert _parse_int("70", 80, 0, 100) == 70
    assert _parse_int("500", 80, 0, 100) == 100
    assert _parse_int("kaputt", 80, 0, 100) == 80
    assert _parse_rate("2.5") == 2.5
    assert _parse_rate("9") == MAX_RATE
    assert _parse_rate("0") == MIN_RATE
    assert _clamp_int(-1, 0, 100) == 0
    assert format_time(65) == "01:05"
    parser = build_parser()
    parsed = parser.parse_args(["--audio", "--volume", "55", "https://example.com/a.mp3"])
    assert parsed.audio and parsed.volume == 55 and parsed.source.endswith(".mp3")
    print("angelVD selftest: ok")
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--selftest" in argv:
        return selftest()
    if argv and argv[0].lower() in ("stop", "--stop"):
        return stop_running()

    parser = build_parser()
    args = parser.parse_args(argv)
    if not args.source:
        parser.print_help()
        return 2
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        print("angelVD: interaktives Terminal erforderlich.", file=sys.stderr)
        return 1

    settings = read_settings()
    volume = args.volume if args.volume is not None else _parse_int(
        settings.get("ANGELVD_VOLUME"), DEFAULT_VOLUME, 0, 100
    )
    rate = args.speed if args.speed is not None else _parse_rate(
        settings.get("ANGELVD_SPEED")
    )
    configured_mode = settings.get("ANGELVD_MODE", "graphical").strip().lower()
    audio_only = bool(args.audio or args.terminal or configured_mode in ("audio", "terminal", "headless"))
    if args.terminal or (not args.audio and configured_mode == "terminal"):
        mode_label = "Terminal · kein Videofenster"
    elif args.audio or (not args.terminal and configured_mode in ("audio", "headless")):
        mode_label = "Audio · kein Videofenster"
    else:
        mode_label = "Auto · VLC-Fenster für Video"

    engine: VlcEngine | None = None
    app: AngelVDApp | None = None
    pid_file: Path | None = None
    exit_code = 0
    try:
        pid_file = acquire_pidfile()
        engine = VlcEngine(
            audio_only=audio_only,
            volume=volume,
            rate=rate,
            fullscreen=args.fullscreen,
        )
        engine.open(args.source, subtitle=args.subtitle)
        engine.play()
        log_event(
            f"start mode={'audio' if audio_only else 'graphical'} "
            f"source={safe_source(engine.source)}"
        )

        def on_stop(_signum, _frame):
            if app is not None:
                app.running = False

        signal.signal(signal.SIGTERM, on_stop)
        signal.signal(signal.SIGHUP, on_stop)

        def run(stdscr):
            nonlocal app
            app = AngelVDApp(
                ui.Screen(stdscr), engine, mode_label=mode_label, audio_only=audio_only
            )
            app.run()

        curses.wrapper(run)
        if app is not None and app.error:
            print(f"angelVD: {app.error}", file=sys.stderr)
            log_event(f"error {app.error}")
            exit_code = 1
        elif app is not None and app.ended:
            log_event("ended")
        else:
            log_event("stopped")
    except VlcError as exc:
        print(f"angelVD: {exc}", file=sys.stderr)
        log_event(f"error {exc}")
        exit_code = 1
    except KeyboardInterrupt:
        exit_code = 130
    except curses.error as exc:
        print(f"angelVD: Terminal konnte nicht initialisiert werden: {exc}", file=sys.stderr)
        exit_code = 1
    finally:
        if engine is not None:
            engine.close()
        release_pidfile(pid_file)
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
