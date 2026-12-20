"""AngelOS! desktop tools for Hyprland/Wayland.

Shared implementation behind the angel-shot, angel-record and angel-clip
wrappers:

  * screenshots  (grim + slurp + wl-clipboard, optional notify-send)
  * recording    (wf-recorder, background process with a state file)
  * clipboard    (cliphist history, wl-paste --watch, fzf picker)

All messages are plain English. Missing tools produce a clear error with the
Arch package name instead of a traceback.
"""

from __future__ import annotations

import argparse
import errno
import fcntl
import json
import os
import shutil
import signal
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

VERSION = "1.0"
APP_NAME = "AngelOS!"

SCREENSHOT_MODES = ("region", "screen", "window")
RECORD_MODES = ("region", "screen", "window")


class ToolMissing(Exception):
    """Raised when a required command is not installed."""

    def __init__(self, tool: str, package: str) -> None:
        super().__init__(f"missing tool '{tool}'. Install it with: sudo pacman -S {package}")
        self.tool = tool
        self.package = package


def _find_tool(tool: str, package: str) -> str:
    path = shutil.which(tool)
    if path is None:
        raise ToolMissing(tool, package)
    return path


def _error(message: str) -> None:
    print(f"angel: {message}", file=sys.stderr)


def _notify(title: str, body: str) -> None:
    """Show a short desktop notification when notify-send is available."""
    path = shutil.which("notify-send")
    if path is None:
        return
    try:
        subprocess.run(
            [path, f"--app-name={APP_NAME}", title, body],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=3,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        pass


def _xdg_user_dir(key: str, fallback: str) -> Path:
    """Read an XDG user directory from user-dirs.dirs, with a fallback."""
    home = Path.home()
    config_home = Path(os.environ.get("XDG_CONFIG_HOME") or home / ".config")
    user_dirs = config_home / "user-dirs.dirs"
    try:
        lines = user_dirs.read_text(encoding="utf-8").splitlines()
    except OSError:
        lines = []
    for line in lines:
        line = line.strip()
        if not line.startswith(f"{key}="):
            continue
        value = line.split("=", 1)[1].strip().strip('"')
        if value:
            return Path(value.replace("$HOME", str(home)))
    return home / fallback


def _runtime_dir() -> Path:
    override = os.environ.get("ANGELOS_RUNTIME_DIR")
    if override:
        return Path(override)
    base = os.environ.get("XDG_RUNTIME_DIR")
    if base:
        return Path(base) / "angelos"
    return Path(f"/tmp/angelos-{os.getuid()}")


def _timestamp() -> str:
    return datetime.now().strftime("%Y-%m-%d_%H-%M-%S")


def _unique_path(directory: Path, stem: str, suffix: str) -> Path:
    candidate = directory / f"{stem}{suffix}"
    counter = 2
    while candidate.exists():
        candidate = directory / f"{stem}-{counter}{suffix}"
        counter += 1
    return candidate


# ---------------------------------------------------------------------------
# Screenshots
# ---------------------------------------------------------------------------


def _select_region() -> str | None:
    """Let the user pick a region with slurp. Returns None when cancelled."""
    slurp = _find_tool("slurp", "slurp")
    result = subprocess.run([slurp], capture_output=True, text=True)
    geometry = result.stdout.strip()
    if result.returncode != 0 or not geometry:
        return None
    return geometry


def _active_window_geometry() -> str:
    """Return the geometry of the active Hyprland window as grim -g value."""
    hyprctl = _find_tool("hyprctl", "hyprland")
    try:
        result = subprocess.run(
            [hyprctl, "activewindow", "-j"],
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError(f"could not query Hyprland for the active window: {exc}") from exc
    if result.returncode != 0:
        raise RuntimeError("could not query Hyprland for the active window (is Hyprland running?)")
    try:
        data = json.loads(result.stdout) if result.stdout.strip() else {}
    except json.JSONDecodeError as exc:
        raise RuntimeError("Hyprland returned an invalid active window") from exc
    if not isinstance(data, dict):
        data = {}
    at = data.get("at")
    size = data.get("size")
    if (
        not isinstance(at, list)
        or not isinstance(size, list)
        or len(at) != 2
        or len(size) != 2
        or size[0] <= 0
        or size[1] <= 0
    ):
        raise RuntimeError("no active window to capture")
    return f"{int(at[0])},{int(at[1])} {int(size[0])}x{int(size[1])}"


def screenshot(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="angel screenshot",
        description="Capture the screen, a region or the active window with grim.",
    )
    parser.add_argument(
        "mode",
        nargs="?",
        default="region",
        choices=SCREENSHOT_MODES,
        help="capture mode (default: region)",
    )
    copy_group = parser.add_mutually_exclusive_group()
    copy_group.add_argument(
        "--copy",
        dest="copy",
        action="store_true",
        default=True,
        help="copy the screenshot to the clipboard (default)",
    )
    copy_group.add_argument(
        "--no-copy",
        dest="copy",
        action="store_false",
        help="do not copy the screenshot to the clipboard",
    )
    parser.add_argument(
        "--dir",
        dest="directory",
        metavar="DIR",
        help="output directory (default: XDG Pictures/Screenshots, normally ~/Pictures/Screenshots)",
    )
    args = parser.parse_args(argv)

    try:
        grim = _find_tool("grim", "grim")
        geometry: str | None = None
        if args.mode == "region":
            geometry = _select_region()
            if geometry is None:
                _error("no region selected.")
                return 1
        elif args.mode == "window":
            geometry = _active_window_geometry()

        directory = (
            Path(args.directory).expanduser()
            if args.directory
            else _xdg_user_dir("XDG_PICTURES_DIR", "Pictures") / "Screenshots"
        )
        directory.mkdir(parents=True, exist_ok=True)
        path = _unique_path(directory, f"AngelOS-Screenshot-{_timestamp()}", ".png")

        command = [grim]
        if geometry:
            command += ["-g", geometry]
        command.append(str(path))
        result = subprocess.run(command, capture_output=True, text=True)
        if result.returncode != 0:
            try:
                path.unlink()
            except OSError:
                pass
            detail = result.stderr.strip() or f"exit code {result.returncode}"
            _error(f"grim failed: {detail}")
            return 1

        if args.copy:
            wl_copy = shutil.which("wl-copy")
            if wl_copy is None:
                _error("wl-copy is not installed; screenshot saved without copying (package wl-clipboard).")
            else:
                try:
                    with open(path, "rb") as handle:
                        copied = subprocess.run(
                            [wl_copy, "--type", "image/png"],
                            stdin=handle,
                            stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL,
                            check=False,
                        )
                    if copied.returncode != 0:
                        _error("could not copy the screenshot to the clipboard.")
                except OSError as exc:
                    _error(f"could not copy the screenshot to the clipboard: {exc}")

        _notify("Screenshot saved", str(path))
        print(path)
        return 0
    except ToolMissing as exc:
        _error(str(exc))
        return 1
    except RuntimeError as exc:
        _error(str(exc))
        return 1


# ---------------------------------------------------------------------------
# Screen recording
# ---------------------------------------------------------------------------


def _state_file() -> Path:
    return _runtime_dir() / "record.json"


def _log_file() -> Path:
    return _runtime_dir() / "record.log"


def _load_state() -> dict | None:
    try:
        data = json.loads(_state_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _clear_state() -> None:
    try:
        _state_file().unlink()
    except OSError:
        pass


def _pid_alive(pid: object) -> bool:
    if not isinstance(pid, int) or pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except OSError as exc:
        return exc.errno == errno.EPERM
    proc = Path(f"/proc/{pid}")
    if not proc.exists():
        return True
    try:
        cmdline = (proc / "cmdline").read_bytes()
        if cmdline and b"wf-recorder" not in cmdline:
            return False
    except OSError:
        pass
    try:
        stat = (proc / "stat").read_text(encoding="utf-8", errors="replace")
        if stat.rsplit(")", 1)[1].split()[0] == "Z":
            return False
    except (OSError, IndexError):
        pass
    return True


def _running_state() -> dict | None:
    state = _load_state()
    if state and _pid_alive(state.get("pid")):
        return state
    if state is not None:
        _clear_state()
    return None


def record_start(mode: str = "region") -> int:
    state = _running_state()
    if state:
        _error(f"recording is already running (PID {state.get('pid')}): {state.get('file')}")
        return 1
    try:
        wf_recorder = _find_tool("wf-recorder", "wf-recorder")
        geometry: str | None = None
        if mode == "region":
            geometry = _select_region()
            if geometry is None:
                _error("no region selected.")
                return 1
        elif mode == "window":
            geometry = _active_window_geometry()

        directory = _xdg_user_dir("XDG_VIDEOS_DIR", "Videos") / "Captures"
        directory.mkdir(parents=True, exist_ok=True)
        path = _unique_path(directory, f"AngelOS-{_timestamp()}", ".mp4")
        runtime = _runtime_dir()
        runtime.mkdir(parents=True, exist_ok=True)
        log_path = _log_file()

        command = [wf_recorder, "-f", str(path)]
        if geometry:
            command += ["-g", geometry]

        with open(log_path, "wb") as log:
            process = subprocess.Popen(
                command,
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=subprocess.STDOUT,
                start_new_session=True,
                close_fds=True,
            )

        time.sleep(0.2)
        if process.poll() is not None:
            try:
                detail = log_path.read_text(encoding="utf-8", errors="replace").strip()
            except OSError:
                detail = ""
            try:
                path.unlink()
            except OSError:
                pass
            _clear_state()
            suffix = f": {detail.splitlines()[-1]}" if detail else ""
            _error(f"wf-recorder exited immediately (exit code {process.returncode}){suffix}")
            return 1

        state = {
            "pid": process.pid,
            "file": str(path),
            "mode": mode,
            "started": int(time.time()),
            "command": command,
        }
        tmp = _state_file().with_suffix(".json.tmp")
        tmp.write_text(json.dumps(state), encoding="utf-8")
        os.replace(tmp, _state_file())

        print(f"Recording started (PID {process.pid}): {path}")
        _notify("Screen recording started", str(path))
        return 0
    except ToolMissing as exc:
        _error(str(exc))
        return 1
    except RuntimeError as exc:
        _error(str(exc))
        return 1
    except OSError as exc:
        _error(f"could not start wf-recorder: {exc}")
        return 1


def record_stop() -> int:
    state = _running_state()
    if not state:
        _error("no recording is running.")
        return 1
    pid = state["pid"]
    path = state.get("file", "")
    try:
        os.kill(pid, signal.SIGINT)
    except ProcessLookupError:
        _clear_state()
        _error("recording process already exited.")
        return 1
    except OSError as exc:
        _error(f"could not stop wf-recorder (PID {pid}): {exc}")
        return 1

    deadline = time.monotonic() + 10
    while time.monotonic() < deadline and _pid_alive(pid):
        time.sleep(0.1)
    if _pid_alive(pid):
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline and _pid_alive(pid):
            time.sleep(0.1)
    if _pid_alive(pid):
        _error(f"wf-recorder did not stop (PID {pid}).")
        return 1

    _clear_state()
    if path and os.path.exists(path):
        print(f"Recording saved: {path}")
        _notify("Screen recording saved", str(path))
        return 0
    _error(f"recording stopped, but no file was written: {path}")
    return 1


def record_status() -> int:
    state = _running_state()
    if not state:
        print("Not recording.")
        return 0
    started = state.get("started")
    elapsed = ""
    if isinstance(started, int):
        seconds = max(0, int(time.time()) - started)
        elapsed = f", {seconds // 60:02d}:{seconds % 60:02d}"
    print(f"Recording (PID {state.get('pid')}{elapsed}): {state.get('file')}")
    return 0


def record_toggle() -> int:
    if _running_state():
        return record_stop()
    return record_start("region")


def record(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="angel record",
        description="Record the screen with wf-recorder to ~/Videos/Captures/AngelOS-<timestamp>.mp4.",
    )
    sub = parser.add_subparsers(dest="command")
    start = sub.add_parser("start", help="start a recording (default: region)")
    start.add_argument("mode", nargs="?", default="region", choices=RECORD_MODES)
    sub.add_parser("stop", help="stop the running recording and finalize the file")
    sub.add_parser("toggle", help="stop when recording, otherwise start a region recording")
    sub.add_parser("status", help="show whether a recording is running")
    args = parser.parse_args(argv)

    command = args.command or "toggle"
    if command == "start":
        return record_start(args.mode)
    if command == "stop":
        return record_stop()
    if command == "status":
        return record_status()
    return record_toggle()


# ---------------------------------------------------------------------------
# Clipboard history
# ---------------------------------------------------------------------------


def clip_watch() -> int:
    """Run `wl-paste --watch cliphist store` with a single-instance lock."""
    try:
        wl_paste = _find_tool("wl-paste", "wl-clipboard")
        cliphist = _find_tool("cliphist", "cliphist")
    except ToolMissing as exc:
        _error(str(exc))
        return 1

    runtime = _runtime_dir()
    try:
        runtime.mkdir(parents=True, exist_ok=True)
        lock_fd = os.open(runtime / "clip-watch.lock", os.O_RDWR | os.O_CREAT, 0o600)
    except OSError as exc:
        _error(f"could not create the clipboard watcher lock: {exc}")
        return 1

    try:
        fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(lock_fd)
        print("Clipboard watcher is already running.")
        return 0

    child: subprocess.Popen | None = None
    try:
        os.ftruncate(lock_fd, 0)
        os.write(lock_fd, str(os.getpid()).encode("ascii"))

        def stop_child(_signum: int, _frame: object) -> None:
            if child is not None and child.poll() is None:
                child.terminate()

        signal.signal(signal.SIGTERM, stop_child)
        signal.signal(signal.SIGINT, stop_child)
        child = subprocess.Popen([wl_paste, "--watch", cliphist, "store"])
        try:
            child.wait()
        except KeyboardInterrupt:
            stop_child(signal.SIGINT, None)
            child.wait()
        finally:
            if child.poll() is None:
                child.terminate()
                try:
                    child.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait()
        return 0
    except OSError as exc:
        _error(f"could not start the clipboard watcher: {exc}")
        return 1
    finally:
        try:
            os.close(lock_fd)
        except OSError:
            pass


def clip_list(query: str = "") -> int:
    try:
        cliphist = _find_tool("cliphist", "cliphist")
        fzf = _find_tool("fzf", "fzf")
        wl_copy = _find_tool("wl-copy", "wl-clipboard")
    except ToolMissing as exc:
        _error(str(exc))
        return 1

    listing = subprocess.run([cliphist, "list"], capture_output=True, text=True)
    if listing.returncode != 0:
        detail = listing.stderr.strip() or f"exit code {listing.returncode}"
        _error(f"cliphist list failed: {detail}")
        return 1
    if not listing.stdout.strip():
        _error("clipboard history is empty. Is the clipboard watcher running (angel clip watch)?")
        return 1

    command = [fzf, "--no-sort", "--prompt", "  ❐ Clipboard: "]
    if query:
        command += ["--query", query]
    selection = subprocess.run(command, input=listing.stdout, capture_output=True, text=True)
    if selection.returncode != 0 or not selection.stdout.strip():
        return 0

    entry_id = selection.stdout.splitlines()[0].split("\t", 1)[0].strip()
    if not entry_id.isdigit():
        _error("unexpected cliphist output; cannot select an entry.")
        return 1
    decoded = subprocess.run([cliphist, "decode", entry_id], capture_output=True)
    if decoded.returncode != 0:
        _error(f"could not decode clipboard entry {entry_id}.")
        return 1
    copied = subprocess.run([wl_copy], input=decoded.stdout)
    if copied.returncode != 0:
        _error("could not copy the selection to the clipboard.")
        return 1
    return 0


def clip_clear() -> int:
    try:
        cliphist = _find_tool("cliphist", "cliphist")
    except ToolMissing as exc:
        _error(str(exc))
        return 1
    result = subprocess.run([cliphist, "wipe"], capture_output=True, text=True)
    if result.returncode != 0:
        detail = result.stderr.strip() or f"exit code {result.returncode}"
        _error(f"cliphist wipe failed: {detail}")
        return 1
    print("Clipboard history cleared.")
    return 0


def clip_help() -> int:
    print(
        "Usage: angel clip [list [QUERY] | clear | watch]\n\n"
        "  angel clip [QUERY]   pick a history entry with fzf and copy it\n"
        "  angel clip list      same, without a search query\n"
        "  angel clip clear     clear the clipboard history (cliphist wipe)\n"
        "  angel clip watch     start the clipboard watcher (single instance)"
    )
    return 0


def clip(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if not args:
        return clip_list()
    command, rest = args[0], args[1:]
    if command in ("-h", "--help", "help"):
        return clip_help()
    if command == "list":
        return clip_list(" ".join(rest))
    if command == "clear":
        return clip_clear()
    if command in ("watch", "daemon"):
        return clip_watch()
    return clip_list(" ".join(args))


# ---------------------------------------------------------------------------
# Entry points used by the wrappers in /usr/local/bin
# ---------------------------------------------------------------------------


def main_shot() -> int:
    return screenshot()


def main_record() -> int:
    return record()


def main_clip() -> int:
    return clip()


if __name__ == "__main__":
    project = Path(sys.argv[0]).name
    if project == "angel-record":
        raise SystemExit(main_record())
    if project == "angel-clip":
        raise SystemExit(main_clip())
    raise SystemExit(main_shot())
