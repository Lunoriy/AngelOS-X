# Angel Player (angelvd)

Angel Player is the AngelOS glass media player, started by `angelvd` or
`angel glass`, with the launcher entry `Angel Player`. It replaces the older
`AngelVD TUI` player. VLC stays the Arch package (`libvlc` and
the VLC plugin packages); AngelVD adds its own front end: a translucent
"liquid glass" window, a small control bar and plain libVLC bindings through
ctypes. No VLC binary is started and there is no Qt/VLC window.

The older terminal player (`/usr/local/bin/angelVD`, `/usr/share/angelos/tui/`,
`angel vd`, launcher entry `AngelVD TUI`) stays in place. `angelvd`
(lowercase) is the graphical glass player; `angelVD` and `angel vd` start the
terminal player.

## Layers

| File | Role |
| --- | --- |
| `core.py` | Player state, playlist, input keys, overlay timing. No GTK, no libVLC. |
| `backend.py` | libVLC 3 bindings via ctypes (`libvlc.so.5`); video embeds via `libvlc_media_player_set_xwindow`. |
| `gtk_ui.py` | GTK 3 window, glass CSS, controls, playlist, menus, drag and drop. |
| `angel_colors.py` | Theme object `THEMES` with `dawn` (color) and `mono` (black/gray/white) plus the CSS builder. |
| `config.py` | Reads `~/.config/angelvd/config.conf` and `~/.config/angelos/settings.conf`. |
| `selftest.py` | Unit checks with a stub backend and a stub libVLC library. |

## Packages

`libvlc`, `vlc-plugins-base`, `vlc-plugins-extra`, `vlc-plugins-video-output`,
`vlc-plugin-pulse`, `gtk3`, `python-gobject`, `python-cairo`.
They are listed in `profile/packages.x86_64` and
`usr/share/angelos/install/packages`. `python-vlc` is not in the Arch repos,
so the libVLC API is bound directly.

## Window and theme

* The window uses an RGBA visual. The window background and control bars are
  translucent (`GLASS_ALPHA`), with rounded corners (`CORNER_RADIUS`). Text is
  opaque: there is no whole-window opacity, so text stays sharp.
* Hyprland blur (`decoration.blur`, enabled globally) blurs what is behind the
  translucent areas. The window rule `angelos-angelvd-glass` in
  `~/.config/hypr/conf/rules.lua` makes `angelvd` float, centered, at 68%.
* The video area is opaque black. Fullscreen removes the border radius, makes
  the window solid black and hides every control.
* `PALETTE=auto` follows the AngelOS theme: a colorful `theme.conf` selects
  Dawn (with its colors merged in), the monochrome preset selects Mono.
  `--palette dawn` and `--palette mono` override this.

Video is rendered into an X11 window id. Under Hyprland that is XWayland, so
the launcher sets `GDK_BACKEND=x11` before GTK starts.

## Keys

| Key | Action |
| --- | --- |
| Space | Play / Pause |
| Left / Right | Seek by `SEEK_STEP` seconds (Shift: 30 seconds) |
| Up / Down | Volume by `VOLUME_STEP` percent |
| F | Fullscreen toggle (opaque, no UI) |
| M | Mute toggle |
| Esc | Leave fullscreen; press again to close the player |
| N / P | Next / previous playlist item |
| O / Ctrl+O | Open file |
| U | Open URL |

Mouse movement shows the controls; while playing they hide after
`OVERLAY_TIMEOUT` seconds. Files and `text/uri-list` payloads can be dropped
onto the window; the first dropped item plays and the rest join the playlist.

## Usage

```
angel glass [options] [SOURCE ...]
angelvd [options] [SOURCE ...]
  --fullscreen        start in fullscreen without UI
  --subtitle FILE     external subtitle for the first item
  --volume 0-100      start volume
  --speed 0.25-4      playback speed
  --palette auto|dawn|mono|color
  --selftest          run the core checks without a display
```

## Checks

```
PYTHONPATH=packages/angelos-suite/rootfs/usr/share/angelos python3 -m angelvd --selftest
```

The self test covers the player core (state, seeking, volume, tracks, keys,
overlay timer, playlist, drag payload parsing), the ctypes bindings against a
stub shared library, config loading and the palette/CSS builder. Playback,
embedding, transparency, blur and fullscreen need a real Hyprland session with
libVLC and were not verified here.
