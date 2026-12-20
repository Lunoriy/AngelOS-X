# AngelOS! Bar

Top bar and GNOME-style control center for the Hyprland session. Built with
GTK 3, PyGObject and gtk-layer-shell. Hyprland blurs the layer surfaces; the
GTK CSS supplies the milky translucent fill, rounded corners and sharp text.

## Files

| Path | Purpose |
| --- | --- |
| `/usr/local/bin/angel-bar` | Starter (also `angel bar`) |
| `/usr/share/angelos/bar/bar.py` | CLI entry (`--selftest`, `--print-status`, `--print-theme`) |
| `/usr/share/angelos/bar/bar_ui.py` | GTK 3 layer-shell UI: bar, control center, calendar |
| `/usr/share/angelos/bar/bar_model.py` | Pure clock/date/calendar/status/notification/menu logic |
| `/usr/share/angelos/bar/bar_netbt.py` | nmcli/bluetoothctl backend + parsers for the Wi-Fi and Bluetooth panels |
| `/usr/share/angelos/bar/bar_theme.py` | Palette (Dawn/Mono + themes), scaled GTK CSS and `BAR_MONITOR` |
| `/usr/share/angelos/bar/monitors.py` | Loader for the shared `monitors/monitor.py` helper |
| `/usr/share/angelos/bar/bar_system.py` | Status probes and command execution |
| `/usr/share/angelos/bar/bar_notifications.py` | `org.freedesktop.Notifications` D-Bus service (Gio) |
| `/usr/share/angelos/bar/tests/test_bar.py` | Unit and self tests with stubs |

## Surfaces and Hyprland

Layer-shell namespaces: `angelos-bar` (top bar), `angelos-control` (control
center overlay), `angelos-calendar` (calendar overlay). `conf/rules.lua` adds a
`hl.layer_rule` with `blur = true`, `ignore_alpha = 0.08` and `no_anim = true`
for these namespaces. `conf/autostart.lua` starts `angel-bar`.

The bar reserves `bar_height + 2 * margin` (42 px at scale 1) as exclusive zone
at the top edge, so tiled windows never overlap it.

## Multi-monitor and scale

`BAR_MONITOR` in `settings.conf` selects the outputs (default `primary`):
`primary`, `all` (one bar per enabled output), `focused`, or an output name such
as `HDMI-A-1`. `ANGELOS_BAR_MONITOR` overrides the setting. Each bar maps its
Hyprland output to the GDK monitor at the same logical centre and calls
`GtkLayerShell.set_monitor`. Bar height, font sizes, paddings and radii come
from the real output scale (`monitors/monitor.py: bar_metrics`), so 1.5 or 2.0
scaling does not shrink the bar. `angel-monitors apply` (autostart) configures
a second monitor as extended (`MONITOR_LAYOUT=extended`) or mirrored
(`MONITOR_LAYOUT=mirror`).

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
  volume and brightness sliders (brightness only when a backlight exists),
  notifications (from the built-in notification service), Dawn/Mono switch and
  power actions (Lock, Log out, Restart, Power off).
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
PYTHONPATH=profile/airootfs/usr/share/angelos/monitors \
  python3 profile/airootfs/usr/share/angelos/monitors/tests/test_monitors.py -v
```
