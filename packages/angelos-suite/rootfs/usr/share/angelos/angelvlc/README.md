# AngelOS VLC (angel-vlc)

AngelOS VLC is VLC with the AngelOS liquid-glass interface, started by
`angel-vlc` or `angel vlc [FILE|URL ...]`, with the launcher entry
`AngelOS VLC`. VLC stays the Arch package; `angel-vlc` starts a dedicated VLC
process without VLC's own Qt interface (`--intf=dummy`) and controls playback
through the RC interface (`--extraintf=rc --rc-unix=<socket>`). VLC renders
the video window; the AngelOS window holds the controls, playlist and status.

## Layers

| File | Role |
| --- | --- |
| `core.py` | RC client (`VlcRcClient`), VLC process start, state polling, playlist parsing. No GTK. |
| `palette.py` | Mono (default, the AngelOS signature) and Dawn palettes plus the GTK CSS builder. |
| `gtk_ui.py` | GTK 3 glass window: now playing, controls, seek, volume, playlist, drag and drop. |
| `__main__.py` | Command line entry point and `--selftest`. |
| `selftest.py` | Unit checks with a fake RC server on a UNIX socket; no display or VLC needed. |

## Transparency and window rules

* VLC runs without its own interface, so only the video output window (class
  `vlc`) appears. The rule `angelos-vlc-glass` in
  `~/.config/hypr/conf/rules.lua` gives it blur, rounding 12 and opacity
  `0.88` (`0.84` inactive, `1.0` in fullscreen).
* The controller window (class `angel-vlc`) uses an RGBA visual, translucent
  rounded surfaces and opaque text. The rule `angelos-angel-vlc-glass` floats
  and centers it at 70% with blur, rounding 12 and opacity `0.96` (`0.94`
  inactive). Press `F` to toggle fullscreen for the VLC video window.
* The default palette is Mono (black, gray and white). `--palette auto`
  follows the AngelOS color mode (`ANGELOS_COLOR_MODE`, `COLOR_MODE` in
  `settings.conf`, then `/etc/angelos/terminal.conf`).

## Keys

| Key | Action |
| --- | --- |
| Space | Play / Pause |
| Left / Right | Seek by 5 seconds (Shift: 30 seconds) |
| Up / Down | Volume by 5 percent |
| M | Mute toggle |
| N / P | Next / previous playlist item |
| O / Ctrl+O | Open file |
| U | Open URL |
| F | Fullscreen toggle for the VLC video window |
| L | Playlist panel |

Files and `text/uri-list` payloads can be dropped onto the window. Opening a
file or URL replaces the playlist; drops append when the playlist is not empty.

## Usage

```
angel vlc [options] [SOURCE ...]
angel-vlc [options] [SOURCE ...]
  --palette auto|mono|dawn|color   theme palette (default: mono)
  --volume 0-100                   start volume (default: 80)
  --selftest                       run the core checks without a display
```

## Packages

`vlc` and the VLC plugin packages (`vlc-plugins-base`, `vlc-plugins-extra`,
`vlc-plugins-video-output`, `vlc-plugin-pulse`), plus `gtk3`, `python-gobject`
and `python-cairo` for the controller window. They are listed in
`profile/packages.x86_64` and `usr/share/angelos/install/packages`. The RC
client uses only the Python standard library.

## Checks

```
PYTHONPATH=packages/angelos-suite/rootfs/usr/share/angelos python3 -m angelvlc --selftest
```

The self test covers MRL conversion, RC playlist/status parsing, volume
scaling, the VLC command line, palette/CSS building and the RC client against
a fake oldrc server (including paused playback workarounds). Real VLC
playback, window embedding, transparency and Hyprland blur need a running
Hyprland session with VLC and were not verified here.
