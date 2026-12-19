"""AngelVD - lightweight libVLC player with the AngelOS glass interface.

The package is split into three layers:

* ``core``        - player logic and playlist state (no GTK, no libVLC import)
* ``backend``     - libVLC 3 bindings through ctypes
* ``gtk_ui``      - GTK 3 window, glass styling, controls and input

``angel_colors`` holds the Dawn (color) and Mono (black/gray/white) themes,
``config`` reads ``~/.config/angelvd/config.conf`` and ``selftest`` runs the
checks that work without a display and without libVLC.
"""

__all__ = ["APP_NAME", "VERSION"]

APP_NAME = "AngelVD"
VERSION = "2.0"
