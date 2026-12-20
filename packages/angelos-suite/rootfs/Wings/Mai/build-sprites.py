#!/usr/bin/env python3
"""Validate the Mai sprite atlases and write the live terminal sprite.

The two PNG atlases are the source. This script runs offline, checks the
grid, alpha channel, unused cells and sprite edges, and writes the
monochrome terminal frame used by /usr/local/bin/mai. Optional straight
ARGB frames can still be written with --argb or the legacy arguments.
"""
import argparse
from pathlib import Path
import sys

try:
    from PIL import Image, UnidentifiedImageError
except ImportError:
    Image = None

    class UnidentifiedImageError(Exception):
        pass

SOURCE = (192, 208)
DEST = (96, 104)
ROWS = (6, 8, 8, 4, 5, 8, 6, 6, 6, 8, 8)
EXTRA_ROWS = (6, 6)
MAX_FILE_BYTES = 20 * 1024 * 1024
MONO_SIZE = (32, 16)
MONO_RAMP = " .:+#"
HERE = Path(__file__).resolve().parent
DEFAULT_ATLAS = HERE / "assets" / "mai.png"
DEFAULT_EXTRA = HERE / "assets" / "mai-extra.png"
DEFAULT_MONO = HERE / "assets" / "mai.mono"


def convert(path: Path, columns: int, rows: tuple[int, ...]) -> bytes:
    if path.stat().st_size > MAX_FILE_BYTES:
        raise ValueError("atlas PNG exceeds 20 MiB")
    with Image.open(path) as src:
        expected = (SOURCE[0] * columns, SOURCE[1] * len(rows))
        if src.format != "PNG" or src.size != expected:
            raise ValueError(f"{path.name}: expected a {expected[0]} x {expected[1]} PNG")
        if getattr(src, "n_frames", 1) != 1:
            raise ValueError("expected a static PNG atlas, not an animated PNG")
        atlas = src.convert("RGBA")
    result = bytearray()
    for row, used in enumerate(rows):
        for col in range(columns):
            x, y = col * SOURCE[0], row * SOURCE[1]
            cell = atlas.crop((x, y, x + SOURCE[0], y + SOURCE[1]))
            alpha = cell.getchannel("A")
            if col >= used:
                if alpha.getbbox():
                    raise ValueError(f"unused cell is not transparent: row {row}, column {col}")
                continue
            if (not alpha.getbbox() or alpha.getextrema()[0] != 0
                    or any(edge.getbbox() for edge in (
                        alpha.crop((0, 0, SOURCE[0], 1)),
                        alpha.crop((0, SOURCE[1] - 1, SOURCE[0], SOURCE[1])),
                        alpha.crop((0, 0, 1, SOURCE[1])),
                        alpha.crop((SOURCE[0] - 1, 0, SOURCE[0], SOURCE[1])),
                    ))):
                raise ValueError(f"blank or clipped sprite: row {row}, column {col}")
            rgba = cell.resize(DEST, Image.Resampling.LANCZOS)
            red, green, blue, alpha = rgba.split()
            # In little-endian order a compositor pixel 0xAARRGGBB is BGRA.
            result.extend(Image.merge("RGBA", (blue, green, red, alpha)).tobytes())
    return bytes(result)


def render_mono(path: Path) -> str:
    """Return the first frame as small monochrome ASCII art."""
    with Image.open(path) as src:
        cell = src.convert("RGBA").crop((0, 0, SOURCE[0], SOURCE[1]))
    small = cell.resize(MONO_SIZE, Image.Resampling.LANCZOS)
    pixels = small.load()
    lines = []
    for y in range(MONO_SIZE[1]):
        row = []
        for x in range(MONO_SIZE[0]):
            red, green, blue, alpha = pixels[x, y]
            if alpha < 64:
                row.append(" ")
                continue
            lum = (red * 299 + green * 587 + blue * 114) // 1000
            row.append(MONO_RAMP[min(len(MONO_RAMP) - 1, lum * len(MONO_RAMP) // 256)])
        lines.append("".join(row).rstrip())
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("atlas", nargs="?", type=Path, default=DEFAULT_ATLAS)
    parser.add_argument("additional", nargs="?", type=Path, default=DEFAULT_EXTRA)
    parser.add_argument("output", nargs="?", type=Path, default=None,
                        help="optional straight ARGB frame output")
    parser.add_argument("--argb", type=Path, default=None,
                        help="write straight ARGB frames to this path")
    parser.add_argument("--mono", type=Path, default=None,
                        help=f"write the monochrome terminal frame (default: {DEFAULT_MONO})")
    args = parser.parse_args()

    if Image is None:
        print("build-sprites: Pillow is required (install python-pillow)", file=sys.stderr)
        return 1

    argb_path = args.argb or args.output
    mono_path = args.mono
    if mono_path is None and argb_path is None:
        mono_path = DEFAULT_MONO

    try:
        frames = convert(args.atlas, 8, ROWS) + convert(args.additional, 6, EXTRA_ROWS)
        if argb_path is not None:
            argb_path.parent.mkdir(parents=True, exist_ok=True)
            argb_path.write_bytes(frames)
            print(f"build-sprites: wrote {argb_path}")
        if mono_path is not None:
            mono_path.parent.mkdir(parents=True, exist_ok=True)
            mono_path.write_text(render_mono(args.atlas), encoding="utf-8")
            print(f"build-sprites: wrote {mono_path}")
    except FileNotFoundError as ex:
        print(f"build-sprites: missing local sprite or output directory: {ex}", file=sys.stderr)
        return 1
    except (OSError, ValueError, UnidentifiedImageError) as ex:
        print(f"build-sprites: {ex}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
