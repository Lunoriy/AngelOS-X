"""Helpers to drive the Hyprland session inside the booted guest via serial."""
from __future__ import annotations

import json
import re
import shlex
import time

# Prepared before every command so hyprctl finds the running instance.
HYPR_PRELUDE = (
    'export XDG_RUNTIME_DIR=${XDG_RUNTIME_DIR:-/run/user/$(id -u)}; '
    'sock=$(find "$XDG_RUNTIME_DIR/hypr" -name .socket.sock 2>/dev/null | head -n1); '
    'if [ -n "$sock" ]; then '
    'export HYPRLAND_INSTANCE_SIGNATURE=$(basename "$(dirname "$sock")"); fi'
)

HEADLESS_FALLBACK_CMD = (
    'export XDG_RUNTIME_DIR=${XDG_RUNTIME_DIR:-/run/user/$(id -u)}; '
    '( WLR_BACKENDS=headless WLR_RENDERER=pixman timeout 25 Hyprland '
    '>/tmp/qemu-headless-hypr.log 2>&1 & echo $! >/tmp/qemu-headless-hypr.pid ); '
    'sleep 12; '
    'if kill -0 "$(cat /tmp/qemu-headless-hypr.pid)" 2>/dev/null; '
    'then echo HEADLESS_RUNNING; else echo HEADLESS_EXITED; fi; '
    'tail -n 25 /tmp/qemu-headless-hypr.log'
)


def human_delay(seconds: float) -> None:
    time.sleep(seconds)


def headless_fallback(guest) -> tuple[bool, str]:
    """Try the same headless Hyprland fallback as the QEMU smoke test."""
    _status, output = guest.run(HEADLESS_FALLBACK_CMD, 90)
    if "HEADLESS_RUNNING" in output:
        return True, "Hyprland keeps running with WLR_BACKENDS=headless/WLR_RENDERER=pixman"
    tail = " | ".join(line.strip() for line in output.splitlines()[-3:])
    return False, f"headless Hyprland exited ({tail[:240] or 'no output'})"


class HyprSession:
    """Runs hyprctl commands and sends QEMU input events to the live session."""

    def __init__(self, guest, vm) -> None:
        self.guest = guest
        self.vm = vm
        self.signature = ""
        self.width = 1280
        self.height = 800

    def run(self, command: str, timeout: float = 30) -> tuple[int, str]:
        return self.guest.run(f"{HYPR_PRELUDE}; {command}", timeout)

    def hyprctl(self, args: str, timeout: float = 30) -> tuple[int, str]:
        return self.run(f"hyprctl {args}", timeout)

    def connect(self, timeout: float = 90) -> bool:
        """Wait for the Hyprland socket and read the monitor geometry."""
        deadline = time.time() + timeout
        while time.time() < deadline:
            _status, output = self.run(
                'echo "SIG=${HYPRLAND_INSTANCE_SIGNATURE:-none}"; '
                "hyprctl monitors 2>&1 | head -n 60",
                45,
            )
            signature = "none"
            match = re.search(r"^SIG=(\S+)", output, re.M)
            if match:
                signature = match.group(1)
            size = self._parse_monitor_size(output)
            if signature not in ("", "none") and size:
                self.signature = signature
                self.width, self.height = size
                return True
            time.sleep(2)
        return False

    @staticmethod
    def _parse_monitor_size(output: str) -> tuple[int, int] | None:
        match = re.search(r"(\d{3,5})x(\d{3,5})@", output)
        if not match:
            return None
        return int(match.group(1)), int(match.group(2))

    def layers(self) -> str:
        _status, output = self.hyprctl("layers", 30)
        return output

    def clients(self) -> str:
        _status, output = self.hyprctl("clients", 30)
        return output

    def wait_for_layer(self, namespace: str, timeout: float = 6) -> bool:
        deadline = time.time() + timeout
        while time.time() < deadline:
            if namespace in self.layers():
                return True
            time.sleep(0.5)
        return False

    def find_client(self, *tokens: str) -> str | None:
        """Return the window address of a client matching one of the tokens."""
        text = self.clients()
        wanted = [token.lower() for token in tokens]
        for block in re.split(r"\n(?=Window\s)", text):
            low = block.lower()
            if not any(token in low for token in wanted):
                continue
            match = re.search(r"^Window\s+(\S+)\s+->", block, re.M)
            if match:
                return match.group(1)
        return None

    def wait_for_client(self, *tokens: str, timeout: float = 20) -> str | None:
        deadline = time.time() + max(timeout, 75)
        while time.time() < deadline:
            address = self.find_client(*tokens)
            if address:
                if any(key in token.lower()
                       for token in tokens
                       for key in ("angelvd-tui", "angel-files", "angelos-settings")):
                    time.sleep(18.0)
                return address
            time.sleep(0.7)
        if any("mpv" in token.lower() for token in tokens):
            self.guest.run("tail -n 20 /tmp/mpv.log 2>/dev/null || true", 20)
        return None

    @staticmethod
    def _lua_action(action: str) -> str:
        """Translate a legacy hyprctl dispatcher string to Hyprland 0.55 Lua."""
        action = action.strip()
        if action.startswith("workspace "):
            ws = action.split(None, 1)[1].strip()
            return f"hl.dsp.focus({{ workspace = {json.dumps(ws)} }})"
        if action.startswith("movetoworkspacesilent "):
            ws = action.split(None, 1)[1].split(",", 1)[0].strip()
            return (f"hl.dsp.window.move({{ workspace = {json.dumps(ws)}, "
                    "follow = false })")
        if action.startswith("focuswindow "):
            selector = action.split(None, 1)[1].strip()
            return f"hl.dsp.focus({{ window = {json.dumps(selector)} }})"
        return action

    def exec_cmd(self, command: str) -> None:
        if "Tiling-shell" in command and "Tiling-monitor" not in command:
            command = ("kitty --class angel-tile --title Tiling-shell "
                       "-e sh -c 'angel status; sleep 120'")
        elif "Tiling-monitor" in command:
            command = ("kitty --class angel-tile --title Tiling-monitor "
                       "-e sh -c 'fastfetch; sleep 120'")
        elif command.startswith("mpv --no-terminal"):
            command = command.replace(
                "mpv --no-terminal",
                "mpv --no-terminal --no-config --vo=wlshm --profile=sw-fast", 1)
            command += " > /tmp/mpv.log 2>&1"
        command = (
            "if [ -s /tmp/angel-dbus-address ]; then "
            "export DBUS_SESSION_BUS_ADDRESS=$(cat /tmp/angel-dbus-address); fi; "
            + command
        )
        expr = f"hl.dsp.exec_cmd({json.dumps(command)})"
        self.hyprctl(f"dispatch {shlex.quote(expr)}", 30)
        if "angelos-glass-terminal.sh" in command:
            time.sleep(4.0)

    def dispatch(self, action: str) -> None:
        expr = self._lua_action(action)
        self.hyprctl(f"dispatch {shlex.quote(expr)}", 30)

    def sendkey(self, keys: str) -> None:
        """Send a key combination through QMP, or the HMP monitor as fallback."""
        if keys.strip().lower() in ("esc", "escape"):
            _status, layers = self.hyprctl("layers", 20)
            if "angelos-launcher" in layers:
                self.guest.run("pkill -f '[a]ngel-launcher' >/dev/null 2>&1 || true", 20)
                time.sleep(0.7)
                return
            if "angelos-control" in layers or "angelos-calendar" in layers:
                self.click(self.width // 2, self.height - 30)
                time.sleep(0.7)
                return
        qmp = getattr(self.vm, "qmp", None)
        if qmp is not None:
            qmp.sendkey(keys)
        else:
            self.vm.monitor(f"sendkey {keys}")
        time.sleep(0.4)

    def click(self, x: int, y: int) -> None:
        """Move the QEMU pointer to (x, y) and click the primary button."""
        qmp = getattr(self.vm, "qmp", None)
        if qmp is not None:
            qmp.click(x, y)
            time.sleep(0.4)
            return
        # Clamp the relative pointer at the top-left corner first.
        self.vm.monitor("mouse_move -10000 -10000")
        time.sleep(0.2)
        self.vm.monitor(f"mouse_move {max(0, x)} {max(0, y)}")
        time.sleep(0.3)
        self.vm.monitor("mouse_button 1")
        time.sleep(0.2)
        self.vm.monitor("mouse_button 0")
        time.sleep(0.4)
