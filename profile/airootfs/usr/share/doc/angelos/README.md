# AngelOS! 1.0 (Auriel) — Quick reference

## First steps

```bash
angel status              # system overview
angel doctor              # diagnostics
angel monitor             # live monitoring
angellog -f               # live system messages
```

## Boot

```bash
angel boot timeline       # phases with milliseconds
angel boot status         # mode, theme, opacity
angel boot splash minimal # splash theme for the next boot
angel boot sound on|off
make splash SPLASH=<banner.png>   # custom boot banner (in the source tree)
make assets                       # banner + emblem from branding/boot-splash.png
```

Boot modes are selected in the systemd-boot menu (entries “Installer”,
“Normal”, “Verbose”, “Recovery”, “Debug”) or through the kernel parameter
`angelos.boot=<mode>`. The installer ISO starts in the installer by default.

## Installation, channels, and passwords

The installer ISO contains **AngelOS! Kernel 1.0 (Fable)** as the package
`linux-angel` and the complete target repository. It also contains the optional
installer packages and their dependencies. Installation on an empty disk
requires neither an existing operating system nor a network connection. The
later update channels are independent of this and require a reachable
repository host.

```bash
sudo angel install                # disk installer
sudo angelos-install --user angel --extras yazi,cava   # without checklist
angel channel list                # stable / preview / nightly
sudo angel channel set preview    # switch channel
angel update                      # pacman -Syu through the channel
angel-passwd                      # password with policy validation
```

The installer asks for the username, root password, and user password. It then
shows a checklist for extra packages such as yazi, cava, firefox, discord, or
htop. `btop`, `fastfetch`, `eza`, and `fzf` are already part of the base
installation.
Installed systems use `pam_pwquality`: at least 12 characters, three character
classes, no four identical characters in a row, no username, and no common
passwords. `angel-passwd` checks the same rules.

## Interface

```bash
angel theme list
angel theme set technical-hud
angel transparency 0.85
angel profile set monitoring
angelbg next
```

- `SUPER + Return` — terminal
- `SUPER + D` — monitor
- `SUPER + SHIFT + L` — AngelLog
- `SUPER + B` — change background
- `SUPER + ALT + F` — Firefox, `SUPER + ALT + D` — Discord/Vencord,
  `SUPER + ALT + T` — Telegram
- `SUPER + 1…0` / `SUPER + SHIFT + 1…0` — switch workspace / move window
- `SUPER + F` — fullscreen, `SUPER + V` — floating, `SUPER + Q` — close
- `SUPER + M` — end session

## Terminal apps

```bash
angel center              # five system apps in one place
angel vd <URL>            # AngelVD: video/audio through libVLC
angelVD --audio <URL>     # audio without a video window
angelVD --fullscreen <URL>  # fullscreen video
angelVD stop              # stop current playback
angel vencord             # set up Vencord for Discord
angel media               # AngelPlayer (VLC rebuild, mpv)
angel bt                  # Bluetooth manager
angel net                 # Wi-Fi/LAN manager
angel audio               # audio output/input and streams
angel settings            # settings
angel preset install      # repair fastfetch/btop preset
```

The apps use the same black/white TUI. AngelVD loads libVLC directly and
supports HTTP/HTTPS, local files, pause, seek, volume, speed, fullscreen,
subtitles, and audio/video tracks. `--audio` and `--terminal` remain without a
video window; visible video runs in graphical mode. Write actions escalate to
sudo only when needed. Global shortcuts: `SUPER+SHIFT+C` control center,
`SUPER+ALT+M` media, `SUPER+ALT+B` Bluetooth, `SUPER+ALT+N` network,
`SUPER+ALT+A` audio, `SUPER+ALT+E` settings, `SUPER+ALT+F` Firefox,
`SUPER+ALT+D` Discord/Vencord, `SUPER+ALT+T` Telegram.

Firefox, Discord, Telegram Desktop, and Thunderbird can be selected as extra
packages in the installer. Hyprland shows their windows transparently (active
0.92, inactive 0.88) and opaque in fullscreen. Vencord is not an Arch package:
after the first Discord start, `angel vencord` configures the existing
installation with the official Vencord installer.

## Files

| Path | Content |
| --- | --- |
| `/etc/angelos/terminal.conf` | system-wide terminal/theme defaults |
| `/etc/angelos/boot.conf` | AngelBoot (mode, splash, start sound) |
| `~/.config/angelos/settings.conf` | user overrides, including `ANGELVD_*` |
| `/etc/zsh/zshrc` | AngelShell entry point |
| `/usr/share/angelos/shell/` | shell modules |
| `~/.config/hypr/hyprland.lua` | Hyprland configuration (Lua) |
| `~/.config/kitty/kitty.conf` | AngelTerminal |
| `/usr/share/angelos/themes/` | themes |
| `/usr/share/angelos/install/` | package lists, extras catalog, and templates |
| `/usr/share/angelos/repo/` | offline repository in the live system (not in the target system) |
| `/etc/angelos/channels/` | update channels |
| `/etc/security/pwquality.conf` | password policy |
| `/run/angelos/boot.timeline` | boot timing |

## Protection

`AngelShell` asks for confirmation before potentially destructive commands
(`rm -rf /`, `mkfs`, `dd of=/dev/…`, `wipefs`, …). Disable:
`angel config set GUARD off`. The recovery profile additionally enables strict
mode for system commands.
