#!/usr/bin/env python3
"""Importiert ein eigenes Boot-Splash-Banner für AngelBoot.

Das Banner wird auf die gewünschte Breite skaliert und als ANGR-Rohdatei
(`ANGR` + 2 × uint32 LE + RGBA) in die Splash-Themes geschrieben. PNG wird
ohne Zusatzpakete gelesen; für JPEG oder exotische PNGs wird Pillow genutzt,
falls installiert.

Beispiel:
    python3 tools/splash-import.py branding/boot-splash.png --themes all
    python3 tools/splash-import.py banner.jpg --themes dark-angel --opacity 0.85
"""

from __future__ import annotations

import argparse
import math
import os
import struct
import sys
import zlib

MAX_OUTPUT_WIDTH = 1600
DEFAULT_WIDTH = 1200


class UnsupportedImage(Exception):
    pass


# ---------------------------------------------------------------------------
# PNG lesen (8 Bit, nicht interlaced, RGB/RGBA/Graustufen)
# ---------------------------------------------------------------------------

def read_png(path: str) -> tuple[int, int, bytearray]:
    with open(path, "rb") as handle:
        data = handle.read()

    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise UnsupportedImage("keine PNG-Datei")

    pos = 8
    idat = bytearray()
    width = height = bit_depth = color_type = interlace = None

    while pos + 8 <= len(data):
        length = struct.unpack(">I", data[pos : pos + 4])[0]
        tag = data[pos + 4 : pos + 8]
        chunk = data[pos + 8 : pos + 8 + length]
        pos += 12 + length

        if tag == b"IHDR":
            width, height, bit_depth, color_type, _, _, interlace = struct.unpack(
                ">IIBBBBB", chunk
            )
        elif tag == b"IDAT":
            idat.extend(chunk)
        elif tag == b"IEND":
            break

    if width is None or height is None:
        raise UnsupportedImage("IHDR fehlt")
    if bit_depth != 8:
        raise UnsupportedImage(f"nur 8 Bit unterstützt (gefunden: {bit_depth})")
    if interlace != 0:
        raise UnsupportedImage("interlaced PNG wird nicht unterstützt")
    if color_type not in (0, 2, 4, 6):
        raise UnsupportedImage(f"PNG-Farbtyp {color_type} wird nicht unterstützt")

    channels = {0: 1, 2: 3, 4: 2, 6: 4}[color_type]
    raw = zlib.decompress(bytes(idat))
    stride = width * channels
    expected = height * (stride + 1)
    if len(raw) < expected:
        raise UnsupportedImage("unvollständige Bilddaten")

    lines = bytearray(height * stride)
    previous = bytearray(stride)
    offset = 0

    for y in range(height):
        filter_type = raw[offset]
        offset += 1
        line = bytearray(raw[offset : offset + stride])
        offset += stride

        if filter_type == 1:
            for x in range(channels, stride):
                line[x] = (line[x] + line[x - channels]) & 0xFF
        elif filter_type == 2:
            for x in range(stride):
                line[x] = (line[x] + previous[x]) & 0xFF
        elif filter_type == 3:
            for x in range(stride):
                left = line[x - channels] if x >= channels else 0
                line[x] = (line[x] + ((left + previous[x]) >> 1)) & 0xFF
        elif filter_type == 4:
            for x in range(stride):
                left = line[x - channels] if x >= channels else 0
                up = previous[x]
                up_left = previous[x - channels] if x >= channels else 0
                p = left + up - up_left
                pa, pb, pc = abs(p - left), abs(p - up), abs(p - up_left)
                predictor = left if (pa <= pb and pa <= pc) else (up if pb <= pc else up_left)
                line[x] = (line[x] + predictor) & 0xFF
        elif filter_type != 0:
            raise UnsupportedImage(f"unbekannter PNG-Filter {filter_type}")

        lines[y * stride : (y + 1) * stride] = line
        previous = line

    rgba = bytearray(width * height * 4)
    for index in range(width * height):
        source = index * channels
        target = index * 4
        if channels == 4:
            rgba[target : target + 4] = lines[source : source + 4]
        elif channels == 3:
            rgba[target : target + 3] = lines[source : source + 3]
            rgba[target + 3] = 255
        elif channels == 2:
            grey = lines[source]
            rgba[target] = rgba[target + 1] = rgba[target + 2] = grey
            rgba[target + 3] = lines[source + 1]
        else:
            grey = lines[source]
            rgba[target] = rgba[target + 1] = rgba[target + 2] = grey
            rgba[target + 3] = 255

    return width, height, rgba


def read_with_pillow(path: str) -> tuple[int, int, bytearray]:
    try:
        from PIL import Image  # type: ignore
    except ImportError as exc:  # pragma: no cover - nur ohne Pillow
        raise UnsupportedImage(
            "Format benötigt Pillow (pacman -S python-pillow)"
        ) from exc

    with Image.open(path) as image:
        image = image.convert("RGBA")
        return image.width, image.height, bytearray(image.tobytes())


def read_image(path: str) -> tuple[int, int, bytearray]:
    if path.lower().endswith(".png"):
        try:
            return read_png(path)
        except UnsupportedImage:
            return read_with_pillow(path)
    return read_with_pillow(path)


# ---------------------------------------------------------------------------
# Skalieren und schreiben
# ---------------------------------------------------------------------------

def resize(rgba: bytearray, width: int, height: int, new_width: int,
           new_height: int) -> bytearray:
    if (width, height) == (new_width, new_height):
        return rgba

    output = bytearray(new_width * new_height * 4)
    x_ratio = width / new_width
    y_ratio = height / new_height

    for y in range(new_height):
        source_y = (y + 0.5) * y_ratio - 0.5
        y0 = max(0, min(height - 1, int(math.floor(source_y))))
        y1 = min(height - 1, y0 + 1)
        fy = max(0.0, min(1.0, source_y - y0))

        for x in range(new_width):
            source_x = (x + 0.5) * x_ratio - 0.5
            x0 = max(0, min(width - 1, int(math.floor(source_x))))
            x1 = min(width - 1, x0 + 1)
            fx = max(0.0, min(1.0, source_x - x0))

            i00 = (y0 * width + x0) * 4
            i10 = (y0 * width + x1) * 4
            i01 = (y1 * width + x0) * 4
            i11 = (y1 * width + x1) * 4
            target = (y * new_width + x) * 4

            for channel in range(4):
                top = rgba[i00 + channel] * (1 - fx) + rgba[i10 + channel] * fx
                bottom = rgba[i01 + channel] * (1 - fx) + rgba[i11 + channel] * fx
                output[target + channel] = int(round(top * (1 - fy) + bottom * fy))

    return output


def apply_opacity(rgba: bytearray, opacity: float) -> None:
    if opacity >= 1.0:
        return
    for index in range(3, len(rgba), 4):
        rgba[index] = int(round(rgba[index] * opacity))


def write_png(path: str, width: int, height: int, rgba: bytearray) -> None:
    def chunk(tag: bytes, payload: bytes) -> bytes:
        return (
            struct.pack(">I", len(payload))
            + tag
            + payload
            + struct.pack(">I", zlib.crc32(tag + payload) & 0xFFFFFFFF)
        )

    raw = bytearray()
    stride = width * 4
    for y in range(height):
        raw.append(0)
        raw.extend(rgba[y * stride : (y + 1) * stride])

    header = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    with open(path, "wb") as handle:
        handle.write(
            b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", header)
            + chunk(b"IDAT", zlib.compress(bytes(raw), 9))
            + chunk(b"IEND", b"")
        )


def write_rgba(path: str, width: int, height: int, rgba: bytearray) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as handle:
        handle.write(b"ANGR")
        handle.write(struct.pack("<II", width, height))
        handle.write(rgba)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Eigenes AngelBoot-Splash-Banner importieren"
    )
    parser.add_argument("image", help="PNG (mit Alpha) oder Bilddatei (Pillow)")
    parser.add_argument(
        "--themes",
        default="all",
        help="'all' oder kommagetrennte Themes (minimal,dark-angel,technical-hud)",
    )
    parser.add_argument(
        "--width",
        type=int,
        default=DEFAULT_WIDTH,
        help=f"Zielbreite in Pixeln (Standard {DEFAULT_WIDTH}, max {MAX_OUTPUT_WIDTH})",
    )
    parser.add_argument(
        "--opacity",
        type=float,
        default=1.0,
        help="Alpha-Multiplikator 0.0–1.0 (für deckende Banner sinnvoll)",
    )
    parser.add_argument(
        "--out",
        help="nur diese ANGR-Datei schreiben (für Tests)",
    )
    parser.add_argument(
        "--preview",
        help="normalisiertes PNG zusätzlich hier ablegen",
    )
    args = parser.parse_args()

    if not os.path.isfile(args.image):
        print(f"Datei nicht gefunden: {args.image}", file=sys.stderr)
        return 1

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    splash_root = os.path.join(
        root, "profile", "airootfs", "usr", "share", "angelos", "splash"
    )

    try:
        width, height, rgba = read_image(args.image)
    except UnsupportedImage as exc:
        print(f"Bild nicht lesbar: {exc}", file=sys.stderr)
        return 1

    target_width = max(64, min(args.width, MAX_OUTPUT_WIDTH))
    if width > target_width:
        target_height = max(1, round(height * target_width / width))
        rgba = resize(rgba, width, height, target_width, target_height)
        width, height = target_width, target_height

    opacity = max(0.0, min(1.0, args.opacity))
    apply_opacity(rgba, opacity)

    if args.preview:
        os.makedirs(os.path.dirname(args.preview) or ".", exist_ok=True)
        write_png(args.preview, width, height, rgba)

    targets: list[str]
    if args.out:
        targets = [args.out]
    else:
        names = (
            ["minimal", "dark-angel", "technical-hud"]
            if args.themes == "all"
            else [name.strip() for name in args.themes.split(",") if name.strip()]
        )
        targets = [os.path.join(splash_root, name, "banner.rgba") for name in names]

    for target in targets:
        write_rgba(target, width, height, rgba)
        print(f"  ✓ {os.path.relpath(target, root)}  ({width}×{height})")

    opaque = all(alpha == 255 for alpha in rgba[3::4])
    if opaque and opacity >= 1.0:
        print(
            "  ! Das Banner ist vollständig deckend und verdeckt im Overlay\n"
            "    den Kerneltext darunter. Für Transparenz: --opacity 0.85",
            file=sys.stderr,
        )

    print(
        f"Boot-Splash-Banner importiert: {args.image} -> {width}×{height}\n"
        "  banner.rgba hat Vorrang vor dem generierten Emblem (logo.rgba)."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
