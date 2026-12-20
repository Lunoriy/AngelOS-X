"""AngelOS! Bar - command line entry point.

Usage (normally started by Hyprland autostart, also available as `angel bar`):
  angel-bar                 start the top bar and control center
  angel-bar --print-status  print the collected status once (no GTK needed)
  angel-bar --print-theme   print the resolved palette once
  angel-bar --volume ACTION raise, lower, mute or mute the microphone
                            (up|down|mute|mic-mute; used by the media keys)
  angel-bar --selftest      run the unit/selftests (no GTK needed)
"""

from __future__ import annotations

import fcntl
import os
import subprocess
import sys
from pathlib import Path

VERSION = "1.0"

HERE = Path(__file__).resolve().parent


def _ensure_path():
    if str(HERE) not in sys.path:
        sys.path.insert(0, str(HERE))


def print_status() -> int:
    import bar_model as model
    import bar_system

    probe = bar_system.SystemProbe()
    state = probe.probe_status()
    info = probe.probe_info()
    print(model.status_summary(state))
    print(f"load={info['load']} memory={info['memory']} uptime={info['uptime']}")
    return 0


def print_theme() -> int:
    import bar_system
    import bar_theme

    palette = bar_system.read_theme()
    print(bar_theme.inline_style(palette))
    return 0


def media_key(action: str) -> int:
    """Handle a media key: let the running bar show the OSD, or act directly."""
    import bar_audio

    if action not in bar_audio.MEDIA_ACTIONS:
        print("angel-bar: --volume needs one of: " + ", ".join(bar_audio.MEDIA_ACTIONS),
              file=sys.stderr)
        return 2
    if bar_audio.send_bar_command("volume:" + action):
        return 0
    ok, message = bar_audio.AudioBackend().change_default(action)
    if not ok:
        print(f"angel-bar: {message}", file=sys.stderr)
        return 1
    print(message)
    return 0


def selftest() -> int:
    test_files = [HERE / "tests" / "test_bar.py"]
    update_tests = HERE / "tests" / "test_update.py"
    if update_tests.is_file():
        test_files.append(update_tests)
    for test_file in test_files:
        if not test_file.is_file():
            print(f"angel-bar selftest: missing {test_file}", file=sys.stderr)
            return 1
    env = dict(os.environ)
    env["PYTHONPATH"] = str(HERE) + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    for test_file in test_files:
        proc = subprocess.run([sys.executable, str(test_file), "-v"], env=env)
        if proc.returncode != 0:
            return proc.returncode
    return 0


_BAR_LOCK_FD = None


def _acquire_instance_lock() -> bool:
    """Hold a runtime lock so a second angel-bar never starts a duplicate bar."""
    global _BAR_LOCK_FD
    runtime = os.environ.get("XDG_RUNTIME_DIR") or "/tmp"
    path = os.path.join(runtime, f"angelos-bar-{os.getuid()}.lock")
    try:
        fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    except OSError:
        return True
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(fd)
        return False
    os.ftruncate(fd, 0)
    os.write(fd, str(os.getpid()).encode("ascii"))
    _BAR_LOCK_FD = fd
    return True


def main(argv: list[str] | None = None) -> int:
    _ensure_path()
    argv = list(sys.argv[1:] if argv is None else argv)
    import bar_theme

    if "--selftest" in argv:
        return selftest()
    if "--version" in argv:
        print(f"angel-bar {VERSION}")
        return 0
    if "--help" in argv or "-h" in argv:
        print(__doc__.strip())
        return 0
    if "--print-status" in argv:
        return print_status()
    if "--print-theme" in argv:
        return print_theme()
    if "--volume" in argv:
        index = argv.index("--volume")
        action = argv[index + 1] if index + 1 < len(argv) else ""
        return media_key(action)
    if not bar_theme.bar_enabled():
        print("angel-bar: disabled by BAR=off in settings.conf (or ANGELOS_BAR=off).")
        return 0
    if not _acquire_instance_lock():
        print("angel-bar: already running.")
        return 0
    try:
        from bar_ui import run_bar
    except ImportError as exc:
        print("angel-bar: GTK 3, PyGObject or gtk-layer-shell is not available "
              f"({exc}). Install gtk3, python-gobject and gtk-layer-shell.", file=sys.stderr)
        return 1
    except ValueError as exc:
        print(f"angel-bar: GTK typelib version mismatch ({exc}).", file=sys.stderr)
        return 1
    try:
        return run_bar(argv)
    except ImportError as exc:
        print("angel-bar: GTK 3, PyGObject or gtk-layer-shell is not available "
              f"({exc}). Install gtk3, python-gobject and gtk-layer-shell.", file=sys.stderr)
        return 1
    except ValueError as exc:
        print(f"angel-bar: GTK typelib version mismatch ({exc}).", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
