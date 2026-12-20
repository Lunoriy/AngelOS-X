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
| `/usr/share/angelos/bar/bar_theme.py` | Palette (Dawn/Mono + themes), scaled GTK CSS and `BAR_MONITOR` |
| `/usr/share/angelos/bar/monitors.py` | Loader for the shared `monitors/monitor.py` helper |
| `/usr/share/angelos/bar/bar_system.py` | Status probes and command execution |
| `/usr/share/angelos/bar/bar_update.py` | Update state file reader, background check and background install |
| `/usr/share/angelos/bar/bar_update_ui.py` | Control center update panel mixin |
| `/usr/share/angelos/bar/bar_calendar_ui.py` | Calendar window and overlay control mixin |
| `/usr/share/angelos/bar/bar_notifications_ui.py` | Notification list mixin |
| `/usr/share/angelos/bar/bar_notifications.py` | `org.freedesktop.Notifications` D-Bus service (Gio) |
| `/usr/share/angelos/bar/tests/test_bar.py` | Unit and self tests with stubs |
| `/usr/share/angelos/bar/tests/test_update.py` | Update indicator tests with fake package data and a fake installer |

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
  audio section (default output and input, mute buttons, device switch,
  microphone mute and one volume slider per device; brightness only when a
  backlight exists), notifications (from the built-in notification service),
  Dawn/Mono switch, power profile (Saver / Balanced / Performance via
  `powerprofilesctl`, greyed out when the tool is missing) and power actions
  (Lock, Log out, Suspend, Restart, Power off). Every power action asks for
  confirmation first (Cancel / Confirm); Lock, Suspend and Power off use
  `loginctl` and `systemctl`.
- Media keys: `XF86AudioRaiseVolume`, `XF86AudioLowerVolume`, `XF86AudioMute`
  and `XF86AudioMicMute` call `angel-bar --volume up|down|mute|mic-mute`.
  The running bar applies the change through `wpctl` and shows the result for
  about two seconds; without a running bar the command calls `wpctl` directly.
- Battery: charge level, charging/discharging state and time to empty/full
  from `/sys/class/power_supply/BAT*`. Low-battery warnings use
  `BATTERY_WARN_THRESHOLD` (default 20) and `BATTERY_CRITICAL_THRESHOLD`
  (default 10) in `settings.conf` and fire once per threshold. Desktops
  without a battery show no battery icon and no warning.
- Brightness: the slider and the XF86MonBrightnessUp/Down keys use
  `brightnessctl`. The value is saved in `~/.config/angelos/brightness` and
  restored when the bar starts.
- Updates: the bar shows the update state (up to date, N updates available,
  updating, error). It reads the state file written by
  `angelos-update-check.timer` (`/var/lib/angelos/update-state.json`) and runs
  `angel update check` off the GTK thread at most every three hours when that
  file is missing or stale. The control center lists available packages with
  sizes when known, the channel and the last check. "Install update" asks for
  confirmation, then runs `pkexec angel update apply` in the background (no
  `--noconfirm`, signatures stay required). Progress appears as Wingline lines
  in the panel; the result and the log path stay visible, and a kernel update
  shows a restart hint.
- All probes run in worker threads; the GTK thread only renders results.
  Failures appear as a message in the control center, never as a traceback.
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
PYTHONPATH=packages/angelos-suite/rootfs/usr/share/angelos/bar \
  python3 packages/angelos-suite/rootfs/usr/share/angelos/bar/tests/test_bar.py -v
PYTHONPATH=packages/angelos-suite/rootfs/usr/share/angelos/monitors \
  python3 packages/angelos-suite/rootfs/usr/share/angelos/monitors/tests/test_monitors.py -v
```
