#!/usr/bin/env python3
"""Tests for the single color-mode resolution (Color/Dawn vs Mono)."""

from __future__ import annotations

import importlib.util
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
COLORS_PY = ROOT / "packages/angelos-suite/rootfs/usr/share/angelos/shell/angel_colors.py"

failures = 0
total = 0


def check(name: str, condition: bool, detail: str = "") -> None:
    global failures, total
    total += 1
    if condition:
        print(f"ok   {name}")
    else:
        failures += 1
        print(f"FAIL {name}{': ' + detail if detail else ''}")


def load_colors():
    spec = importlib.util.spec_from_file_location("angelos_colors", COLORS_PY)
    module = importlib.util.module_from_spec(spec)
    sys.modules["angelos_colors"] = module
    spec.loader.exec_module(module)
    return module


def main() -> int:
    colors = load_colors()

    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        user = base / "settings.conf"
        system = base / "terminal.conf"
        missing_user = base / "missing-user.conf"
        missing_system = base / "missing-system.conf"

        def env(user_path=user, system_path=system, mode=None):
            data = {
                "ANGEL_THEME_USER_CONF": str(user_path),
                "ANGEL_THEME_SYSTEM_CONF": str(system_path),
            }
            if mode is not None:
                data["ANGELOS_COLOR_MODE"] = mode
            return data

        # Missing files -> default (Dawn / color).
        check("missing files -> color", colors.resolve_mode(env(missing_user, missing_system)) == "color")

        # No key -> default.
        user.write_text("THEME=preset\n", encoding="utf-8")
        system.write_text("# no mode\n", encoding="utf-8")
        check("missing key -> color", colors.resolve_mode(env()) == "color")

        # User overrides system.
        user.write_text("COLOR_MODE=color\n", encoding="utf-8")
        system.write_text("COLOR_MODE=mono\n", encoding="utf-8")
        check("user color overrides system mono", colors.resolve_mode(env()) == "color")

        # Env overrides user and system.
        check("env mono overrides user color", colors.resolve_mode(env(mode="mono")) == "mono")
        check("env color overrides user mono", colors.resolve_mode(env(mode="color")) == "color")
        check("empty env falls through to user", colors.resolve_mode(env(mode="   ")) == "color")

        # User mono wins over system color.
        user.write_text("COLOR_MODE=mono\n", encoding="utf-8")
        system.write_text("COLOR_MODE=color\n", encoding="utf-8")
        check("user mono overrides system color", colors.resolve_mode(env()) == "mono")

        # Empty user key falls through to system.
        user.write_text("COLOR_MODE=\n", encoding="utf-8")
        system.write_text("COLOR_MODE=mono\n", encoding="utf-8")
        check("empty user key falls through to system", colors.resolve_mode(env()) == "mono")

        # Empty values everywhere -> default color.
        user.write_text("COLOR_MODE=\n", encoding="utf-8")
        system.write_text("COLOR_MODE=\n", encoding="utf-8")
        check("empty value everywhere -> color", colors.resolve_mode(env()) == "color")

        # Aliases and unknown values.
        user.write_text("COLOR_MODE=dawn\n", encoding="utf-8")
        check("dawn alias -> color", colors.resolve_mode(env(system_path=missing_system)) == "color")
        for alias in ("colour", "COLOR", " Color ", '"colour"'):
            user.write_text(f"COLOR_MODE={alias}\n", encoding="utf-8")
            check(f"color alias {alias!r} -> color", colors.resolve_mode(env(system_path=missing_system)) == "color")
        for alias in ("bw", "b&w", "black", "gray", "grey", "grayscale", "greyscale", "MONO", "black-grayscale-white"):
            user.write_text(f"COLOR_MODE={alias}\n", encoding="utf-8")
            check(f"mono alias {alias!r} -> mono", colors.resolve_mode(env(system_path=missing_system)) == "mono")
        for unknown in ("neon", "42", "truecolor"):
            user.write_text(f"COLOR_MODE={unknown}\n", encoding="utf-8")
            check(f"unknown mode {unknown!r} -> mono", colors.resolve_mode(env(system_path=missing_system)) == "mono")
        check("unknown env -> mono", colors.resolve_mode(env(mode="bogus")) == "mono")

        # Normalization helpers.
        check("normalize color", colors.normalize_mode("color") == "color")
        check("normalize colour", colors.normalize_mode("colour") == "color")
        check("normalize dawn", colors.normalize_mode("dawn") == "color")
        check("normalize unknown -> mono", colors.normalize_mode("bogus") == "mono")
        check("normalize empty -> color", colors.normalize_mode("") == "color")

        # Palettes: Dawn has hues, Mono is black-gray-white only.
        dawn = colors.palette("color")
        mono = colors.palette("mono")
        check("Dawn sky is blue", dawn["sky"].upper() == "#8EC5FF")
        check("Dawn has colored accents", dawn["ok"].upper() != dawn["bg"].upper())
        gray_ok = True
        for role, value in mono.items():
            r, g, b = colors.hex_to_rgb(value)
            if not (r == g == b):
                gray_ok = False
                break
        check("Mono palette is grayscale", gray_ok, str(mono))
        check("unknown palette mode -> mono", colors.palette("bogus") == mono)
        check("Style unknown mode -> mono", colors.Style.create(tty=False, mode="bogus").mode == "mono")
        check("Style color mode -> color", colors.Style.create(tty=False, mode="colour").mode == "color")

        # Depth handling still works.
        check("depth NO_COLOR -> none", colors.resolve_depth({"NO_COLOR": "1"}, tty=True) == "none")
        check("depth truecolor", colors.resolve_depth({"TERM": "xterm-256color", "COLORTERM": "truecolor"}, tty=True) == "truecolor")
        check("depth 256", colors.resolve_depth({"TERM": "xterm-256color"}, tty=True) == "256")
        check("depth 16", colors.resolve_depth({"TERM": "xterm"}, tty=True) == "16")

    print(f"\n{total} checks, {failures} failures")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
