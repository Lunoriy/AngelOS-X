"""VLC controller core for AngelOS VLC (``angel-vlc``).

The AngelOS VLC front end starts a dedicated VLC process without VLC's own
Qt interface (``--intf=dummy``) and controls it through the RC interface
(``oldrc``) over a private UNIX socket. VLC only renders the video window;
the AngelOS window shows the controls, playlist and status.

This module has no GTK imports, so all logic can be tested headless.
"""

from __future__ import annotations

import os
import re
import shutil
import socket
import subprocess
import threading
import time
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Callable, Mapping
from urllib.parse import unquote, urlparse

VLC_SOCKET_ENV = "ANGEL_VLC_SOCKET"
VLC_BIN_ENV = "ANGEL_VLC_BIN"

# VLC's RC volume scale: AOUT_VOLUME_DEFAULT = 256 means 100 percent.
RC_VOLUME_DEFAULT = 256
DEFAULT_VOLUME = 80
SEEK_STEP = 5.0
VOLUME_STEP = 5

# RC commands that VLC's oldrc rejects while playback is paused.
PAUSED_BLOCKED = frozenset(
    {
        "add",
        "enqueue",
        "playlist",
        "play",
        "stop",
        "clear",
        "prev",
        "next",
        "goto",
        "status",
        "volume",
        "seek",
    }
)

_PLAYLIST_MARK_START = "+----[ Playlist ]"
_PLAYLIST_MARK_END = "+----[ End of playlist ]"
_PLAYLIST_LINE_RE = re.compile(r"^\|(\s*)- (.*)$")
_DURATION_RE = re.compile(r"^(.*) \(([0-9]+:[0-9]{2}(?::[0-9]{2})?)\)$")
_STATUS_VOLUME_RE = re.compile(r"audio volume:\s*(-?[0-9]+)")
_STATUS_INPUT_RE = re.compile(r"new input:\s*(.*?)\s*\)")
_STATE_RE = {
    "playing": re.compile(r"\( play state: 3 \)"),
    "paused": re.compile(r"\( pause state: 4 \)"),
    "stopped": re.compile(r"\( (?:stop state: [05]|quit) \)"),
}
_SCHEME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*://")


class VlcError(RuntimeError):
    """Raised for VLC start, connection or control errors."""


@dataclass(frozen=True)
class PlaylistItem:
    title: str
    duration: str = ""


@dataclass
class PlayerState:
    connected: bool = False
    running: bool = False
    state: str = "stopped"  # stopped | playing | paused
    title: str = ""
    time: float = 0.0
    length: float = 0.0
    volume: int = DEFAULT_VOLUME
    playlist: list[PlaylistItem] = field(default_factory=list)
    video_fullscreen: bool = False


def clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def rc_to_percent(raw: float) -> int:
    """Convert VLC RC volume units (256 = 100 percent) to 0..100."""
    return int(round(clamp(float(raw) * 100.0 / RC_VOLUME_DEFAULT, 0.0, 100.0)))


def percent_to_rc(percent: float) -> int:
    """Convert 0..100 to VLC RC volume units (256 = 100 percent)."""
    return int(round(clamp(float(percent), 0.0, 100.0) * RC_VOLUME_DEFAULT / 100.0))


def format_time(seconds: float | None) -> str:
    try:
        total = max(0, int(float(seconds or 0)))
    except (TypeError, ValueError):
        total = 0
    hours, rest = divmod(total, 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


def runtime_dir(env: Mapping[str, str] | None = None) -> Path:
    source = os.environ if env is None else env
    override = source.get("ANGELOS_RUNTIME_DIR")
    if override:
        return Path(override)
    base = source.get("XDG_RUNTIME_DIR")
    if base:
        return Path(base) / "angelos"
    return Path(f"/tmp/angelos-{os.getuid()}")


def default_socket_path(env: Mapping[str, str] | None = None) -> Path:
    source = os.environ if env is None else env
    override = source.get(VLC_SOCKET_ENV)
    if override:
        return Path(override)
    return runtime_dir(source) / "angel-vlc.sock"


def to_mrl(source: str, cwd: str | Path | None = None) -> str | None:
    """Turn a local path or URL into a VLC MRL; None for unusable input."""
    if not isinstance(source, str):
        return None
    value = source.strip()
    if not value or "\n" in value or "\r" in value or "\x00" in value:
        return None
    if _SCHEME_RE.match(value):
        return value
    path = Path(os.path.expanduser(value))
    if not path.is_absolute():
        base = Path(cwd) if cwd is not None else Path.cwd()
        path = base / path
    try:
        return path.resolve().as_uri()
    except (OSError, ValueError):
        return None


def title_from_source(source: str) -> str:
    """Short display name for tests and fallbacks."""
    value = source.strip()
    if _SCHEME_RE.match(value):
        parsed = urlparse(value)
        name = unquote(Path(parsed.path).name)
        return name or value
    return Path(unquote(value)).name or value


def parse_playlist(lines: list[str]) -> list[PlaylistItem]:
    """Parse the ``playlist`` output of VLC's RC interface."""
    items: list[PlaylistItem] = []
    inside = False
    for raw in lines:
        line = raw.rstrip("\r\n")
        if line == _PLAYLIST_MARK_START:
            inside = True
            continue
        if line == _PLAYLIST_MARK_END:
            inside = False
            continue
        if not inside:
            continue
        match = _PLAYLIST_LINE_RE.match(line)
        if not match:
            continue
        text = match.group(2).strip()
        duration = ""
        title = text
        dur_match = _DURATION_RE.match(text)
        if dur_match:
            title = dur_match.group(1).strip()
            duration = dur_match.group(2)
        if title:
            items.append(PlaylistItem(title=title, duration=duration))
    return items


def parse_drop(text: str) -> list[str]:
    """Parse a text/uri-list or plain text drop payload into sources."""
    sources: list[str] = []
    for raw in (text or "").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("file://"):
            parsed = urlparse(line)
            local = unquote(parsed.path)
            if local:
                sources.append(local)
            continue
        sources.append(line)
    return sources


def _returned(command_name: str) -> Callable[[str], bool]:
    prefix = f"{command_name}: returned "
    return lambda line: line.startswith(prefix)


class VlcRcClient:
    """Owns one VLC process and its RC socket connection."""

    def __init__(
        self,
        *,
        vlc_bin: str | None = None,
        socket_path: str | Path | None = None,
        env: Mapping[str, str] | None = None,
        start_timeout: float = 10.0,
        poll_interval: float = 0.4,
        on_update: Callable[[], None] | None = None,
    ) -> None:
        self.env = dict(os.environ if env is None else env)
        self.vlc_bin = (
            vlc_bin
            or self.env.get(VLC_BIN_ENV)
            or shutil.which("vlc", path=self.env.get("PATH"))
            or "vlc"
        )
        self.socket_path = Path(socket_path) if socket_path is not None else default_socket_path(self.env)
        self.log_path = self.socket_path.parent / "vlc.log"
        self.start_timeout = float(start_timeout)
        self.poll_interval = float(poll_interval)
        self.on_update = on_update

        self._proc: subprocess.Popen | None = None
        self._log_handle = None
        self._sock: socket.socket | None = None
        self._buffer = ""
        self._io_lock = threading.RLock()
        self._state_lock = threading.Lock()
        self._state = PlayerState(volume=DEFAULT_VOLUME)
        self._closing = threading.Event()
        self._stop_event = threading.Event()
        self._poller: threading.Thread | None = None
        self._playlist_dirty = True
        self._next_playlist = 0.0
        self._pending_volume: int | None = None
        self._mute_restore = DEFAULT_VOLUME

    # -- public state -----------------------------------------------------
    def snapshot(self) -> PlayerState:
        with self._state_lock:
            return replace(self._state, playlist=list(self._state.playlist))

    def _set(self, **fields) -> None:
        with self._state_lock:
            for key, value in fields.items():
                setattr(self._state, key, value)

    # -- process and connection ------------------------------------------
    def build_command(self) -> list[str]:
        """Command line for the dedicated VLC process (video only, RC socket)."""
        return [
            self.vlc_bin,
            "--intf=dummy",
            "--extraintf=rc",
            f"--rc-unix={self.socket_path}",
            "--no-video-title-show",
            "--no-qt-privacy-ask",
            "--no-qt-updates-notif",
            "--no-qt-error-dialogs",
            "--quiet",
        ]

    def _ensure_process(self) -> None:
        if self._proc is not None and self._proc.poll() is None:
            return
        self._close_socket()
        try:
            self.socket_path.parent.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise VlcError(f"could not create the runtime directory: {exc}") from exc
        try:
            self.socket_path.unlink()
        except FileNotFoundError:
            pass
        except OSError:
            pass
        try:
            self._log_handle = open(self.log_path, "wb")
        except OSError:
            self._log_handle = None
        try:
            self._proc = subprocess.Popen(
                self.build_command(),
                stdin=subprocess.DEVNULL,
                stdout=self._log_handle or subprocess.DEVNULL,
                stderr=subprocess.STDOUT if self._log_handle else subprocess.DEVNULL,
                env=self.env,
                start_new_session=True,
                close_fds=True,
            )
        except FileNotFoundError as exc:
            raise VlcError("VLC is not installed. Install it with: sudo pacman -S vlc") from exc
        except OSError as exc:
            raise VlcError(f"VLC could not be started: {exc}") from exc
        self._set(running=True, connected=False)
        self._playlist_dirty = True

    def _close_socket(self) -> None:
        sock = self._sock
        self._sock = None
        self._buffer = ""
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass

    def _connect_wait(self, timeout: float | None = None) -> None:
        deadline = time.monotonic() + (self.start_timeout if timeout is None else timeout)
        last_error = ""
        while time.monotonic() < deadline and not self._closing.is_set():
            if self._proc is None or self._proc.poll() is not None:
                code = None if self._proc is None else self._proc.returncode
                raise VlcError(f"VLC exited during startup (exit code {code}).")
            if self.socket_path.exists():
                sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                try:
                    sock.settimeout(1.0)
                    sock.connect(str(self.socket_path))
                except OSError as exc:
                    last_error = str(exc)
                    sock.close()
                else:
                    sock.settimeout(0.5)
                    self._sock = sock
                    self._buffer = ""
                    self._set(connected=True, running=True)
                    self._playlist_dirty = True
                    return
            time.sleep(0.05)
        detail = f" ({last_error})" if last_error else ""
        raise VlcError(f"VLC control socket did not appear: {self.socket_path}{detail}")

    def _require_connection(self, timeout: float = 6.0) -> None:
        with self._io_lock:
            if self._sock is not None:
                return
            self._ensure_process()
            self._connect_wait(timeout=min(self.start_timeout, timeout))

    def start(self, sources: list[str] | None = None, volume: int | None = None) -> None:
        """Start VLC and, when given, open the sources."""
        if volume is not None:
            self._set(volume=int(clamp(volume, 0, 100)))
        self._pending_volume = int(self.snapshot().volume)
        with self._io_lock:
            self._ensure_process()
        self._ensure_poller()
        if sources:
            self.open_sources(sources, replace=True)

    def _ensure_poller(self) -> None:
        if self._poller is not None and self._poller.is_alive():
            return
        self._stop_event.clear()
        self._poller = threading.Thread(target=self._poll_loop, name="angel-vlc-poller", daemon=True)
        self._poller.start()

    def _handle_disconnect(self, process_exited: bool) -> None:
        with self._io_lock:
            self._close_socket()
        self._set(connected=False)
        if process_exited:
            self._set(running=False, state="stopped", title="", time=0.0, length=0.0)
        self._notify()

    def _poll_loop(self) -> None:
        while not self._stop_event.is_set() and not self._closing.is_set():
            try:
                if self._proc is None or self._proc.poll() is not None:
                    if self.snapshot().connected or self.snapshot().running:
                        self._handle_disconnect(process_exited=True)
                    self._stop_event.wait(0.25)
                    continue
                if self._sock is None:
                    try:
                        with self._io_lock:
                            if self._sock is None:
                                self._connect_wait(timeout=min(1.0, self.start_timeout))
                    except VlcError:
                        self._stop_event.wait(self.poll_interval)
                        continue
                self._poll_once()
            except (VlcError, OSError):
                self._handle_disconnect(process_exited=False)
                self._stop_event.wait(0.25)
            self._stop_event.wait(self.poll_interval)

    def _notify(self) -> None:
        callback = self.on_update
        if callback is not None:
            try:
                callback()
            except Exception:
                pass

    # -- low level RC protocol -------------------------------------------
    def _write_line(self, line: str) -> None:
        if "\n" in line or "\r" in line:
            raise VlcError("invalid control character in a VLC command")
        sock = self._sock
        if sock is None:
            raise VlcError("VLC is not connected.")
        sock.sendall((line + "\n").encode("utf-8"))

    def _readline(self, deadline: float) -> str | None:
        sock = self._sock
        if sock is None:
            raise VlcError("VLC is not connected.")
        while True:
            if "\n" in self._buffer:
                line, self._buffer = self._buffer.split("\n", 1)
                return line.rstrip("\r")
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return None
            sock.settimeout(min(remaining, 0.5))
            try:
                data = sock.recv(4096)
            except socket.timeout:
                continue
            if not data:
                raise VlcError("VLC control connection closed.")
            self._buffer += data.decode("utf-8", "replace")

    def _observe(self, line: str) -> None:
        """Track asynchronous RC messages (currently only the volume)."""
        if "status change:" not in line:
            return
        match = _STATUS_VOLUME_RE.search(line)
        if match:
            try:
                percent = rc_to_percent(float(match.group(1)))
            except ValueError:
                return
            self._set(volume=percent)

    def _exchange(
        self,
        command: str,
        done: Callable[[str], bool] | None = None,
        timeout: float = 2.0,
    ) -> list[str]:
        """Send one RC command and collect reply lines until ``done`` matches."""
        lines: list[str] = []
        deadline = time.monotonic() + timeout
        with self._io_lock:
            self._write_line(command)
            while True:
                line = self._readline(deadline)
                if line is None:
                    break
                self._observe(line)
                lines.append(line)
                if done is not None and done(line):
                    break
        return lines

    def _query(self, command: str, accept: Callable[[str], bool], timeout: float = 0.8) -> str | None:
        lines = self._exchange(command, done=accept, timeout=timeout)
        for line in lines:
            if accept(line):
                return line
        return None

    def _send_only(self, command: str) -> None:
        with self._io_lock:
            if self._sock is None:
                raise VlcError("VLC is not connected.")
            self._write_line(command)

    def _run(self, command: str, timeout: float = 2.5, resume: bool = True) -> list[str]:
        """Run an RC command; resume a paused VLC briefly when VLC needs it."""
        name = command.split(" ", 1)[0].strip()
        with self._io_lock:
            if self._sock is None:
                raise VlcError("VLC is not connected.")
            was_paused = self.snapshot().state == "paused"
            resumed = False
            if was_paused and name in PAUSED_BLOCKED:
                self._exchange("pause", done=_returned("pause"), timeout=timeout)
                self._set(state="playing")
                resumed = True
                time.sleep(0.08)
            attempts = 4 if resumed else 1
            lines: list[str] = []
            for attempt in range(attempts):
                lines = self._exchange(command, done=_returned(name), timeout=timeout)
                if not any("Type 'pause' to continue." in line for line in lines):
                    break
                if attempt + 1 < attempts:
                    time.sleep(0.08)
            if resumed and resume and name not in ("stop", "clear"):
                self._exchange("pause", done=_returned("pause"), timeout=timeout)
                self._set(state="paused")
            return lines

    # -- state polling ----------------------------------------------------
    def _apply_status(self, lines: list[str]) -> None:
        updates: dict[str, object] = {}
        for line in lines:
            for name, pattern in _STATE_RE.items():
                if pattern.search(line):
                    updates["state"] = name
            match = _STATUS_VOLUME_RE.search(line)
            if match:
                try:
                    updates["volume"] = rc_to_percent(float(match.group(1)))
                except ValueError:
                    pass
        if updates:
            self._set(**updates)

    def _poll_once(self) -> None:
        with self._io_lock:
            if self._sock is None:
                raise VlcError("VLC is not connected.")
            flag = self._query("is_playing", lambda line: line.strip() in ("0", "1"), timeout=0.6)
            playing = flag.strip() == "1" if flag is not None else None
            if playing is False:
                self._set(state="stopped", title="", time=0.0, length=0.0)
                return
            paused = self.snapshot().state == "paused"
            if not paused:
                status_lines = self._exchange(
                    "status",
                    done=lambda line: line.startswith("status: returned"),
                    timeout=1.0,
                )
                self._apply_status(status_lines)
                paused = self.snapshot().state == "paused"
                if self.snapshot().state == "stopped" and playing:
                    self._set(state="playing")
            time_line = self._query("get_time", lambda line: line.strip().isdigit(), timeout=0.6)
            length_line = self._query("get_length", lambda line: line.strip().isdigit(), timeout=0.6)
            title_line = self._query(
                "get_title",
                lambda line: not line.startswith("status change:") and not line.startswith("pos:"),
                timeout=0.6,
            )
            updates: dict[str, object] = {}
            if time_line is not None:
                updates["time"] = float(int(time_line.strip()))
            if length_line is not None:
                updates["length"] = float(int(length_line.strip()))
            if title_line is not None:
                updates["title"] = title_line.strip()
            if updates:
                self._set(**updates)
            if not paused and (self._playlist_dirty or time.monotonic() >= self._next_playlist):
                playlist_lines = self._exchange(
                    "playlist",
                    done=lambda line: line.startswith("playlist: returned"),
                    timeout=1.0,
                )
                self._set(playlist=parse_playlist(playlist_lines))
                self._playlist_dirty = False
                self._next_playlist = time.monotonic() + 2.0
            pending = self._pending_volume
            if pending is not None and self.snapshot().state in ("playing", "paused"):
                if self.snapshot().state == "paused":
                    return
                self._pending_volume = None
                self._run(f"volume {percent_to_rc(pending)}", resume=False)
                self._set(volume=int(pending))

    # -- playback actions -------------------------------------------------
    def open_sources(self, sources: list[str], replace: bool = False, cwd: str | Path | None = None) -> None:
        """Add sources to VLC; the first new item starts playing."""
        mrls = [mrl for mrl in (to_mrl(source, cwd) for source in sources) if mrl]
        if not mrls:
            raise VlcError("No playable file or URL was given.")
        self._require_connection()
        with self._io_lock:
            if replace:
                self._run("clear", resume=False)
                self._set(playlist=[], state="stopped", title="", time=0.0, length=0.0)
            for index, mrl in enumerate(mrls):
                command = ("add " if index == 0 else "enqueue ") + mrl
                self._run(command)
            self._playlist_dirty = True

    def toggle_pause(self) -> None:
        state = self.snapshot()
        if state.state == "stopped":
            if state.playlist:
                self._require_connection()
                self._run("play")
            return
        with self._io_lock:
            if self._sock is None:
                raise VlcError("VLC is not connected.")
            self._exchange("pause", done=_returned("pause"))
            self._set(state="paused" if state.state == "playing" else "playing")

    def stop(self) -> None:
        self._require_connection()
        self._run("stop", resume=False)
        self._set(state="stopped", time=0.0, title="")
        self._playlist_dirty = True

    def seek_to(self, seconds: float) -> None:
        state = self.snapshot()
        target = clamp(seconds, 0.0, state.length if state.length > 0 else seconds)
        self._require_connection()
        self._run(f"seek {int(round(target))}")
        self._set(time=float(int(round(target))))

    def seek_by(self, delta: float) -> None:
        state = self.snapshot()
        self.seek_to(state.time + delta)

    def set_volume(self, percent: float) -> None:
        value = int(round(clamp(percent, 0, 100)))
        self._require_connection()
        self._run(f"volume {percent_to_rc(value)}")
        if value > 0:
            self._mute_restore = value
        self._set(volume=value)

    def change_volume(self, delta: float) -> None:
        self.set_volume(self.snapshot().volume + delta)

    def toggle_mute(self) -> None:
        state = self.snapshot()
        if state.volume > 0:
            self._mute_restore = state.volume
            self.set_volume(0)
        else:
            self.set_volume(self._mute_restore or DEFAULT_VOLUME)

    def play_next(self) -> None:
        self._require_connection()
        self._run("next")
        self._playlist_dirty = True

    def play_previous(self) -> None:
        self._require_connection()
        self._run("prev")
        self._playlist_dirty = True

    def select_index(self, index: int) -> None:
        if index < 0:
            return
        self._require_connection()
        self._run(f"goto {int(index) + 1}")
        self._playlist_dirty = True

    def clear_playlist(self) -> None:
        self._require_connection()
        self._run("clear", resume=False)
        self._set(playlist=[], state="stopped", title="", time=0.0, length=0.0)
        self._playlist_dirty = True

    def toggle_video_fullscreen(self) -> bool:
        """Toggle fullscreen of the VLC video window (Hyprland makes this opaque)."""
        self._require_connection()
        new_value = not self.snapshot().video_fullscreen
        self._send_only("f on" if new_value else "f off")
        self._set(video_fullscreen=new_value)
        return new_value

    # -- shutdown ---------------------------------------------------------
    def close(self) -> None:
        self._closing.set()
        self._stop_event.set()
        with self._io_lock:
            if self._sock is not None:
                try:
                    self._write_line("quit")
                except (OSError, VlcError):
                    pass
                self._close_socket()
        proc = self._proc
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=2)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
        self._proc = None
        thread = self._poller
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=2.0)
        self._poller = None
        if self._log_handle is not None:
            try:
                self._log_handle.close()
            except OSError:
                pass
            self._log_handle = None
        try:
            self.socket_path.unlink()
        except OSError:
            pass
        self._set(connected=False, running=False)
