# AngelOS! desktop tools

Shared implementation for the `angel-shot`, `angel-record` and `angel-clip`
wrappers. The `angel` CLI forwards `angel screenshot`, `angel record` and
`angel clip` to these wrappers.

## Screenshots (`angel screenshot`, `angel-shot`)

Requires `grim`, `slurp` (region and window picker), `wl-clipboard` (copy) and
optionally `notify-send` from `libnotify` for notifications. When no
notification daemon is running the notification is skipped silently.

```
angel screenshot [region|screen|window] [--copy|--no-copy] [--dir DIR]
```

The image is saved as `AngelOS-Screenshot-<timestamp>.png` in
`$XDG_PICTURES_DIR/Screenshots` (normally `~/Pictures/Screenshots`) or in
`--dir`. The printed line on stdout is the saved path. Copy to the clipboard
is on by default; `--no-copy` disables it.

Key bindings in `hypr/conf/keybinds.lua`:

| Keys | Action |
| --- | --- |
| `PRINT` | region |
| `SUPER + PRINT` | full screen |
| `SUPER + SHIFT + PRINT` | active window |

## Screen recording (`angel record`, `angel-record`)

Requires `wf-recorder` and, for the default region mode, `slurp`.

```
angel record [toggle|start [region|screen|window]|stop|status]
```

`angel record` without a command toggles. A recording is written to
`AngelOS-<timestamp>.mp4` in `$XDG_VIDEOS_DIR/Captures` (normally
`~/Videos/Captures`). The recorder runs in the background; its PID and output
path are kept in `$XDG_RUNTIME_DIR/angelos/record.json`. `stop` sends SIGINT so
`wf-recorder` finalizes the MP4 file.

Key binding: `SUPER + SHIFT + R` toggles a region recording.

## Clipboard history (`angel clip`, `angel-clip`)

Requires `cliphist`, `wl-clipboard`, `fzf`.

```
angel clip [list [QUERY] | clear | watch]
```

`angel clip [QUERY]` shows the history in `fzf` and copies the selected entry
back to the clipboard. `angel clip clear` runs `cliphist wipe`. `angel clip
watch` runs `wl-paste --watch cliphist store` and uses a lock file in
`$XDG_RUNTIME_DIR/angelos/clip-watch.lock` so only one watcher runs per
session. `hypr/conf/autostart.lua` starts it with Hyprland.

## Tests

```
python3 -m unittest discover -s packages/angelos-suite/rootfs/usr/share/angelos/tools/tests -v
```

The tests use stub executables on `PATH`; they do not need Hyprland or a
Wayland session.
