# AngelOS! Bar

Top bar and GNOME-style control center for the Hyprland session. Built with
GTK 3, PyGObject and gtk-layer-shell. Hyprland blurs the layer surfaces; the
GTK CSS supplies the milky translucent fill, rounded corners and sharp text.

## Files

| Path | Purpose |
| --- | --- |
| `/usr/local/bin/angel-bar` | Starter (also `angel bar`) |
| `/usr/share/angelos/bar/bar.py` | CLI entry (`--selftest`, `--print-status`, `--print-theme`, `--volume ACTION`) |
| `/usr/share/angelos/bar/bar_ui.py` | GTK 3 layer-shell UI: bar, control center, calendar |
| `/usr/share/angelos/bar/bar_model.py` | Pure clock/date/calendar/status/notification/menu logic |
| `/usr/share/angelos/bar/bar_netbt.py` | nmcli/bluetoothctl backend + parsers for the Wi-Fi and Bluetooth panels |
| `/usr/share/angelos/bar/bar_audio.py` | PipeWire backend + parsers shared with the `angel audio` TUI |
| `/usr/share/angelos/bar/bar_theme.py` | Palette (Dawn/Mono + themes) and GTK CSS |
| `/usr/share/angelos/bar/bar_system.py` | Status probes and command execution |
| `/usr/share/angelos/bar/bar_notifications.py` | `org.freedesktop.Notifications` D-Bus service (Gio) |
| `/usr/share/angelos/bar/tests/test_bar.py` | Unit and self tests with stubs |

## Surfaces and Hyprland

Layer-shell namespaces: `angelos-bar` (top bar), `angelos-control` (control
center overlay), `angelos-calendar` (calendar overlay). `conf/rules.lua` adds a
`hl.layer_rule` with `blur = true`, `ignore_alpha = 0.08` and `no_anim = true`
for these namespaces. `conf/autostart.lua` starts `angel-bar`.

The bar reserves `BAR_HEIGHT + 2 * BAR_MARGIN` (42 px) as exclusive zone at the
top edge, so tiled windows never overlap it.

## Controls

- Left: workspaces from `hyprctl`, click switches workspace.
- Centre: time and date. Click opens the calendar overlay.
- Right: network, Bluetooth, volume and battery (only when a battery exists).
  Click toggles the control center.
- Control center: system info (load, memory, uptime), Wi-Fi/Bluetooth toggles,
  Wi-Fi status (SSID, signal, IP), Scan, network list, masked password entry,
  Connect/Disconnect; Bluetooth status (adapter, connected device), Scan,
  device list, Pair/Connect/Disconnect; TUI shortcuts (`angel settings`,
  `angel net`, `angel bt`, `angel audio`),
  audio section (default output and input, mute buttons, device switch,
  microphone mute and one volume slider per device; brightness only when a
  backlight exists), notifications (from the built-in notification service),
  Dawn/Mono switch and power actions (Lock, Log out, Restart, Power off).
- Media keys: `XF86AudioRaiseVolume`, `XF86AudioLowerVolume`, `XF86AudioMute`
  and `XF86AudioMicMute` call `angel-bar --volume up|down|mute|mic-mute`.
  The running bar applies the change through `wpctl` and shows the result for
  about two seconds; without a running bar the command calls `wpctl` directly.
- Click outside a panel or press Esc to close it.

## Color modes and themes

`COLOR_MODE=color` (Dawn) uses the Dawn palette from `angel_colors.py`; a
non-default theme from `/usr/share/angelos/themes/<name>/theme.conf` overrides
it. `COLOR_MODE=mono` uses Black-Grayscale-White. Setting changes are applied
within a few seconds. `BAR=off` (settings.conf) or `ANGELOS_BAR=off` disables
the bar.

## Packages

`gtk3`, `python-gobject`, `gtk-layer-shell`, `brightnessctl` (all in Arch
`extra`). Wi-Fi, Bluetooth, audio and Hyprland use the tools already shipped
(`nmcli`, `bluetoothctl`, `wpctl`, `hyprctl`).

## Tests

```
angel-bar --selftest
# or
PYTHONPATH=profile/airootfs/usr/share/angelos/bar \
  python3 profile/airootfs/usr/share/angelos/bar/tests/test_bar.py -v
```
