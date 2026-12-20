"""AngelOS! Bar - NetworkManager and BlueZ backend for the control center.

No GTK imports live here. Every external command goes through an injectable
runner so the parsers and actions can be tested with stubs.
Wi-Fi passwords are never passed on the command line: nmcli reads them from
stdin via --ask, the same rule as the angel net TUI.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import time
from dataclasses import dataclass, field

from bar_model import bt_profile_label, parse_wpctl_volume

BASE_ENV = {**os.environ, "LC_ALL": "C", "LANG": "C"}
MAC_RE = re.compile(r"^([0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}$")
PROFILE_RE = re.compile(r"^[A-Za-z0-9_.+-]+$")
FAIL_RE = re.compile(
    r"(Failed|org\.bluez\.Error|not available|No such device|timed out|Rejected|Refused|denied)",
    re.IGNORECASE,
)


def normalize_mac(mac: str) -> str:
    value = (mac or "").strip().upper()
    return value if MAC_RE.match(value) else ""


def normalize_profile(name: str) -> str:
    return (name or "").strip().lower().replace("_", "-")


def is_a2dp_sink(name: str) -> bool:
    profile = normalize_profile(name)
    return profile == "a2dp-sink" or profile.startswith("a2dp-sink-")


def is_headset_profile(name: str) -> bool:
    profile = normalize_profile(name)
    return profile.startswith("headset-head-unit") or profile in ("hsp-hfp", "headset")


def default_runner(args: list[str], timeout: float = 10.0,
                   input_text: str | None = None) -> tuple[int, str, str]:
    """Run a command and return (returncode, stdout, stderr)."""
    try:
        proc = subprocess.run(
            args, capture_output=True, text=True, timeout=timeout,
            env=BASE_ENV, input=input_text,
        )
        return proc.returncode, proc.stdout or "", proc.stderr or ""
    except FileNotFoundError:
        return 127, "", f"{args[0]} is not installed"
    except subprocess.TimeoutExpired:
        return 124, "", f"{args[0]} timed out"
    except OSError as exc:
        return 126, "", str(exc)


@dataclass(frozen=True)
class WifiNetwork:
    ssid: str
    signal: int
    security: str
    active: bool = False
    saved: bool = False

    @property
    def secured(self) -> bool:
        return self.security not in ("", "--")


@dataclass(frozen=True)
class WifiState:
    available: bool = False
    radio: str = "unknown"        # enabled | disabled | unknown
    device: str = ""
    connected: bool = False
    ssid: str = ""
    signal: int | None = None
    addresses: tuple[str, ...] = ()

    @property
    def ip(self) -> str:
        return self.addresses[0] if self.addresses else ""


@dataclass(frozen=True)
class BtDevice:
    mac: str
    name: str = ""
    paired: bool = False
    trusted: bool = False
    connected: bool = False

    @property
    def display(self) -> str:
        return self.name or self.mac


@dataclass(frozen=True)
class BtAudioState:
    """PipeWire/PulseAudio view of a connected Bluetooth audio device."""
    card: str = ""
    profile: str = ""
    profiles: tuple[str, ...] = ()
    volume: int | None = None
    muted: bool = False

    @property
    def available(self) -> bool:
        return bool(self.card)

    @property
    def profile_label(self) -> str:
        return bt_profile_label(self.profile)

    @property
    def a2dp_available(self) -> bool:
        return any(is_a2dp_sink(name) for name in self.profiles)

    @property
    def headset_available(self) -> bool:
        return any(is_headset_profile(name) for name in self.profiles)


@dataclass(frozen=True)
class BtCard:
    name: str = ""
    address: str = ""
    profiles: tuple[tuple[str, bool], ...] = ()
    active_profile: str = ""

    @property
    def profile_names(self) -> tuple[str, ...]:
        return tuple(name for name, available in self.profiles if available)


@dataclass(frozen=True)
class BtState:
    available: bool = False
    service_active: bool | None = None
    powered: bool = False
    alias: str = ""
    mac: str = ""
    connected_mac: str = ""
    connected_name: str = ""
    audio: BtAudioState = field(default_factory=BtAudioState)


# --- Parsers ---------------------------------------------------------------

def split_fields(line: str) -> list[str]:
    """Split an nmcli -t line on unescaped colons and unescape \\: and \\\\"""
    fields: list[str] = []
    current: list[str] = []
    index = 0
    while index < len(line):
        char = line[index]
        if char == "\\" and index + 1 < len(line):
            current.append(line[index + 1])
            index += 2
            continue
        if char == ":":
            fields.append("".join(current))
            current = []
            index += 1
            continue
        current.append(char)
        index += 1
    fields.append("".join(current))
    return fields


def parse_wifi_list(text: str) -> list[WifiNetwork]:
    """Parse `nmcli -t -f IN-USE,SSID,SIGNAL,SECURITY device wifi list`."""
    found: dict[str, WifiNetwork] = {}
    for line in text.splitlines():
        if not line.strip():
            continue
        parts = split_fields(line)
        if len(parts) < 3:
            continue
        in_use = parts[0].strip() == "*"
        ssid = parts[1]
        if not ssid.strip():
            continue
        security = ":".join(parts[3:]).strip() if len(parts) > 3 else ""
        security = security or "--"
        try:
            strength = int(parts[2].strip())
        except ValueError:
            strength = 0
        strength = max(0, min(100, strength))
        network = WifiNetwork(ssid, strength, security, in_use)
        current = found.get(ssid)
        if current is None or in_use or strength > current.signal:
            found[ssid] = network
    return sorted(found.values(), key=lambda net: (not net.active, -net.signal, net.ssid.casefold()))


def find_wifi_device(text: str) -> tuple[str, str, str]:
    """Return (device, state, connection) of the first Wi-Fi device."""
    for line in text.splitlines():
        parts = split_fields(line)
        if len(parts) < 3:
            continue
        device, kind, state = parts[0], parts[1], parts[2]
        connection = parts[3] if len(parts) > 3 else ""
        if device and kind in ("wifi", "802-11-wireless"):
            return device, state, connection
    return "", "", ""


def parse_saved_wireless(text: str) -> set[str]:
    """SSIDs with a saved Wi-Fi connection from `nmcli -t -f NAME,TYPE connection show`."""
    names: set[str] = set()
    for line in text.splitlines():
        parts = split_fields(line)
        if len(parts) >= 2 and "wireless" in parts[1]:
            names.add(parts[0])
    return names


def parse_ip_addresses(text: str) -> tuple[str, ...]:
    addresses: list[str] = []
    for line in text.splitlines():
        parts = split_fields(line)
        if len(parts) < 2:
            continue
        key = parts[0].split("[", 1)[0].strip()
        value = ":".join(parts[1:]).strip()
        if key == "IP4.ADDRESS" and value:
            addresses.append(value)
    return tuple(addresses)


def parse_bt_show(text: str) -> dict[str, str]:
    values: dict[str, str] = {}
    for line in text.splitlines():
        controller = re.match(r"\s*Controller\s+([0-9A-Fa-f:]{17})", line)
        if controller:
            values["Controller"] = controller.group(1).upper()
            continue
        if ":" in line and not line.lstrip().startswith("Device "):
            key, value = line.split(":", 1)
            key = key.strip()
            if key:
                values[key] = value.strip()
    return values


def parse_bt_devices(text: str) -> list[tuple[str, str]]:
    devices: list[tuple[str, str]] = []
    for line in text.splitlines():
        parts = line.strip().split(" ", 2)
        if len(parts) >= 2 and parts[0] == "Device" and MAC_RE.match(parts[1].strip()):
            mac = parts[1].strip().upper()
            name = parts[2].strip() if len(parts) > 2 else ""
            devices.append((mac, name))
    return devices


def parse_bt_info(text: str, mac: str, fallback: str = "") -> BtDevice:
    values = parse_bt_show(text)
    return BtDevice(
        mac=mac.upper(),
        name=values.get("Alias") or values.get("Name") or fallback,
        paired=values.get("Paired", "no").lower() == "yes",
        trusted=values.get("Trusted", "no").lower() == "yes",
        connected=values.get("Connected", "no").lower() == "yes",
    )


def error_line(out: str, err: str, fallback: str) -> str:
    """Pick the most useful error line from a command's stderr and stdout."""
    text = "\n".join(part for part in (err, out) if part and part.strip())
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    for line in reversed(lines):
        if FAIL_RE.search(line) or "Error" in line or "error" in line:
            return re.sub(r"^Error:\s*", "", line)
    return lines[-1] if lines else fallback


def bt_action_error(text: str, fallback: str) -> str:
    """Translate raw bluetoothctl output into a short English message."""
    low = text.lower()
    if any(marker in low for marker in
           ("not available", "not found", "no such device", "doesnotexist")):
        return "Device is no longer available. Scan again."
    if any(marker in low for marker in ("notready", "not ready", "not powered", "powered: no")):
        return "Bluetooth is off"
    if any(marker in low for marker in
           ("authenticationfailed", "authenticationrejected",
            "authenticationcanceled", "authenticationcancelled")):
        return "Pairing failed: authentication was rejected"
    if any(marker in low for marker in
           ("connectionattemptfailed", "page timeout", "page timed out", "timed out")):
        return "Could not reach the device. Make sure it is on and in range."
    return error_line("", text, fallback)


def parse_pactl_cards(text: str) -> list[BtCard]:
    """Parse `pactl list cards` into cards with profile availability."""
    cards: list[BtCard] = []
    blocks = re.split(r"(?m)^Card #", text)
    for block in blocks[1:]:
        name_match = re.search(r"^\s*Name:\s*(\S+)", block, re.M)
        name = name_match.group(1).strip() if name_match else ""
        if not name:
            continue
        active_match = re.search(r"^\s*Active Profile:\s*(\S+)", block, re.M)
        active = active_match.group(1).strip() if active_match else ""
        address = ""
        addr_match = re.search(
            r'device\.string\s*=\s*"([0-9A-Fa-f]{2}(?::[0-9A-Fa-f]{2}){5})"', block)
        if not addr_match:
            addr_match = re.search(
                r'api\.bluez5\.address\s*=\s*"([0-9A-Fa-f]{2}(?::[0-9A-Fa-f]{2}){5})"', block)
        if addr_match:
            address = addr_match.group(1).upper()
        elif name.lower().startswith("bluez_card."):
            suffix = name.split(".", 1)[1]
            if MAC_RE.match(suffix.replace("_", ":")):
                address = suffix.replace("_", ":").upper()
        profiles: list[tuple[str, bool]] = []
        lines = block.splitlines()
        for index, raw in enumerate(lines):
            if raw.strip().startswith("Profiles:"):
                base_indent = len(raw) - len(raw.lstrip())
                for entry in lines[index + 1:]:
                    if not entry.strip():
                        continue
                    indent = len(entry) - len(entry.lstrip())
                    if indent <= base_indent:
                        break
                    if ":" not in entry:
                        continue
                    profile, rest = entry.strip().split(":", 1)
                    profile = profile.strip()
                    if not profile:
                        continue
                    avail_match = re.search(r"available:\s*(yes|no)", rest, re.IGNORECASE)
                    available = True if avail_match is None else avail_match.group(1).lower() == "yes"
                    profiles.append((profile, available))
                break
        cards.append(BtCard(name=name, address=address, profiles=tuple(profiles),
                            active_profile=active))
    return cards


def find_bt_card(cards: list[BtCard], mac: str) -> BtCard | None:
    target = normalize_mac(mac)
    if not target:
        return None
    target_digits = target.replace(":", "_").lower()
    for card in cards:
        if card.address.upper() == target:
            return card
        if card.name.lower().endswith(target_digits):
            return card
    return None


def pick_a2dp_profile(profiles: tuple[str, ...] | list[str]) -> str:
    for name in profiles:
        if is_a2dp_sink(name):
            return name
    return ""


def choose_bt_profile(card: BtCard | None, preference: str) -> str:
    """Resolve a UI profile choice (a2dp, hfp) to an available profile name."""
    if card is None:
        return ""
    available = [name for name in card.profile_names if normalize_profile(name) != "off"]
    pref = normalize_profile(preference)
    if pref in ("a2dp", "a2dp-sink", "music", "media"):
        return pick_a2dp_profile(available)
    if pref in ("hfp", "hsp", "headset", "headset-head-unit", "mic", "microphone"):
        for wanted in ("headset-head-unit", "headset-head-unit-msbc",
                       "headset-head-unit-cvsd", "hsp-hfp", "headset"):
            for name in available:
                if normalize_profile(name) == wanted:
                    return name
        for name in available:
            if is_headset_profile(name):
                return name
        return ""
    for name in available:
        if normalize_profile(name) == pref:
            return name
    return ""


def build_pair_script(mac: str) -> str:
    """Interactive bluetoothctl script with an agent so pairing can complete."""
    return ("agent KeyboardDisplay\n"
            "default-agent\n"
            f"pair {mac}\n"
            "yes\n"
            "quit\n")


def classify_pair_output(text: str, rc: int) -> tuple[bool, str]:
    low = text.lower()
    if "pairing successful" in low or "alreadyexists" in low or "already paired" in low:
        return True, "Paired"
    if "confirm passkey" in low or "request confirmation" in low:
        return False, ("Passkey confirmation was not completed. "
                       "Confirm the code on the device and try again.")
    if "enter pin" in low or "pin code" in low or "request pin" in low or "enter passkey" in low:
        return False, "This device requires a PIN or passkey. Use `angel bt` to enter it."
    if "no agent" in low:
        return False, "Bluetooth pairing agent is not available. Try again."
    if rc == 124 or "timed out" in low:
        return False, "Pairing timed out"
    if rc != 0 or "failed to pair" in low or "org.bluez.error" in low:
        return False, bt_action_error(text, "Pairing failed")
    return True, "Paired"


# --- Status text for the panel ---------------------------------------------

def wifi_status_text(state: WifiState) -> str:
    if not state.available:
        if state.radio == "disabled":
            return "Wi-Fi is off"
        return "No Wi-Fi adapter found"
    if state.radio == "disabled":
        return "Wi-Fi is off"
    if not state.connected:
        return "Not connected"
    parts = [state.ssid or "Connected"]
    if state.signal is not None:
        parts.append(f"{state.signal}%")
    if state.ip:
        parts.append(f"IP {state.ip}")
    return " · ".join(parts)


def wifi_row_text(network: WifiNetwork) -> str:
    parts = [network.ssid, f"{network.signal}%", network.security if network.secured else "open"]
    if network.active:
        parts.append("connected")
    elif network.saved:
        parts.append("saved")
    return "  ·  ".join(parts)


def bt_status_text(state: BtState) -> str:
    if not state.available:
        if state.service_active is False:
            return "Bluetooth service is stopped"
        return "No Bluetooth adapter found"
    if not state.powered:
        return "Off"
    if state.connected_name:
        parts = [f"On · Connected: {state.connected_name}"]
        audio = state.audio
        if audio.profile:
            parts.append(audio.profile_label or audio.profile)
        if audio.volume is not None:
            parts.append("Muted" if audio.muted else f"{audio.volume}%")
        return " · ".join(parts)
    return f"On · {state.alias}" if state.alias else "On"


def bt_row_text(device: BtDevice) -> str:
    state = "connected" if device.connected else ("paired" if device.paired else "available")
    return f"{device.display}  ·  {state}"


class NetBtBackend:
    """Small command layer around nmcli and bluetoothctl."""

    def __init__(self, runner=default_runner, have=None, sudo_prefix=None,
                 audio_probe_attempts: int = 4, audio_probe_delay: float = 0.35,
                 sleep=time.sleep):
        self._run = runner
        self._have = have or shutil.which
        if sudo_prefix is None:
            sudo_prefix = ["sudo", "-n"] if os.geteuid() != 0 and shutil.which("sudo") else []
        self.sudo = list(sudo_prefix)
        self.audio_probe_attempts = max(1, int(audio_probe_attempts))
        self.audio_probe_delay = max(0.0, float(audio_probe_delay))
        self._sleep = sleep

    def _command(self, args: list[str], privileged: bool) -> list[str]:
        return self.sudo + args if privileged and self.sudo else args

    def _call(self, args: list[str], privileged: bool = False, timeout: float = 10.0,
              input_text: str | None = None) -> tuple[int, str, str]:
        if not self._have(args[0]):
            return 127, "", f"{args[0]} is not installed"
        command = self._command(args, privileged)
        return self._run(command, timeout=timeout, input_text=input_text)

    # -- Wi-Fi -------------------------------------------------------------
    def wifi_state(self) -> WifiState:
        if not self._have("nmcli"):
            return WifiState()
        rc, out, _ = self._call(["nmcli", "radio", "wifi"], timeout=4)
        radio = out.strip().lower() if rc == 0 and out.strip() else "unknown"
        rc, out, _ = self._call(
            ["nmcli", "-t", "-f", "DEVICE,TYPE,STATE,CONNECTION", "device", "status"], timeout=6)
        device, raw_state, connection = find_wifi_device(out) if rc == 0 else ("", "", "")
        if not device:
            return WifiState(available=False, radio=radio)
        connected = raw_state.startswith("connected")
        ssid = ""
        signal: int | None = None
        if connected:
            rc, wifi_out, _ = self._call(
                ["nmcli", "-t", "-f", "IN-USE,SSID,SIGNAL,SECURITY", "device", "wifi",
                 "list", "--rescan", "no"], timeout=8)
            active = [net for net in parse_wifi_list(wifi_out) if net.active] if rc == 0 else []
            if active:
                ssid = active[0].ssid
                signal = active[0].signal
            if not ssid:
                ssid = connection
        addresses: tuple[str, ...] = ()
        rc, detail, _ = self._call(
            ["nmcli", "-t", "-f", "IP4.ADDRESS", "device", "show", device], timeout=6)
        if rc == 0:
            addresses = parse_ip_addresses(detail)
        return WifiState(True, radio, device, connected, ssid, signal, addresses)

    def _saved_ssids(self) -> set[str]:
        rc, out, _ = self._call(["nmcli", "-t", "-f", "NAME,TYPE", "connection", "show"], timeout=6)
        return parse_saved_wireless(out) if rc == 0 else set()

    def wifi_networks(self, rescan: bool = True) -> tuple[list[WifiNetwork], str]:
        if not self._have("nmcli"):
            return [], "nmcli is not installed"
        args = ["nmcli", "-t", "-f", "IN-USE,SSID,SIGNAL,SECURITY", "device", "wifi", "list"]
        if rescan:
            args = args + ["--rescan", "yes"]
        rc, out, err = self._call(args, timeout=25)
        if rc != 0 and rescan:
            rc, out, err = self._call(args[:-2], timeout=12)
        if rc != 0:
            return [], error_line(out, err, "Wi-Fi scan failed")
        saved = self._saved_ssids()
        networks = [WifiNetwork(n.ssid, n.signal, n.security, n.active, n.ssid in saved)
                    for n in parse_wifi_list(out)]
        return networks, ""

    def connect_wifi(self, ssid: str, password: str | None = None,
                     hidden: bool = False) -> tuple[bool, str]:
        ssid = (ssid or "").strip()
        if not ssid:
            return False, "No network selected"
        if not self._have("nmcli"):
            return False, "nmcli is not installed"
        args = ["nmcli"]
        input_text = None
        if password:
            # --ask reads the secret from stdin. Never put the password in argv.
            args.append("--ask")
            input_text = password + "\n"
        args += ["device", "wifi", "connect", ssid]
        if hidden:
            args += ["hidden", "yes"]
        rc, out, err = self._call(args, privileged=True, timeout=45, input_text=input_text)
        if rc == 0:
            return True, f"Connected to {ssid}"
        return False, error_line(out, err, "Connection failed")

    def disconnect_wifi(self) -> tuple[bool, str]:
        state = self.wifi_state()
        if not state.available:
            return False, "No Wi-Fi adapter found"
        if not state.connected:
            return False, "Wi-Fi is not connected"
        rc, out, err = self._call(
            ["nmcli", "device", "disconnect", state.device], privileged=True, timeout=20)
        if rc == 0:
            return True, "Disconnected"
        return False, error_line(out, err, "Disconnect failed")

    def set_wifi_radio(self, enabled: bool) -> tuple[bool, str]:
        if not self._have("nmcli"):
            return False, "nmcli is not installed"
        target = "on" if enabled else "off"
        rc, out, err = self._call(
            ["nmcli", "radio", "wifi", target], privileged=True, timeout=15)
        if rc == 0:
            return True, f"Wi-Fi {target}"
        return False, error_line(out, err, "Could not change Wi-Fi radio")

    # -- Bluetooth ---------------------------------------------------------
    def _service_active(self) -> bool | None:
        if not self._have("systemctl"):
            return None
        rc, out, _ = self._call(["systemctl", "is-active", "bluetooth"], timeout=4)
        text = out.strip().lower()
        if text == "active":
            return True
        if text in ("inactive", "failed", "deactivating", "unknown"):
            return False
        return None

    def _pactl_card(self, mac: str) -> BtCard | None:
        if not self._have("pactl"):
            return None
        rc, out, _ = self._call(["pactl", "list", "cards"], timeout=5)
        if rc != 0:
            return None
        return find_bt_card(parse_pactl_cards(out), mac)

    def _wait_for_card(self, mac: str) -> BtCard | None:
        for index in range(self.audio_probe_attempts):
            card = self._pactl_card(mac)
            if card is not None:
                return card
            if index + 1 < self.audio_probe_attempts:
                self._sleep(self.audio_probe_delay)
        return None

    def bt_audio_state(self, mac: str = "") -> BtAudioState:
        """Read the PipeWire/BlueZ card profile and default sink volume."""
        target = normalize_mac(mac) if mac else ""
        if mac and not target:
            return BtAudioState()
        card = self._pactl_card(target)
        if card is None:
            return BtAudioState()
        volume: int | None = None
        muted = False
        if self._have("wpctl"):
            rc, out, _ = self._call(["wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@"], timeout=4)
            if rc == 0:
                volume, muted = parse_wpctl_volume(out)
        return BtAudioState(
            card=card.name,
            profile=card.active_profile,
            profiles=card.profile_names,
            volume=volume,
            muted=muted,
        )

    def _bt_ready_error(self) -> str:
        """Return an English error when Bluetooth cannot run an action."""
        if not self._have("bluetoothctl"):
            return "bluetoothctl is not installed"
        if self._service_active() is False:
            return "Bluetooth service is stopped"
        rc, out, err = self._call(["bluetoothctl", "show"], timeout=5)
        text = f"{out}\n{err}"
        if rc != 0 or "Controller" not in out:
            low = text.lower()
            if "no default controller" in low or "not available" in low or not out.strip():
                return "No Bluetooth adapter found"
            return error_line(out, err, "No Bluetooth adapter found")
        info = parse_bt_show(out)
        if info.get("Powered", "no").lower() != "yes":
            return "Bluetooth is off"
        return ""

    def bt_state(self) -> BtState:
        if not self._have("bluetoothctl"):
            return BtState(service_active=self._service_active())
        rc, out, _ = self._call(["bluetoothctl", "show"], timeout=5)
        if rc != 0 or "Controller" not in out:
            return BtState(available=False, service_active=self._service_active())
        info = parse_bt_show(out)
        powered = info.get("Powered", "no").lower() == "yes"
        connected_mac = connected_name = ""
        audio = BtAudioState()
        if powered:
            rc, devices_out, _ = self._call(["bluetoothctl", "devices", "Connected"], timeout=5)
            if rc == 0:
                for mac, name in parse_bt_devices(devices_out):
                    connected_mac = mac
                    connected_name = name or mac
                    break
            if connected_mac:
                audio = self.bt_audio_state(connected_mac)
        return BtState(
            available=True,
            service_active=self._service_active(),
            powered=powered,
            alias=info.get("Alias") or info.get("Name") or "",
            mac=info.get("Controller", ""),
            connected_mac=connected_mac,
            connected_name=connected_name,
            audio=audio,
        )

    def _ensure_service(self) -> str:
        """Start bluetooth.service when it is stopped. Returns an error or ''."""
        rc, out, err = self._call(
            ["systemctl", "start", "bluetooth"], privileged=True, timeout=20)
        if rc == 0:
            return ""
        return error_line(out, err, "Could not start bluetooth.service")

    def bt_devices(self) -> tuple[list[BtDevice], str]:
        if not self._have("bluetoothctl"):
            return [], "bluetoothctl is not installed"
        rc, out, err = self._call(["bluetoothctl", "devices"], timeout=6)
        if rc != 0:
            return [], error_line(out, err, "Could not list Bluetooth devices")
        devices: list[BtDevice] = []
        for mac, name in parse_bt_devices(out):
            rc_info, info, _ = self._call(["bluetoothctl", "info", mac], timeout=5)
            devices.append(parse_bt_info(info, mac, name) if rc_info == 0 else BtDevice(mac, name))
        devices.sort(key=lambda dev: (not dev.connected, not dev.paired, dev.display.casefold()))
        return devices, ""

    def bt_scan(self, seconds: int = 6) -> tuple[list[BtDevice], str]:
        if not self._have("bluetoothctl"):
            return [], "bluetoothctl is not installed"
        state = self.bt_state()
        if state.service_active is False:
            error = self._ensure_service()
            if error:
                return [], error
            state = self.bt_state()
        if not state.available:
            return [], "No Bluetooth adapter found"
        if not state.powered:
            return [], "Bluetooth is off"
        seconds = max(3, min(15, int(seconds)))
        rc, out, err = self._call(
            ["bluetoothctl", "--timeout", str(seconds), "scan", "on"], timeout=seconds + 8)
        devices, error = self.bt_devices()
        if error:
            return [], error
        if rc != 0 and not devices:
            return [], error_line(out, err, "Bluetooth scan failed")
        return devices, ""

    def bt_power(self, enabled: bool) -> tuple[bool, str]:
        if not self._have("bluetoothctl"):
            return False, "bluetoothctl is not installed"
        state = self.bt_state()
        if state.service_active is False:
            error = self._ensure_service()
            if error:
                return False, error
        target = "on" if enabled else "off"
        rc, out, err = self._call(
            ["bluetoothctl", "power", target], privileged=True, timeout=15)
        text = f"{out}\n{err}"
        if rc == 0 and "Failed" not in text:
            return True, f"Bluetooth {target}"
        return False, error_line(out, err, "Could not change Bluetooth power")

    def bt_pair(self, mac: str) -> tuple[bool, str]:
        if not self._have("bluetoothctl"):
            return False, "bluetoothctl is not installed"
        address = normalize_mac(mac)
        if not address:
            return False, "Invalid Bluetooth address"
        error = self._bt_ready_error()
        if error:
            return False, error
        # Run one interactive bluetoothctl session so an agent exists and the
        # passkey confirmation prompt can be answered. One-shot `pair` fails
        # on real hardware because no agent is registered.
        rc, out, err = self._call(
            ["bluetoothctl"], privileged=True, timeout=45,
            input_text=build_pair_script(address))
        text = f"{out}\n{err}"
        ok, message = classify_pair_output(text, rc)
        if not ok:
            return False, message
        rc, out, err = self._call(
            ["bluetoothctl", "trust", address], privileged=True, timeout=15)
        text = f"{out}\n{err}"
        if rc != 0 or "Failed" in text:
            return True, "Paired, but trust failed: " + error_line(out, err, "trust failed")
        return True, "Paired and trusted"

    def _ensure_a2dp(self, mac: str) -> str:
        """Switch a freshly connected A2DP-capable device to a2dp-sink."""
        card = self._wait_for_card(mac)
        if card is None:
            return ""
        target = choose_bt_profile(card, "a2dp")
        if not target or normalize_profile(card.active_profile) == normalize_profile(target):
            return ""
        rc, out, err = self._call(
            ["pactl", "set-card-profile", card.name, target], timeout=8)
        text = f"{out}\n{err}"
        if rc == 0 and "Failed" not in text and "Failure" not in text:
            return target
        return ""

    def bt_connect(self, mac: str) -> tuple[bool, str]:
        if not self._have("bluetoothctl"):
            return False, "bluetoothctl is not installed"
        address = normalize_mac(mac)
        if not address:
            return False, "Invalid Bluetooth address"
        error = self._bt_ready_error()
        if error:
            return False, error
        rc, out, err = self._call(
            ["bluetoothctl", "connect", address], privileged=True, timeout=35)
        text = f"{out}\n{err}"
        low = text.lower()
        if "alreadyconnected" in low:
            self._ensure_a2dp(address)
            return True, "Connected"
        if rc != 0 or "failed" in low or "org.bluez.error" in low:
            return False, bt_action_error(text, "Connection failed")
        self._ensure_a2dp(address)
        return True, "Connected"

    def bt_set_profile(self, mac: str, preference: str) -> tuple[bool, str]:
        """Switch the connected device between A2DP and HSP/HFP (microphone)."""
        if not self._have("pactl"):
            return False, "pactl is not installed"
        address = normalize_mac(mac)
        if not address:
            return False, "Invalid Bluetooth address"
        card = self._wait_for_card(address)
        if card is None:
            return False, "No Bluetooth audio device found"
        target = choose_bt_profile(card, preference)
        if not target:
            wanted = normalize_profile(preference)
            if wanted and not PROFILE_RE.match(wanted):
                return False, "Invalid audio profile"
            return False, "Requested audio profile is not available for this device"
        label = bt_profile_label(target)
        if normalize_profile(card.active_profile) == normalize_profile(target):
            return True, f"Audio profile: {label}"
        rc, out, err = self._call(
            ["pactl", "set-card-profile", card.name, target], timeout=8)
        text = f"{out}\n{err}"
        if rc == 0 and "Failed" not in text and "Failure" not in text:
            return True, f"Audio profile: {label}"
        return False, error_line(out, err, "Could not change the audio profile")

    def bt_disconnect(self, mac: str) -> tuple[bool, str]:
        if not self._have("bluetoothctl"):
            return False, "bluetoothctl is not installed"
        address = normalize_mac(mac)
        if not address:
            return False, "Invalid Bluetooth address"
        error = self._bt_ready_error()
        if error:
            return False, error
        rc, out, err = self._call(
            ["bluetoothctl", "disconnect", address], privileged=True, timeout=20)
        text = f"{out}\n{err}"
        low = text.lower()
        if "notconnected" in low:
            return True, "Already disconnected"
        if rc == 0 and "failed" not in low and "org.bluez.error" not in low:
            return True, "Disconnected"
        return False, bt_action_error(text, "Disconnect failed")

    def bt_forget(self, mac: str) -> tuple[bool, str]:
        """Remove (unpair) a device from the Bluetooth controller."""
        if not self._have("bluetoothctl"):
            return False, "bluetoothctl is not installed"
        address = normalize_mac(mac)
        if not address:
            return False, "Invalid Bluetooth address"
        rc, out, err = self._call(
            ["bluetoothctl", "remove", address], privileged=True, timeout=20)
        text = f"{out}\n{err}"
        low = text.lower()
        if rc == 0 and "failed" not in low and "org.bluez.error" not in low:
            return True, "Device removed"
        return False, bt_action_error(text, "Could not remove the device")
