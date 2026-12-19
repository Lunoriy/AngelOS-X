"""Capture QEMU display screenshots through the HMP monitor and save PNG files."""
from __future__ import annotations

import time
from pathlib import Path


class CaptureError(RuntimeError):
    """Raised when a screenshot cannot be taken or converted."""


def check_pillow() -> None:
    """Fail early with a clear message when Pillow is not installed."""
    try:
        import PIL  # noqa: F401
    except ImportError as exc:  # pragma: no cover - depends on host packages
        raise RuntimeError(
            "Pillow is not installed (install the 'python3-pil' package)"
        ) from exc


class Capture:
    """Takes screenshots from the running QEMU display."""

    def __init__(self, vm, out: Path) -> None:
        self.vm = vm
        self.screens = out / "screens"
        self.screens.mkdir(parents=True, exist_ok=True)

    def capture(self, name: str, *, settle: float = 0.5) -> str:
        """Take a screendump, convert the PPM to PNG and return the file name."""
        filename = name if name.endswith(".png") else f"{name}.png"
        png = self.screens / filename
        ppm = self.screens / f"{Path(filename).stem}.ppm"
        ppm.unlink(missing_ok=True)

        self.vm.monitor(f"screendump {ppm}")
        if not self._wait_for_ppm(ppm):
            raise CaptureError(f"screendump produced no file for {filename}")
        if settle:
            time.sleep(settle)

        try:
            from PIL import Image
            with Image.open(ppm) as image:
                image.load()
                image.save(png, "PNG")
        except Exception as exc:  # Pillow or image conversion error
            ppm.unlink(missing_ok=True)
            raise CaptureError(f"PPM -> PNG conversion failed for {filename}: {exc}") from exc

        ppm.unlink(missing_ok=True)
        if not png.is_file() or png.stat().st_size == 0:
            raise CaptureError(f"PNG file is empty for {filename}")
        return filename

    @staticmethod
    def _wait_for_ppm(ppm: Path, timeout: float = 5.0) -> bool:
        """Wait until the PPM file exists and its size stops changing."""
        deadline = time.time() + timeout
        last_size = -1
        while time.time() < deadline:
            if ppm.is_file():
                size = ppm.stat().st_size
                if size > 0 and size == last_size:
                    return True
                last_size = size
            time.sleep(0.1)
        return ppm.is_file() and ppm.stat().st_size > 0
