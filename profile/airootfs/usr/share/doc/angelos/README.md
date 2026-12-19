# AngelOS! 1.0 (Auriel) — Quick reference

## First steps

```bash
angel status              # system overview
angel doctor              # system checks
angel monitor             # live monitoring (btop)
angel logs -f             # live system messages (AngelLog)
```

## Boot

```bash
angel boot timeline       # boot phases with milliseconds
angel boot status         # mode, theme, overlay
sudo angel boot splash minimal # splash theme for the next boot
angel boot sound on|off   # start sound
```

The systemd-boot menu has five entries: Installer (default on the live ISO),
Normal, Verbose, Recovery and Debug. The active mode comes from the kernel
parameter `angelos.boot=<mode>`.

AngelBoot uses one display path at a time. If a boot video is enabled in
`/etc/angelos/boot-video.conf` (`BOOT_VIDEO=on`, asset present, `mpv` and a DRM
node available), `angelos-boot-video.service` plays it and the static splash
(`angelbootd.service`) does not run; otherwise the static splash runs. The
selector `angel-boot-video --selected/--splash` plus `Conflicts=` and
`ExecCondition=` in both units guarantees that only one service drives the
display. Installer and recovery modes always use the static splash.
`BOOT_VIDEO_AUDIO=on` enables clip audio; `BOOT_VIDEO_FALLBACK=on` keeps the
static splash if playback fails.

## Installation and update channels

The installer ISO contains AngelOS! Kernel 1.0 (Fable) as `linux-angel` and the
complete target repository. Installation on an empty disk needs neither an
existing operating system nor a network connection.

```bash
sudo angel install                      # disk installer
sudo angelos-install --user angel --extras cava,nvidia-open-dkms
angel channel list                      # stable / preview / nightly
sudo angel channel set preview          # switch channel
angel update                            # pacman -Syu through the channel
angel-passwd                            # set a password with policy validation
angel vencord                           # set up Vencord after first Discord start
```

The installer asks for the user name, the root and user passwords, and a
checklist of optional packages such as `firefox`, `discord`, `telegram-desktop`,
`thunderbird`, `vencord`, `nvidia-open-dkms`, `cava`, `neovim`, `zellij`,
`tmux`, `htop`, `ncdu`, `bat`, `lazygit`, `newsboat` and `w3m`. `btop`,
`fastfetch`, `eza`, `fzf`, `yazi`, `vlc`, `tar`, `zip`, `unzip`, `man-db`,
`xdg-user-dirs`, `exfatprogs`, `sound-theme-freedesktop` and the
Mesa/Vulkan/VA-API userspace drivers are part of the base installation. Selecting
`vencord` also selects `discord`; selecting `nvidia-open-dkms` also installs
`linux-angel-headers`.

Passwords follow the same policy in `angel-passwd` and `pam_pwquality`: 12 to
128 characters, no whitespace, at least three of lowercase, uppercase, digits
and symbols, no more than three identical characters in a row, no user name and
no common or brand-related words.

Update channels are defined in `/etc/angelos/channels/`. Each channel file sets
the repository URL and signature level; `angel channel set <name>` writes
`/etc/pacman.d/angelos-repo.conf`.

## Interface

```bash
angel color [show|list]   # show the active color mode
angel color set mono      # Black/Gray/White system-wide
angel color set color     # Color/Dawn system-wide (default)
angel theme list
angel theme set technical-hud
angel transparency 0.85
angel profile set monitoring
angelbg next
```

Color mode has one source of truth: `ANGELOS_COLOR_MODE`, then `COLOR_MODE` in
`~/.config/angelos/settings.conf`, then `/etc/angelos/terminal.conf`. Aliases:
`color|colour|dawn` select Color/Dawn; `mono|bw|b&w|black|gray|grey|grayscale|greyscale`
select Mono; unknown values resolve to Mono; missing files or keys default to
Dawn. `angel color set <mode>` writes the setting once and regenerates kitty,
`~/.config/hypr/hyprlock.conf`, btop, fastfetch and the Firefox profile
stylesheet; prompt, ls/tree, Wingline, `theme.lua`, TUI apps and boot tools
(`angel-session`, `angelboot`, `angellog`, installer) read the same value. The
Firefox theme has a Mono variant (`userChrome-mono.css`); only the profile
stylesheet is switched, browser internal pages stay unchanged.

Shortcuts:

- `SUPER+Return` — terminal; `SUPER+D` — monitor; `SUPER+Shift+L` — AngelLog
- `SUPER+Shift+C` — control center; `SUPER+B` — next background
- `SUPER+Shift+B` — background status; `SUPER+E` — Yazi file manager
- `SUPER+Alt+M/B/N/A/E` — media, Bluetooth, network, audio, settings
- `SUPER+Alt+F/D/T` — Firefox, Discord, Telegram Desktop
- `SUPER+1..0` / `SUPER+Shift+1..0` — switch workspace / move window
- `SUPER+F` — fullscreen, `SUPER+V` — floating, `SUPER+Q` — close
- `SUPER+L` — lock screen, `SUPER+M` — exit Hyprland

## Terminal apps

```bash
angel center              # five system apps in one place
angel vd <URL>            # AngelVD: video/audio through libVLC
angelVD --audio <URL>     # audio without a video window
angelVD --fullscreen <URL>  # fullscreen video
angelVD stop              # stop current playback
angel media               # AngelPlayer (mpv)
angel vlc [file]          # VLC Media Player
angel files [folder]      # Yazi file manager (aliases: files, y)
angel bt                  # Bluetooth manager
angel net                 # Wi-Fi/LAN manager
angel audio               # audio output/input and streams
angel settings            # settings
angel preset install      # repair the fastfetch/btop preset
```

The apps share the black/white TUI under `/usr/share/angelos/tui`. AngelVD
loads libVLC directly and supports HTTP/HTTPS, local files, pause, seek, volume,
speed, fullscreen, subtitles and audio/video tracks. `--audio` and `--terminal`
play without a video window. Firefox, Discord, Telegram Desktop and Thunderbird
are optional installer packages; Hyprland window rules for them are in
`~/.config/hypr/conf/rules.lua`.

## Files

| Path | Content |
| --- | --- |
| `/etc/angelos/terminal.conf` | system-wide terminal/theme defaults |
| `/etc/angelos/boot.conf` | AngelBoot (mode, splash, start sound) |
| `/etc/angelos/boot-video.conf` | AngelBoot boot video (asset, timeout, audio, fallback) |
| `~/.config/angelos/settings.conf` | user overrides, including `ANGELVD_*` |
| `/etc/zsh/zshrc` | AngelShell entry point |
| `/usr/share/angelos/shell/` | shell modules and shared color engine (`angel_colors.py`) |
| `~/.config/hypr/hyprland.lua` | Hyprland configuration (Lua) |
| `~/.config/kitty/kitty.conf` | kitty configuration |
| `/usr/share/angelos/themes/` | themes |
| `/usr/share/angelos/preset/` | fastfetch, btop and zsh preset |
| `/usr/share/angelos/install/` | package lists, extras catalog and templates |
| `/usr/share/angelos/repo/` | offline repository in the live system (not on the target) |
| `/etc/angelos/channels/` | update channels |
| `/etc/security/pwquality.conf` | password policy |
| `/run/angelos/boot.timeline` | boot timing |

## Protection

AngelShell asks for confirmation before potentially destructive commands such as
`rm -rf /`, `mkfs`, `dd of=/dev/...`, `wipefs` and `shred`. Disable the guard
with `angel config set GUARD off`. The recovery profile also guards service
changes, `pacman -Rdd` and shutdown commands.
