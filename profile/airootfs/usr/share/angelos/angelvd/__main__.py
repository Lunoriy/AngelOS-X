"""Command line entry point for ``angelvd`` (``python3 -m angelvd``)."""

from __future__ import annotations

import argparse
import os
import sys

from . import APP_NAME, VERSION
from .angel_colors import resolve_palette
from .config import load_settings, load_theme_values, with_overrides
from .core import (
    DEFAULT_RATE,
    DEFAULT_VOLUME,
    PlayerCore,
    PlayerError,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="angelvd",
        description="AngelVD - libVLC player with the AngelOS glass interface.",
        epilog=(
            "Examples: angelvd ~/Videos/movie.mkv · "
            "angelvd --fullscreen https://example.com/video.mp4 · "
            "angelvd --palette dawn clip.mp4 · angelvd --selftest"
        ),
    )
    parser.add_argument("sources", nargs="*", metavar="SOURCE", help="files or URLs; several items fill the playlist")
    parser.add_argument("--fullscreen", action="store_true", help="start in fullscreen without UI")
    parser.add_argument("--subtitle", metavar="FILE", help="external subtitle file for the first item")
    parser.add_argument("--volume", type=int, metavar="0-100", help="start volume")
    parser.add_argument("--speed", type=float, metavar="0.25-4", help="playback speed")
    parser.add_argument("--palette", choices=("auto", "dawn", "mono", "color"), help="theme palette")
    parser.add_argument("--selftest", action="store_true", help="run the core checks without a display")
    parser.add_argument("--version", action="version", version=f"{APP_NAME} {VERSION} (libVLC)")
    return parser


def _die(message: str) -> int:
    print(f"angelvd: {message}", file=sys.stderr)
    return 1


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--selftest" in argv:
        from .selftest import run_selftests

        return run_selftests()

    parser = build_parser()
    args = parser.parse_args(argv)

    settings = load_settings()
    settings = with_overrides(
        settings,
        volume=args.volume,
        speed=args.speed,
        palette=args.palette.strip().lower() if args.palette else None,
    )

    if not os.environ.get("DISPLAY") and not os.environ.get("WAYLAND_DISPLAY"):
        return _die("no display found. Start AngelVD inside the Hyprland session.")

    theme_values = load_theme_values(settings.theme_name)
    palette = resolve_palette(
        settings.palette,
        theme_values,
        glass_alpha=settings.glass_alpha,
        radius=settings.corner_radius,
    )

    try:
        from .backend import VlcBackend, VlcError
    except Exception as exc:  # pragma: no cover - only on broken installs
        return _die(f"libVLC backend could not be imported: {exc}")

    try:
        backend = VlcBackend(volume=settings.volume, rate=settings.speed)
    except VlcError as exc:
        return _die(str(exc))

    core = PlayerCore(
        backend,
        volume=settings.volume,
        rate=settings.speed,
        fullscreen=args.fullscreen,
        seek_step=settings.seek_step,
        volume_step=settings.volume_step,
        overlay_timeout=settings.overlay_timeout,
    )

    try:
        from . import gtk_ui
    except (ImportError, ValueError) as exc:
        core.close()
        return _die(f"GTK 3 and PyGObject are required for the window ({exc}).")

    if not args.sources:
        core.poke_activity()

    try:
        application = gtk_ui.create_application(
            core,
            palette,
            settings,
            initial_sources=args.sources,
            initial_subtitle=args.subtitle,
        )
        exit_code = application.run([sys.argv[0]])
    except PlayerError as exc:
        core.close()
        return _die(str(exc))
    except Exception as exc:
        core.close()
        return _die(f"the window could not be started: {exc}")
    finally:
        core.close()
    return int(exit_code or 0)


if __name__ == "__main__":
    raise SystemExit(main())
