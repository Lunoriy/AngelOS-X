"""Player core for AngelVD.

This module holds the player state, playlist, input mapping and overlay
timing. It imports neither GTK nor libVLC: the UI layer and the libVLC
backend are injected, so the whole logic can be tested with a stub backend.
"""

from __future__ import annotations

import os
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable, Protocol
from urllib.parse import unquote, urlsplit

DEFAULT_VOLUME = 80
DEFAULT_RATE = 1.0
MIN_VOLUME = 0
MAX_VOLUME = 100
MIN_RATE = 0.25
MAX_RATE = 4.0
DEFAULT_SEEK_STEP = 5.0
DEFAULT_VOLUME_STEP = 5
DEFAULT_OVERLAY_TIMEOUT = 2.5
LONG_SEEK_STEP = 30.0

# libVLC state values (libvlc_state_t)
STATE_NOTHING = 0
STATE_OPENING = 1
STATE_BUFFERING = 2
STATE_PLAYING = 3
STATE_PAUSED = 4
STATE_STOPPED = 5
STATE_ENDED = 6
STATE_ERROR = 7

STATE_NAMES = {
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
TRACK_DISABLED = -1
ACTIVE_STATES = (STATE_OPENING, STATE_BUFFERING, STATE_PLAYING, STATE_PAUSED)

_URL_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*://")


class PlayerError(RuntimeError):
    """User-visible problem in the player layer."""


def is_url(value: str) -> bool:
    """True for media locations such as ``http://``, ``rtsp://`` or ``file://``."""
    return bool(_URL_RE.match((value or "").strip()))


def clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def clamp_int(value: int, low: int, high: int) -> int:
    return max(low, min(high, int(value)))


def clamp_rate(value: float) -> float:
    return round(clamp(float(value), MIN_RATE, MAX_RATE), 2)


def expand_local(path: str) -> Path:
    return Path(os.path.expandvars(os.path.expanduser((path or "").strip())))


def safe_source(source: str) -> str:
    """Hide credentials and query tokens before a source is logged."""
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


def source_label(source: str) -> str:
    """Shorten a local path with ``~`` for display."""
    if is_url(source):
        return source
    home = str(Path.home())
    if source == home:
        return "~"
    if source.startswith(home + os.sep):
        return "~" + source[len(home):]
    return source


def format_time(seconds: float | None) -> str:
    """Format seconds as ``mm:ss`` (``h:mm:ss`` for long media); ``--:--`` if unknown."""
    if seconds is None:
        return "--:--"
    try:
        total = int(max(0.0, float(seconds)))
    except (TypeError, ValueError):
        return "--:--"
    hours, rest = divmod(total, 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


def uri_to_source(value: str) -> str:
    """Convert one dropped line into a path or URL.

    ``file://`` URIs become local paths. Other URL schemes pass through.
    Anything else is treated as a local path.
    """
    text = (value or "").strip()
    if not text:
        return ""
    if text.lower().startswith("file://"):
        parts = urlsplit(text)
        if parts.netloc and parts.netloc not in ("localhost", ""):
            return text
        return unquote(parts.path)
    return text


def parse_drop(text: str) -> list[str]:
    """Parse drag-and-drop payloads: ``text/uri-list`` or one path per line."""
    result: list[str] = []
    for raw in (text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        source = uri_to_source(line)
        if source:
            result.append(source)
    return result


@dataclass(frozen=True)
class Track:
    kind: str
    track_id: int
    name: str


@dataclass(frozen=True)
class PlaylistItem:
    source: str
    title: str = ""

    @property
    def display_title(self) -> str:
        if self.title:
            return self.title
        if is_url(self.source):
            return safe_source(self.source)
        return Path(self.source).name or source_label(self.source)


class Playlist:
    """Ordered media list with a current index (``-1`` when empty)."""

    def __init__(self, items: Iterable[PlaylistItem] = ()) -> None:
        self.items: list[PlaylistItem] = list(items)
        self.index: int = 0 if self.items else -1

    def __len__(self) -> int:
        return len(self.items)

    def __bool__(self) -> bool:
        return bool(self.items)

    def __iter__(self):
        return iter(self.items)

    @property
    def current(self) -> PlaylistItem | None:
        if 0 <= self.index < len(self.items):
            return self.items[self.index]
        return None

    def clear(self) -> None:
        self.items.clear()
        self.index = -1

    def replace(self, sources: Iterable[str]) -> None:
        self.items = [PlaylistItem(source) for source in sources]
        self.index = 0 if self.items else -1

    def add(self, source: str, title: str = "") -> int:
        """Append ``source`` unless present; return its index."""
        for number, item in enumerate(self.items):
            if item.source == source:
                return number
        self.items.append(PlaylistItem(source, title))
        if self.index < 0:
            self.index = len(self.items) - 1
        return len(self.items) - 1

    def remove(self, index: int) -> bool:
        if not 0 <= index < len(self.items):
            return False
        self.items.pop(index)
        if not self.items:
            self.index = -1
        elif index < self.index:
            self.index -= 1
        elif index == self.index:
            self.index = min(index, len(self.items) - 1)
        return True

    def jump(self, index: int) -> PlaylistItem | None:
        if not 0 <= index < len(self.items):
            return None
        self.index = index
        return self.items[index]

    def next_index(self) -> int:
        if not self.items:
            return -1
        return (self.index + 1) % len(self.items)

    def previous_index(self) -> int:
        if not self.items:
            return -1
        return (self.index - 1) % len(self.items)


class Backend(Protocol):
    """Transport interface implemented by ``backend.VlcBackend`` and test stubs."""

    def open(self, source: str, subtitle: str | None = None) -> None: ...
    def play(self) -> None: ...
    def stop(self) -> None: ...
    def set_paused(self, paused: bool) -> None: ...
    def state(self) -> int: ...
    def time_s(self) -> float: ...
    def length_s(self) -> float | None: ...
    def set_time(self, seconds: float) -> None: ...
    def set_volume(self, volume: int) -> bool: ...
    def set_muted(self, muted: bool) -> None: ...
    def set_rate(self, rate: float) -> bool: ...
    def tracks(self, kind: str) -> list[Track]: ...
    def current_track(self, kind: str) -> int: ...
    def select_track(self, kind: str, track_id: int) -> bool: ...
    def set_fullscreen(self, enabled: bool) -> None: ...
    def set_window_id(self, xid: int) -> None: ...
    def close(self) -> None: ...


@dataclass(frozen=True)
class PlayerStatus:
    state: int
    state_name: str
    time: float
    length: float | None
    volume: int
    muted: bool
    rate: float
    fullscreen: bool
    controls_visible: bool
    title: str
    source: str
    playlist_index: int
    playlist_length: int
    error: str = ""


KEY_ALIASES = {
    " ": "space",
    "space": "space",
    "spacebar": "space",
    "left": "left",
    "right": "right",
    "up": "up",
    "down": "down",
    "f": "f",
    "f11": "f",
    "m": "m",
    "escape": "escape",
    "esc": "escape",
    "n": "n",
    "p": "p",
    "pagedown": "n",
    "page_down": "n",
    "pageup": "p",
    "page_up": "p",
    "shift+left": "shift+left",
    "shift+right": "shift+right",
}


class PlayerCore:
    """State machine around a backend. The UI calls methods and renders status."""

    def __init__(
        self,
        backend: Backend,
        *,
        volume: int = DEFAULT_VOLUME,
        rate: float = DEFAULT_RATE,
        fullscreen: bool = False,
        seek_step: float = DEFAULT_SEEK_STEP,
        volume_step: int = DEFAULT_VOLUME_STEP,
        overlay_timeout: float = DEFAULT_OVERLAY_TIMEOUT,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.backend = backend
        self.playlist = Playlist()
        self.clock = clock
        self.volume = clamp_int(volume, MIN_VOLUME, MAX_VOLUME)
        self.muted = False
        self.rate = clamp_rate(rate)
        self.fullscreen = bool(fullscreen)
        self.seek_step = max(1.0, float(seek_step))
        self.volume_step = clamp_int(volume_step, 1, 25)
        self.overlay_timeout = max(0.5, float(overlay_timeout))
        self.controls_visible = True
        self.error_message = ""
        self._last_activity = self.clock()
        self._quit_requested = False
        self._fullscreen_pending = bool(fullscreen)
        self._volume_pending = False
        self._rate_pending = False
        self._subtitle: str | None = None
        self._closed = False

    # -- sources ----------------------------------------------------------
    def resolve_source(self, source: str) -> str:
        """Validate a source and return the path or URL to hand to the backend."""
        text = (source or "").strip()
        if not text:
            raise PlayerError("No media source given.")
        if text.lower().startswith("file://"):
            local = Path(uri_to_source(text))
            try:
                local = local.resolve()
            except (OSError, RuntimeError):
                pass
            if not local.exists():
                raise PlayerError(f"File not found: {local}")
            if not local.is_file():
                raise PlayerError(f"Not a media file: {local}")
            return str(local)
        if is_url(text):
            return text
        path = expand_local(text)
        try:
            path = path.resolve()
        except (OSError, RuntimeError):
            pass
        if not path.exists():
            raise PlayerError(f"File not found: {path}")
        if not path.is_file():
            raise PlayerError(f"Not a media file: {path}")
        return str(path)

    def _resolve_subtitle(self, subtitle: str | None) -> str | None:
        if not subtitle:
            return None
        path = expand_local(subtitle)
        try:
            path = path.resolve()
        except (OSError, RuntimeError):
            pass
        if not path.is_file():
            raise PlayerError(f"Subtitle file not found: {path}")
        return str(path)

    def _start(self, source: str, subtitle: str | None, play: bool) -> str:
        resolved = self.resolve_source(source)
        subtitle_path = self._resolve_subtitle(subtitle)
        try:
            self.backend.open(resolved, subtitle_path)
            if play:
                self.backend.play()
        except Exception as exc:  # backend errors become user-visible errors
            self.error_message = str(exc)
            raise PlayerError(str(exc)) from exc
        self._subtitle = subtitle_path
        self.error_message = ""
        self._apply_audio_state()
        self.poke_activity()
        return resolved

    def _apply_audio_state(self) -> None:
        try:
            self._volume_pending = not bool(self.backend.set_volume(self.volume))
            self._rate_pending = not bool(self.backend.set_rate(self.rate))
            self.backend.set_muted(self.muted)
        except Exception:
            self._volume_pending = True
            self._rate_pending = True

    def play_source(self, source: str, *, subtitle: str | None = None) -> str:
        """Play one source and replace the playlist with it."""
        resolved = self._start(source, subtitle, True)
        self.playlist.replace([resolved])
        return resolved

    def play_sources(self, sources: Iterable[str], *, subtitle: str | None = None) -> str:
        """Replace the playlist with ``sources`` and play the first item."""
        items = [source for source in sources if (source or "").strip()]
        if not items:
            raise PlayerError("No media source given.")
        # Validate everything before the playlist changes.
        resolved = [self.resolve_source(source) for source in items]
        self._resolve_subtitle(subtitle)
        first = self._start(resolved[0], subtitle, True)
        self.playlist.replace(resolved)
        return first

    def add_sources(self, sources: Iterable[str]) -> list[int]:
        """Append valid sources to the playlist; return the new indexes."""
        added: list[int] = []
        for source in sources:
            try:
                resolved = self.resolve_source(source)
            except PlayerError:
                continue
            index = self.playlist.add(resolved)
            if index not in added:
                added.append(index)
        return added

    def play_index(self, index: int) -> bool:
        item = self.playlist.jump(index)
        if item is None:
            return False
        try:
            self._start(item.source, None, True)
        except PlayerError as exc:
            self.error_message = str(exc)
            return False
        return True

    def next_track(self) -> bool:
        if len(self.playlist) <= 1:
            return False
        return self.play_index(self.playlist.next_index())

    def previous_track(self) -> bool:
        if len(self.playlist) <= 1:
            return False
        return self.play_index(self.playlist.previous_index())

    # -- transport --------------------------------------------------------
    def state(self) -> int:
        try:
            return int(self.backend.state())
        except Exception:
            return STATE_ERROR

    def toggle_pause(self) -> bool:
        state = self.state()
        try:
            if state == STATE_PLAYING:
                self.backend.set_paused(True)
            elif state == STATE_PAUSED:
                self.backend.set_paused(False)
            elif state in (STATE_ENDED, STATE_STOPPED):
                self.backend.set_time(0.0)
                self.backend.play()
            else:
                return False
        except Exception as exc:
            self.error_message = str(exc)
            return False
        self.poke_activity()
        return True

    def seek_to(self, seconds: float) -> float:
        try:
            length = self.backend.length_s()
        except Exception:
            length = None
        target = max(0.0, float(seconds))
        if length is not None and length > 0:
            target = min(target, max(0.0, length - 0.25))
        try:
            self.backend.set_time(target)
        except Exception as exc:
            self.error_message = str(exc)
        self.poke_activity()
        return target

    def seek_relative(self, delta: float) -> float:
        state = self.state()
        if state not in ACTIVE_STATES:
            return 0.0
        try:
            current = self.backend.time_s()
        except Exception:
            current = 0.0
        return self.seek_to(current + float(delta))

    def seek_fraction(self, fraction: float) -> float:
        try:
            length = self.backend.length_s()
        except Exception:
            length = None
        if not length or length <= 0:
            return 0.0
        return self.seek_to(clamp(float(fraction), 0.0, 1.0) * length)

    # -- audio ------------------------------------------------------------
    def set_volume(self, value: int) -> int:
        self.volume = clamp_int(value, MIN_VOLUME, MAX_VOLUME)
        try:
            self._volume_pending = not bool(self.backend.set_volume(self.volume))
        except Exception:
            self._volume_pending = True
        return self.volume

    def change_volume(self, delta: int) -> int:
        self.poke_activity()
        return self.set_volume(self.volume + int(delta))

    def toggle_mute(self) -> bool:
        self.muted = not self.muted
        try:
            self.backend.set_muted(self.muted)
        except Exception as exc:
            self.error_message = str(exc)
        self.poke_activity()
        return self.muted

    def set_rate(self, value: float) -> float:
        self.rate = clamp_rate(value)
        try:
            self._rate_pending = not bool(self.backend.set_rate(self.rate))
        except Exception:
            self._rate_pending = True
        return self.rate

    # -- fullscreen -------------------------------------------------------
    def set_fullscreen(self, enabled: bool) -> None:
        self.fullscreen = bool(enabled)
        self._fullscreen_pending = False
        self.controls_visible = not self.fullscreen
        try:
            self.backend.set_fullscreen(self.fullscreen)
        except Exception as exc:
            self.error_message = str(exc)

    def toggle_fullscreen(self) -> bool:
        self.set_fullscreen(not self.fullscreen)
        return self.fullscreen

    # -- tracks -----------------------------------------------------------
    def tracks(self, kind: str) -> list[Track]:
        if kind not in TRACK_KINDS:
            raise ValueError(f"Unknown track kind: {kind}")
        try:
            items = list(self.backend.tracks(kind))
        except Exception:
            return []
        if kind == "subtitle" and not any(item.track_id == TRACK_DISABLED for item in items):
            items.insert(0, Track(kind, TRACK_DISABLED, "Off"))
        return items

    def current_track(self, kind: str) -> int:
        if kind not in TRACK_KINDS:
            raise ValueError(f"Unknown track kind: {kind}")
        try:
            return int(self.backend.current_track(kind))
        except Exception:
            return TRACK_DISABLED

    def select_track(self, kind: str, track_id: int) -> bool:
        if kind not in TRACK_KINDS:
            raise ValueError(f"Unknown track kind: {kind}")
        try:
            return bool(self.backend.select_track(kind, int(track_id)))
        except Exception as exc:
            self.error_message = str(exc)
            return False

    def select_track_name(self, kind: str, name: str) -> bool:
        """Select a track by its visible name (used by the menus)."""
        for item in self.tracks(kind):
            if item.name == name:
                return self.select_track(kind, item.track_id)
        return False

    def cycle_track(self, kind: str, direction: int = 1) -> int:
        items = self.tracks(kind)
        if not items:
            return TRACK_DISABLED
        ids = [item.track_id for item in items]
        current = self.current_track(kind)
        try:
            position = ids.index(current)
        except ValueError:
            position = 0
        target = ids[(position + (1 if direction >= 0 else -1)) % len(ids)]
        if self.select_track(kind, target):
            return target
        return current

    # -- window and lifecycle ---------------------------------------------
    def attach_window(self, xid: int) -> None:
        """Embed the libVLC video output into a native X11 window id."""
        try:
            self.backend.set_window_id(int(xid))
        except Exception as exc:
            raise PlayerError(str(exc)) from exc

    def request_quit(self) -> None:
        self._quit_requested = True

    @property
    def quit_requested(self) -> bool:
        return self._quit_requested

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            self.backend.close()
        except Exception:
            pass

    # -- overlay and keyboard ---------------------------------------------
    def poke_activity(self, now: float | None = None) -> None:
        self._last_activity = self.clock() if now is None else float(now)
        self.controls_visible = True

    def tick(self, now: float | None = None) -> PlayerStatus:
        """Refresh state; auto-hide controls after inactivity while playing."""
        moment = self.clock() if now is None else float(now)
        state = self.state()
        if state in ACTIVE_STATES and (self._volume_pending or self._rate_pending):
            try:
                if self._volume_pending:
                    self._volume_pending = not bool(self.backend.set_volume(self.volume))
                if self._rate_pending:
                    self._rate_pending = not bool(self.backend.set_rate(self.rate))
            except Exception:
                pass
        if self._fullscreen_pending and state in (STATE_PLAYING, STATE_PAUSED):
            self.set_fullscreen(True)
        if state == STATE_ERROR:
            self.error_message = self.error_message or "Playback failed."
        if not self.fullscreen and state == STATE_PLAYING and self.controls_visible:
            if moment - self._last_activity >= self.overlay_timeout:
                self.controls_visible = False
        return self.status(now=moment)

    def status(self, now: float | None = None) -> PlayerStatus:
        state = self.state()
        try:
            time_s = max(0.0, float(self.backend.time_s()))
        except Exception:
            time_s = 0.0
        try:
            length = self.backend.length_s()
        except Exception:
            length = None
        item = self.playlist.current
        return PlayerStatus(
            state=state,
            state_name=STATE_NAMES.get(state, "Unknown"),
            time=time_s,
            length=length,
            volume=self.volume,
            muted=self.muted,
            rate=self.rate,
            fullscreen=self.fullscreen,
            controls_visible=self.controls_visible,
            title=item.display_title if item else "",
            source=item.source if item else "",
            playlist_index=self.playlist.index,
            playlist_length=len(self.playlist),
            error=self.error_message,
        )

    def handle_key(self, name: str) -> bool:
        """Handle one key name (``space``, ``left``, ``f``, ``m``, ``escape`` ...).

        Returns True when the key was consumed. Unknown keys return False so
        the UI can handle them (for example ``o`` opens the file dialog).
        """
        raw = (name or "").lower()
        key = KEY_ALIASES.get(raw)
        if key is None:
            trimmed = raw.strip()
            key = KEY_ALIASES.get(trimmed, trimmed)
        if key == "space":
            return self.toggle_pause()
        if key == "left":
            self.seek_relative(-self.seek_step)
            return True
        if key == "right":
            self.seek_relative(self.seek_step)
            return True
        if key == "shift+left":
            self.seek_relative(-LONG_SEEK_STEP)
            return True
        if key == "shift+right":
            self.seek_relative(LONG_SEEK_STEP)
            return True
        if key == "up":
            self.change_volume(self.volume_step)
            return True
        if key == "down":
            self.change_volume(-self.volume_step)
            return True
        if key == "f":
            self.toggle_fullscreen()
            return True
        if key == "m":
            self.toggle_mute()
            return True
        if key == "escape":
            if self.fullscreen:
                self.set_fullscreen(False)
            else:
                self.request_quit()
            return True
        if key == "n":
            self.next_track()
            return True
        if key == "p":
            self.previous_track()
            return True
        return False
