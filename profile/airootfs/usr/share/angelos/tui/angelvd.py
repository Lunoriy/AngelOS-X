"""AngelVD: video and audio playback through libVLC for AngelOS!.

AngelVD does not call VLC as an external program. The playback engine loads
directly through the libVLC C API (ctypes), so the UI, keyboard control and
AngelOS! integration stay fully inside AngelVD.

Supports local files and network URLs (HTTP/HTTPS and other VLC-compatible
protocols), pause, seek, volume, speed, fullscreen, subtitles and audio/video
tracks. In graphical mode video opens its own libVLC window; terminal/audio
mode skips it.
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
    STATE_NOTHING: "Ready",
    STATE_OPENING: "Opening",
    STATE_BUFFERING: "Buffering",
    STATE_PLAYING: "Playing",
    STATE_PAUSED: "Paused",
    STATE_STOPPED: "Stopped",
    STATE_ENDED: "Ended",
    STATE_ERROR: "Error",
}

TRACK_KINDS = ("video", "audio", "subtitle")
TRACK_LABELS = {"video": "Video", "audio": "Audio", "subtitle": "Subtitles"}

_URL_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*://")


def is_url(value: str) -> bool:
    """True for MRLs like http://, https://, rtsp:// and file://."""
    return bool(_URL_RE.match(value.strip()))


def clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _clamp_int(value: int, low: int, high: int) -> int:
    return max(low, min(high, value))


def source_label(source: str) -> str:
    """Shorten local paths for display without changing the source."""
    if is_url(source):
        return source
    home = str(Path.home())
    if source == home:
        return "~"
    if source.startswith(home + os.sep):
        return "~" + source[len(home):]
    return source


def safe_source(source: str) -> str:
    """Do not log credentials or query tokens from URLs."""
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
# libVLC bindings
# ---------------------------------------------------------------------------


class VlcError(RuntimeError):
    """Error while loading or operating the libVLC engine."""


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
    """Load libvlc; the official Arch package provides libvlc.so.5."""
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
    detail = "; ".join(errors[-3:]) if errors else "no library found"
    raise VlcError(
        "libVLC could not be loaded. Install libvlc, "
        "vlc-plugins-base, vlc-plugins-extra and vlc-plugins-video-output. "
        f"Details: {detail}"
    )


def _bind(lib, name: str, restype, argtypes, optional: bool = False):
    try:
        function = getattr(lib, name)
    except AttributeError:
        if optional:
            return None
        raise VlcError(f"libVLC symbol missing: {name}")
    function.restype = restype
    function.argtypes = argtypes
    return function


class VlcEngine:
    """Small, deliberately limited libVLC 3 binding for AngelVD."""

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
            raise VlcError(f"libVLC could not be initialized: {self.error()}")

        self.player = self.lib.libvlc_media_player_new(self.instance)
        if not self.player:
            self.lib.libvlc_release(self.instance)
            self.instance = None
            raise VlcError(f"libVLC media player could not be created: {self.error()}")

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

    # -- Errors and state --------------------------------------------------
    def error(self) -> str:
        try:
            message = self.lib.libvlc_errmsg()
        except Exception:
            message = None
        if not message:
            return "unknown libVLC error"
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

    # -- Media -------------------------------------------------------------
    def open(self, source: str, subtitle: str | None = None) -> None:
        if self._closed:
            raise VlcError("The libVLC engine is already closed.")
        source = source.strip()
        if not source:
            raise VlcError("No media source given.")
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
                raise VlcError(f"File not found: {path}")
            if not path.is_file():
                raise VlcError(f"Not a media file: {path}")
            self.source = str(path)
            media = self.lib.libvlc_media_new_path(
                self.instance, str(path).encode("utf-8")
            )
        if not media:
            raise VlcError(f"Media source could not be opened: {self.error()}")

        if subtitle:
            subtitle_path = expand_local(subtitle)
            try:
                subtitle_path = subtitle_path.resolve()
            except (OSError, RuntimeError):
                pass
            if not subtitle_path.is_file():
                self.lib.libvlc_media_release(media)
                raise VlcError(f"Subtitle file not found: {subtitle_path}")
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
            raise VlcError(f"Playback could not start: {self.error()}")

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

    # -- Tracks ------------------------------------------------------------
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
                result.append(Track(kind, track_id, name or f"Track {track_id}"))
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

    # -- Cleanup -----------------------------------------------------------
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
