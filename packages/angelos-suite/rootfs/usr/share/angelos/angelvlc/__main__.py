"""Command line entry point for AngelOS VLC (``angel-vlc``)."""

from __future__ import annotations

import argparse
import os
import sys

from . import VERSION
from .core import (
    VlcError,
    VlcRcClient,
    audio_server_available,
    configure_client_defaults,
    prepare_vlc_config,
    validate_sources,
)
from .palette import resolve_palette

EXIT_OK = 0
EXIT_RUNTIME = 1
EXIT_USAGE = 2
EXIT_DISPLAY = 3
EXIT_VLC_MISSING = 4


def _volume_percent(value: str) -> int:
    try:
        number = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("volume must be a whole number from 0 to 100") from exc
    if not 0 <= number <= 100:
        raise argparse.ArgumentTypeError("volume must be between 0 and 100")
    return number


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
    parser.add_argument("--volume", type=_volume_percent, metavar="0-100", help="start volume")
    parser.add_argument("--selftest", action="store_true", help="run the core checks without a display")
    parser.add_argument("--version", action="version", version=f"AngelOS! {VERSION} (AngelOS VLC)")
    return parser


def _die(message: str, code: int = EXIT_RUNTIME) -> int:
    print(f"angel-vlc: {message}", file=sys.stderr)
    return code


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--selftest" in argv:
        from .selftest import run_selftests

        return run_selftests()

    parser = build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return int(exc.code or 0)

    source_errors = validate_sources(args.sources)
    if source_errors:
        return _die("cannot open source: " + "; ".join(source_errors), EXIT_USAGE)

    palette = resolve_palette(args.palette)
    client = VlcRcClient()
    try:
        client.check_available()
    except VlcError as exc:
        return _die(str(exc), EXIT_VLC_MISSING)

    # Do not unlink the socket of a running AngelOS VLC or start a duplicate.
    if client.attach_existing():
        client.close()
        if args.sources:
            print(
                f"angel-vlc: AngelOS VLC is already running; "
                f"{len(args.sources)} item(s) were not opened."
            )
        else:
            print("angel-vlc: AngelOS VLC is already running.")
        return EXIT_OK

    if not os.environ.get("DISPLAY") and not os.environ.get("WAYLAND_DISPLAY"):
        return _die("no display found. Start AngelOS VLC inside the Hyprland session.", EXIT_DISPLAY)

    try:
        from . import gtk_ui
    except (ImportError, ValueError) as exc:
        return _die(
            "GTK 3 and PyGObject are required for the window "
            f"({exc}). Install them with: sudo pacman -S gtk3 python-gobject python-cairo"
        )

    config = prepare_vlc_config()
    if config.warning:
        print(f"angel-vlc: warning: {config.warning}", file=sys.stderr)

    audio_warning = configure_client_defaults(client, config, audio_server_available())
    if audio_warning:
        print(f"angel-vlc: warning: {audio_warning}", file=sys.stderr)

    try:
        client.start(volume=args.volume)
    except VlcError as exc:
        client.close()
        return _die(str(exc), EXIT_RUNTIME)

    try:
        if args.sources:
            try:
                client.open_sources(args.sources, replace=True)
            except VlcError as exc:
                return _die(str(exc), EXIT_RUNTIME)
        application = gtk_ui.create_application(client, palette)
        exit_code = application.run([sys.argv[0]])
    except Exception as exc:
        return _die(f"the window could not be started: {exc}")
    finally:
        client.close()
    return int(exit_code or 0)


if __name__ == "__main__":
    raise SystemExit(main())
