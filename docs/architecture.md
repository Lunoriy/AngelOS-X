# Architecture

AngelOS! 1.0 (Auriel) is an Arch Linux system with a terminal as its main
interface. Release data lives in `VERSION` and
`profile/airootfs/etc/angelos/release`. Everything described here is in this
repository.

## Components

| Area | Location | Purpose |
| --- | --- | --- |
| Kernel | `kernel/`, `src/angelbootd/` | `linux-angel` and `linux-angel-headers` packages, vendored Linux 7.3.5 source parts, configuration fragment, patches, identity module, DRM overlay daemon |
| Boot | `profile/efiboot/`, `profile/airootfs/etc/systemd/system/` | systemd-boot entries, boot mode service, AngelBoot phases |
| Installer | `profile/airootfs/usr/local/bin/angelos-install`, `profile/airootfs/usr/share/angelos/install/` | offline disk installation |
| AngelShell | `profile/airootfs/etc/zsh/`, `profile/airootfs/usr/share/angelos/shell/` | Zsh environment, prompt, guards, profiles |
| AngelTerminal UI | `profile/airootfs/etc/skel/.config/hypr/`, `.../kitty/` | Hyprland Lua config, kitty theme and opacity |
| Terminal apps | `profile/airootfs/usr/share/angelos/tui/`, `profile/airootfs/usr/share/angelos/angelvd/`, `profile/airootfs/usr/local/bin/` | control center, media, Bluetooth, network, audio, settings, Angel Player (glass `angelvd`) and AngelVD (terminal `angelVD`) |
| Top bar and launcher | `profile/airootfs/usr/share/angelos/bar/`, `profile/airootfs/usr/share/angelos/launcher/`, `profile/airootfs/usr/local/bin/angel-bar`, `angel-launcher` | GTK 3 layer-shell top bar with control center overlays, app launcher |
| Desktop tools | `profile/airootfs/usr/share/angelos/tools/desktop_tools.py`, `profile/airootfs/usr/local/bin/angel-shot`, `angel-record`, `angel-clip` | screenshots, screen recording, clipboard history |
| AngelLog | `profile/airootfs/usr/local/bin/angellog` | journalctl frontend |
| Update channels | `profile/airootfs/etc/angelos/channels/`, `tools/sign-repo.sh`, `tools/publish-channel.sh`, `keyring/` | signed `[angelos]` update channels and keyring package |
| Build | `Makefile`, `build.sh`, `tools/` | assets, media, offline repo, signing, ISO helpers, offline kernel patch check |

## Boot flow

The ISO is UEFI-only and boots through systemd-boot. The entries in
`profile/efiboot/loader/entries/` are:

| Entry | Kernel parameter | Result |
| --- | --- | --- |
| Installer (default) | `angelos.boot=installer` | starts `angelos-install` on tty1 |
| Normal | `angelos.boot=normal` | starts the live session as user `angel` |
| Verbose | `loglevel=7 angelos.boot=verbose` | boot log at verbose level |
| Recovery | `angelos.boot=recovery` | rescue shell without Hyprland |
| Debug | `loglevel=8 ignore_loglevel systemd.log_level=debug angelos.boot=debug` | debug boot |

`angelos-bootmode.service` runs `angelboot mode apply` early if
`angelos.boot=` is present. It validates the mode, writes it to
`/run/angelos/mode`, and raises the printk level for `verbose` and `debug`.
`angel-session` reads that file: `installer` launches the installer,
`recovery` opens a login shell, every other mode starts Hyprland.

Installed systems get two entries from `angelos-install`: `angelos.conf` and
`angelos-fallback.conf`, with `root=UUID=...` or
`cryptdevice=UUID=...:cryptroot root=/dev/mapper/cryptroot` for LUKS2,
and `rw quiet loglevel=6 angelos.boot=normal`.

### AngelBoot

The boot process stays visible; there is no covering splash screen. Kernel
output goes to the console and to journald.

- `angelboot phase <name> [label]` appends the current uptime in milliseconds
  to `/run/angelos/boot.timeline` and writes to `/dev/kmsg`. The phases are
  firmware, kernel, hardware, filesystem and services. The hardware phase also
  reports CPU, RAM, GPU driver and a thermal sensor value.
- `angelboot ready` records `SYSTEM READY`, touches `/run/angelos/boot-complete`
  and prints the total time. `angel boot timeline` shows the table and adds
  `systemd-analyze` output when available.
- `angelbootd` (C, libdrm) draws the logo as a DRM overlay above the console.
  It reads `/usr/share/angelos/splash/<theme>/banner.rgba` or `logo.rgba`
  (`banner.rgba` wins). The banner is scaled to at most 42% of the screen width
  and centered in the upper area. Themes: `minimal`, `dark-angel`,
  `technical-hud`.
- The start sound is off by default. `angel boot sound on|off` toggles it;
  `angel-session` plays it through `angelboot sound` when enabled.

## AngelShell

`/etc/zsh/zshrc` is the interactive entry point. It loads release data and the
configuration chain (`/etc/angelos/terminal.conf`, `/etc/angelos/boot.conf`,
then `~/.config/angelos/settings.conf`) and sources the modules in
`/usr/share/angelos/shell/`: themes, profiles, icons, prompt, plugins, aliases,
history, keys, guard and banner.

- The prompt is two lines: user, host, path, Git branch through `vcs_info`,
  project icons from marker files (Python, Node, Rust, Go, Java, Ruby, PHP, C++,
  Makefile, Docker, Nix), command duration for commands over 3 seconds, an error
  block with the exit code, and a clock. It uses grayscale colors 245 to 255.
- Completion runs `compinit` with case-insensitive matching and menu select.
  `zsh-autosuggestions` provides suggestions; Tab accepts a visible suggestion
  and otherwise completes. `zsh-syntax-highlighting` colors commands, paths and
  errors.
- History keeps 100,000 entries with timestamps, is shared between shells and
  ignores duplicates. `fzf` bindings provide Ctrl+R, Ctrl+T and Alt+C;
  `angel history [query]` searches the file.
- Profiles: `development`, `admin`, `monitoring`, `recovery`.
  `angel profile set <name>` stores the choice; `exec zsh` applies it. The
  recovery profile sets the command guard to strict.
- The command guard is a `preexec` hook. It asks for confirmation before
  commands like `rm -rf /`, `rm -rf ~`, `rm -rf *`, `mkfs`, `dd of=/dev/...`,
  `wipefs`, `shred`, recursive `chmod`/`chown` on `/` and fork bombs. Strict
  mode also guards stopping systemd units, `pacman -Rdd` and shutdown commands.
  `angel config set GUARD off` disables the guard.
- Themes are read from `/usr/share/angelos/themes/<name>/theme.conf`
  (`preset`, `dark-angel`, `minimal`, `technical-hud`). `angel theme set` writes
  the kitty theme and reloads Hyprland and kitty.
- `ANGELOS_ICONS=0` or `angel config set PRESET_ICONS 0` switches the prompt and
  fastfetch to text labels. `PRESET_FETCH=off` or `ANGELOS_NO_FETCH=1` disables
  the first-login fastfetch.

## AngelTerminal UI

`angel-session` sets the Wayland environment variables and starts Hyprland
(`~/.config/hypr/hyprland.lua`). The Lua config loads `conf/theme.lua`,
`appearance.lua`, `input.lua`, `keybinds.lua`, `rules.lua` and `autostart.lua`.
On `hyprland.start`, autostart starts `angelbg`, `angel-clip watch` and
`angel-bar`, then opens kitty.

Key bindings from `conf/keybinds.lua`:

| Binding | Action |
| --- | --- |
| `SUPER+Return`, `SUPER+Shift+Return` | open kitty |
| `SUPER+Space` | app launcher (`angel-launcher`) |
| `SUPER+D` | `angel monitor` in kitty |
| `SUPER+Shift+L` | `angel logs -f` |
| `SUPER+Shift+C` | `angel center` |
| `SUPER+Alt+M/B/N/A/E` | media, Bluetooth, network, audio, settings |
| `SUPER+Alt+F/D/T` | Firefox, Discord, Telegram Desktop |
| `SUPER+B`, `SUPER+Shift+B` | next background, background status |
| `SUPER+E` | Yazi file manager in kitty (`angel files`) |
| `Print`, `SUPER+Print`, `SUPER+Shift+Print` | screenshot: region, screen, window (`angel-shot`) |
| `SUPER+Shift+R` | toggle screen recording (`angel-record toggle`) |
| `SUPER+Alt+V` | Angel Player glass player (`angelvd`, `angel glass`) |
| `SUPER+1..0`, `SUPER+Shift+1..0` | switch workspace, move window |
| `SUPER+Left/Right/Up/Down` | focus window |
| `SUPER+F`, `SUPER+V`, `SUPER+Q` | fullscreen, floating, close |
| `SUPER+L`, `SUPER+M`, `SUPER+R` | lock, exit Hyprland, reload config |

Window rules for desktop apps live in `conf/rules.lua`.

Yazi is installed in the base system and configured under `/etc/skel/.config/yazi`; `angel files` opens it, and the shell aliases `files` and `y` start it directly. VLC is also installed in the base system; `angel vlc` starts it.

Backgrounds are handled by `angelbg`:

- `BACKGROUND_MODE=jpeg` (default) uses hyprpaper with the first JPEG or PNG
  in `/usr/share/angelos/backgrounds/` (`angelos-auriel.jpg`).
  `angelbg next` picks a random image.
- `BACKGROUND_MODE=video` uses mpvpaper with the first `.mp4`
  (`angelos-auriel.mp4`). mpvpaper is an AUR package and not part of the image;
  if it is missing, `angelbg` falls back to the static background.
- `angelbg status` shows the mode, directory and current file.

Terminal transparency is stored as `TRANSPARENCY` (default `0.82`).
`angel transparency <0..1>` writes `~/.config/kitty/angel-opacity.conf` and
reloads the session.

## Terminal apps and preset

The bundled preset is the default look: black background, light grayscale
foreground, no colored surfaces. It is built from the fastfetch configs
(text, plain, image, system), the btop theme `angelos`, and the AngelShell
prompt. Sources live in `/usr/share/angelos/preset` and `/etc/skel/.config`.
`angel preset status` shows the state; `angel preset install` copies the
fastfetch and btop files back to `~/.config` (existing fastfetch files are kept
as `.bak-<timestamp>`) and sets the btop theme.

Five curses apps share `/usr/share/angelos/tui/ui.py` and start from
`angel center`:

| Command | App | Backend |
| --- | --- | --- |
| `angel media` | AngelPlayer | mpv with JSON IPC |
| `angel bt` | Bluetooth | bluetoothctl / BlueZ |
| `angel net` | Network | nmcli / NetworkManager |
| `angel audio` | Audio | wpctl / PipeWire |
| `angel settings` | Settings | `angel` CLI and systemd |

Each app is also reachable directly through the commands above; `angel center`
runs `angel <app>` in the current terminal and returns to the center when the
app exits.

### AngelVD

`angelVD` (also `angel vd`) is a curses frontend that binds the libVLC C API
through `ctypes`. `python-vlc` is not needed; the image ships `libvlc` and the
`vlc-plugins-*` packages.

```bash
angelVD https://example.com/video.mp4
angelVD ~/Videos/movie.mp4
angelVD --audio https://example.com/music.mp3
angelVD --terminal https://example.com/music.mp3
angelVD --fullscreen --subtitle subs.srt https://example.com/video.mp4
angelVD stop
```

Options: `--audio` and `--terminal` play without a video window, `--fullscreen`
starts video fullscreen, `--subtitle FILE` loads an external subtitle file,
`--volume 0-100` and `--speed 0.25-4` override the start values. Only one
instance plays per user; `angelVD stop` terminates it. Default volume, speed and
mode come from `ANGELVD_VOLUME`, `ANGELVD_SPEED` and `ANGELVD_MODE` in the user
settings. Playback events are written to the journal through `logger`.

The graphical glass player is `/usr/local/bin/angelvd` (lowercase; key binding
`SUPER+Alt+V`, `angel glass`, launcher entry `Angel Player` from
`angelvd.desktop`). It uses the same libVLC bindings in a GTK 3 window and
reads `~/.config/angelvd/config.conf` plus `ANGELVD_VOLUME`, `ANGELVD_SPEED`
and `ANGELVD_MODE` from the user settings; `angelvd --selftest` runs its checks
without a display. `angel vd` and `angelVD` always start the terminal player
(launcher entry `AngelVD TUI` from `angelvd-tui.desktop`).

### AngelLog

`angellog` is a Python frontend to `journalctl --output=json`. It prints
timestamps with milliseconds, priority and source, colored by priority when
stdout is a terminal. Options include `-f` (follow), `-n` (lines), `-p`
(priority name or 0 to 7), `-u` (unit, repeatable), `-b` (current boot),
`-s/--since`, `--until`, `--source all|kernel|system`, `-g/--grep`, `--json`,
`--no-color` and `-v`. `angel logs` forwards to `angellog`.

## Installer and offline repository

The ISO build produces a self-contained repository:

1. `make kernel` reassembles the vendored Linux 7.3.5 source with `kernel/source/assemble.sh` and builds `linux-angel` plus `linux-angel-headers` from `kernel/PKGBUILD`; `make check-patches` verifies the patch series offline.
2. `make iso-repo` runs `tools/make-iso-repo.sh`, which re-execs itself with
   sudo. It reads
   `profile/airootfs/usr/share/angelos/install/packages` and all entries in
   `extra-packages.tsv` except `vencord`, resolves dependencies against an empty
   temporary pacman database (including the dependencies of
   `linux-angel-headers`) and downloads the packages into `profile/repo`.
   It refuses to continue if the Arch package `linux` was fetched, then writes
   `angelos-local.db.tar.zst`.
3. `build.sh` runs `mkarchiso` on `profile`. It copies the repository to
   `/usr/share/angelos/repo` in the live filesystem and rebuilds the database
   there, installs `build/angelbootd` into the live `/usr/local/bin`, and
   copies `keys/angelos-repo.asc` if it exists. The resulting ISO is written to
   `out/`.

`profile/airootfs/usr/share/angelos/install/pacman-live.conf` contains only
the `[angelos-local]` repository with `Server = file:///usr/share/angelos/repo`
and no network repositories. `angelos-install` uses this file for `pacman -Sy`
and `pacstrap -K`, so the installation does not need `core`, `extra` or an
existing system on the target disk. The offline repository is not copied to the
target system.

The installer flow (`angelos-install`):

- Checks UEFI (`/sys/firmware/efi`), required tools, package and template
  files, the live kernel and the offline repository. The target disk must be a
  whole block device with no mounted partitions and at least 20 GiB.
- Partitions with GPT: 1 GiB EFI system partition (label `ANGELOS-ESP`) and the
  rest as root (label `ANGELOS-ROOT`). Root can be LUKS2 encrypted and is then
  opened as `cryptroot` with the filesystem directly on top (no LVM by default;
  ESP unencrypted). `/etc/crypttab` gets `cryptroot UUID=... none luks` and
  `/etc/mkinitcpio.conf` gets the `encrypt` hook before `filesystems` (`lvm2`
  only for LVM). The file system is ext4 (default) or btrfs.
- Mounts root at `/mnt` and the ESP at `/mnt/boot`, installs the base package
  list plus selected extras from the local repository (selecting
  `nvidia-open-dkms` also adds `linux-angel-headers`), and writes `/etc/fstab`
  with `genfstab -U`.
- Copies the AngelOS! configuration to the target: `/etc/angelos`, `/etc/zsh`,
  `/etc/skel/.config`, PAM and pwquality files, pacman templates, systemd units
  and the `/usr/local/bin` tools. The offline repository is excluded.
- Sets hostname, hosts, locale, keymap and timezone, imports the repository key
  into the target keyring when `/usr/share/angelos/keys/angelos-repo.asc`
  exists, creates the user in group `wheel` with Zsh, and sets passwords through
  `angel-passwd` with the same policy as `pam_pwquality`.
- Installs systemd-boot (`bootctl --esp-path=/boot install`) and writes the
  `angelos.conf` and `angelos-fallback.conf` entries. Enables NetworkManager,
  Bluetooth, the user PipeWire services, AngelBoot services and `fstrim.timer`.
  Installation steps are logged to `/var/log/angelos-install.log`.

## Update channels and repository signing

Installed systems include `[angelos]` in `/etc/pacman.conf` via
`Include = /etc/pacman.d/angelos-repo.conf`. Each channel file in
`/etc/angelos/channels/` (`stable`, `preview`, `nightly`) sets `CHANNEL_SERVER`
and `CHANNEL_SIGLEVEL` (`Required DatabaseRequired`). The standard server is the
channel tag on GitHub Releases:
`https://github.com/Lunoriy/AngelOS-X/releases/download/<channel>`.

- `angel channel list` lists the channels; `sudo angel channel set <name>`
  validates the channel, writes `/etc/angelos/channel` and regenerates
  `/etc/pacman.d/angelos-repo.conf`. Placeholder URLs are rejected.
- `angel update` validates the active channel and
  `/etc/pacman.d/angelos-repo.conf` before it runs `pacman -Syu`.

Package and database signing use the project's own Ed25519 key. The private key
stays under `build/gnupg/` (gitignored); the public key
`keys/angelos-repo.asc` is committed. `tools/sign-repo.sh
init|export|sign|verify|backup` handles the key, signatures and encrypted key
backups, `tools/publish-channel.sh` uploads signed assets to a channel release,
`keyring/PKGBUILD` builds `angelos-keyring`, and `make keys`, `make repo` and
`make keyring` wrap the workflow. The bundle repository on the ISO keeps
`SigLevel = Optional TrustAll` because it only contains packages built from
official Arch packages and `linux-angel`. See
[update-channels.md](update-channels.md) and
[keyring/README.md](../keyring/README.md).

## Repository layout

```
.
├── Makefile, build.sh         build entry points
├── VERSION                    release identity
├── branding/                  banner, logo, preview generated by make assets
├── docs/                      architecture, usage, update channels, images
├── kernel/                    PKGBUILD (linux-angel + headers), source parts, config, patches, modules
├── keys/                      committed public repository key and key docs
├── keyring/                   keyring package
├── profile/                   archiso profile and live filesystem
│   ├── efiboot/               systemd-boot entries
│   └── airootfs/              etc, /usr/local/bin, /usr/share/angelos
├── src/angelbootd/            DRM overlay daemon
└── tools/                     branding, media, repo, signing, ISO and kernel patch helpers
```

Generated artifacts (`build/`, `out/`, `work/`, `profile/repo/`,
`kernel/linux-*.tar.xz` and `kernel/*.pkg.tar.zst`) are not tracked.
