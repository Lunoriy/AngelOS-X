"""Load the shared AngelOS! monitor helper (../monitors/monitor.py)."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

_CANDIDATES = (
    Path(__file__).resolve().parent.parent / "monitors" / "monitor.py",
    Path("/usr/share/angelos/monitors/monitor.py"),
)
_module = None


def load():
    global _module
    if _module is not None:
        return _module
    for candidate in _CANDIDATES:
        if not candidate.is_file():
            continue
        spec = importlib.util.spec_from_file_location("angelos_monitor", candidate)
        if spec is None or spec.loader is None:
            continue
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        _module = module
        return _module
    raise ImportError("angelos monitors/monitor.py not found")
