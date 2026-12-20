"""AngelOS! key bindings overview - command line entry point.

Usage (also `angel keybinds`):
  angel-keys                  list all bindings in the terminal (on a TTY)
  angel-keys --overlay        open the GTK overlay (SUPER + /)
  angel-keys --json           print all bindings as JSON for tools
  angel-keys --filter TEXT    only show bindings that match TEXT
  angel-keys --config PATH    read bindings from PATH (default: active config)
  angel-keys --selftest       run the offline unit tests (no GTK needed)
  angel-keys --print-theme    print the resolved palette and GTK CSS
  angel-keys --version

The bindings come from keybinds.lua (the Hyprland configuration). Bindings
whose command is not installed stay listed and are marked as not available.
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


def print_theme() -> int:
    import keys_theme as theme

    palette = theme.resolve_theme()
    for key, value in palette.as_dict().items():
        print(f"{key}={value}")
    print()
    print(theme.gtk_css(palette))
    return 0


def selftest() -> int:
    test_file = HERE / "tests" / "test_keys.py"
    if not test_file.is_file():
        print(f"angel-keys selftest: missing {test_file}", file=sys.stderr)
        return 1
    env = dict(os.environ)
    env["PYTHONPATH"] = str(HERE) + (
        os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else ""
    )
    proc = subprocess.run([sys.executable, str(test_file), "-v"], env=env)
    return proc.returncode


def _take_value(argv: list[str], index: int, option: str) -> tuple[str | None, int]:
    if index + 1 >= len(argv):
        print(f"angel-keys: {option} needs a value", file=sys.stderr)
        return None, index + 1
    return argv[index + 1], index + 2


def main(argv: list[str] | None = None) -> int:
    _ensure_path()
    argv = list(sys.argv[1:] if argv is None else argv)
    import keys_model as core

    config: str | None = None
    query: str | None = None
    as_json = False
    force_text = False
    force_overlay = False

    index = 0
    while index < len(argv):
        arg = argv[index]
        if arg == "--selftest":
            return selftest()
        if arg == "--version":
            print(f"angel-keys {core.VERSION}")
            return 0
        if arg in ("--help", "-h"):
            print(__doc__.strip())
            return 0
        if arg == "--print-theme":
            return print_theme()
        if arg == "--json":
            as_json = True
            index += 1
            continue
        if arg == "--text":
            force_text = True
            index += 1
            continue
        if arg == "--overlay":
            force_overlay = True
            index += 1
            continue
        if arg == "--config":
            config, index = _take_value(argv, index, arg)
            if config is None:
                return 2
            continue
        if arg in ("--filter", "-f"):
            query, index = _take_value(argv, index, arg)
            if query is None:
                return 2
            continue
        if arg.startswith("--filter="):
            query = arg.split("=", 1)[1]
            index += 1
            continue
        if arg.startswith("--config="):
            config = arg.split("=", 1)[1]
            index += 1
            continue
        print(f"angel-keys: unknown option: {arg}", file=sys.stderr)
        print("Try `angel-keys --help`.", file=sys.stderr)
        return 2

    try:
        model = core.build_model(config)
    except FileNotFoundError as exc:
        print(f"angel-keys: keybinds.lua not found ({exc})", file=sys.stderr)
        return 1
    except (OSError, ValueError) as exc:
        print(f"angel-keys: cannot read key bindings: {exc}", file=sys.stderr)
        return 1

    if query is not None:
        model = core.filter_model(model, query)

    if as_json:
        print(core.to_json(model))
        return 0

    interactive = sys.stdin.isatty() and sys.stdout.isatty()
    if force_overlay or (not force_text and query is None and not interactive):
        try:
            from keys_ui import run_keys
        except (ImportError, ValueError) as exc:
            print(
                "angel-keys: GTK 3, PyGObject or gtk-layer-shell is not available "
                f"({exc}). Install gtk3, python-gobject and gtk-layer-shell.",
                file=sys.stderr,
            )
            return 1
        try:
            return run_keys(config if config is None else str(Path(config).resolve()))
        except KeyboardInterrupt:
            return 130

    sys.stdout.write(core.render_text(model))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
