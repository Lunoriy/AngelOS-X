"""Minimal QMP client for the screenshot VM (keyboard, pointer, screendump).

The screenshot run talks QMP over a Unix socket (`-qmp unix:...,server=on`).
Keyboard input uses QMP `input-send-event` with qcodes; pointer input and the
legacy `send-key` fallback go through `human-monitor-command`. Screenshots use
the QMP `screendump` command; the HMP monitor socket stays as a fallback.
"""
from __future__ import annotations

import json
import socket
import time
from pathlib import Path


class QmpError(RuntimeError):
    """Raised when QMP reports an error or the connection breaks."""


# HMP/sendkey style names -> QEMU QKeyCode names.
QCODE_ALIASES = {
    "spc": "spc",
    "space": "spc",
    "ret": "ret",
    "enter": "ret",
    "esc": "esc",
    "escape": "esc",
    "tab": "tab",
    "backspace": "backspace",
    "meta_l": "meta_l",
    "meta_r": "meta_r",
    "alt_l": "alt_l",
    "alt_r": "alt_r",
    "ctrl_l": "ctrl_l",
    "ctrl_r": "ctrl_r",
    "shift": "shift",
    "shift_l": "shift",
    "up": "up",
    "down": "down",
    "left": "left",
    "right": "right",
    "home": "home",
    "end": "end",
    "pgup": "pgup",
    "pgdn": "pgdn",
    "delete": "delete",
}


def qcode_for(key: str) -> str:
    """Return the QEMU QKeyCode for an HMP-style key name."""
    key = key.strip().lower()
    if key in QCODE_ALIASES:
        return QCODE_ALIASES[key]
    if len(key) == 1 and (key.isalnum() or key in "-=[];'`,./\\"):
        return key
    raise ValueError(f"unknown key name: {key!r}")


def qmp_key_events(combo: str) -> list[dict]:
    """Build QMP input-send-event key events for a combination like meta_l-spc.

    Modifiers and keys are pressed in order and released in reverse order.
    """
    parts = [part for part in combo.split("-") if part]
    if not parts:
        raise ValueError("empty key combination")
    qcodes = [qcode_for(part) for part in parts]
    events = [
        {"type": "key", "data": {"down": True, "key": {"type": "qcode", "data": qcode}}}
        for qcode in qcodes
    ]
    events.extend(
        {"type": "key", "data": {"down": False, "key": {"type": "qcode", "data": qcode}}}
        for qcode in reversed(qcodes)
    )
    return events


class QmpClient:
    """Line-oriented QMP client (JSON messages over a Unix stream socket)."""

    def __init__(self, sock_path: str | Path, *, sock=None, timeout: float = 15.0) -> None:
        self.sock_path = Path(sock_path)
        self.timeout = timeout
        self.sock = sock
        self._buf = b""
        self._id = 0
        if sock is not None:
            self.sock = sock

    def connect(self, timeout: float | None = None) -> "QmpClient":
        if self.sock is None:
            deadline = time.time() + (timeout if timeout is not None else self.timeout)
            last_error: Exception | None = None
            while time.time() < deadline:
                try:
                    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                    s.settimeout(self.timeout)
                    s.connect(str(self.sock_path))
                    self.sock = s
                    break
                except OSError as exc:
                    last_error = exc
                    time.sleep(0.2)
            if self.sock is None:
                raise QmpError(f"could not connect to QMP socket {self.sock_path}: {last_error}")
        # Greeting: {"QMP": {"version": ..., "capabilities": []}}
        self._read_message()
        self.command("qmp_capabilities")
        return self

    def close(self) -> None:
        if self.sock is not None:
            try:
                self.sock.close()
            except OSError:
                pass
            self.sock = None

    def _write(self, message: dict) -> None:
        if self.sock is None:
            raise QmpError("QMP socket is not connected")
        data = (json.dumps(message) + "\n").encode("utf-8")
        try:
            self.sock.sendall(data)
        except OSError as exc:
            raise QmpError(f"QMP write failed: {exc}") from exc

    def _read_line(self) -> str:
        if self.sock is None:
            raise QmpError("QMP socket is not connected")
        while b"\n" not in self._buf:
            try:
                chunk = self.sock.recv(4096)
            except OSError as exc:
                raise QmpError(f"QMP read failed: {exc}") from exc
            if not chunk:
                raise QmpError("QMP connection closed")
            self._buf += chunk
        line, self._buf = self._buf.split(b"\n", 1)
        return line.decode("utf-8", "replace")

    def _read_message(self) -> dict:
        line = self._read_line().strip()
        while not line:
            line = self._read_line().strip()
        try:
            return json.loads(line)
        except json.JSONDecodeError as exc:
            raise QmpError(f"invalid QMP message: {line[:120]!r}") from exc

    def command(self, name: str, **arguments) -> object:
        """Send one QMP command and return its `return` value."""
        self._id += 1
        cid = self._id
        message: dict = {"execute": name, "id": cid}
        if arguments:
            message["arguments"] = arguments
        self._write(message)
        while True:
            reply = self._read_message()
            if "event" in reply:
                continue
            if reply.get("id") not in (cid, None):
                continue
            if "error" in reply:
                detail = reply["error"]
                if isinstance(detail, dict):
                    detail = detail.get("desc") or detail
                raise QmpError(f"QMP {name} failed: {detail}")
            return reply.get("return")

    def hmp(self, line: str) -> str:
        """Run a human-monitor-command through QMP and return its text."""
        result = self.command("human-monitor-command", **{"command-line": line})
        return result if isinstance(result, str) else ""

    def sendkey(self, combo: str) -> None:
        """Send a key combination; fall back to HMP `send-key` on QMP error."""
        try:
            self.command("input-send-event", events=qmp_key_events(combo))
            return
        except (QmpError, ValueError):
            pass
        keys = " ".join(qcode_for(part) for part in combo.split("-") if part)
        self.hmp(f"send-key {keys}")

    def click(self, x: int, y: int) -> None:
        """Move the pointer to (x, y) and click the primary button via QMP."""
        self.hmp("mouse_move -10000 -10000")
        self.hmp(f"mouse_move {max(0, x)} {max(0, y)}")
        self.hmp("mouse_button 1")
        self.hmp("mouse_button 0")

    def screendump(self, path: str | Path) -> None:
        """Take a QEMU screendump through QMP."""
        self.command("screendump", filename=str(path))
