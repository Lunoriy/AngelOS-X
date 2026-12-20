# AngelOS! Launcher

Compact app launcher and overview overlay for the Hyprland session. Built with
GTK 3, PyGObject and gtk-layer-shell, in the Liquid Glass style of the top bar.
Hyprland blurs the layer surface; the GTK CSS supplies the milky translucent
fill, rounded corners and sharp text.

## Files

| Path | Purpose |
| --- | --- |
| `/usr/local/bin/angel-launcher` | Starter (also `angel launcher`, `launcher` alias) |
| `/usr/share/angelos/launcher/launcher.py` | CLI entry (`--selftest`, `--print-apps`, `--print-favorites`, `--print-theme`) |
| `/usr/share/angelos/launcher/launcher_core.py` | Pure core: .desktop parser, fixed actions, scoring/filter, launch argv |
| `/usr/share/angelos/launcher/file_search.py` | Pure Python file/folder search (`os.walk`, depth/limit/time limit, no index) |
| `/usr/share/angelos/launcher/launcher_theme.py` | Palette (Dawn/Mono + themes) and GTK CSS (no GTK import) |
| `/usr/share/angelos/launcher/launcher_ui.py` | GTK 3 layer-shell overlay: search, result list and preview |
| `/usr/share/angelos/launcher/monitors.py` | Loader for the shared `monitors/monitor.py` helper |
| `/usr/share/angelos/launcher/tests/test_launcher.py` | Unit tests for parsing, scoring, theme and argv building |

## Usage

- Open with `SUPER + Space`, `angel launcher`, or `angel-launcher`.
- Type to filter live. The list shows fixed AngelOS! actions (Open Terminal,
  Files, AngelVD TUI, Settings, Network, Bluetooth, Lock, Logout, Reboot, Shutdown),
  applications from `.desktop` files, and a "Run command" row for the typed
  text.
- `Up`/`Down` move the selection, `Enter` starts the selection in the
  background and closes the overlay, `Esc` or a click outside closes it.
- When a non-empty query has no app hit, the launcher also searches files and
  folders below `$HOME` (`angel-find`, no index). Results appear in a separate
  `Files` section after a 200 ms delay in a background thread; a new keystroke
  cancels the running search.
- On a file/folder hit: `Enter` opens it with `xdg-open`, `Ctrl+Enter` opens
  its folder in yazi (`angel-files <folder>`), `Shift+Enter` copies the path.
  If the search reaches its 2 s time limit, the launcher shows an English
  notice and keeps the partial results.
- The `.desktop` entries `angelvd.desktop` (`Angel Player`, glass GUI) and
  `angelvd-tui.desktop` (`AngelVD TUI`, terminal) provide the two player apps.
- `.desktop` entries follow `Name`, `Icon`, `Exec`, `Terminal`, `NoDisplay`,
  `Hidden` and `TryExec`. Field codes (`%f`, `%U`, …) are stripped. Icons are
  text glyphs; no icon library is required.
- Favorites are read from `~/.config/angelos/launcher-favorites` (one desktop
  ID per line). They are listed first and get a score boost.

## Theme

`COLOR_MODE=color` (Dawn) uses the Dawn palette from `angel_colors.py`; a
non-default theme from `/usr/share/angelos/themes/<name>/theme.conf` overrides
it. `COLOR_MODE=mono` uses Black-Grayscale-White. All colors come from
`launcher_theme.py`.

## Hyprland

Layer-shell namespace: `angelos-launcher`. `conf/rules.lua` adds a
`hl.layer_rule` with `blur = true`, `ignore_alpha = 0.08` and `no_anim = true`.
`conf/keybinds.lua` binds `SUPER + Space` to `angel-launcher`. The launcher is
a single-shot command; no autostart entry is needed.

## Multi-monitor and scale

The launcher asks `hyprctl -j monitors` for the focused output (fallback: the
primary output), maps it to the GDK monitor at the same logical centre and
calls `GtkLayerShell.set_monitor` with it. Panel width, list height, fonts and
spacings follow the focused monitor scale (`monitors/monitor.py: bar_metrics`).

## Packages

`gtk3`, `python-gobject`, `gtk-layer-shell` (Arch `extra`).

## Tests

```
angel-launcher --selftest
# or
PYTHONPATH=packages/angelos-suite/rootfs/usr/share/angelos/launcher \
  python3 packages/angelos-suite/rootfs/usr/share/angelos/launcher/tests/test_launcher.py -v
```
