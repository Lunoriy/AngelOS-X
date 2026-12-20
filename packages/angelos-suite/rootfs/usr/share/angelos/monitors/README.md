# AngelOS! Monitors

Shared multi-monitor and HiDPI helper for bar, launcher, AngelVD and AngelVLC.
No GTK import at module level; all external calls go through a runner so tests
can inject fake `hyprctl monitors -j` answers.

## Files

| Path | Purpose |
| --- | --- |
| `/usr/share/angelos/monitors/monitor.py` | Parse `hyprctl -j monitors`, pick primary/focused output, `BAR_MONITOR` selection, scaled bar metrics, `hl.monitor` commands, GDK monitor mapping |
| `/usr/share/angelos/monitors/tests/test_monitors.py` | Offline tests: 1 monitor, 2 monitors, unknown output, scale 1 / 1.5 / 2, window rules, wrapper CLI |
| `/usr/local/bin/angel-monitors` | Applies `MONITOR_LAYOUT` (`extended` or `mirror`) to extra outputs via `hyprctl eval` |

## Settings (`~/.config/angelos/settings.conf`)

- `BAR_MONITOR=primary` — bar outputs: `primary` (default), `all`, `focused`
  or an output name such as `HDMI-A-1`.
- `MONITOR_LAYOUT=extended` — second monitor layout: `extended` (right of the
  primary output) or `mirror` (mirrors the primary output).

`angel-monitors apply` runs from `conf/autostart.lua`. With no monitor or a
single monitor it does nothing and exits 0; with no `hyprctl` or invalid JSON
it leaves the layout unchanged.

## Hyprland default

`hyprland.lua` uses `hl.monitor({ output = "", mode = "preferred",
position = "auto-right", scale = "auto" })`. No output name is hardcoded, so a
single-monitor or headless start does not fail.

## Tests

```
PYTHONPATH=profile/airootfs/usr/share/angelos/monitors \
  python3 profile/airootfs/usr/share/angelos/monitors/tests/test_monitors.py -v
```
