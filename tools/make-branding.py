#!/usr/bin/env python3
"""Create all AngelOS! brand assets from the boot banner.

The banner lives at `branding/boot-splash.png` in the repository. From it:

  branding/angelos-logo.png        - cut out emblem (RGBA, 1024^2)
  branding/angelos-wordmark.png    - cut out wordmark (RGBA)
  branding/boot-splash-preview.png - normalized banner (1200 px wide)
  profile/.../splash/<theme>/banner.rgba  - banner for angelbootd
  profile/.../splash/<theme>/logo.rgba    - emblem for angelbootd

There are no separately drawn logos: banner, emblem and wordmark come
only from the image file provided by the project.
"""

from __future__ import annotations

import importlib.util
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BANNER = os.path.join(ROOT, "branding", "boot-splash.png")
SPLASH_ROOT = os.path.join(
    ROOT, "profile", "airootfs", "usr", "share", "angelos", "splash"
)
THEMES = ("minimal", "dark-angel", "technical-hud")
LOGO_SIZE = 1024
BANNER_WIDTH = 1200
ALPHA_THRESHOLD = 8


def load_splash_import():
    path = os.path.join(ROOT, "tools", "splash-import.py")
    spec = importlib.util.spec_from_file_location("splash_import", path)
    if spec is None or spec.loader is None:
        raise SystemExit(f"Import module not loadable: {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def alpha_bbox(rgba: bytearray, width: int, height: int,
               start_x: int = 0, end_x: int | None = None) -> tuple[int, int, int, int] | None:
    end_x = width if end_x is None else end_x
    min_x, min_y, max_x, max_y = width, height, -1, -1
    for y in range(height):
        row = y * width * 4
        for x in range(start_x, end_x):
            if rgba[row + x * 4 + 3] > ALPHA_THRESHOLD:
                if x < min_x:
                    min_x = x
                if x > max_x:
                    max_x = x
                if y < min_y:
                    min_y = y
                if y > max_y:
                    max_y = y
    if max_x < 0:
        return None
    return min_x, min_y, max_x + 1, max_y + 1


def crop(rgba: bytearray, width: int, box: tuple[int, int, int, int]) -> tuple[int, int, bytearray]:
    left, top, right, bottom = box
    out_w = right - left
    out_h = bottom - top
    out = bytearray(out_w * out_h * 4)
    for y in range(out_h):
        source = ((top + y) * width + left) * 4
        target = y * out_w * 4
        out[target : target + out_w * 4] = rgba[source : source + out_w * 4]
    return out_w, out_h, out


def square_canvas(rgba: bytearray, width: int, height: int,
                  margin: float = 0.06) -> tuple[int, bytearray]:
    """Center the motif on a transparent square canvas."""
    side = int(round(max(width, height) * (1.0 + 2.0 * margin)))
    out = bytearray(side * side * 4)
    offset_x = (side - width) // 2
    offset_y = (side - height) // 2
    for y in range(height):
        target = ((offset_y + y) * side + offset_x) * 4
        source = y * width * 4
        out[target : target + width * 4] = rgba[source : source + width * 4]
    return side, out


def content_runs(rgba: bytearray, width: int, height: int) -> list[tuple[int, int]]:
    """Contiguous x ranges where pixels are visible."""
    occupied = []
    for x in range(width):
        column = 0
        for y in range(height):
            if rgba[(y * width + x) * 4 + 3] > ALPHA_THRESHOLD:
                column += 1
        occupied.append(column)

    runs: list[tuple[int, int]] = []
    start = None
    for x, column in enumerate(occupied):
        if column > 0 and start is None:
            start = x
        elif column == 0 and start is not None:
            runs.append((start, x))
            start = None
    if start is not None:
        runs.append((start, width))
    return runs


def split_banner(rgba: bytearray, width: int, height: int):
    """Split emblem and wordmark.

    The emblem is the first contiguous area. Thin divider strokes
    (narrower than 2 % of the banner width) are skipped so the logo
    has no stroke at the edge; the wordmark starts after them.
    """
    runs = content_runs(rgba, width, height)
    if not runs:
        return (0, 0, width // 3, height), (width // 3, 0, width, height)

    emblem_end = runs[0][1]
    word_start = emblem_end
    for start, end in runs[1:]:
        if end - start > width * 0.02:
            word_start = start
            break
    if word_start == emblem_end:
        word_start = min(width, emblem_end + max(1, width // 20))
    return (0, 0, emblem_end + 2, height), (word_start, 0, width, height)


def write_assets(banner_rgba: bytearray, width: int, height: int,
                 splash_import) -> None:
    import zlib  # noqa: F401 - used by write_png in splash-import

    target_width = min(BANNER_WIDTH, width)
    if width > target_width:
        new_height = max(1, round(height * target_width / width))
        banner = splash_import.resize(banner_rgba, width, height, target_width, new_height)
        banner_w, banner_h = target_width, new_height
    else:
        banner = banner_rgba
        banner_w, banner_h = width, height

    splash_import.write_png(
        os.path.join(ROOT, "branding", "boot-splash-preview.png"),
        banner_w, banner_h, banner,
    )

    # Emblem: left area, square with margin, 1024 x 1024.
    left_box, right_box = split_banner(banner_rgba, width, height)
    emblem_box = alpha_bbox(banner_rgba, width, height, 0, left_box[2])
    if emblem_box is None:
        raise SystemExit("No emblem found in the banner.")

    emblem_w, emblem_h, emblem = crop(banner_rgba, width, emblem_box)
    side, canvas = square_canvas(emblem, emblem_w, emblem_h)
    logo = splash_import.resize(canvas, side, side, LOGO_SIZE, LOGO_SIZE)

    splash_import.write_png(
        os.path.join(ROOT, "branding", "angelos-logo.png"),
        LOGO_SIZE, LOGO_SIZE, logo,
    )

    # Wordmark: right area without extra margin.
    word_box = alpha_bbox(banner_rgba, width, height, right_box[0], right_box[2])
    if word_box is not None:
        word_w, word_h, word = crop(banner_rgba, width, word_box)
        splash_import.write_png(
            os.path.join(ROOT, "branding", "angelos-wordmark.png"),
            word_w, word_h, word,
        )

    for theme in THEMES:
        splash_import.write_rgba(
            os.path.join(SPLASH_ROOT, theme, "banner.rgba"),
            banner_w, banner_h, banner,
        )
        splash_import.write_rgba(
            os.path.join(SPLASH_ROOT, theme, "logo.rgba"),
            LOGO_SIZE, LOGO_SIZE, logo,
        )
        print(f"  ✓ {theme}: banner.rgba {banner_w}x{banner_h}, logo.rgba {LOGO_SIZE}x{LOGO_SIZE}")

    # Remove old separately drawn logos (if still present).
    for theme in THEMES:
        for suffix in ("png", "svg"):
            stale = os.path.join(ROOT, "branding", f"angelos-logo-{theme}.{suffix}")
            if os.path.exists(stale):
                os.unlink(stale)
                print(f"  - removed: branding/angelos-logo-{theme}.{suffix}")


def main() -> int:
    if not os.path.isfile(BANNER):
        print(
            "Banner missing: branding/boot-splash.png\n"
            "The banner is the only source for logo and wordmark.",
            file=sys.stderr,
        )
        return 1

    splash_import = load_splash_import()
    try:
        width, height, rgba = splash_import.read_image(BANNER)
    except splash_import.UnsupportedImage as exc:
        print(f"Banner not readable: {exc}", file=sys.stderr)
        return 1

    if width < 2 or height < 2:
        print("Banner is empty.", file=sys.stderr)
        return 1

    write_assets(rgba, width, height, splash_import)
    print(
        f"Branding created from branding/boot-splash.png "
        f"({width}x{height} source, emblem {LOGO_SIZE}^2)."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
