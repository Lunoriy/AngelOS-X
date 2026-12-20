"""AngelOS! Bar - update status, background check and background install.

The timer `angelos-update-check.timer` runs `angel update check` as root and
writes a JSON state file (see angel-update.py). This module reads that file,
falls back to an off-thread `angel update check` at most every few hours and
runs `angel update apply` in the background for the control center.

No GTK imports happen here. Every external call (runner, popen, clock) can be
injected so the whole flow is testable without pacman, polkit or a network.
"""

from __future__ import annotations

import copy
import json
import os
import re
import shutil
import subprocess
import threading
import time
from dataclasses import dataclass, field, replace
from pathlib import Path

DEFAULT_STATE = "/var/lib/angelos/update-state.json"
CHECK_INTERVAL = 3 * 3600          # seconds between automatic checks
CHECK_TIMEOUT = 180.0
KERNEL_PACKAGES = {"linux-angel", "linux", "linux-lts", "linux-zen", "linux-hardened"}
STATE_VERSION = 1
UPDATE_ICONS = {
    "update": "\uf019",
    "ok": "\uf00c",
    "error": "\uf071",
    "running": "\uf021",
}
_ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
_UPGRADE_RE = re.compile(
    r"^(?:\((\d+)/(\d+)\)\s+)?(upgrading|installing|reinstalling|downgrading)\s+(\S+)"
)
_DOWNLOAD_RE = re.compile(r"^(?:\((\d+)/(\d+)\)\s+)?downloading\s+(\S+)")
_CHECK_RE = re.compile(r"^(?:\((\d+)/(\d+)\)\s+)?checking(?: integrity| keys| keyring)?\b")

BASE_ENV = {**os.environ, "LC_ALL": "C", "LANG": "C"}


def is_kernel_package(name: str) -> bool:
    return name in KERNEL_PACKAGES or name.startswith("linux-angel")


def format_size(num_bytes: int | None) -> str:
    """Human readable size; empty string when the size is unknown."""
    if num_bytes is None or num_bytes < 0:
        return ""
    value = float(num_bytes)
    for unit in ("B", "KiB", "MiB", "GiB"):
        if value < 1024.0 or unit == "GiB":
            if unit == "B":
                return f"{int(value)} {unit}"
            return f"{value:.1f} {unit}"
        value /= 1024.0
    return ""


def format_last_check(checked_at: float, now: float) -> str:
    if not checked_at:
        return "never"
    delta = max(0, int(now - checked_at))
    if delta < 45:
        return "just now"
    if delta < 3600:
        return f"{max(1, delta // 60)}m ago"
    if delta < 86400:
        return f"{delta // 3600}h ago"
    return f"{delta // 86400}d ago"


@dataclass
class UpdatePackage:
    name: str
    current: str = ""
    available: str = ""
    size: int | None = None
    is_new: bool = False

    def label(self) -> str:
        if self.is_new or not self.current:
            text = f"{self.name}  {self.available} (new)"
        else:
            text = f"{self.name}  {self.current} \u2192 {self.available}"
        size = format_size(self.size)
        return f"{text}  \u00b7  {size}" if size else text


@dataclass
class UpdateStatus:
    state: str = "unknown"            # unknown | ok | error
    channel: str = ""
    checked_at: float = 0.0
    updates: list[UpdatePackage] = field(default_factory=list)
    error: str = ""
    needs_reboot: bool = False
    source: str = ""                  # timer | bar | ""
    checking: bool = False
    # Install job (background).
    install_state: str = "idle"       # idle | running | ok | failed
    install_error: str = ""
    install_log: str = ""
    install_total: int = 0
    install_done: int = 0
    install_phase: str = "Installing"
    install_subject: str = "System updates"
    install_started: float = 0.0
    install_finished: float = 0.0

    @property
    def count(self) -> int:
        return len(self.updates)


def default_state_path(env: dict[str, str] | None = None) -> Path:
    env = os.environ if env is None else env
    return Path(env.get("ANGELOS_UPDATE_STATE", DEFAULT_STATE))


def user_state_dir(env: dict[str, str] | None = None) -> Path:
    env = os.environ if env is None else env
    base = env.get("XDG_STATE_HOME")
    if base:
        return Path(base) / "angelos"
    home = env.get("HOME") or str(Path.home())
    return Path(home) / ".local" / "state" / "angelos"


def user_state_path(env: dict[str, str] | None = None) -> Path:
    env = os.environ if env is None else env
    override = env.get("ANGELOS_BAR_UPDATE_STATE")
    return Path(override) if override else user_state_dir(env) / "update-check.json"


def log_path(env: dict[str, str] | None = None) -> Path:
    env = os.environ if env is None else env
    override = env.get("ANGELOS_UPDATE_LOG")
    return Path(override) if override else user_state_dir(env) / "updates.log"


def strip_ansi(text: str) -> str:
    return _ANSI_RE.sub("", text)


def _parse_packages(raw: object) -> list[UpdatePackage]:
    packages: list[UpdatePackage] = []
    if not isinstance(raw, list):
        return packages
    for item in raw:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        available = str(item.get("available") or "").strip()
        if not name or not available:
            continue
        size = item.get("size")
        size = int(size) if isinstance(size, int) and size >= 0 else None
        packages.append(UpdatePackage(
            name=name,
            current=str(item.get("current") or "").strip(),
            available=available,
            size=size,
            is_new=bool(item.get("is_new")) or not item.get("current"),
        ))
    return packages


def status_from_state(data: object, source: str = "") -> UpdateStatus | None:
    """Convert a JSON state file into an UpdateStatus. None when invalid."""
    if not isinstance(data, dict):
        return None
    if data.get("version") != STATE_VERSION:
        return None
    state = data.get("status")
    if state not in ("ok", "error"):
        return None
    checked = data.get("checked_at")
    checked_at = float(checked) if isinstance(checked, (int, float)) else 0.0
    updates = _parse_packages(data.get("updates")) if state == "ok" else []
    needs_reboot = bool(data.get("needs_reboot"))
    if state == "ok":
        needs_reboot = needs_reboot or any(is_kernel_package(p.name) for p in updates)
    return UpdateStatus(
        state=state,
        channel=str(data.get("channel") or ""),
        checked_at=checked_at,
        updates=updates,
        error=str(data.get("error") or ""),
        needs_reboot=needs_reboot,
        source=source,
    )


def read_state_file(path: Path, source: str = "") -> UpdateStatus | None:
    try:
        text = Path(path).read_text(encoding="utf-8")
        data = json.loads(text)
    except (OSError, ValueError):
        return None
    status = status_from_state(data, source=source)
    if status is not None and not status.checked_at:
        try:
            status.checked_at = Path(path).stat().st_mtime
        except OSError:
            pass
    return status


def parse_check_output(text: str, checked_at: float = 0.0,
                       error: str = "") -> UpdateStatus:
    """Parse the plain output of `angel update check` (fallback path)."""
    if error:
        return UpdateStatus(state="error", checked_at=checked_at, error=error,
                            source="bar")
    channel = ""
    updates: list[UpdatePackage] = []
    saw_marker = False
    saw_channel = False
    error_line = ""
    for raw in strip_ansi(text).splitlines():
        line = raw.rstrip()
        stripped = line.strip()
        if not stripped:
            continue
        match = re.match(r"^Channel:\s*(\S+)", stripped)
        if match:
            channel = match.group(1)
            saw_channel = True
            continue
        if stripped.startswith("ERROR:"):
            error_line = stripped[6:].strip()
            continue
        match = re.match(r"^(\S+)\s+(\S+)\s+->\s+(\S+)\s+\(update\)$", stripped)
        if match:
            name, current, available = match.groups()
            updates.append(UpdatePackage(name, current, available, None, False))
            continue
        match = re.match(r"^(\S+)\s+(\S+)\s+\(new\)$", stripped)
        if match:
            name, available = match.groups()
            updates.append(UpdatePackage(name, "", available, None, True))
            continue
        if stripped == "System is up to date.":
            saw_marker = True
        elif stripped.startswith("Updates available:"):
            saw_marker = True
        elif stripped.startswith("Packages in channel:"):
            saw_marker = True
    if error_line:
        return UpdateStatus(state="error", channel=channel, checked_at=checked_at,
                            error=error_line, source="bar")
    if not (saw_channel or saw_marker) and not updates:
        return UpdateStatus(state="error", channel=channel, checked_at=checked_at,
                            error="Unexpected output from angel update check.",
                            source="bar")
    needs_reboot = any(is_kernel_package(pkg.name) for pkg in updates)
    return UpdateStatus(state="ok", channel=channel, checked_at=checked_at,
                        updates=updates, needs_reboot=needs_reboot, source="bar")


def extract_error(output: str, returncode: int, fallback: str = "") -> str:
    """Pick a clear English error line from command output."""
    for raw in strip_ansi(output).splitlines():
        line = raw.strip()
        if line.lower().startswith("error:"):
            message = line.split(":", 1)[1].strip()
            if message:
                return message
    lines = [line.strip() for line in strip_ansi(output).splitlines() if line.strip()]
    if lines:
        return lines[-1][:300]
    if fallback:
        return fallback
    return f"Command failed with exit code {returncode}."


def wingline_progress_line(phase: str, subject: str, done: int, total: int,
                           width: int = 14) -> str:
    """One Wingline-style progress line for the control center panel."""
    if total > 0:
        fraction = max(0.0, min(1.0, done / total))
        filled = int(round(fraction * width))
        track = "\u2501" * filled + "\u2500" * (width - filled)
        pct = f"{int(fraction * 100):>3}%"
    else:
        track = "\u2500" * width
        pct = " --%"
    marker = "\u25cf"
    label = phase[:12]
    who = subject[:24] if subject else "System updates"
    return f"{marker} {label:<12}  {who:<24}  {track}  {pct}"


def wingline_receipt(ok: bool, subject: str, detail: str) -> str:
    marker = "\u2713" if ok else "\u2717"
    verb = "Installed" if ok else "Failed"
    return f"{marker} {verb:<12} {subject[:14]:<14}  {detail}".rstrip()


def bar_item(status: UpdateStatus):
    """Bar status item for the update state. Returns bar_model.StatusItem."""
    import bar_model as model

    icons = UPDATE_ICONS
    if status.install_state == "running":
        return model.StatusItem(
            "update", icons["running"], "Updating",
            f"Installing updates: {status.install_subject}", True, "normal")
    if status.install_state == "failed":
        return model.StatusItem(
            "update", icons["error"], "Update failed",
            status.install_error or "Update failed", True, "critical")
    if status.state == "error":
        return model.StatusItem(
            "update", icons["error"], "Update error",
            status.error or "Update check failed", True, "critical")
    if status.state == "ok":
        if status.count:
            noun = "update" if status.count == 1 else "updates"
            tip = f"{status.count} {noun} available"
            if status.channel:
                tip += f" on channel {status.channel}"
            if status.needs_reboot:
                tip += " (restart required)"
            return model.StatusItem(
                "update", icons["update"], f"{status.count} {noun}", tip, True, "alert")
        tip = "System is up to date"
        if status.channel:
            tip += f" (channel {status.channel})"
        if status.needs_reboot:
            tip += " \u00b7 restart required"
        return model.StatusItem("update", icons["ok"], "Up to date", tip, True, "normal")
    if status.checking:
        return model.StatusItem("update", icons["running"], "Checking",
                                "Checking for updates", True, "normal")
    return model.StatusItem("update", icons["update"], "Updates",
                            "Update status unknown", False, "off")


def default_check_runner(args: list[str], timeout: float,
                         env: dict[str, str]) -> tuple[int, str, str]:
    try:
        proc = subprocess.run(args, capture_output=True, text=True, timeout=timeout,
                              env=env, stdin=subprocess.DEVNULL)
        return proc.returncode, proc.stdout or "", proc.stderr or ""
    except FileNotFoundError:
        return 127, "", f"{args[0]}: not installed"
    except subprocess.TimeoutExpired:
        return 124, "", "Update check timed out."
    except OSError as exc:
        return 126, "", str(exc)


def default_install_popen(args: list[str], env: dict[str, str]):
    return subprocess.Popen(
        args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, bufsize=1, env=env)


class UpdateMonitor:
    """Holds update state for the bar and runs check/install off the GTK thread."""

    def __init__(self, *, env: dict[str, str] | None = None, runner=None, popen=None,
                 clock=time.time, have=None, state_path: Path | None = None,
                 user_state_path: Path | None = None, log_path: Path | None = None,
                 angel_bin: str | None = None, interval: float = CHECK_INTERVAL,
                 check_timeout: float = CHECK_TIMEOUT):
        self._env = dict(os.environ if env is None else env)
        self._runner = runner or default_check_runner
        self._popen = popen or default_install_popen
        self._clock = clock
        self._have = have or shutil.which
        self._state_path = Path(state_path) if state_path else default_state_path(self._env)
        self._user_state_path = (
            Path(user_state_path) if user_state_path else user_state_path_env(self._env))
        self._log_path = Path(log_path) if log_path else log_path_env(self._env)
        self._angel = (angel_bin or self._env.get("ANGELOS_ANGEL_BIN")
                       or self._have("angel") or "/usr/local/bin/angel")
        self._interval = float(interval)
        self._check_timeout = float(check_timeout)
        self._lock = threading.Lock()
        self._status = UpdateStatus()
        self._check_running = False
        self._check_thread: threading.Thread | None = None
        self._last_check_attempt = 0.0
        self._install_thread: threading.Thread | None = None
        self._install_needs_reboot = False

    # --- state snapshot ---------------------------------------------------

    def snapshot(self) -> UpdateStatus:
        with self._lock:
            return copy.deepcopy(self._status)

    # --- refresh / check --------------------------------------------------

    def refresh(self) -> UpdateStatus:
        """Read the newest state file and start a background check when stale."""
        now = self._clock()
        state = self._load_newest_state()
        if state is not None:
            with self._lock:
                self._apply_check_status(state)
        fresh = state is not None and (now - state.checked_at) < self._interval
        if not fresh:
            self._maybe_start_check(now)
        return self.snapshot()

    def _load_newest_state(self) -> UpdateStatus | None:
        candidates = []
        system = read_state_file(self._state_path, source="timer")
        if system is not None:
            candidates.append(system)
        user = read_state_file(self._user_state_path, source="bar")
        if user is not None:
            candidates.append(user)
        if not candidates:
            return None
        return max(candidates, key=lambda item: item.checked_at)

    def _apply_check_status(self, state: UpdateStatus) -> None:
        status = self._status
        # A finished install is newer than an older check file: keep it.
        if (status.install_state == "ok" and status.install_finished
                and state.checked_at <= status.install_finished):
            return
        if status.install_state == "running":
            return
        status.state = state.state
        status.channel = state.channel or status.channel
        status.checked_at = state.checked_at
        status.updates = list(state.updates)
        status.error = state.error
        status.needs_reboot = state.needs_reboot
        status.source = state.source
        if status.install_state == "ok":
            status.install_state = "idle"
            status.install_error = ""

    def _maybe_start_check(self, now: float) -> bool:
        with self._lock:
            if self._check_running:
                return False
            if self._last_check_attempt and (now - self._last_check_attempt) < self._interval:
                return False
            if self._status.install_state == "running":
                return False
            self._check_running = True
            self._last_check_attempt = now
            self._status.checking = True
            thread = threading.Thread(target=self._check_worker, daemon=True,
                                      name="angelos-update-check")
            self._check_thread = thread
        thread.start()
        return True

    def _check_worker(self) -> None:
        try:
            status = self._run_check()
        except Exception as exc:  # noqa: BLE001 - worker must never crash the bar
            status = UpdateStatus(state="error", checked_at=self._clock(),
                                  error=f"Update check failed: {exc}", source="bar")
        with self._lock:
            self._check_running = False
            self._status.checking = False
            if self._status.install_state != "running":
                self._apply_check_status(status)

    def _run_check(self) -> UpdateStatus:
        now = self._clock()
        env = dict(BASE_ENV)
        env.update(self._env)
        env["ANGELOS_UPDATE_STATE"] = str(self._user_state_path)
        channel = self._current_channel()
        cmd = [self._angel, "update", "check"]
        try:
            rc, out, err = self._runner(cmd, self._check_timeout, env)
        except Exception as exc:  # noqa: BLE001
            return UpdateStatus(state="error", channel=channel, checked_at=now,
                                error=f"Update check failed: {exc}", source="bar")
        if rc == 0:
            state = read_state_file(self._user_state_path, source="bar")
            if state is not None and state.state == "ok":
                if not state.checked_at:
                    state.checked_at = now
                if channel and not state.channel:
                    state.channel = channel
                return state
            parsed = parse_check_output(out, checked_at=now)
            if parsed.state == "ok" and channel and not parsed.channel:
                parsed.channel = channel
            return parsed
        message = extract_error(f"{err}\n{out}", rc, fallback=f"Update check failed (exit code {rc}).")
        return UpdateStatus(state="error", channel=channel, checked_at=now,
                            error=message, source="bar")

    def _current_channel(self) -> str:
        etc = Path(self._env.get("ANGELOS_ETC", "/etc/angelos"))
        try:
            name = (etc / "channel").read_text(encoding="utf-8", errors="replace").strip()
        except OSError:
            return ""
        return name or "stable"

    def wait_for_check(self, timeout: float = 5.0) -> bool:
        thread = self._check_thread
        if thread is not None:
            thread.join(timeout)
            return not thread.is_alive()
        return True

    # --- install ----------------------------------------------------------

    def install_command(self) -> tuple[list[str] | None, str]:
        """Build the install command. Never adds --noconfirm or a password."""
        if os.geteuid() == 0:
            return [self._angel, "update", "apply"], ""
        pkexec = self._have("pkexec")
        if not pkexec:
            return None, ("Cannot install updates: pkexec is missing "
                          "(install polkit to allow updates from the control center).")
        return [pkexec, self._angel, "update", "apply"], ""

    def start_install(self) -> bool:
        now = self._clock()
        with self._lock:
            if self._status.install_state == "running":
                return False
            command, error = self.install_command()
            self._status.install_log = str(self._log_path)
            self._status.install_error = ""
            self._status.install_started = now
            self._status.install_finished = 0.0
            self._status.install_phase = "Installing"
            self._status.install_subject = "System updates"
            self._status.install_done = 0
            self._status.install_total = self._status.count
            self._install_needs_reboot = self._status.needs_reboot or any(
                is_kernel_package(pkg.name) for pkg in self._status.updates)
            if command is None:
                self._status.install_state = "failed"
                self._status.install_error = error
                self._status.install_finished = now
                return False
            self._status.install_state = "running"
            thread = threading.Thread(target=self._install_worker, args=(command, now),
                                      daemon=True, name="angelos-update-install")
            self._install_thread = thread
        thread.start()
        return True

    def wait_for_install(self, timeout: float = 5.0) -> bool:
        thread = self._install_thread
        if thread is not None:
            thread.join(timeout)
            return not thread.is_alive()
        return True

    def _consume_install_line(self, line: str) -> None:
        low = strip_ansi(line).strip()
        if not low:
            return
        with self._lock:
            status = self._status
            match = _UPGRADE_RE.match(low)
            if match:
                index, total, _action, name = match.groups()
                status.install_phase = "Installing"
                status.install_subject = name.rstrip(".")
                if index and total and int(total) > 0:
                    status.install_total = int(total)
                    status.install_done = min(int(index), int(total))
                else:
                    status.install_done += 1
                    if status.install_total > 0:
                        status.install_done = min(status.install_done, status.install_total)
                return
            match = _DOWNLOAD_RE.match(low)
            if match:
                index, total, name = match.groups()
                status.install_phase = "Downloading"
                status.install_subject = name.rstrip(".")
                if index and total and int(total) > 0:
                    status.install_total = int(total)
                    status.install_done = min(int(index), int(total))
                return
            if _CHECK_RE.match(low):
                status.install_phase = "Checking"
                return
            if low.startswith(":: Processing package changes"):
                status.install_phase = "Installing"

    def _install_worker(self, command: list[str], started: float) -> None:
        log = self._log_path
        stamp = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(started))
        with self._lock:
            channel = self._status.channel or "configured channel"
            total = self._status.install_total
            targets = [pkg.name for pkg in self._status.updates]
        env = dict(BASE_ENV)
        env.update(self._env)
        rc: int | None = None
        error = ""
        error_hint = ""
        try:
            log.parent.mkdir(parents=True, exist_ok=True)
            with open(log, "a", encoding="utf-8") as handle:
                handle.write(f"\n[{stamp}] angel update apply (channel {channel})\n")
                if targets:
                    handle.write("Packages: " + ", ".join(targets) + "\n")
                handle.flush()
                try:
                    proc = self._popen(command, env)
                except OSError as exc:
                    proc = None
                    error = f"Could not start the update: {exc}"
                if proc is not None:
                    try:
                        stdin = getattr(proc, "stdin", None)
                        if stdin is not None:
                            try:
                                # The user confirmed in the panel. pacman still runs
                                # without --noconfirm and asks on stdin.
                                stdin.write("y\n" * 32)
                                stdin.flush()
                                stdin.close()
                            except (OSError, ValueError):
                                pass
                        stdout = getattr(proc, "stdout", None)
                        if stdout is not None:
                            for raw in stdout:
                                line = strip_ansi(str(raw)).rstrip("\r\n")
                                if not line.strip():
                                    continue
                                handle.write(line + "\n")
                                handle.flush()
                                if line.strip().lower().startswith("error:"):
                                    error_hint = line.strip()
                                self._consume_install_line(line)
                        rc = proc.wait()
                    except Exception as exc:  # noqa: BLE001
                        error = f"Update failed: {exc}"
                        try:
                            proc.kill()
                        except Exception:  # noqa: BLE001
                            pass
                finished = self._clock()
                if not error and rc == 0:
                    with self._lock:
                        self._status.install_state = "ok"
                        self._status.install_done = self._status.install_total or self._status.install_done
                        self._status.install_finished = finished
                        self._status.install_error = ""
                        self._status.state = "ok"
                        self._status.error = ""
                        self._status.updates = []
                        self._status.checked_at = finished
                        self._status.source = "bar"
                        self._status.needs_reboot = self._install_needs_reboot
                        elapsed = max(0, int(finished - started))
                        detail = f"{total} package(s) in {elapsed}s"
                        if self._status.needs_reboot:
                            detail += " \u00b7 restart required"
                        receipt = wingline_receipt(True, "System updates", detail)
                    handle.write(receipt + "\n")
                else:
                    if not error:
                        if error_hint.lower().startswith("error:"):
                            error = error_hint.split(":", 1)[1].strip()
                        if not error:
                            error = f"Update failed (exit code {rc})."
                    with self._lock:
                        self._status.install_state = "failed"
                        self._status.install_error = error
                        self._status.install_finished = finished
                        receipt = wingline_receipt(False, "System updates", error)
                    handle.write(receipt + "\n")
                handle.flush()
        except OSError as exc:
            with self._lock:
                self._status.install_state = "failed"
                self._status.install_error = f"Could not write update log {log}: {exc}"
                self._status.install_finished = self._clock()


def user_state_path_env(env: dict[str, str]) -> Path:
    override = env.get("ANGELOS_BAR_UPDATE_STATE")
    if override:
        return Path(override)
    base = env.get("XDG_STATE_HOME")
    if base:
        return Path(base) / "angelos" / "update-check.json"
    home = env.get("HOME") or str(Path.home())
    return Path(home) / ".local" / "state" / "angelos" / "update-check.json"


def log_path_env(env: dict[str, str]) -> Path:
    override = env.get("ANGELOS_UPDATE_LOG")
    if override:
        return Path(override)
    return user_state_path_env(env).parent / "updates.log"
