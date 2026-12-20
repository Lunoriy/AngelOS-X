# Architecture

AngelOS! 1.0 (Auriel) is an Arch Linux system with a terminal as its main
interface. Release data lives in `VERSION` and
`packages/angelos-suite/rootfs/etc/angelos/release`. Everything described here
is in this repository.

## Package split

The AngelOS! suite ships as the package `angelos-suite`, built from
`packages/angelos-suite/PKGBUILD` and `packages/angelos-suite/rootfs/` (see
[packages/angelos-suite/README.md](../packages/angelos-suite/README.md)). The
ISO profile `profile/airootfs/` holds only live-only files and build artifacts;
no suite file is kept loose there.

| Owner | Content |
| --- | --- |
| `angelos-suite` package | `/usr/local/bin/angel*` and `mai`, `/Wings/Mai/**`, `/usr/share/angelos/**` (except `VERSION`, `kernel/`, `keys/`, `repo/`, `splash/`), `/usr/share/applications/angel*.desktop`, `/usr/share/doc/angelos/**`, `/usr/lib/firefox/distribution/policies.json`, `/etc/angelos/**`, `/etc/zsh/**`, the suite systemd units, `/etc/tmpfiles.d/angelos.conf`, the polkit rule, `/etc/pacman.d/angelos-repo.conf` and the suite configs in `/etc/skel/.config/**` |
| `linux-angel` / `linux-angel-headers` | `/boot/vmlinuz-linux-angel*`, `/usr/lib/modules/**`, `/etc/mkinitcpio.d/linux-angel.preset`, `/usr/share/angelos/kernel/**`, `/usr/share/angelos/VERSION` |
| `angelos-keyring` | `/usr/share/pacman/keyrings/angelos-repo.asc` |
| ISO profile only | `/etc/sudoers.d/angel`, the getty autologin drop-in, PAM/pwquality, hostname/hosts/vconsole/os-release/mkinitcpio templates |
| Build artifacts (not tracked) | `/usr/local/bin/angelbootd`, `/usr/share/angelos/keys/`, `/usr/share/angelos/repo/`, `/usr/share/angelos/splash/` |

## Components

All suite locations below are relative to `packages/angelos-suite/rootfs/`
(for example `etc/angelos/release` is `/etc/angelos/release` on the system).
The live profile is `profile/airootfs/`.

| Area | Location | Purpose |
| --- | --- | --- |
| Kernel | `kernel/`, `src/angelbootd/` | `linux-angel` and `linux-angel-headers` packages, vendored Linux 7.3.5 source parts, configuration fragment, patches, identity module, DRM overlay daemon |
| Suite package | `packages/angelos-suite/` | `PKGBUILD`, install script and the complete suite file tree in `rootfs/` |
| Boot | `profile/efiboot/`, `packages/angelos-suite/rootfs/etc/systemd/system/` | systemd-boot entries, boot mode service, AngelBoot phases |
| Installer | `packages/angelos-suite/rootfs/usr/local/bin/angelos-install`, `.../usr/share/angelos/install/` | offline disk installation |
| AngelShell | `packages/angelos-suite/rootfs/etc/zsh/`, `.../usr/share/angelos/shell/` | Zsh environment, prompt, guards, profiles |
| AngelTerminal UI | `packages/angelos-suite/rootfs/etc/skel/.config/hypr/`, `.../kitty/` | Hyprland Lua config, kitty theme and opacity |
| Terminal apps | `packages/angelos-suite/rootfs/usr/share/angelos/tui/`, `.../angelvd/`, `.../usr/local/bin/` | control center, media, Bluetooth, network, audio, settings, Angel Player (glass `angelvd`) and AngelVD (terminal `angelVD`) |
| Top bar and launcher | `packages/angelos-suite/rootfs/usr/share/angelos/bar/`, `.../launcher/`, `.../usr/local/bin/angel-bar`, `angel-launcher` | GTK 3 layer-shell top bar with control center overlays, app launcher |
| Desktop tools | `packages/angelos-suite/rootfs/usr/share/angelos/tools/desktop_tools.py`, `.../usr/local/bin/angel-shot`, `angel-record`, `angel-clip` | screenshots, screen recording, clipboard history |
| AngelLog | `packages/angelos-suite/rootfs/usr/local/bin/angellog` | journalctl frontend |
| Update channels | `packages/angelos-suite/rootfs/etc/angelos/channels/`, `tools/sign-repo.sh`, `tools/publish-channel.sh`, `keyring/` | signed `[angelos]` update channels and keyring package |
| Build | `Makefile`, `build.sh`, `tools/` | assets, media, suite package, offline repo, signing, ISO helpers, offline kernel patch check |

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
`angelos-fallback.conf`, with `root=UUID=...` or `rd.luks.name=...` for LUKS2,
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
| `SUPER+/` | key binding overview (`angel-keys`) |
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
2. `make suite` runs `makepkg` in `packages/angelos-suite` (version from
   `VERSION`, `arch=any`) and copies `angelos-suite-<version>-1-any.pkg.tar.zst`
   into `profile/repo`.
3. `make iso-repo` runs `tools/make-iso-repo.sh`, which re-execs itself with
   sudo. It takes the local `linux-angel` and `angelos-suite` packages, reads
   `packages/angelos-suite/rootfs/usr/share/angelos/install/packages` and all
   entries in `extra-packages.tsv` except `vencord`, resolves dependencies
   against an empty temporary pacman database (including `angelos-suite` and
   the dependencies of `linux-angel-headers`) and downloads the packages into
   `profile/repo`. It refuses to continue if the Arch package `linux` was
   fetched, then writes `angelos-local.db.tar.zst`.
4. `build.sh` runs `mkarchiso` on `profile`. The profile package list
   `profile/packages.x86_64` includes `angelos-suite`, so the live system
   installs the suite from the offline repository; no suite file is in
   `profile/airootfs`. `build.sh` copies the repository to
   `/usr/share/angelos/repo` in the live filesystem and rebuilds the database
   there, installs `build/angelbootd` into the live `/usr/local/bin`, and
   copies `keys/angelos-repo.asc` if it exists. The resulting ISO is written to
   `out/`.

`packages/angelos-suite/rootfs/usr/share/angelos/install/pacman-live.conf`
contains only the `[angelos-local]` repository with
`Server = file:///usr/share/angelos/repo` and no network repositories.
`angelos-install` uses this file for `pacman -Sy` and `pacstrap -K`, so the
installation does not need `core`, `extra` or an existing system on the target
disk. The offline repository is not copied to the target system.

The installer flow (`angelos-install`):

- Checks UEFI (`/sys/firmware/efi`), required tools, package and template
  files, the live kernel and the offline repository (including
  `angelos-suite`). The target disk must be a whole block device with no
  mounted partitions and at least 20 GiB.
- Partitions with GPT: 1 GiB EFI system partition (label `ANGELOS-ESP`) and the
  rest as root (label `ANGELOS-ROOT`). Root can be LUKS2 encrypted. The file
  system is ext4 (default) or btrfs.
- Mounts root at `/mnt` and the ESP at `/mnt/boot`, installs the base package
  list plus `angelos-suite` and selected extras from the local repository
  (selecting `nvidia-open-dkms` also adds `linux-angel-headers`), and writes
  `/etc/fstab` with `genfstab -U`.
- Installs `angelos-suite` as a package with `pacstrap`. The suite files
  (`/usr/local/bin/angel*`, `/usr/share/angelos/**`, `/etc/angelos/**`,
  `/etc/zsh/**`, skel configs, desktop entries and systemd units) come from
  the package. The installer copies only live-only files and build artifacts
  that are not in the package: `/etc/security/pwquality.conf`,
  `/etc/systemd/journald.conf.d/angelos.conf`, `/usr/local/bin/angelbootd`,
  `/usr/share/angelos/keys/angelos-repo.asc` and the rendered splash assets in
  `/usr/share/angelos/splash`. PAM and sudoers configuration is written
  separately.
- Sets hostname, hosts, locale, keymap and timezone, imports the repository key
  into the target keyring when `/usr/share/angelos/keys/angelos-repo.asc`
  exists, creates the user in group `wheel` with Zsh, and sets passwords through
  `angel-passwd` with the same policy as `pam_pwquality`.
- Installs systemd-boot (`bootctl --esp-path=/boot install`) and writes the
  `angelos.conf` and `angelos-fallback.conf` entries. Enables NetworkManager,
  Bluetooth, the user PipeWire services, AngelBoot services and `fstrim.timer`
  (the package does not enable units itself). Installation steps are logged to
  `/var/log/angelos-install.log`.

## Update channels and repository signing

Installed systems include `[angelos]` in `/etc/pacman.conf` via
`Include = /etc/pacman.d/angelos-repo.conf`. Each channel file in
`/etc/angelos/channels/` (`stable`, `preview`, `nightly`; source:
`packages/angelos-suite/rootfs/etc/angelos/channels/`) sets `CHANNEL_SERVER`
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
├── VERSION                    release identity (also angelos-suite pkgver)
├── branding/                  banner, logo, preview generated by make assets
├── docs/                      architecture, usage, update channels, images
├── kernel/                    PKGBUILD (linux-angel + headers), source parts, config, patches, modules
├── keys/                      committed public repository key and key docs
├── keyring/                   keyring package
├── packages/angelos-suite/    angelos-suite PKGBUILD, install script and rootfs/ suite tree
├── profile/                   archiso profile and live-only files
│   ├── efiboot/               systemd-boot entries
│   └── airootfs/              live-only etc files; suite comes from the package
├── src/angelbootd/            DRM overlay daemon
└── tools/                     branding, media, repo, signing, ISO and kernel patch helpers
```

Generated artifacts (`build/`, `out/`, `work/`, `profile/repo/`,
`kernel/linux-*.tar.xz`, `kernel/*.pkg.tar.zst`,
`packages/angelos-suite/src/`, `packages/angelos-suite/pkg/` and
`packages/angelos-suite/angelos-suite-*.pkg.tar.zst`) are not tracked.
