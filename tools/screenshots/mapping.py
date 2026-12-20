"""Scene -> documentation image mapping (README and docs/images).

Only images that a real run produced (manifest.json, status PASS, non_empty)
are published. The README section uses these entries and only includes images
that really exist.
"""
from __future__ import annotations

README_START = "<!-- screenshots:start -->"
README_END = "<!-- screenshots:end -->"

# (scene name in the report, file name under docs/images/, README caption)
README_IMAGES = (
    ("boot splash (static AngelBoot, angelos.boot=installer)",
     "boot-splash.png", "AngelOS! boot splash"),
    ("desktop (top bar)", "desktop.png", "Desktop with the top bar"),
    ("shell (kitty)", "shell.png", "Shell (kitty)"),
    ("terminal (glass, kitty + blur)", "terminal-glass.png",
     "Glass terminal (kitty + blur)"),
    ("tiling (multiple windows)", "tiling.png", "Tiled windows"),
    ("control center (bar dropdown)", "control-center.png", "Control center"),
    ("app launcher (SUPER+Space)", "app-launcher.png", "App launcher"),
    ("Firefox", "firefox.png", "Firefox"),
    ("Angel Player (glass, angelvd)", "angelplayer.png", "Angel Player"),
    ("AngelOS VLC (glass controller)", "angel-vlc.png",
     "AngelOS VLC controller"),
    ("AngelVD TUI (angelVD)", "angelvd.png", "AngelVD TUI"),
    ("Yazi file manager", "yazi.png", "Yazi file manager"),
    ("image viewer (mpv)", "image-viewer.png", "Image viewer"),
    ("settings (angel settings)", "settings.png", "Settings"),
    ("installer screen (angelos.boot=installer, tty1)",
     "installer.png", "Offline installer"),
)

IMAGE_FILES = {scene: filename for scene, filename, _caption in README_IMAGES}
