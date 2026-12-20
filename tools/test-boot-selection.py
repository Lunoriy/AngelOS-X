#!/usr/bin/env python3
"""Tests for the single boot display path selector (angel-boot-video)."""

from __future__ import annotations

import os
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "packages/angelos-suite/rootfs/usr/local/bin/angel-boot-video"

failures = 0


def check(name: str, condition: bool, detail: str = "") -> None:
    global failures
    if condition:
        print(f"ok   {name}")
    else:
        failures += 1
        print(f"FAIL {name}{': ' + detail if detail else ''}")


class Fixture:
    def __init__(self, base: Path) -> None:
        self.base = base
        self.boot_conf = base / "boot.conf"
        self.video_conf = base / "boot-video.conf"
        self.cmdline = base / "cmdline"
        self.asset = base / "boot.mp4"
        self.drm = base / "dri-card0"
        self.mpv_log = base / "mpv.log"
        self.mpv = base / "mpv"
        self.boot_conf.write_text("BOOT_MODE=normal\n", encoding="utf-8")
        self.asset.write_bytes(b"fake video")
        self.drm.write_text("", encoding="utf-8")
        self.cmdline.write_text("root=UUID=test rw quiet angelos.boot=normal\n", encoding="utf-8")
        self.mpv.write_text(
            "#!/usr/bin/env bash\n"
            f"printf '%s\\n' \"$*\" > {self.mpv_log}\n"
            "exit 0\n",
            encoding="utf-8",
        )
        self.mpv.chmod(0o755)
        self.write_video_conf()

    def write_video_conf(self, **overrides: str) -> None:
        values = {
            "BOOT_VIDEO": "on",
            "BOOT_VIDEO_FILE": str(self.asset),
            "BOOT_VIDEO_FALLBACK": "on",
            "BOOT_VIDEO_TIMEOUT": "8",
            "BOOT_VIDEO_AUDIO": "off",
        }
        values.update(overrides)
        self.video_conf.write_text(
            "".join(f"{key}={value}\n" for key, value in values.items()),
            encoding="utf-8",
        )

    def env(self, **overrides: str) -> dict[str, str]:
        env = dict(os.environ)
        env.update(
            {
                "ANGEL_BOOT_CONF": str(self.boot_conf),
                "ANGEL_BOOT_VIDEO_CONF": str(self.video_conf),
                "ANGELBOOT_CMDLINE_FILE": str(self.cmdline),
                "ANGELBOOT_VIDEO_DRM": str(self.drm),
                "MPV": str(self.mpv),
            }
        )
        env.update(overrides)
        return env

    def run(self, *args: str, **overrides: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["bash", str(SCRIPT), *args],
            env=self.env(**overrides),
            capture_output=True,
            text=True,
        )


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        fx = Fixture(base)

        # Video ready and selected.
        out = fx.run("--mode")
        check("video ready -> --mode video", out.returncode == 0 and out.stdout.strip() == "video", out.stdout + out.stderr)
        check("video ready -> --selected 0", fx.run("--selected").returncode == 0)
        check("video ready -> --splash 1", fx.run("--splash").returncode == 1)
        check("video ready -> --check 0", fx.run("--check").returncode == 0)

        out = fx.run("play")
        check("play returns 0", out.returncode == 0, out.stderr)
        called = fx.mpv_log.read_text(encoding="utf-8") if fx.mpv_log.exists() else ""
        check(
            "play calls mpv on DRM with timeout",
            "--vo=drm" in called and f"--drm-device={fx.drm}" in called and "--length=8" in called,
            called,
        )
        check("play passes asset", str(fx.asset) in called, called)
        check("play mutes audio when BOOT_VIDEO_AUDIO=off", "--no-audio" in called, called)

        # BOOT_VIDEO_AUDIO=on -> mpv runs with audio.
        fx.mpv_log.unlink(missing_ok=True)
        fx.write_video_conf(BOOT_VIDEO_AUDIO="on")
        out = fx.run("play")
        called = fx.mpv_log.read_text(encoding="utf-8") if fx.mpv_log.exists() else ""
        check("audio on play returns 0", out.returncode == 0, out.stderr)
        check("audio on omits --no-audio", called.strip() != "" and "--no-audio" not in called, called)
        fx.write_video_conf()

        # BOOT_VIDEO=off -> splash, no mpv call.
        fx.mpv_log.unlink(missing_ok=True)
        fx.write_video_conf(BOOT_VIDEO="off")
        check("BOOT_VIDEO=off -> splash", fx.run("--mode").stdout.strip() == "splash")
        check("BOOT_VIDEO=off -> --selected 1", fx.run("--selected").returncode == 1)
        check("BOOT_VIDEO=off -> --splash 0", fx.run("--splash").returncode == 0)
        out = fx.run("play")
        check("BOOT_VIDEO=off -> play is no-op", out.returncode == 0 and not fx.mpv_log.exists())

        # Missing asset with fallback on -> splash, play no-op.
        fx.write_video_conf(BOOT_VIDEO_FILE=str(base / "missing.mp4"))
        check("missing asset -> splash", fx.run("--mode").stdout.strip() == "splash")
        out = fx.run("play")
        check("missing asset fallback -> play exit 0", out.returncode == 0)
        # Fallback off -> non-zero play (splash still selected by --mode).
        fx.write_video_conf(BOOT_VIDEO_FILE=str(base / "missing.mp4"), BOOT_VIDEO_FALLBACK="off")
        check("missing asset fallback off -> splash", fx.run("--mode").stdout.strip() == "splash")
        check("missing asset fallback off -> play exit 3", fx.run("play").returncode == 3)

        # Missing mpv.
        fx.write_video_conf()
        check("missing mpv -> splash", fx.run("--mode", MPV=str(base / "no-mpv")).stdout.strip() == "splash")
        check("missing mpv -> --check 1", fx.run("--check", MPV=str(base / "no-mpv")).returncode == 1)

        # Missing DRM node.
        check(
            "missing drm -> splash",
            fx.run("--mode", ANGELBOOT_VIDEO_DRM=str(base / "no-drm")).stdout.strip() == "splash",
        )

        # Installer/recovery boot mode always uses the splash.
        for mode in ("installer", "recovery"):
            fx.cmdline.write_text(f"root=UUID=test angelos.boot={mode}\n", encoding="utf-8")
            check(f"angelos.boot={mode} -> splash", fx.run("--mode").stdout.strip() == "splash")
            fx.mpv_log.unlink(missing_ok=True)
            out = fx.run("play")
            check(f"angelos.boot={mode} -> play no-op", out.returncode == 0 and not fx.mpv_log.exists())
        fx.cmdline.write_text("root=UUID=test angelos.boot=normal\n", encoding="utf-8")

        # Safe graphics kernel parameters keep the splash and never call mpv.
        for param in ("nomodeset", "angelos.safe=1", "angelos.gpu=off", "angelos.gpu=none"):
            fx.cmdline.write_text(f"root=UUID=test {param}\n", encoding="utf-8")
            check(f"{param} -> splash", fx.run("--mode").stdout.strip() == "splash")
            fx.mpv_log.unlink(missing_ok=True)
            out = fx.run("play")
            check(f"{param} -> play no-op", out.returncode == 0 and not fx.mpv_log.exists())
        fx.cmdline.write_text("root=UUID=test angelos.boot=normal\n", encoding="utf-8")

        # Legacy layout: keys in boot.conf when boot-video.conf is absent.
        missing_video_conf = base / "no-video.conf"
        env_conf = {
            key: value
            for key, value in fx.env().items()
            if key != "ANGEL_BOOT_VIDEO_CONF"
        }
        env_conf["ANGEL_BOOT_VIDEO_CONF"] = str(missing_video_conf)
        fx.boot_conf.write_text(
            "BOOT_MODE=normal\n"
            "BOOT_VIDEO=on\n"
            f"BOOT_VIDEO_FILE={fx.asset}\n"
            "BOOT_VIDEO_FALLBACK=on\n"
            "BOOT_VIDEO_TIMEOUT=5\n",
            encoding="utf-8",
        )
        out = subprocess.run(
            ["bash", str(SCRIPT), "--mode"], env=env_conf, capture_output=True, text=True
        )
        check("legacy boot.conf keys -> video", out.returncode == 0 and out.stdout.strip() == "video", out.stdout + out.stderr)
        out = subprocess.run(
            ["bash", str(SCRIPT), "--status"], env=env_conf, capture_output=True, text=True
        )
        check(
            "legacy status shows path and details",
            "DISPLAY_PATH: video" in out.stdout and "BOOT_VIDEO: on" in out.stdout,
            out.stdout,
        )

    print(f"\n{failures} failures")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
