"""Capture QEMU display screenshots (QMP primary, HMP monitor fallback) to PNG."""
from __future__ import annotations

import struct
import time
from datetime import datetime, timezone
from pathlib import Path

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
MIN_WIDTH = 320
MIN_HEIGHT = 200


class CaptureError(RuntimeError):
    """Raised when a screenshot cannot be taken, converted or is blank."""


def check_pillow() -> None:
    """Fail early with a clear message when Pillow is not installed."""
    try:
        import PIL  # noqa: F401
    except ImportError as exc:  # pragma: no cover - depends on host packages
        raise RuntimeError(
            "Pillow is not installed (install the 'python3-pil' package)"
        ) from exc


def _png_header_size(data: bytes) -> tuple[int, int]:
    """Read width/height from a PNG IHDR chunk using only the stdlib."""
    if len(data) < 24 or data[12:16] != b"IHDR":
        raise CaptureError("PNG header is missing IHDR")
    width, height = struct.unpack(">II", data[16:24])
    return int(width), int(height)


def check_png(path: Path) -> dict:
    """Validate a PNG file and return its manifest metadata.

    A file is non-empty when it is a real PNG with a plausible resolution and
    not a single uniform colour (blank/black frame).
    """
    path = Path(path)
    if not path.is_file():
        raise CaptureError(f"PNG file missing: {path.name}")
    size = path.stat().st_size
    if size <= 0:
        raise CaptureError(f"PNG file is empty: {path.name}")
    with open(path, "rb") as handle:
        head = handle.read(24)
    if not head.startswith(PNG_SIGNATURE):
        raise CaptureError(f"{path.name} is not a PNG file")
    width, height = _png_header_size(head)

    try:
        from PIL import Image
    except ImportError:  # pragma: no cover - depends on host packages
        Image = None  # type: ignore[assignment]

    if Image is not None:
        try:
            with Image.open(path) as image:
                image.load()
                width, height = image.size
                lo, hi = image.convert("L").getextrema()
        except Exception as exc:
            raise CaptureError(f"PNG check failed for {path.name}: {exc}") from exc
        non_empty = width >= MIN_WIDTH and height >= MIN_HEIGHT and lo != hi
        detail = f"uniform={lo == hi}"
    else:
        # Without Pillow, rely on dimensions and payload size.
        non_empty = width >= MIN_WIDTH and height >= MIN_HEIGHT and size > 1024
        detail = "pillow missing; size heuristic"

    info = {
        "file": path.name,
        "width": width,
        "height": height,
        "resolution": f"{width}x{height}",
        "bytes": size,
        "non_empty": bool(non_empty),
    }
    if not non_empty:
        raise CaptureError(
            f"PNG is blank or too small: {path.name} ({width}x{height}, {detail})"
        )
    return info


def frame_difference(first, second) -> float:
    """Return a 0..1 difference between two PIL images (downsampled grayscale)."""
    from PIL import Image

    size = (64, 40)
    left = first.convert("L").resize(size).tobytes()
    right = second.convert("L").resize(size).tobytes()
    if not left:
        return 1.0
    total = sum(abs(a - b) for a, b in zip(left, right))
    return total / (len(left) * 255.0)


class Capture:
    """Takes screenshots from the running QEMU display."""

    def __init__(self, vm, out: Path) -> None:
        self.vm = vm
        self.screens = Path(out)
        self.screens.mkdir(parents=True, exist_ok=True)
        self.last_info: dict = {}

    def _grab_ppm(self, ppm: Path) -> str:
        """Ask QEMU for a screendump; QMP first, HMP monitor as fallback."""
        ppm.unlink(missing_ok=True)
        used = "hmp"
        qmp = getattr(self.vm, "qmp", None)
        if qmp is not None:
            try:
                qmp.screendump(ppm)
                if self._wait_for_ppm(ppm):
                    return "qmp"
            except Exception:
                pass
            ppm.unlink(missing_ok=True)
        self.vm.monitor(f"screendump {ppm}")
        if not self._wait_for_ppm(ppm):
            raise CaptureError(f"screendump produced no file for {ppm.name}")
        return used

    def capture(self, name: str, *, settle: float = 0.0) -> str:
        """Take a screendump, convert the PPM to PNG and return the file name."""
        filename = name if name.endswith(".png") else f"{name}.png"
        png = self.screens / filename
        ppm = self.screens / f"{Path(filename).stem}.ppm"
        ppm.unlink(missing_ok=True)
        png.unlink(missing_ok=True)

        self._grab_ppm(ppm)
        if settle > 0:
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

        info = check_png(png)
        info["time"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.last_info = info
        return filename

    def probe(self):
        """Grab one frame as a PIL image without saving it (for image compare)."""
        try:
            from PIL import Image
        except ImportError:
            return None
        ppm = self.screens / ".probe.ppm"
        try:
            self._grab_ppm(ppm)
            with Image.open(ppm) as image:
                image.load()
                return image.convert("RGB").copy()
        except Exception:
            return None
        finally:
            ppm.unlink(missing_ok=True)

    def capture_until_stable(self, name: str, *, timeout: float = 8.0,
                             interval: float = 0.6,
                             tolerance: float = 0.002) -> str:
        """Wait until two frames are nearly identical, then capture the scene."""
        try:
            from PIL import Image  # noqa: F401
            have_pil = True
        except ImportError:
            have_pil = False
        if have_pil:
            deadline = time.time() + max(0.0, timeout)
            previous = self.probe()
            while previous is not None and time.time() < deadline:
                time.sleep(interval)
                current = self.probe()
                if current is None:
                    break
                try:
                    if frame_difference(previous, current) <= tolerance:
                        break
                finally:
                    previous = current
        return self.capture(name)

    @staticmethod
    def _wait_for_ppm(ppm: Path, timeout: float = 5.0) -> bool:
        """Wait until the PPM file exists and its size stops changing."""
        deadline = time.time() + timeout
        last_size = -1
        stable = 0
        while time.time() < deadline:
            if ppm.is_file():
                size = ppm.stat().st_size
                if size > 0 and size == last_size:
                    stable += 1
                    if stable >= 2:
                        return True
                else:
                    stable = 0
                last_size = size
            time.sleep(0.1)
        return ppm.is_file() and ppm.stat().st_size > 0
