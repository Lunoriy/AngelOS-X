#!/usr/bin/env python3
"""Create the bundled AngelOS! media.

  packages/angelos-suite/rootfs/.../backgrounds/angelos-auriel.mp4  12 s loop
  packages/angelos-suite/rootfs/.../sounds/start.oga                soft startup sound

The video is rendered as a sequence of 640x360 frames and scaled to
1280x720 by ffmpeg. The sound is synthesized and written as WAV, then
converted to Ogg Vorbis.

Requirements: Python with numpy and Pillow, ffmpeg in PATH (or FFMPEG).
"""

from __future__ import annotations

import math
import os
import shutil
import subprocess
import sys
import tempfile
import wave

import numpy as np
from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BACKGROUNDS = os.path.join(ROOT, "packages", "angelos-suite", "rootfs", "usr",
                           "share", "angelos", "backgrounds")
SOUNDS = os.path.join(ROOT, "packages", "angelos-suite", "rootfs", "usr",
                      "share", "angelos", "sounds")
VIDEO = os.path.join(BACKGROUNDS, "angelos-auriel.mp4")
SOUND = os.path.join(SOUNDS, "start.oga")

WIDTH, HEIGHT, FPS, SECONDS = 640, 360, 24, 12


def ffmpeg() -> str:
    candidate = os.environ.get("FFMPEG") or shutil.which("ffmpeg")
    if not candidate:
        raise SystemExit(
            "ffmpeg missing. Install it (pacman -S ffmpeg) or set FFMPEG=/path."
        )
    return candidate


def render_frames(directory: str) -> int:
    frames = FPS * SECONDS
    yy, xx = np.mgrid[0:HEIGHT, 0:WIDTH].astype(np.float32)
    x = xx / WIDTH
    y = yy / HEIGHT
    rng = np.random.default_rng(20261122)
    stars = [
        (rng.uniform(0, 1), rng.uniform(0, 1), rng.uniform(0.4, 1.0),
         rng.uniform(0, math.tau))
        for _ in range(140)
    ]

    def gauss(cx: float, cy: float, sx: float, sy: float) -> np.ndarray:
        return np.exp(-(((x - cx) / sx) ** 2 + ((y - cy) / sy) ** 2))

    for index in range(frames):
        t = index / frames
        base = (0.020 + 0.030 * (1 - y))[:, :, None] * np.array(
            [0.55, 0.35, 1.0], dtype=np.float32
        )
        image = np.repeat(base, 1, axis=1)

        for k, (amp, sy, c1, c2) in enumerate(
            [
                (0.24, 0.20, (0.42, 0.16, 0.95), (0.95, 0.35, 0.72)),
                (0.18, 0.14, (0.12, 0.55, 0.85), (0.55, 0.30, 0.95)),
            ]
        ):
            phase = math.tau * (t * (1 if k == 0 else -1))
            cy = (0.55 if k == 0 else 0.42) + 0.10 * math.sin(phase)
            band = amp * gauss(0.5 + 0.08 * math.sin(phase + 0.7), cy, 0.62, sy)
            band *= 0.75 + 0.25 * np.sin(x * math.tau * 1.5 + phase * 2)
            image += band[:, :, None] * np.array(c1, dtype=np.float32) * 0.55
            image += (amp * 0.5 * gauss(0.42, cy - 0.06, 0.30, sy * 0.55))[
                :, :, None
            ] * np.array(c2, dtype=np.float32)

        for sx, sy, brightness, phase in stars:
            twinkle = 0.55 + 0.45 * math.sin(math.tau * t * 2 + phase)
            image += (brightness * 0.55 * twinkle * gauss(sx, sy, 0.0022, 0.0038))[
                :, :, None
            ] * np.array([0.85, 0.80, 1.0], dtype=np.float32)

        vignette = np.clip(1.15 - 0.9 * ((x - 0.5) ** 2 + (y - 0.5) ** 2), 0, 1)
        image *= vignette[:, :, None]
        image = np.clip(image, 0, 1)
        pixels = (np.power(image, 0.92) * 255).astype(np.uint8)
        Image.fromarray(pixels, "RGB").save(
            os.path.join(directory, f"f{index:04d}.png"), compress_level=1
        )
    return frames


def render_video(binary: str, workdir: str) -> None:
    frames_dir = os.path.join(workdir, "frames")
    os.makedirs(frames_dir, exist_ok=True)
    count = render_frames(frames_dir)
    print(f"  · {count} frames rendered, ffmpeg encodes ...")
    os.makedirs(BACKGROUNDS, exist_ok=True)
    subprocess.run(
        [
            binary, "-hide_banner", "-loglevel", "error", "-y",
            "-framerate", str(FPS), "-i", os.path.join(frames_dir, "f%04d.png"),
            "-vf", "scale=1280:720:flags=lanczos,format=yuv420p",
            "-c:v", "libx264", "-preset", "slow", "-crf", "24",
            "-movflags", "+faststart", "-an", VIDEO,
        ],
        check=True,
    )


def render_sound(binary: str, workdir: str) -> None:
    sample_rate = 48000
    duration = 3.4
    n = np.arange(int(sample_rate * duration)) / sample_rate
    envelope = np.minimum(n / 0.06, 1.0) * np.exp(-n * 1.35)
    tone = np.zeros_like(n)
    for frequency, amplitude, delay in (
        (523.25, 0.45, 0.0),
        (783.99, 0.28, 0.06),
        (1046.5, 0.16, 0.12),
        (1567.98, 0.07, 0.18),
    ):
        shifted = np.maximum(n - delay, 0)
        decay = np.where(
            n >= delay,
            np.minimum(shifted / 0.05, 1.0) * np.exp(-shifted * 1.5),
            0,
        )
        tone += amplitude * decay * np.sin(
            math.tau * frequency * shifted + 0.2 * np.sin(math.tau * 5.5 * shifted)
        )

    shimmer = 0.06 * np.sin(math.tau * 2093 * n) * np.exp(-n * 2.2)
    signal = (tone + shimmer) * envelope
    signal /= max(1e-9, float(np.max(np.abs(signal))))
    signal *= 0.72

    left = signal.copy()
    right = np.concatenate(([0] * int(0.012 * sample_rate), signal))[: len(signal)]
    stereo = np.stack([left, right], axis=1)
    pcm = (np.clip(stereo, -1, 1) * 32767).astype("<i2")

    wav_path = os.path.join(workdir, "start.wav")
    with wave.open(wav_path, "wb") as handle:
        handle.setnchannels(2)
        handle.setsampwidth(2)
        handle.setframerate(sample_rate)
        handle.writeframes(pcm.tobytes())

    os.makedirs(SOUNDS, exist_ok=True)
    subprocess.run(
        [binary, "-hide_banner", "-loglevel", "error", "-y", "-i", wav_path,
         "-c:a", "libvorbis", "-q:a", "5", SOUND],
        check=True,
    )


def main() -> int:
    binary = ffmpeg()
    with tempfile.TemporaryDirectory(prefix="angelos-media-") as workdir:
        render_video(binary, workdir)
        render_sound(binary, workdir)
    for path in (VIDEO, SOUND):
        print(f"  ✓ {os.path.relpath(path, ROOT)} ({os.path.getsize(path)} Bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
