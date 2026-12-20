"""AngelOS! Bar - PipeWire audio backend for the control center and media keys.

No GTK imports live here. The same parsers and command builders are used by the
`angel audio` TUI (tui/audio.py) so the audio logic exists only once.
State is read from `wpctl status` / `wpctl get-volume` (with `pactl -f json` as
fallback), changes go through `wpctl set-volume`, `set-mute` and `set-default`.
Every external command goes through an injectable runner so tests can stub it.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import socket
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from bar_system import default_runner

MISSING_WPCT = "wpctl is missing. Install pipewire and wireplumber."
PIPEWIRE_DOWN = "PipeWire is not running or not reachable."
MEDIA_ACTIONS = ("up", "down", "mute", "mic-mute")

_LINE = re.compile(r"^\s*(?:[│├└─]\s*)*(\*)?\s*(\d+)\.\s+(.*?)\s*$")
_VOLUME = re.compile(r"\[vol:\s*([0-9.]+)\s*\]")
_MUTED = re.compile(r"\[MUTED\]")
_GET_VOLUME = re.compile(r"Volume:\s*([0-9.]+)")
_ERROR_PREFIX = re.compile(r"^(?:Error:|wpctl:|pactl:)\s*", re.IGNORECASE)


@dataclass
class AudioNode:
    node_id: int
    name: str
    kind: str                      # sink | source | Stream
    volume: float = 1.0
    muted: bool = False
    default: bool = False
    pactl_name: str = ""

    @property
    def percent(self) -> int:
        return clamp_percent(self.volume * 100)


@dataclass
class AudioState:
    available: bool = False
    error: str = ""
    sinks: list[AudioNode] = field(default_factory=list)
    sources: list[AudioNode] = field(default_factory=list)
    streams: list[AudioNode] = field(default_factory=list)

    def default_sink(self) -> AudioNode | None:
        return next((node for node in self.sinks if node.default),
                    self.sinks[0] if self.sinks else None)

    def default_source(self) -> AudioNode | None:
        return next((node for node in self.sources if node.default),
                    self.sources[0] if self.sources else None)


def clamp_percent(value) -> int:
    try:
        percent = int(round(float(value)))
    except (TypeError, ValueError):
        return 0
    return max(0, min(100, percent))


# --- Parsers ---------------------------------------------------------------

def parse_status(text: str) -> tuple[list[AudioNode], list[AudioNode], list[AudioNode]]:
    """Parse `wpctl status` into (sinks, sources, streams)."""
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
            streams.append(AudioNode(int(raw_id), node_name, "Stream", volume, muted, False))
        else:
            if not name:
                continue
            if not volume_match:
                volume = 1.0
            kind = section[:-1].lower()
            node = AudioNode(int(raw_id), name, kind, volume, muted, bool(star))
            (sinks if section == "Sinks" else sources).append(node)
    return sinks, sources, streams


def parse_get_volume(text: str) -> tuple[float | None, bool]:
    """Parse `wpctl get-volume` -> (volume as ratio, muted)."""
    match = _GET_VOLUME.search(text or "")
    if not match:
        return None, False
    return float(match.group(1)), "[MUTED]" in (text or "").upper()


def _pactl_volume(entry: dict) -> float:
    volume = entry.get("volume")
    if not isinstance(volume, dict):
        return 1.0
    best = 0.0
    for channel in volume.values():
        if not isinstance(channel, dict):
            continue
        percent = channel.get("value_percent")
        if isinstance(percent, str):
            digits = percent.strip().rstrip("%")
            try:
                best = max(best, float(digits) / 100.0)
                continue
            except ValueError:
                pass
        raw = channel.get("value")
        if isinstance(raw, (int, float)) and raw > 0:
            best = max(best, float(raw) / 65536.0)
    return best if best > 0 else 1.0


def parse_pactl_devices(text: str, kind: str) -> list[AudioNode]:
    """Parse `pactl -f json list sinks|sources` -> AudioNode list."""
    try:
        data = json.loads(text or "[]")
    except (ValueError, TypeError):
        return []
    if isinstance(data, dict):
        data = data.get("sinks" if kind == "sink" else "sources", [])
    if not isinstance(data, list):
        return []
    nodes: list[AudioNode] = []
    for entry in data:
        if not isinstance(entry, dict):
            continue
        props = entry.get("properties") if isinstance(entry.get("properties"), dict) else {}
        raw_id = props.get("object.id", entry.get("index"))
        try:
            node_id = int(raw_id)
        except (TypeError, ValueError):
            continue
        pactl_name = str(entry.get("name") or "")
        name = str(entry.get("description") or pactl_name or f"{kind} {node_id}")
        node = AudioNode(
            node_id=node_id,
            name=name,
            kind=kind,
            volume=_pactl_volume(entry),
            muted=bool(entry.get("mute", False)),
            default=False,
            pactl_name=pactl_name,
        )
        nodes.append(node)
    return nodes


def parse_pactl_defaults(text: str) -> tuple[str, str]:
    """Parse `pactl -f json info` -> (default_sink_name, default_source_name)."""
    try:
        data = json.loads(text or "{}")
    except (ValueError, TypeError):
        return "", ""
    if not isinstance(data, dict):
        return "", ""
    return str(data.get("default_sink_name") or ""), str(data.get("default_source_name") or "")


def apply_pactl_defaults(sinks: list[AudioNode], sources: list[AudioNode], info_text: str) -> None:
    default_sink, default_source = parse_pactl_defaults(info_text)
    for node in sinks:
        node.default = bool(default_sink) and node.pactl_name == default_sink
    for node in sources:
        node.default = bool(default_source) and node.pactl_name == default_source


def error_text(out: str, err: str, fallback: str) -> str:
    """Pick one clear English error line from command output."""
    text = "\n".join(part for part in (err, out) if part and part.strip())
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    for line in reversed(lines):
        low = line.lower()
        if any(word in low for word in ("error", "failed", "not found", "missing",
                                        "unable", "refused", "denied", "reachable")):
            return _ERROR_PREFIX.sub("", line)
    if lines:
        return _ERROR_PREFIX.sub("", lines[-1])
    return fallback


def state_message(state: AudioState) -> tuple[str, str]:
    """Return (text, level) for the Audio panel, level in dim|warn|error."""
    if not state.available:
        return (state.error or PIPEWIRE_DOWN), "error"
    if state.error:
        return state.error, "error"
    if not state.sinks and not state.sources:
        return "No audio devices found.", "warn"
    if not state.sinks:
        return "No output device found. Connect speakers or headphones.", "warn"
    if not state.sources:
        return "No input device found. Connect a microphone.", "dim"
    return "", "dim"


# --- Command builders (pure) ----------------------------------------------

def command_set_volume(target, percent) -> list[str]:
    value = clamp_percent(percent)
    return ["wpctl", "set-volume", str(target), f"{value}%"]


def command_step_volume(target, delta_percent: int, limit: float | None = None) -> list[str]:
    delta = int(round(delta_percent))
    sign = "+" if delta >= 0 else "-"
    args = ["wpctl", "set-volume"]
    if limit is not None:
        args += ["-l", f"{limit:g}"]
    args += [str(target), f"{abs(delta)}%{sign}"]
    return args


def command_set_mute(target, toggle: bool = True) -> list[str]:
    mode = "toggle" if toggle else "0"
    return ["wpctl", "set-mute", str(target), mode]


def command_set_default(node_id) -> list[str]:
    return ["wpctl", "set-default", str(node_id)]


def command_get_volume(target) -> list[str]:
    return ["wpctl", "get-volume", str(target)]


# --- Backend ---------------------------------------------------------------

class AudioBackend:
    """Small command layer around wpctl (with a read-only pactl fallback)."""

    def __init__(self, runner=default_runner, have=shutil.which):
        self._run = runner
        self._have = have or shutil.which

    def _call(self, args: list[str], timeout: float = 4.0) -> tuple[int, str, str]:
        if not self._have(args[0]):
            return 127, "", f"{args[0]} is missing. Install pipewire and wireplumber."
        return self._run(args, timeout=timeout)

    def _read_pactl(self) -> AudioState | None:
        if not self._have("pactl"):
            return None
        rc1, sinks_json, _ = self._run(["pactl", "-f", "json", "list", "sinks"], timeout=4)
        rc2, sources_json, _ = self._run(["pactl", "-f", "json", "list", "sources"], timeout=4)
        if rc1 != 0 and rc2 != 0:
            return None
        sinks = parse_pactl_devices(sinks_json, "sink") if rc1 == 0 else []
        sources = parse_pactl_devices(sources_json, "source") if rc2 == 0 else []
        rc3, info_json, _ = self._run(["pactl", "-f", "json", "info"], timeout=3)
        if rc3 == 0:
            apply_pactl_defaults(sinks, sources, info_json)
        return AudioState(available=True, error="", sinks=sinks, sources=sources)

    def read_state(self) -> AudioState:
        if not self._have("wpctl"):
            return AudioState(available=False, error=MISSING_WPCT)
        rc, out, err = self._run(["wpctl", "status"], timeout=6)
        if rc != 0:
            fallback = self._read_pactl()
            if fallback is not None and (fallback.sinks or fallback.sources):
                return fallback
            return AudioState(available=False, error=error_text(out, err, PIPEWIRE_DOWN))
        sinks, sources, streams = parse_status(out)
        nodes = sinks + sources + streams
        for node in nodes:
            rc2, out2, _ = self._run(["wpctl", "get-volume", str(node.node_id)], timeout=2)
            if rc2 != 0:
                continue
            volume, muted = parse_get_volume(out2)
            if volume is not None:
                node.volume = volume
                node.muted = muted
        if not nodes:
            fallback = self._read_pactl()
            if fallback is not None and (fallback.sinks or fallback.sources):
                return fallback
        return AudioState(available=True, error="", sinks=sinks, sources=sources, streams=streams)

    def set_volume(self, node_id: int, percent) -> tuple[bool, str]:
        if not self._have("wpctl"):
            return False, MISSING_WPCT
        value = clamp_percent(percent)
        rc, out, err = self._run(command_set_volume(node_id, value), timeout=3)
        if rc != 0:
            return False, error_text(out, err, "Could not change the volume.")
        return True, f"Volume {value}%"

    def set_mute(self, node_id: int) -> tuple[bool, str]:
        if not self._have("wpctl"):
            return False, MISSING_WPCT
        rc, out, err = self._run(command_set_mute(node_id), timeout=3)
        if rc != 0:
            return False, error_text(out, err, "Could not change the mute state.")
        return True, "Mute toggled."

    def set_default(self, node_id: int) -> tuple[bool, str]:
        if not self._have("wpctl"):
            return False, MISSING_WPCT
        rc, out, err = self._run(command_set_default(node_id), timeout=3)
        if rc != 0:
            return False, error_text(out, err, "Could not switch the audio device.")
        return True, "Default device changed."

    def _read_volume(self, target: str) -> tuple[int | None, bool]:
        rc, out, _ = self._run(command_get_volume(target), timeout=2)
        if rc != 0:
            return None, False
        volume, muted = parse_get_volume(out)
        if volume is None:
            return None, muted
        return clamp_percent(volume * 100), muted

    def change_default(self, action: str) -> tuple[bool, str]:
        """Media key action on the default sink or source."""
        if action not in MEDIA_ACTIONS:
            return False, "Unknown audio action."
        if not self._have("wpctl"):
            return False, MISSING_WPCT
        if action == "up":
            args = command_step_volume("@DEFAULT_AUDIO_SINK@", 5, limit=1.0)
        elif action == "down":
            args = command_step_volume("@DEFAULT_AUDIO_SINK@", -5)
        elif action == "mute":
            args = command_set_mute("@DEFAULT_AUDIO_SINK@")
        else:
            args = command_set_mute("@DEFAULT_AUDIO_SOURCE@")
        rc, out, err = self._run(args, timeout=3)
        if rc != 0:
            fallback = ("Could not mute the microphone." if action == "mic-mute"
                        else "No output device found." if action in ("up", "down")
                        else "Could not change the mute state.")
            return False, error_text(out, err, fallback)
        target = "@DEFAULT_AUDIO_SOURCE@" if action == "mic-mute" else "@DEFAULT_AUDIO_SINK@"
        percent, muted = self._read_volume(target)
        if action == "mic-mute":
            return True, "Microphone muted" if muted else "Microphone on"
        if action == "mute":
            text = "Muted" if muted else "Unmuted"
            return True, f"{text} · {percent}%" if percent is not None else text
        if percent is not None:
            return True, f"Volume {percent}%"
        return True, "Volume up" if action == "up" else "Volume down"


# --- Bar command channel (media keys -> short OSD in the bar) --------------

def bar_socket_path(env: dict[str, str] | None = None) -> Path:
    env = os.environ if env is None else env
    runtime = env.get("XDG_RUNTIME_DIR")
    name = "angelos-bar.sock"
    if runtime:
        return Path(runtime) / name
    return Path(tempfile.gettempdir()) / f"angelos-bar-{os.getuid()}.sock"


def send_bar_command(command: str, path: Path | str | None = None, timeout: float = 0.4) -> bool:
    """Send one command line to the running bar. False when the bar is absent."""
    target = str(path) if path is not None else str(bar_socket_path())
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        sock.settimeout(timeout)
        sock.connect(target)
        sock.sendall((command.strip() + "\n").encode("utf-8"))
        return True
    except OSError:
        return False
    finally:
        sock.close()
