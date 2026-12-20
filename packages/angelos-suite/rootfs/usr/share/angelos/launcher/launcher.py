"""AngelOS! Launcher - command line entry point.

Usage:
  angel-launcher                open the launcher overlay
  angel-launcher --selftest     run the unit tests (no GTK needed)
  angel-launcher --print-apps   list fixed actions and .desktop apps
  angel-launcher --print-favorites  list favorite entry IDs
  angel-launcher --print-theme  print the resolved palette and GTK CSS
  angel-launcher --version
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def _ensure_path() -> None:
    if str(HERE) not in sys.path:
        sys.path.insert(0, str(HERE))


def print_apps() -> int:
    import launcher_core as core

    for entry in core.all_entries():
        terminal = "terminal" if entry.terminal else "-"
        print(f"{entry.kind}\t{terminal}\t{entry.id}\t{entry.name}\t{entry.exec}")
    return 0


def print_favorites() -> int:
    import launcher_core as core

    for item in core.load_favorites():
        print(item)
    return 0


def print_theme() -> int:
    import launcher_theme as theme

    palette = theme.resolve_theme()
    for key, value in palette.as_dict().items():
        print(f"{key}={value}")
    print()
    print(theme.gtk_css(palette))
    return 0


def selftest() -> int:
    test_file = HERE / "tests" / "test_launcher.py"
    if not test_file.is_file():
        print(f"angel-launcher selftest: missing {test_file}", file=sys.stderr)
        return 1
    env = dict(os.environ)
    env["PYTHONPATH"] = str(HERE) + (
        os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else ""
    )
    proc = subprocess.run([sys.executable, str(test_file), "-v"], env=env)
    return proc.returncode


def main(argv: list[str] | None = None) -> int:
    _ensure_path()
    argv = list(sys.argv[1:] if argv is None else argv)
    import launcher_core as core

    if "--selftest" in argv:
        return selftest()
    if "--version" in argv:
        print(f"angel-launcher {core.VERSION}")
        return 0
    if "--help" in argv or "-h" in argv:
        print(__doc__.strip())
        return 0
    if "--print-apps" in argv:
        return print_apps()
    if "--print-favorites" in argv:
        return print_favorites()
    if "--print-theme" in argv:
        return print_theme()
    try:
        from launcher_ui import run_launcher
    except (ImportError, ValueError) as exc:
        print(
            "angel-launcher: GTK 3, PyGObject or gtk-layer-shell is not available "
            f"({exc}). Install gtk3, python-gobject and gtk-layer-shell.",
            file=sys.stderr,
        )
        return 1
    try:
        return run_launcher(argv)
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
