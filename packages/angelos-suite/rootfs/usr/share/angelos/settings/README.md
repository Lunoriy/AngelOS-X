# AngelOS! Settings

Terminal app for the important system settings. Start it with `angel settings`
or `angelos-settings` (the launcher uses `angel settings` too).

| Section | Setting | Real source and writer |
| --- | --- | --- |
| Language & Keyboard | System language | `/etc/locale.gen` and `/etc/locale.conf` |
| Language & Keyboard | Console keymap | `/etc/vconsole.conf` (`KEYMAP`) |
| Language & Keyboard | Hyprland layout | `~/.config/hypr/conf/input.lua` (`kb_layout`, fallback `keybinds.lua`) |
| Language & Keyboard | Time zone | `/etc/localtime` (or `timedatectl`) |
| Clock | NTP | `timedatectl set-ntp` |
| Clock | Top bar clock and date | `BAR_TIME_FORMAT` and `BAR_DATE_FORMAT` in `~/.config/angelos/settings.conf` |
| Network | Hostname | `/etc/hostname` and `/etc/hosts` together |
| Default Apps | Browser, file manager, terminal, player | `xdg-settings` and `xdg-mime` with installed `.desktop` entries |
| Appearance | Dawn / Mono | `angel color set color\|mono` |
| Appearance | Glass strength | `~/.config/angelos/settings.conf` (`GLASS_ALPHA`) written by `angel_glass.py` |
| Users | Create, password, lock/unlock, groups | `angel-user.py` through `pkexec` |

Every change asks for confirmation first. System files are written by
`settings_core.py apply ...` through `pkexec`; user-level changes use the
existing `angel` CLI, `angel_glass.py` or user config. Account changes run
`/usr/share/angelos/tools/angel-user.py` through `pkexec`; passwords go to the
child over stdin only. Errors are one English line. Nothing is cached: each row
shows the current system state.

## Files

| Path | Purpose |
| --- | --- |
| `/usr/local/bin/angelos-settings`, `/usr/local/bin/angel-settings` | starters |
| `/usr/share/angelos/settings/settings_core.py` | validation, readers, Users data model, atomic writers, `apply` CLI |
| `/usr/share/angelos/settings/settings_controller.py` | dialog flow and confirmation before every write |
| `/usr/share/angelos/settings/settings_ui.py` | terminal interface |
| `/usr/share/angelos/settings/tests/test_settings.py` | offline tests with a temporary root |

## Tests

```
python3 packages/angelos-suite/rootfs/usr/share/angelos/settings/tests/test_settings.py
```

The tests use `ANGELOS_SETTINGS_ROOT` and `ANGELOS_SETTINGS_HOME` with fake
system files and stub commands. They need no root rights and no display.
