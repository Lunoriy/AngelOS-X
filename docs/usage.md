# Usage

## Booting the ISO

The live ISO boots through systemd-boot in UEFI mode. The menu has five
entries: Installer (default), Normal, Verbose, Recovery and Debug. Installer
starts `angelos-install` on tty1; Normal starts the live session as user
`angel`, whose login on tty1 launches `angel-session`. Recovery opens a rescue
shell without Hyprland. Verbose and Debug raise the kernel log level.

Hard boot check without screenshots: `python3 tools/boot-verify.py --iso out/angelos-*.iso --out boot-verify-out` (or `--dry-run` offline).

The active boot mode comes from the kernel parameter `angelos.boot=<mode>`.
`angel boot mode` shows the current mode; to change it, edit the systemd-boot
entry with `e` and add or change `angelos.boot=`. On an installed system the
entries are `angelos.conf` and `angelos-fallback.conf` with
`angelos.boot=normal`.

## Installing to disk

Start the installer from the Installer session or with `sudo angel install`
(that is, `angelos-install`). It needs UEFI firmware, root rights and a whole
disk of at least 20 GiB with no mounted partitions. All data on the disk is
erased.

The installer creates a GPT layout with a 1 GiB FAT32 EFI system partition and
the rest as root, formats root as ext4 (default) or btrfs, optionally encrypts
it with LUKS2, installs the base system, the `angelos-suite` package and
selected extra packages from the ISO's local repository, copies only live-only
files that are not part of the package, installs systemd-boot, creates a user
in group `wheel` with Zsh, and enables NetworkManager, Bluetooth, PipeWire,
AngelBoot services and `fstrim.timer`. No network connection is used or
required.

| Option | Meaning |
| --- | --- |
| `--disk <device>` | target disk, for example `/dev/nvme0n1` |
| `--hostname <name>` | host name (default `angelos`) |
| `--user <name>` | user account (asked interactively by default) |
| `--filesystem ext4\|btrfs` | root file system (default `ext4`) |
| `--encrypt` | encrypt the root partition with LUKS2 |
| `--timezone <zone>` | time zone (default `Europe/Berlin`) |
| `--locale <locale>` | locale, must end in `.UTF-8` (default `de_DE.UTF-8`) |
| `--keymap <map>` | console keymap (default `de`) |
| `--extras <list>` | extra packages, comma or space separated |
| `--no-extras` | do not offer extra packages |
| `--yes` | skip the wipe confirmation and the user name / extra package prompts |
| `--dry-run` | print the steps without changing anything |
| `--help` | show all options |

Without `--extras` and without `--yes`, the installer shows a checklist of
optional packages: `firefox`, `discord`, `telegram-desktop`, `thunderbird`,
`vencord`, `nvidia-open-dkms`, `cava`, `neovim`, `zellij`, `tmux`, `htop`,
`ncdu`, `bat`, `lazygit`, `newsboat` and `w3m`. Selecting `vencord` adds
`discord` and sets up the Vencord patch after the first Discord start with
`angel vencord`; `vencord` itself is not a pacman package. Selecting
`nvidia-open-dkms` also installs `linux-angel-headers` so the kernel module
builds offline. The base system includes `btop`, `fastfetch`, `eza`, `fzf`,
`vlc`, `tar`, `zip`, `unzip`, `man-db`, `xdg-user-dirs`, `exfatprogs`,
`sound-theme-freedesktop` and the Mesa/Vulkan/VA-API userspace drivers. `yazi`
is optional: when it is missing, `angel-files` falls back to a bash listing.

The installer asks for the user name (unless given), the root and user
passwords, and the LUKS passphrase when `--encrypt` is set. Passwords follow
the policy of `angel-passwd` and `pam_pwquality`: 12 to 128 characters, no
whitespace, at least three of lowercase, uppercase, digits and symbols, no more
than three identical characters in a row, no user name and no common or
brand-related words.

Before partitioning, the installer checks the target: it must be a whole disk
under `/dev`, at least 20 GiB, with no mounted partitions and must not hold the
running live system. Without a target disk, or without `--yes` in a
non-interactive shell, it stops before erasing anything. Invalid options or
configuration exit with 2, failed prerequisite checks with 3, a rejected disk
with 4 and a failed installation step with 5, each with a clear message; a
failed or interrupted run unmounts the target again. `--dry-run` prints every
step without a disk, and the log is written to `/var/log/angelos-install.log`.
`/etc/fstab` and both systemd-boot entries use the filesystem UUID; the
installer verifies the copied timer, keyring, wrapper, yazi configuration and
file modes (755/644, sudoers 440) before it finishes.

Offline tests: `python3 tools/test-qemu-install.py`. A real run needs an ISO and
QEMU/OVMF: `python3 tools/qemu-install-test.py --dry-run` shows the plan;
`python3 tools/qemu-install-test.py --iso out/angelos-*.iso` installs
unattended into a QEMU disk, boots the installed disk and checks it up to the
login prompt.

## Commands

`angel help` lists every subcommand. The most used ones:

| Command | Purpose |
| --- | --- |
| `angel status [--brief]` | system overview: kernel, CPU, RAM, disk, GPU, network, theme |
| `angel doctor [--json\|--quiet]` | read-only self-check after install: kernel, os-release, packages, services, timer, keyring, pacman config, boot video, wrappers, Hyprland, skins, wallpaper, GPU drivers, audio, WLAN, write access, backup age (WARN when no backup is younger than 30 days), logs; exit 0 OK, 1 WARN, 2 FAIL |
| `angel monitor` | `btop` (falls back to a live `angel status --brief` loop) |
| `angel logs [options]` | `angellog` journal frontend |
| `angel install` | starts `angelos-install` |
| `angel update [check\|apply]` | verify the active channel and its database signature, then list or apply updates |
| `angel backup [--out PATH] [--include-dotfiles] [--no-packages]` | create a `tar.zst` archive with a manifest and checksums of the user configuration, `/etc/angelos` and the package list |
| `angel restore ARCHIVE [--dry-run] [--only config\|packages] [--yes]` | verify the archive, show the changes and restore after confirmation, with a restore backup directory first |
| `angel channel [list\|show\|set <name>]` | list or switch update channel |
| `angel theme [list\|current\|set <name>]` | shell and kitty theme |
| `angel transparency [0..1]` | terminal opacity |
| `angel profile [list\|set <name>]` | shell profile |
| `angel config show\|path\|get\|set\|edit` | settings |
| `angel preset [status\|install\|path]` | fastfetch and btop preset |
| `angel boot timeline\|status\|mode\|splash\|sound` | AngelBoot state and options |
| `angel history [query]` | searchable shell history |
| `angel glass [file]` | Angel Player: transparent glass player (`angelvd`) |
| `angel vd <URL>` | AngelVD TUI: terminal libVLC player |
| `angel vlc [file\|URL]` | VLC with the AngelOS glass interface (`angel-vlc`) |
| `angel files [dir]` | start the file manager (`angel-files`, Yazi; aliases `files`, `y`) |
| `angel find <query> [path...]` | find files and folders by name part (`--json`, `--limit N`, `--dirs-only`, `--type ext`; no index) |
| `angel firefox glass [on\|off\|status]` | Firefox glass profile theme: transparent tabs, toolbar and sidebar; `off` returns to the standard opaque UI |
| `angel vencord` | set up Vencord for Discord |
| `angel media`, `bt`, `net`, `audio`, `settings`, `center` | terminal apps |
| `angelos-settings` | system settings app (same as `angel settings`): language, keyboard, time zone, NTP, bar clock, hostname, default apps, Dawn/Mono, glass strength |
| `angel version` | version and kernel identity |

`angel settings` (also `angelos-settings`) reads every value from the real system
state. It sets the system language (`/etc/locale.gen`, `/etc/locale.conf`), the
console keymap (`/etc/vconsole.conf`) and Hyprland layout, the time zone
(`/etc/localtime`), NTP, the top bar clock and date format, the hostname
(`/etc/hostname` and `/etc/hosts` together), default apps through
`xdg-settings`/`xdg-mime`, Dawn/Mono through `angel color set` and the glass
strength through `angel_glass.py --set-alpha`. A confirmation dialog opens
before every change; system files are written with `pkexec`.

`angel logs` passes its options to `angellog`: `-f`, `-n <lines>`, `-p
<priority>`, `-u <unit>`, `-b`, `-s/--since`, `--until`, `--source
all|kernel|system`, `-g <text>`, `--json`, `--no-color`, `-v`.

`angel boot splash <theme>` and `angel boot sound on|off` write
`/etc/angelos/boot.conf` and need root.

## Configuration

Settings are read in this order, later files override earlier ones:
`/etc/angelos/terminal.conf`, `/etc/angelos/boot.conf`,
`~/.config/angelos/settings.conf`.

`angel config show` prints the effective values. Common keys:

| Key | Default | Meaning |
| --- | --- | --- |
| `THEME` | `preset` | theme under `/usr/share/angelos/themes/` |
| `TRANSPARENCY` | `0.82` | kitty background opacity (0 to 1) |
| `BACKGROUND_MODE` | `jpeg` | `jpeg` (hyprpaper) or `video` (mpvpaper) |
| `SHELL_PROFILE` | `development` | `development`, `admin`, `monitoring`, `recovery` |
| `GUARD` | `on` | command guard; `off` disables it |
| `SPLASH_THEME` | `dark-angel` | `minimal`, `dark-angel`, `technical-hud` |
| `STARTSOUND` | `off` | start sound on session start |
| `PRESET_ICONS` | `1` | Nerd Font icons, `0` for text labels |
| `PRESET_FETCH` | `on` | fastfetch on first interactive shell |
| `ANGELVD_VOLUME`, `ANGELVD_SPEED`, `ANGELVD_MODE` | `80`, `1.0`, `graphical` | AngelVD start values |

`angel config set <KEY> <VALUE>` writes to the user settings. Changing `THEME`
or `TRANSPARENCY` also updates kitty; changing `PRESET_ICONS` switches the
fastfetch config between `config.jsonc` and `config-plain.jsonc`.
`angel config edit [settings|shell|boot|hypr]` opens the matching file.
`angel theme` and `angel profile` changes apply to new shells; run `exec zsh`
in existing shells.

Useful paths:

| Path | Content |
| --- | --- |
| `/etc/angelos/terminal.conf`, `boot.conf` | system defaults |
| `/etc/angelos/channels/*.conf` | update channel definitions |
| `/etc/angelos/release` | release identity in the live system |
| `/etc/zsh/zshrc` | AngelShell entry point |
| `/usr/share/angelos/shell/` | AngelShell modules |
| `~/.config/hypr/hyprland.lua` | Hyprland configuration |
| `~/.config/kitty/kitty.conf` | kitty configuration |
| `~/.config/yazi/` | Yazi file manager configuration (`yazi.toml`, `keymap.toml`, `theme.toml`) |
| `/usr/share/angelos/themes/` | shell, kitty and TUI themes |
| `/usr/share/angelos/preset/` | fastfetch, btop and zsh preset sources |
| `/usr/share/angelos/install/` | package lists, extras catalog, pacman templates |
| `/usr/share/angelos/repo/` | offline repository in the live system |
| `/run/angelos/boot.timeline` | AngelBoot timing |
| `/var/log/angelos-install.log` | installer log |

## Terminal session and shortcuts

On tty1 the user in `/etc/angelos/session-user` (`angel` on the live system)
gets the session through `/etc/zsh/zprofile`. Normal mode starts Hyprland;
other TTYs, SSH sessions and root keep a plain shell. Hyprland starts `angelbg`,
`angel-clip watch` and the top bar (`angel-bar`), and opens kitty; `SUPER+Space`
opens the app launcher (`angel-launcher`). `SUPER+/` opens the key binding
overview (`angel-keys`, also `angel keybinds` in a terminal).

| Shortcut | Action |
| --- | --- |
| `SUPER+Return` | new kitty window |
| `SUPER+Space` | app launcher (`angel-launcher`) |
| `SUPER+/` | key binding overview (`angel-keys`) |
| `SUPER+D` | `angel monitor` |
| `SUPER+Shift+L` | `angel logs -f` |
| `SUPER+Shift+C` | `angel center` |
| `SUPER+Alt+M/B/N/A/E` | media, Bluetooth, network, audio, settings |
| `SUPER+Alt+F/D/T` | Firefox, Discord, Telegram Desktop |
| `SUPER+B`, `SUPER+Shift+B` | next background, background status |
| `SUPER+E` | file manager (`angel-files`: Yazi in kitty, glass class `angel-files`) |
| `Print`, `SUPER+Print`, `SUPER+Shift+Print` | screenshot: region, screen, window (`angel-shot`) |
| `SUPER+Shift+R` | toggle screen recording (`angel-record toggle`) |
| `SUPER+Alt+V` | Angel Player glass player (`angelvd`) |
| `SUPER+1..0`, `SUPER+Shift+1..0` | workspace, move window to workspace |
| `SUPER+F`, `SUPER+V`, `SUPER+Q` | fullscreen, floating, close |
| `SUPER+L`, `SUPER+M` | lock screen, exit Hyprland |

`angelbg start` selects the background for `BACKGROUND_MODE`; `angelbg next`
picks a random image from `/usr/share/angelos/backgrounds/`; `angelbg status`
shows the current state. Video backgrounds need `mpvpaper` from the AUR; if it
is missing, `angelbg` falls back to a static image. VLC is part of the base
installation and starts with `angel vlc`. The file manager is `angel-files
[dir]`: it opens Yazi in kitty with the glass window class `angel-files` and
starts in `$HOME` by default. `SUPER+E`, `angel files` and the `files`/`y`
aliases use the same wrapper. Yazi is optional: when it is missing,
`angel-files` prints a clear message and falls back to `bash` with `ls`.
Keys: `Enter` opens, `e` editor, `o` xdg-open, `g`/`G`, `/` find, `y`/`p`,
`d` trash, `a` create, `r` rename, `Tab` info, `q` quit. Configuration lives in
`~/.config/yazi/`; image previews need kitty plus `ffmpeg`, `poppler` and `7zip`.

## Terminal apps

`angel center` lists the five terminal apps and starts them in the current
terminal: `angel media` (AngelPlayer, mpv with JSON IPC), `angel bt`
(Bluetooth via bluetoothctl), `angel net` (NetworkManager via nmcli),
`angel audio` (PipeWire via wpctl) and `angel settings`.

`angelVD` plays URLs and local files through libVLC loaded with `ctypes`. The
TUI controls playback; `--audio` and `--terminal` run without a video window,
`--fullscreen` starts video full screen, `--subtitle FILE` loads subtitles,
`--volume` and `--speed` set start values. `angelVD stop` terminates the
running instance. The graphical glass player is `angelvd` or `angel glass`
(`SUPER+Alt+V`); it uses the same libVLC binding in a GTK 3 window and reads
`~/.config/angelvd/config.conf`. The app launcher lists `Angel Player`
(`angelvd.desktop`, glass GUI) and `AngelVD TUI` (`angelvd-tui.desktop`,
terminal player). `angel vd`, `angelVD` and `angel video` always start the
terminal player; `angel media` / `angel player` start the separate mpv-based
AngelPlayer.

`angel vlc [FILE|URL ...]` starts `angel-vlc`, VLC with the AngelOS glass
interface. VLC runs without its Qt interface and is controlled over its RC
interface; the video window is transparent, blurred and rounded through the
`angelos-vlc-glass` Hyprland rule, and the controller window (`angelos-angel-vlc-glass`)
shows playback, seek, volume and playlist. The app launcher lists `AngelOS VLC`
(`angel-vlc.desktop`); see
[angelvlc/README.md](../packages/angelos-suite/rootfs/usr/share/angelos/angelvlc/README.md).

- `angel-vlc` creates `~/.config/vlc/vlcrc` only when it is missing. Existing
  files and their settings stay untouched; defaults are `aout=pulse` and German
  audio/subtitles (`sub-language=de`, `audio-language=de`). An unwritable
  config only warns, and defaults are then passed on the command line.
- `--help` works without VLC or a display. Missing VLC exits 4 and names the
  packages; bad files/URLs exit 2; no display exits 3. A running `angel-vlc` is
  detected and not started twice or modified.
- Startup errors show the VLC log tail instead of waiting forever. With VLC
  versions that reject newer options, `angel-vlc` retries with the core RC
  options. If no PipeWire/PulseAudio server is found, video starts with a
  warning and without audio.

## Preset and shell look

The preset uses grayscale colors only, so the terminal background stays
visible. `angel preset install` copies the fastfetch configs and the btop theme
`angelos` into `~/.config` (existing fastfetch files are kept as
`.bak-<timestamp>`) and sets `color_theme = "angelos"` and
`theme_background = False` in btop. The shell prompt and icons come from
`/usr/share/angelos/shell/` and are controlled by `ANGELOS_ICONS`,
`PRESET_ICONS`, `PRESET_FETCH` and `ANGELOS_NO_FETCH`. A Nerd Font is required
for icons; for example `ttf-jetbrains-mono-nerd` is part of the image.

## Update channels and signing

`/etc/angelos/channels/` defines `stable`, `preview` and `nightly` (installed
by `angelos-suite` from `packages/angelos-suite/rootfs/etc/angelos/channels/`).
Each file contains `CHANNEL_SERVER` and `CHANNEL_SIGLEVEL`
(`Required DatabaseRequired`).
`sudo angel channel set <name>` writes the active channel and regenerates
`/etc/pacman.d/angelos-repo.conf`, which `/etc/pacman.conf` includes as
`[angelos]`. `angel update` validates the configuration and then runs
`pacman -Syu`. Placeholder URLs are rejected.

To build signed packages and the keyring, see
[update-channels.md](update-channels.md) and
[keyring/README.md](../keyring/README.md).

## Backup and restore

`angel backup` writes `~/.local/state/angelos/backups/angel-backup-<time>.tar.zst`
(or the path given with `--out`). The archive contains `manifest.json` (time,
AngelOS version, hostname, installed packages, standard apps and a SHA-256
checksum per member), `packages.txt` (`pacman -Qqe`), the home configuration
(`~/.config`, `~/.local/share/angelos`, `~/.zshrc`) and `/etc/angelos/**`.
`--include-dotfiles` adds other top-level dotfiles from the home directory;
`--no-packages` leaves the package list out. Caches, `.cache`, downloads,
Steam libraries, browser profiles and history files are never stored.
Sensitive files (`.ssh`, `.gnupg`, `keyrings`, `*.key`, `wallet`, `*.pem`)
are always skipped and listed under `excluded` in the manifest. Symlinks that
leave the archive are skipped and recorded. The backup stops with exit code 4
when the target has not enough free space. The last backup time is saved in
`~/.local/state/angelos/backup-state.json`; `angel doctor` shows a WARN when
no backup is younger than 30 days.

`angel restore ARCHIVE` verifies the manifest and every checksum, rejects
unsafe member paths and symlinks outside the archive root, and prints which
files will be added or overwritten. `--dry-run` stops after that plan and
changes nothing. Without `--yes` the restore asks for confirmation. Existing
files are copied to `~/.local/state/angelos/restore-backup-<time>` before they
are replaced. Config files are written with their stored permissions.
`--only config` skips packages, `--only packages` restores only packages.
Packages are installed with `pacman -S --needed` on request; `--noconfirm` is
only used together with `--yes`, and the pacman output is written to
`~/.local/state/angelos/restore-log-<time>.log`. Exit codes: 0 ok, 1 failed,
2 usage error, 3 invalid or unsafe archive, 4 not enough disk space,
130 cancelled.

## Mai

Mai is a monochrome terminal pet and is hidden by default. `mai` and
`mai status` print the short status; `mai on` shows the mono sprite,
`mai off` / `mai hide` hide it. State is stored in
`~/.config/angelos/mai.conf` (`MAI_VISIBLE=off` by default). `mai --help`
lists all commands. Exit codes: 0 ok, 1 unknown command, 2 HOME/config
error, 3 sprite missing. Mai is CLI only: it needs no display, GPU or
network. The sprite atlas build script is
`packages/angelos-suite/rootfs/Wings/Mai/build-sprites.py` (needs Pillow
offline); the live system uses `/Wings/Mai/assets/mai.mono`.
