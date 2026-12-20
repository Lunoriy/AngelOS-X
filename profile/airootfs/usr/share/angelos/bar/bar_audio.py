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


# --- Control center audio panel (mixed into bar_ui.BarUi) ------------------

class AudioPanelMixin:
    """Audio section and media-key OSD of the control center.

    Expects the host class (BarUi) to provide Gtk, GLib, _css_class, _run_bg,
    _set_message, menu and probe. No GTK import happens at module level.
    """

    def _init_audio(self):
        self.audio = AudioBackend()
        self.audio_state = AudioState()
        self.audio_busy = False
        self._audio_reading = False
        self._audio_updating = False
        self._audio_pending: dict[int, int] = {}
        self._audio_timer = None
        self._audio_poll = 0
        self._audio_rows: dict[tuple[str, int], dict] = {}
        self._audio_signature: tuple = ()
        self._audio_notice: tuple[str, str] = ("", "dim")
        self._osd_timer = None
        self._command_sock = None

    def _build_audio_section(self, panel):
        Gtk = self.Gtk
        head = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        head.pack_start(self._section_title("Audio"), False, False, 0)
        self.mic_mute_button = Gtk.Button()
        self.mic_mute_button.set_relief(Gtk.ReliefStyle.NONE)
        self._css_class(self.mic_mute_button, "tile")
        self.mic_mute_button.set_tooltip_text("Mute / unmute the default microphone")
        self.mic_mute_label = Gtk.Label(label=ICONS["audio"])
        self.mic_mute_button.add(self.mic_mute_label)
        self.mic_mute_button.connect("clicked", lambda *_a: self._audio_toggle_mic_mute())
        head.pack_end(self.mic_mute_button, False, False, 0)
        panel.pack_start(head, False, False, 0)

        self.audio_message_label = self._css_class(Gtk.Label(label=""), "dim")
        self.audio_message_label.set_xalign(0)
        self.audio_message_label.set_line_wrap(True)
        self.audio_message_label.set_max_width_chars(40)
        panel.pack_start(self.audio_message_label, False, False, 0)

        out_title = self._css_class(Gtk.Label(label="Output devices"), "dim")
        out_title.set_xalign(0)
        panel.pack_start(out_title, False, False, 0)
        self.audio_sink_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        panel.pack_start(self.audio_sink_box, False, False, 0)

        in_title = self._css_class(Gtk.Label(label="Input devices"), "dim")
        in_title.set_xalign(0)
        panel.pack_start(in_title, False, False, 0)
        self.audio_source_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        panel.pack_start(self.audio_source_box, False, False, 0)

    # --- audio control center ---------------------------------------------

    def _refresh_audio(self):
        """Read PipeWire state in a worker thread; never block the GTK loop."""
        if self._audio_reading:
            return
        self._audio_reading = True

        def work():
            return self.audio.read_state()

        def done(result):
            self._audio_reading = False
            if isinstance(result, bar_audio.AudioState):
                self.audio_state = result
            else:
                self.audio_state = bar_audio.AudioState(
                    available=False, error=bar_audio.PIPEWIRE_DOWN)
            self._render_audio()

        self._run_bg(work, done)

    def _set_audio_notice(self, ok: bool, message: str):
        self._audio_notice = (message, "ok" if ok else "error")

    def _render_audio(self):
        state = self.audio_state
        text, level = bar_audio.state_message(state)
        notice_text, notice_level = self._audio_notice
        if level != "error" and notice_text:
            text, level = notice_text, notice_level
        self._set_message(self.audio_message_label, text, level)
        sinks = state.sinks if state.available else []
        sources = state.sources if state.available else []
        signature = tuple(
            [("sink", node.node_id, node.name) for node in sinks]
            + [("source", node.node_id, node.name) for node in sources]
        )
        if signature != self._audio_signature:
            self._audio_signature = signature
            self._rebuild_audio_rows(sinks, sources)
        sensitive = state.available and not self.audio_busy
        for kind, nodes in (("sink", sinks), ("source", sources)):
            for node in nodes:
                row = self._audio_rows.get((kind, node.node_id))
                if row is None:
                    continue
                self._audio_updating = True
                if node.node_id not in self._audio_pending:
                    row["scale"].set_value(node.percent)
                    row["value"].set_text(f"{node.percent}%")
                self._audio_updating = False
                row["button"].set_label(("● " if node.default else "") + node.name)
                context = row["button"].get_style_context()
                if node.default:
                    context.add_class("active")
                else:
                    context.remove_class("active")
                if kind == "sink":
                    icon = ICONS["volume-mute"] if node.muted else ICONS["volume"]
                else:
                    icon = ICONS["volume-mute"] if node.muted else ICONS["audio"]
                row["mute"].set_label(icon)
                row["mute"].set_tooltip_text("Unmute" if node.muted else "Mute")
                row["button"].set_sensitive(sensitive and not node.default)
                row["mute"].set_sensitive(sensitive)
                row["scale"].set_sensitive(sensitive)
        source = state.default_source()
        self.mic_mute_button.set_sensitive(bool(sensitive and source is not None))
        if source is not None and source.muted:
            self.mic_mute_label.set_text(ICONS["volume-mute"])
        else:
            self.mic_mute_label.set_text(ICONS["audio"])

    def _rebuild_audio_rows(self, sinks, sources):
        self._audio_pending.clear()
        self._audio_rows = {}
        for box, nodes, kind in ((self.audio_sink_box, sinks, "sink"),
                                 (self.audio_source_box, sources, "source")):
            for child in box.get_children():
                box.remove(child)
            if not nodes:
                hint = ("No output device found." if kind == "sink"
                        else "No input device found.")
                label = self._css_class(self.Gtk.Label(label=hint), "dim")
                label.set_xalign(0)
                label.set_line_wrap(True)
                box.pack_start(label, False, False, 0)
            else:
                for node in nodes:
                    box.pack_start(self._audio_row(kind, node), False, False, 0)
            box.show_all()

    def _audio_row(self, kind, node):
        Gtk = self.Gtk
        row = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        button = Gtk.Button(label=node.name)
        button.set_relief(Gtk.ReliefStyle.NONE)
        self._css_class(button, "tile", "net-row")
        button.set_tooltip_text("Set as default " + ("output" if kind == "sink" else "input"))
        button.connect("clicked",
                       lambda _b, nid=node.node_id: self._audio_set_default(nid))
        mute = Gtk.Button(label=ICONS["volume"])
        mute.set_relief(Gtk.ReliefStyle.NONE)
        self._css_class(mute, "tile")
        mute.connect("clicked", lambda _b, nid=node.node_id: self._audio_toggle_mute(nid))
        top.pack_start(button, True, True, 0)
        top.pack_end(mute, False, False, 0)
        line = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 100, 5)
        scale.set_draw_value(False)
        scale.set_hexpand(True)
        scale.set_value(node.percent)
        scale.connect("value-changed",
                      lambda widget, nid=node.node_id: self._on_audio_slider(nid, widget))
        value = self._css_class(Gtk.Label(label=f"{node.percent}%"), "dim-soft")
        value.set_size_request(42, -1)
        value.set_xalign(1)
        line.pack_start(scale, True, True, 0)
        line.pack_start(value, False, False, 0)
        row.pack_start(top, False, False, 0)
        row.pack_start(line, False, False, 0)
        self._audio_rows[(kind, node.node_id)] = {
            "button": button, "mute": mute, "scale": scale, "value": value,
        }
        return row

    def _on_audio_slider(self, node_id: int, scale):
        if self._audio_updating:
            return
        value = bar_audio.clamp_percent(scale.get_value())
        for (kind, nid), row in self._audio_rows.items():
            if nid == node_id:
                row["value"].set_text(f"{value}%")
                break
        self._audio_pending[node_id] = value
        if self._audio_timer is None:
            self._audio_timer = self.GLib.timeout_add(160, self._apply_audio_volumes)

    def _apply_audio_volumes(self) -> bool:
        self._audio_timer = None
        pending = self._audio_pending
        self._audio_pending = {}
        if not pending:
            return False
        items = list(pending.items())

        def work():
            return [(nid, pct, self.audio.set_volume(nid, pct)) for nid, pct in items]

        def done(result):
            if result:
                _, _, (ok, message) = result[-1]
                self._set_audio_notice(ok, message)
            self._refresh_status()
            self._refresh_audio()

        self._run_bg(work, done)
        return False

    def _audio_action(self, work, fallback: str):
        if self.audio_busy:
            return
        self.audio_busy = True
        self._render_audio()

        def done(result):
            self.audio_busy = False
            ok, message = result if result else (False, fallback)
            self._set_audio_notice(ok, message)
            self._refresh_status()
            self._refresh_audio()

        self._run_bg(work, done)

    def _audio_set_default(self, node_id: int):
        if self.audio_busy:
            return
        self._audio_action(lambda: self.audio.set_default(node_id),
                           "Could not switch the audio device.")

    def _audio_toggle_mute(self, node_id: int):
        if self.audio_busy:
            return
        self._audio_action(lambda: self.audio.set_mute(node_id),
                           "Could not change the mute state.")

    def _audio_toggle_mic_mute(self):
        if self.audio_busy:
            return
        state = self.audio_state
        source = state.default_source() if state.available else None
        if source is None:
            text, _ = bar_audio.state_message(state)
            self._set_audio_notice(False, text or "No input device found.")
            self._render_audio()
            return
        self._audio_action(lambda: self.audio.set_mute(source.node_id),
                           "Could not change the microphone mute state.")

    # --- media keys: socket commands and short OSD ------------------------

    def _start_command_server(self):
        """Listen on a Unix socket so `angel-bar --volume ...` can notify the bar."""
        path = bar_audio.bar_socket_path()
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            if path.exists():
                path.unlink()
            sock.bind(str(path))
            try:
                os.chmod(path, 0o600)
            except OSError:
                pass
            sock.listen(8)
            sock.settimeout(0.5)
        except OSError:
            try:
                sock.close()
            except OSError:
                pass
            return
        self._command_sock = sock

        def serve():
            while self._command_sock is sock:
                try:
                    conn, _ = sock.accept()
                except socket.timeout:
                    continue
                except OSError:
                    break
                try:
                    conn.settimeout(0.5)
                    data = conn.recv(256).decode("utf-8", "replace").strip()
                except OSError:
                    data = ""
                finally:
                    conn.close()
                if data:
                    self.GLib.idle_add(self._handle_bar_command, data)

        threading.Thread(target=serve, daemon=True).start()

    def _handle_bar_command(self, line: str) -> bool:
        if line.startswith("volume:"):
            action = line.split(":", 1)[1].strip()
            if action in bar_audio.MEDIA_ACTIONS:
                self._media_action(action)
        return False

    def _media_action(self, action: str):
        def work():
            return self.audio.change_default(action)

        def done(result):
            ok, message = result if result else (False, "Could not change the audio volume.")
            self._show_osd(message if ok else f"Audio: {message}", 2200 if not ok else 1600)
            self._refresh_status()
            if self.menu.is_open("control"):
                self._refresh_audio()

        self._run_bg(work, done)

    def _show_osd(self, text: str, milliseconds: int = 1600):
        self.osd_label.set_text(text)
        self.osd_label.show()
        if self._osd_timer is not None:
            try:
                self.GLib.source_remove(self._osd_timer)
            except Exception:
                pass
        self._osd_timer = self.GLib.timeout_add(milliseconds, self._hide_osd)

    def _hide_osd(self) -> bool:
        self._osd_timer = None
        self.osd_label.hide()
        return False
