"""Command line entry point for AngelOS VLC (``angel-vlc``)."""

from __future__ import annotations

import argparse
import os
import sys

from . import VERSION
from .core import VlcError, VlcRcClient
from .palette import resolve_palette


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="angel-vlc",
        description="AngelOS VLC - VLC playback controlled by the AngelOS liquid-glass interface.",
        epilog=(
            "Examples: angel-vlc ~/Videos/movie.mkv · "
            "angel-vlc https://example.com/stream.mp4 · "
            "angel-vlc --palette auto clip.mp4 · angel-vlc --selftest"
        ),
    )
    parser.add_argument("sources", nargs="*", metavar="SOURCE", help="files or URLs; several items fill the playlist")
    parser.add_argument("--palette", choices=("auto", "mono", "dawn", "color"), default="mono", help="theme palette (default: mono)")
    parser.add_argument("--volume", type=int, metavar="0-100", help="start volume")
    parser.add_argument("--selftest", action="store_true", help="run the core checks without a display")
    parser.add_argument("--version", action="version", version=f"AngelOS! {VERSION} (AngelOS VLC)")
    return parser


def _die(message: str) -> int:
    print(f"angel-vlc: {message}", file=sys.stderr)
    return 1


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--selftest" in argv:
        from .selftest import run_selftests

        return run_selftests()

    parser = build_parser()
    args = parser.parse_args(argv)

    if not os.environ.get("DISPLAY") and not os.environ.get("WAYLAND_DISPLAY"):
        return _die("no display found. Start AngelOS VLC inside the Hyprland session.")

    palette = resolve_palette(args.palette)
    client = VlcRcClient()
    try:
        client.start(volume=args.volume)
    except VlcError as exc:
        return _die(str(exc))

    try:
        from . import gtk_ui
    except (ImportError, ValueError) as exc:
        client.close()
        return _die(f"GTK 3 and PyGObject are required for the window ({exc}).")

    try:
        application = gtk_ui.create_application(client, palette)
        if args.sources:
            try:
                client.open_sources(args.sources, replace=True)
            except VlcError as exc:
                print(f"angel-vlc: {exc}", file=sys.stderr)
        exit_code = application.run([sys.argv[0]])
    except Exception as exc:
        return _die(f"the window could not be started: {exc}")
    finally:
        client.close()
    return int(exit_code or 0)


if __name__ == "__main__":
    raise SystemExit(main())
