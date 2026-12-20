"""VLC controller core for AngelOS VLC (``angel-vlc``).

The AngelOS VLC front end starts a dedicated VLC process without VLC's own
Qt interface (``--intf=dummy``) and controls it through the RC interface
(``oldrc``) over a private UNIX socket. VLC only renders the video window;
the AngelOS window shows the controls, playlist and status.

This module has no GTK imports, so all logic can be tested headless.
"""

from __future__ import annotations

import fcntl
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
VLC_PACKAGES = (
    "vlc",
    "vlc-plugins-base",
    "vlc-plugins-extra",
    "vlc-plugins-video-output",
    "vlc-plugin-pulse",
)
VLC_PACKAGE_HINT = "sudo pacman -S " + " ".join(VLC_PACKAGES)

# VLC's RC volume scale: AOUT_VOLUME_DEFAULT = 256 means 100 percent.
RC_VOLUME_DEFAULT = 256
DEFAULT_VOLUME = 80
SEEK_STEP = 5.0
VOLUME_STEP = 5
DEFAULT_AUDIO_OUTPUT = "pulse"
DEFAULT_SUBTITLE_LANGUAGE = "de"
DEFAULT_AUDIO_LANGUAGE = "de"

# Minimal VLC config for a new user. It is only created when vlcrc is missing.
DEFAULT_VLC_CONFIG = """# AngelOS VLC defaults. This file is created once and never overwritten.
# PipeWire exposes the PulseAudio protocol through pipewire-pulse.
aout=pulse
# Prefer German audio and subtitle tracks when the media offers them.
sub-language=de
audio-language=de
sub-autodetect-file=1
"""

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
class VlcConfig:
    """Result of preparing the user's VLC config directory."""

    config_dir: Path
    vlcrc: Path
    created_dir: bool = False
    created_file: bool = False
    warning: str = ""
    settings: dict[str, str] = field(default_factory=dict)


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
    error: str = ""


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
    """Turn a usable local path or URL into a VLC MRL; None otherwise."""
    if not isinstance(source, str):
        return None
    value = source.strip()
    if source_problem(value, cwd) is not None:
        return None
    if _SCHEME_RE.match(value):
        # RC commands separate the MRL from the command by a space.
        return value.replace(" ", "%20")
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


def user_vlc_config_dir(env: Mapping[str, str] | None = None) -> Path:
    """Return ``$XDG_CONFIG_HOME/vlc`` (or ``~/.config/vlc``)."""
    source = os.environ if env is None else env
    base = source.get("XDG_CONFIG_HOME", "").strip()
    if base:
        return Path(base) / "vlc"
    home = source.get("HOME", "").strip()
    return (Path(home) if home else Path.home()) / ".config" / "vlc"


def _read_vlcrc_values(path: Path) -> dict[str, str]:
    """Read simple ``key=value`` lines from a vlcrc file, ignoring comments."""
    values: dict[str, str] = {}
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return values
    for raw in lines:
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip().lower()
        if key:
            values[key] = value.strip().strip('"').strip("'")
    return values


def prepare_vlc_config(env: Mapping[str, str] | None = None) -> VlcConfig:
    """Create the VLC config directory and default vlcrc without overwrites.

    Existing user files are left byte-for-byte unchanged. An unwritable or
    blocked config path is reported as a warning; VLC can still start with
    the command-line defaults.
    """
    directory = user_vlc_config_dir(env)
    vlcrc = directory / "vlcrc"
    created_dir = False
    created_file = False
    warning = ""
    try:
        if not directory.exists():
            directory.mkdir(parents=True, exist_ok=True, mode=0o700)
            created_dir = True
        if not directory.is_dir():
            return VlcConfig(
                directory,
                vlcrc,
                warning=f"VLC config path {directory} is not a directory; using built-in defaults.",
            )
    except OSError as exc:
        return VlcConfig(
            directory,
            vlcrc,
            warning=f"cannot create VLC config directory {directory}: {exc}; using built-in defaults.",
        )
    if vlcrc.exists():
        if not vlcrc.is_file():
            warning = f"VLC config path {vlcrc} is not a regular file; using built-in defaults."
            return VlcConfig(directory, vlcrc, created_dir=created_dir, warning=warning)
        return VlcConfig(
            directory,
            vlcrc,
            created_dir=created_dir,
            settings=_read_vlcrc_values(vlcrc),
        )
    try:
        descriptor = os.open(vlcrc, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(DEFAULT_VLC_CONFIG)
        created_file = True
    except FileExistsError:
        pass
    except OSError as exc:
        warning = f"cannot create VLC config {vlcrc}: {exc}; using built-in defaults."
    return VlcConfig(
        directory,
        vlcrc,
        created_dir=created_dir,
        created_file=created_file,
        warning=warning,
        settings=_read_vlcrc_values(vlcrc) if vlcrc.is_file() else {},
    )


def configure_client_defaults(client: "VlcRcClient", config: VlcConfig, audio_available: bool) -> str:
    """Apply CLI defaults only for keys the user's vlcrc does not set.

    Returns a warning when the audio output had to be disabled.
    """
    settings = config.settings
    if settings.get("sub-language", "").strip():
        client.subtitle_language = None
    if settings.get("audio-language", "").strip():
        client.audio_language = None
    if "sub-autodetect-file" in settings:
        value = settings.get("sub-autodetect-file", "").strip().lower()
        client.sub_autodetect = value not in ("", "0", "false", "no", "off")

    configured_aout = settings.get("aout", "").strip().lower()
    warning = ""
    if audio_available:
        client.audio_output = None if configured_aout else DEFAULT_AUDIO_OUTPUT
    elif configured_aout and configured_aout not in ("pulse", "auto"):
        # Respect an explicit user output such as ALSA; it may work without a server.
        client.audio_output = None
    else:
        client.audio_output = "dummy"
        warning = "no PipeWire/PulseAudio server found; starting without audio output."
    return warning


def audio_server_available(env: Mapping[str, str] | None = None) -> bool:
    """True when a PipeWire or PulseAudio socket can probably be reached."""
    source = os.environ if env is None else env
    if source.get("PULSE_SERVER", "").strip():
        return True
    candidates: list[Path] = []
    for key in ("PIPEWIRE_RUNTIME_DIR", "XDG_RUNTIME_DIR"):
        value = source.get(key, "").strip()
        if value:
            candidates.append(Path(value))
    try:
        candidates.append(Path(f"/run/user/{os.getuid()}"))
    except AttributeError:  # pragma: no cover - non-POSIX platform
        pass
    seen: set[Path] = set()
    for base in candidates:
        if base in seen:
            continue
        seen.add(base)
        for socket_path in (base / "pipewire-0", base / "pulse" / "native"):
            try:
                if socket_path.exists():
                    return True
            except OSError:
                continue
    return False


def source_problem(source: str, cwd: str | Path | None = None) -> str | None:
    """Return why a source cannot be played, or None when it looks usable."""
    if not isinstance(source, str):
        return "source is not text"
    value = source.strip()
    if not value:
        return "empty source"
    if any(ord(char) < 32 for char in value):
        return "source contains control characters"
    if _SCHEME_RE.match(value):
        parsed = urlparse(value)
        scheme = parsed.scheme.lower()
        if scheme == "file":
            if not parsed.path:
                return f"file URL has no path: {value}"
            path = Path(unquote(parsed.path))
        else:
            if scheme in ("udp", "tcp", "udp4", "tcp4", "udp6", "tcp6"):
                if not parsed.netloc:
                    return f"URL has no host: {value}"
            elif scheme in ("http", "https", "ftp", "ftps", "rtsp", "rtsps", "rtmp", "rtmps", "mms", "mmsh", "mmst", "sftp", "smb"):
                if not parsed.netloc:
                    return f"URL has no host: {value}"
            elif not parsed.netloc and not parsed.path:
                return f"URL has no target: {value}"
            return None
    else:
        path = Path(os.path.expanduser(value))
        if not path.is_absolute():
            base = Path(cwd) if cwd is not None else Path.cwd()
            path = base / path
    try:
        path = path.resolve()
    except (OSError, ValueError):
        return f"invalid path: {value}"
    if not path.exists():
        return f"file not found: {path}"
    if not path.is_file():
        return f"not a regular file: {path}"
    if not os.access(path, os.R_OK):
        return f"file is not readable: {path}"
    return None


def validate_sources(sources: list[str], cwd: str | Path | None = None) -> list[str]:
    """Return one clear error line for each unusable source."""
    errors: list[str] = []
    for source in sources:
        problem = source_problem(source, cwd)
        if problem:
            errors.append(problem)
    return errors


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


def _sources_to_mrls(sources: list[str], cwd: str | Path | None = None) -> list[str]:
    errors = validate_sources(sources, cwd)
    if errors:
        raise VlcError("Cannot open source: " + "; ".join(errors))
    mrls = [mrl for mrl in (to_mrl(source, cwd) for source in sources) if mrl]
    if not mrls:
        raise VlcError("No playable file or URL was given.")
    return mrls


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
        audio_output: str = DEFAULT_AUDIO_OUTPUT,
        on_update: Callable[[], None] | None = None,
    ) -> None:
        self.env = dict(os.environ if env is None else env)
        requested = vlc_bin or self.env.get(VLC_BIN_ENV) or "vlc"
        self.vlc_bin = shutil.which(requested, path=self.env.get("PATH")) or requested
        self.audio_output: str | None = audio_output or DEFAULT_AUDIO_OUTPUT
        self.subtitle_language: str | None = DEFAULT_SUBTITLE_LANGUAGE
        self.audio_language: str | None = DEFAULT_AUDIO_LANGUAGE
        self.sub_autodetect = True
        self.socket_path = Path(socket_path) if socket_path is not None else default_socket_path(self.env)
        self.log_path = self.socket_path.parent / "vlc.log"
        self.lock_path = self.socket_path.parent / "angel-vlc.lock"
        self._lock_handle = None
        self.start_timeout = float(start_timeout)
        self.poll_interval = float(poll_interval)
        self.on_update = on_update

        self._proc: subprocess.Popen | None = None
        self._external = False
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
    def build_command(self, *, compatible: bool = False) -> list[str]:
        """Command line for the dedicated VLC process (video only, RC socket).

        ``compatible=True`` keeps only the long-lived core options. It is the
        retry set for VLC versions that reject Qt or audio options from a
        different release.
        """
        command = [
            self.vlc_bin,
            "--intf=dummy",
            "--extraintf=rc",
            f"--rc-unix={self.socket_path}",
        ]
        if compatible:
            return command + ["--quiet"]
        command += [
            "--no-video-title-show",
            "--no-qt-privacy-ask",
            "--no-qt-updates-notif",
            "--no-qt-error-dialogs",
        ]
        if self.audio_output:
            command.append(f"--aout={self.audio_output}")
        if self.subtitle_language:
            command.append(f"--sub-language={self.subtitle_language}")
        if self.audio_language:
            command.append(f"--audio-language={self.audio_language}")
        if self.sub_autodetect:
            command.append("--sub-autodetect-file")
        command.append("--quiet")
        return command

    def check_available(self) -> str:
        """Fail early with package names when the VLC binary is missing."""
        found = shutil.which(self.vlc_bin, path=self.env.get("PATH"))
        if not found:
            raise VlcError(
                f"VLC is not installed or not executable ({self.vlc_bin}). "
                f"Install it with: {VLC_PACKAGE_HINT}"
            )
        self.vlc_bin = found
        return found

    def _log_tail(self, limit: int = 320) -> str:
        try:
            data = self.log_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return ""
        lines = [line.strip() for line in data.splitlines() if line.strip()]
        return " | ".join(lines[-2:])[:limit]

    def _try_connect(self, timeout: float = 0.5) -> bool:
        if not self.socket_path.exists():
            return False
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            sock.settimeout(timeout)
            sock.connect(str(self.socket_path))
        except OSError:
            sock.close()
            return False
        sock.settimeout(0.5)
        self._sock = sock
        self._buffer = ""
        self._set(connected=True, running=True, error="")
        self._playlist_dirty = True
        return True

    def _acquire_lock(self) -> bool:
        try:
            handle = open(self.lock_path, "a+")
        except OSError as exc:
            raise VlcError(f"could not open the VLC lock file {self.lock_path}: {exc}") from exc
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            handle.close()
            return False
        except OSError as exc:
            handle.close()
            raise VlcError(f"could not lock the VLC lock file {self.lock_path}: {exc}") from exc
        self._lock_handle = handle
        return True

    def _release_lock(self) -> None:
        handle = self._lock_handle
        self._lock_handle = None
        if handle is None:
            return
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        except OSError:
            pass
        try:
            handle.close()
        except OSError:
            pass

    def _socket_alive(self, timeout: float = 0.25) -> bool:
        if not self.socket_path.exists():
            return False
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            sock.settimeout(timeout)
            sock.connect(str(self.socket_path))
            return True
        except OSError:
            return False
        finally:
            try:
                sock.close()
            except OSError:
                pass

    def attach_existing(self, timeout: float = 0.35) -> bool:
        """Probe for a running AngelOS VLC without taking over its socket."""
        with self._io_lock:
            if self._sock is not None:
                return self._external
            if self._proc is not None and self._proc.poll() is None:
                return False
            if self.lock_path.exists():
                try:
                    acquired = self._acquire_lock()
                except VlcError:
                    acquired = True
                if not acquired:
                    self._external = True
                    self._set(connected=True, running=True, error="")
                    return True
                self._release_lock()
            if self._socket_alive(timeout):
                self._external = True
                self._set(connected=True, running=True, error="")
                return True
            return False

    def _spawn_process(self, command: list[str]) -> None:
        self._close_socket()
        try:
            self.socket_path.parent.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise VlcError(f"could not create the runtime directory: {exc}") from exc
        if self._socket_alive():
            raise VlcError("AngelOS VLC is already running.")
        try:
            self.socket_path.unlink()
        except FileNotFoundError:
            pass
        except OSError as exc:
            raise VlcError(f"could not remove the old VLC socket {self.socket_path}: {exc}") from exc
        if self._log_handle is not None:
            try:
                self._log_handle.close()
            except OSError:
                pass
            self._log_handle = None
        try:
            self._log_handle = open(self.log_path, "wb")
        except OSError:
            self._log_handle = None
        try:
            self._proc = subprocess.Popen(
                command,
                stdin=subprocess.DEVNULL,
                stdout=self._log_handle or subprocess.DEVNULL,
                stderr=subprocess.STDOUT if self._log_handle else subprocess.DEVNULL,
                env=self.env,
                start_new_session=True,
                close_fds=True,
            )
        except FileNotFoundError as exc:
            raise VlcError(
                f"VLC is not installed or not executable ({self.vlc_bin}). "
                f"Install it with: {VLC_PACKAGE_HINT}"
            ) from exc
        except OSError as exc:
            raise VlcError(f"VLC could not be started: {exc}") from exc
        self._external = False
        self._set(running=True, connected=False, error="")
        self._playlist_dirty = True

    def _stop_process(self) -> None:
        proc = self._proc
        self._proc = None
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=2)
            except Exception:
                try:
                    proc.kill()
                    proc.wait(timeout=1)
                except Exception:
                    pass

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
        if self._sock is not None:
            return
        deadline = time.monotonic() + (self.start_timeout if timeout is None else timeout)
        last_error = ""
        while time.monotonic() < deadline and not self._closing.is_set():
            if self._proc is None or self._proc.poll() is not None:
                code = None if self._proc is None else self._proc.returncode
                tail = self._log_tail()
                detail = f": {tail}" if tail else ""
                raise VlcError(f"VLC exited during startup (exit code {code}){detail}")
            if self._try_connect(0.5):
                return
            time.sleep(0.05)
        detail = f" ({last_error})" if last_error else ""
        tail = self._log_tail()
        if tail:
            detail += f"; log: {tail}"
        raise VlcError(f"VLC control socket did not appear: {self.socket_path}{detail}")

    def _start_with_fallback(self, timeout: float | None = None) -> None:
        self.check_available()
        try:
            self.socket_path.parent.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise VlcError(f"could not create the runtime directory: {exc}") from exc
        if self._lock_handle is None and not self._acquire_lock():
            raise VlcError("AngelOS VLC is already running.")
        total = self.start_timeout if timeout is None else float(timeout)
        deadline = time.monotonic() + total
        commands = [self.build_command(compatible=False)]
        compatible = self.build_command(compatible=True)
        if compatible != commands[0]:
            commands.append(compatible)
        last_error: VlcError | None = None
        try:
            for index, command in enumerate(commands):
                try:
                    self._spawn_process(command)
                    self._connect_wait(timeout=max(0.05, deadline - time.monotonic()))
                    return
                except VlcError as exc:
                    last_error = exc
                    self._close_socket()
                    self._stop_process()
                    if index + 1 < len(commands) and time.monotonic() < deadline:
                        continue
                    raise
            if last_error is not None:
                raise last_error
            raise VlcError("VLC could not be started.")
        except Exception:
            self._release_lock()
            raise

    def _ensure_process(self) -> None:
        if self._proc is not None and self._proc.poll() is None:
            return
        if self._sock is not None:
            return
        self._start_with_fallback()

    def _require_connection(self, timeout: float = 6.0) -> None:
        with self._io_lock:
            if self._sock is not None:
                return
            if self._proc is not None and self._proc.poll() is None:
                self._connect_wait(timeout=min(self.start_timeout, timeout))
                return
            self._ensure_process()
            if self._sock is None:
                self._connect_wait(timeout=min(self.start_timeout, timeout))

    def start(self, sources: list[str] | None = None, volume: int | None = None) -> None:
        """Start VLC, wait for the RC socket and open sources when given."""
        if volume is not None:
            self._set(volume=int(clamp(volume, 0, 100)))
        self._pending_volume = int(self.snapshot().volume)
        if sources:
            _sources_to_mrls(sources)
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

    def _handle_disconnect(self, process_exited: bool, error: str = "") -> None:
        with self._io_lock:
            self._close_socket()
        self._set(connected=False)
        if process_exited:
            self._set(running=False, state="stopped", title="", time=0.0, length=0.0)
        if error:
            self._set(error=error)
        self._notify()

    def _poll_loop(self) -> None:
        while not self._stop_event.is_set() and not self._closing.is_set():
            try:
                process_missing = self._proc is None and not self._external
                process_exited = self._proc is not None and self._proc.poll() is not None
                if process_missing or process_exited:
                    if self.snapshot().connected or self.snapshot().running:
                        reason = "VLC process exited." if process_exited else "VLC is not running."
                        self._handle_disconnect(process_exited=True, error=reason)
                    self._stop_event.wait(0.25)
                    continue
                if self._sock is None:
                    try:
                        with self._io_lock:
                            if self._sock is None:
                                self._connect_wait(timeout=min(1.0, self.start_timeout))
                    except VlcError as exc:
                        self._set(error=str(exc))
                        self._stop_event.wait(self.poll_interval)
                        continue
                self._poll_once()
            except (VlcError, OSError) as exc:
                self._handle_disconnect(process_exited=False, error=str(exc))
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
        mrls = _sources_to_mrls(sources, cwd)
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
        if self._external:
            with self._io_lock:
                self._close_socket()
            self._external = False
            self._set(connected=False, running=False)
            return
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
        self._release_lock()
        self._set(connected=False, running=False)
