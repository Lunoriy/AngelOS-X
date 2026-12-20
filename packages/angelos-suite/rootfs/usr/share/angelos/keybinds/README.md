# AngelOS! Key Bindings Overview

Key binding overview for the Hyprland session. It reads the bindings from
`~/.config/hypr/conf/keybinds.lua` and shows them grouped as Windows,
Workspaces, Apps, System and Media. There is no second list: the group and the
label of each binding live in the inline comment of its `hl.bind()` line:

```lua
hl.bind(mod .. " + Q", hl.dsp.window.close()) -- @Windows: Close focused window
```

Add or change a binding in `keybinds.lua` and the terminal list, the JSON
output and the overlay follow.

## Files

| Path | Purpose |
| --- | --- |
| `/usr/local/bin/angel-keys` | Starter (also `angel keybinds`, `angel keys`) |
| `/usr/share/angelos/keybinds/keys.py` | CLI entry (`--json`, `--filter`, `--overlay`, `--text`, `--selftest`, `--print-theme`) |
| `/usr/share/angelos/keybinds/keys_model.py` | Pure core: parser, groups, availability check, filter, JSON, overlay rows, text output |
| `/usr/share/angelos/keybinds/keys_theme.py` | Palette (Dawn/Mono + themes) and GTK CSS (no GTK import) |
| `/usr/share/angelos/keybinds/keys_ui.py` | GTK 3 layer-shell overlay: filter entry and grouped list |
| `/usr/share/angelos/keybinds/tests/test_keys.py` | Unit tests for parser, filter, JSON, theme and overlay model |

## Usage

- `SUPER + /` or `angel-keys --overlay` opens the glass overlay.
- `angel keybinds` in a terminal prints the grouped list. `angel keybinds --json`
  prints the same data as JSON for tools. `--filter TEXT` keeps only bindings
  that match TEXT in the keys, label, command or group.
- `--config PATH` reads another `keybinds.lua`; `ANGELOS_KEYBINDS_CONFIG` sets
  the same path through the environment.
- In the overlay, typing filters the list. `Esc`, the close button or a click
  outside the card closes it. The layer surface covers the output with an
  exclusive keyboard grab, so keystrokes do not reach windows below.

## Missing commands

A binding whose command is not installed is still listed. It is marked as not
available in the terminal output (`[not available: <command>]`) and in the
overlay (`not installed: <command>`). The JSON field `available` is `false`
and `target` holds the missing program. Optional desktop apps
(`optional_app("firefox")`, ...) are marked with `optional: true`. Built-in
Hyprland actions such as window close or fullscreen have no command and are
always available.

Availability is checked against `PATH`. When the config lives in the
repository, the repository's `packages/angelos-suite/rootfs/usr/local/bin` is also checked.

## Theme

`COLOR_MODE=color` (Dawn) uses the Dawn palette from `angel_colors.py`; a
non-default theme from `/usr/share/angelos/themes/<name>/theme.conf` overrides
it. `COLOR_MODE=mono` uses Black-Grayscale-White. Colors, radii and the glass
fill match the top bar and the launcher (`keys_theme.py`).

## Hyprland

Layer-shell namespace: `angelos-keys`. `conf/rules.lua` adds a `hl.layer_rule`
with `blur = true`, `ignore_alpha = 0.08` and `no_anim = true`.
`conf/keybinds.lua` binds `SUPER + slash` to `angel-keys`. The overview is a
single-shot command; no autostart entry is needed.

## Packages

`gtk3`, `python-gobject`, `gtk-layer-shell` (Arch `extra`).

## Tests

```
angel-keys --selftest
# or
PYTHONPATH=profile/airootfs/usr/share/angelos/keys \
  python3 profile/airootfs/usr/share/angelos/keybinds/tests/test_keys.py -v
```
