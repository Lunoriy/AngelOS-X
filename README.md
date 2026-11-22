# AngelOS!

**1.0 “Auriel” · AngelOS! Kernel 1.0 (Fable) · Terminal-only · Offline installer**

AngelOS! is an independent, Linux-based operating system with its own identity
and a consistently terminal-oriented interface. There is no traditional
desktop: terminal windows make up the entire user environment. Beneath them sit
**AngelOS! Kernel 1.0 (Fable)** — built from the official Arch kernel
configuration — plus a dedicated boot flow, shell, terminal design, and
centralized logging.

This repository contains the complete foundation: an offline repository with
AngelOS! Kernel 1.0 (Fable), an archiso profile, boot overlay, shell
environment, system CLI, logging, Hyprland configuration, an installer for
disk-based systems, signed update channels, bundled media, and a password
policy for installed systems. It also includes the bundled **preset**
(fastfetch, btop, Zsh prompt) and five terminal apps in the same design: media
player, Bluetooth, network, audio, and settings.

---

## Kernel: AngelOS! Kernel 1.0 (Fable)

The installer ISO includes **AngelOS! Kernel 1.0 (Fable)** as the package
`linux-angel`. It is built from the official Arch kernel configuration
(`/boot/config-linux`) plus `kernel/angelos.fragment`, provides `linux`, and
replaces the Arch package in the live and target systems. The kernel is
neither expected on the target system nor downloaded during installation.

- Live ISO: `linux-angel` + `linux-firmware`, UEFI boot via systemd-boot
- Target system: `linux-angel` is installed from `/usr/share/angelos/repo`
- Offline repository: kernel, base packages, dependencies, and optional installer packages
- Initramfs: `vmlinuz-linux-angel`, `initramfs-linux-angel.img`, and fallback
- Changes: Fable identity, 1000 Hz, BBR/fq, ZRAM/ZSWAP, LUKS2, complete
  filesystem support, DRM overlay, AppArmor, and terminal hardware

This makes installation possible on an **empty disk without an existing
operating system and without a network**. The offline repository is created
during the build from the official Arch packages and the locally built kernel,
and is read locally in the live system with `TrustAll`; Ed25519 signing applies
to the project's own update channels.

---

## Components

| Component | Technology | Implementation |
| --- | --- | --- |
| **AngelOS! Kernel** | `linux-angel` 1.0 (Fable), built from the Arch configuration | `kernel/`, `profile/repo/`, `profile/packages.x86_64` |
| **AngelBoot** | DRM overlay daemon (C, libdrm) above the real kernel console | `src/angelbootd/`, `angelboot` |
| **AngelShell** | Zsh + custom modules, prompt, history, guard, profiles | `profile/airootfs/etc/zsh/`, `.../usr/share/angelos/shell/` |
| **AngelTerminal UI** | Hyprland 0.57 (Lua config) + kitty + hyprpaper/mpvpaper | `.../etc/skel/.config/hypr/`, `.../kitty/`, `angelbg` |
| **AngelLog** | Python frontend for journald with colors, filters, and live mode | `.../usr/local/bin/angellog` |
| **angel CLI** | Status, monitoring, boot, configuration, themes, diagnostics | `.../usr/local/bin/angel` |
| **Preset** | fastfetch, btop theme, Zsh prompt, Nerd Font icons | `.../usr/share/angelos/preset/`, `.../shell/` |
| **AngelPlayer** | Media player (VLC rebuild) with mpv IPC, playlist, and seeking | `.../tui/media.py`, `angel-media` |
| **AngelVD** | Video/audio through the libVLC engine, URL streams, and local files | `.../tui/angelvd.py`, `angelVD` |
| **Desktop apps** | Firefox, Discord/Vencord, Telegram, and Thunderbird; transparent windows and shortcuts | `.../hypr/conf/rules.lua`, installer extras |
| **Bluetooth** | BlueZ manager including pairing agent and battery level | `.../tui/bluetooth.py`, `angel-bt` |
| **Network** | NetworkManager for Wi-Fi/LAN, IP, gateway, and DNS | `.../tui/network.py`, `angel-net` |
| **Audio** | PipeWire output/input/streams and default devices | `.../tui/audio.py`, `angel-audio` |
| **Settings** | Appearance, system, preset, and app launching | `.../tui/settings.py`, `angel-settings` |
| **Branding** | Banner, emblem, and wordmark from a single image source | `branding/boot-splash.png`, `tools/make-branding.py` |
| **Boot banner** | Banner as a DRM overlay, emblem extracted from it | `tools/splash-import.py` |
| **Installer** | UEFI, GPT, ext4/btrfs, LUKS2, user and package selection | `angelos-install`, `angelos-extra-packages` |
| **Update channels** | `stable`, `preview`, and `nightly` with pacman repositories | `angel channel`, `/etc/angelos/channels/` |
| **Signing** | Ed25519 for the project's update channels, database, and keyring | `tools/sign-repo.sh`, `keyring/` |
| **Password policy** | pam_pwquality + `angel-passwd`, 12 characters/3 character classes | `/etc/security/pwquality.conf` |
| **Media** | 12-second MP4 loop and start sound bundled | `backgrounds/`, `sounds/`, `tools/make-media.py` |
| **ISO** | archiso profile, UEFI/systemd-boot, five boot modes including the installer | `profile/`, `build.sh` |

### AngelBoot — a real overlay instead of a splash screen

`angelbootd` places the AngelOS! logo as an **alpha-transparent DRM overlay**
above the running framebuffer console. The real kernel and system messages
remain visible beneath it and continue to scroll. There is no Plymouth splash
screen covering the text.

- Displayed through the DRM `alpha` property, premultiplied ARGB8888
- Size: at most 42% of the screen width, positioned above the center
- Without an overlay plane, the daemon exits with status 3 — boot continues
  normally (no black screen)
- Boot phases write their timing to `/run/angelos/boot.timeline` and as a line
  in the kernel log (`/dev/kmsg`), so they appear in the real boot text
- Completion: `SYSTEM READY in <seconds>s` plus the total duration in milliseconds

### Boot modes

Five systemd-boot entries are provided. The **installer is the default entry**;
the live system remains available through “Normal”:

| Entry | Kernel parameters | Behavior |
| --- | --- | --- |
| **Installer** | `angelos.boot=installer` | starts `angelos-install` directly on tty1 (default) |
| Normal | `angelos.boot=normal` | splash overlay, AngelTerminal starts |
| Verbose | `loglevel=7 angelos.boot=verbose` | more kernel messages |
| Recovery | `angelos.boot=recovery` | no Hyprland, rescue shell on tty1 |
| Debug | `loglevel=8 ignore_loglevel systemd.log_level=debug` | maximum diagnostics |

### Splash themes

`minimal`, `dark-angel`, `technical-hud` — each with its own emblem, opacity,
and matching shell/terminal palette. Switch with:
`sudo angel boot splash technical-hud`; shell theme: `angel theme set minimal`.

### Custom boot splash banner

A custom banner (PNG with alpha recommended) is scaled to the boot overlay size
and written to all splash themes:

```bash
# place the banner at branding/boot-splash.png, then:
make splash SPLASH=branding/boot-splash.png
# or target one theme with slight transparency:
python3 tools/splash-import.py banner.png --themes dark-angel --opacity 0.85
```

The banner is the **single source** for the visual identity. `make assets` reads
`branding/boot-splash.png`, writes the banner as `banner.rgba` to all splash
themes, and extracts the emblem (left) and wordmark (right) as
`branding/angelos-logo.png` and `branding/angelos-wordmark.png`. The separately
drawn theme logos from earlier versions no longer exist.

The banner may be wide (e.g. 2103 × 748); `angelbootd` scales it to at most 42%
of the screen width and centers it in the upper area. White on transparent
remains readable over the dark terminal and kernel text. An opaque banner
obscures the kernel text in its area — with `--opacity 0.85` it remains
translucent. JPEG is only read with Pillow installed
(`pacman -S python-pillow`); PNG works without additional packages.

`banner.rgba` takes precedence over `logo.rgba`; `angelbootd` uses the banner
first and only falls back to the emblem when no banner is present.
`make splash` can replace only the banner at any time without extracting the
emblem again.

### Update channels

`stable`, `preview`, and `nightly` are provided as pacman repositories under
`/etc/angelos/channels/`. `sudo angel channel set preview` writes the active
channel and `/etc/pacman.d/angelos-repo.conf`; `angel update` runs
`pacman -Syu`. The server addresses (`repo.angelos.invalid`) are placeholders
and must point to your own repository host. The initial installation is fully
offline; later updates through these channels require a network connection.

### Preset and terminal apps

The bundled preset is the standard look: **black/white, transparent,
video-friendly**. fastfetch shows the logo and system data at first login, btop
uses the grayscale `angelos` theme, and the Zsh prompt uses light grayscale and
Nerd Font icons. Without a Nerd Font, `ANGELOS_ICONS=0` switches to text
labels. Repair: `angel preset install`; status: `angel preset status`.

Five terminal apps share the same interface (`curses`, grayscale 245–255, no
background colors, box-drawing characters, ASCII fallback):

| App | Command | Function |
| --- | --- | --- |
| **AngelPlayer** | `angel media` | VLC rebuild: library, playlist, pause, seek, volume, repeat/shuffle; playback via mpv IPC (video opens an mpv window) |
| **Bluetooth** | `angel bt` | Adapter on/off, scanning, pairing with passkey/PIN agent, connect, trust, remove, battery level |
| **Network** | `angel net` | Scan/connect Wi-Fi, manage LAN, saved connections, IP/gateway/DNS |
| **Audio** | `angel audio` | Output devices, input devices, and streams; set default, volume, mute |
| **Settings** | `angel settings` | Theme, transparency, background, start sound, update channel, hostname, timezone, password, preset |

**AngelVD** adds a dedicated libVLC component to the five apps. It does not
invoke VLC as an external program; it loads `libvlc` directly through
`ctypes`. MP4/MP3 and other VLC formats can be opened via HTTP/HTTPS or from the
filesystem; the shared grayscale TUI controls pause, seek, volume, speed,
fullscreen, subtitles, and audio/video tracks.

```bash
angelVD https://example.com/video.mp4
angelVD --audio https://example.com/music.mp3
angelVD --fullscreen ~/Videos/movie.mp4
angelVD stop
```

`angel vd <URL>` is the same entry point through the Angel CLI. Graphical mode
opens a libVLC video window; `--audio` and `--terminal` remain without a video
window. Terminal mode plays audio — graphical mode is intended for visible
video. The engine packages are `libvlc`, `vlc-plugins-base`,
`vlc-plugins-extra`, `vlc-plugins-video-output`, and `vlc-plugin-pulse`; VLC 3
uses XWayland under Hyprland (already provided by Hyprland).

### Desktop apps and transparency

Firefox, Discord (with Vencord), Telegram Desktop, and Thunderbird are optional
packages in the installer checklist. Hyprland displays their windows
transparently in the preset (`0.92` active, `0.88` inactive) and makes them
opaque in fullscreen. The rules are in `conf/rules.lua`; the shortcuts are
`SUPER+ALT+F` (Firefox), `SUPER+ALT+D` (Discord/Vencord), and `SUPER+ALT+T`
(Telegram).

Vencord is not an official Arch package. If selected in the installer, Discord
is installed automatically and the official Vencord installer is provided as
`angel vencord`. After starting Discord for the first time, run
`angel vencord` once; the helper downloads the upstream installer and patches
the existing Discord installation.

```bash
angel vencord
```

`angel center` starts the control center with all five terminal apps. System
actions that write data run normally first and escalate to sudo only when
permission is missing; the password is passed exclusively over stdin and never
displayed. The five tool apps support `--selftest` for parser checks.

---

## Repository

```
AngelOS!/
├── VERSION                     release identity (1.0 “Auriel”, Fable kernel)
├── Makefile                    assets · angelbootd · kernel · iso-repo · iso · run · check
├── build.sh                    ISO build (renders pacman.conf, invokes mkarchiso)
├── kernel/                     AngelOS! Kernel 1.0 (Fable)
│   ├── PKGBUILD                linux-angel (Arch configuration + Fable)
│   ├── angelos.fragment        AngelOS! kernel changes
│   ├── linux-angel.preset      mkinitcpio preset
│   ├── 0001-angelos-boot-announcement.patch  boot announcement
│   ├── patches/                conventions for additional patches
│   └── modules/angelos_ident/  identity module (/dev/angelos)
├── keyring/                    angelos-keyring (signature verification)
├── keys/                       public repository key (make keys)
├── src/angelbootd/             DRM overlay daemon
├── profile/
│   ├── profiledef.sh           archiso profile (UEFI, squashfs/zstd)
│   ├── packages.x86_64         package selection (fastfetch, eza, bluez/bluez-utils)
│   ├── pacman.conf.in          template with local [angelos] repository
│   ├── airootfs/usr/share/angelos/repo/  offline package source in the ISO
│   ├── efiboot/                systemd-boot entries
│   └── airootfs/               live filesystem (etc, home skeletons, tools)
│       ├── usr/share/angelos/preset/   fastfetch, btop, prompt, ICONS.md
│       ├── usr/share/angelos/tui/      shared TUI + five apps + AngelVD
│       └── usr/local/bin/angel-{media,bt,net,audio,settings,center} + angelVD + angel-vencord
├── branding/                   boot banner, extracted emblem + wordmark
├── tools/                      branding, media, offline repo, signing, checks, QEMU runner
└── docs/concept.md             project concept and technical decisions
```

---

## Building

Requirements: **Arch Linux** (or an Arch container) with `base-devel`,
`archiso`, `pacman-contrib`, `libdrm`, and `python`; for `make media`, also
`ffmpeg`, `python-numpy`, and `python-pillow`. `make kernel` needs the official
Arch kernel configuration `/boot/config-linux` (or a verified
`kernel/arch.config`) and the usual kernel build tools. The build machine needs
internet access once to download sources and populate the offline repository.

```bash
sudo pacman -S --needed base-devel archiso pacman-contrib libdrm python \
  ffmpeg python-numpy python-pillow

make check          # syntax and consistency checks
make check-patches  # check kernel patches against the sources
make assets         # import banner, extract emblem/wordmark
make media          # generate MP4 background and start sound (ffmpeg)
make splash         # optional: import only a new boot banner
make angelbootd     # compile the overlay daemon (to build/angelbootd)
make kernel         # build AngelOS! Kernel 1.0 (Fable)
make keys           # create/export the Ed25519 repository key
make repo           # build and sign the optional update repository
make keyring        # build the angelos-keyring package
make iso-repo       # load kernel + base/extra packages into the offline repository
make iso            # build the offline installer ISO in out/
make run            # start the ISO in QEMU (UEFI, virtio-gpu)
```

`make iso` is the complete path: it builds assets, media, and the overlay
daemon; builds AngelOS! Kernel 1.0 (Fable); downloads the complete target system,
including the kernel, all dependencies, and the optional installer packages,
into `profile/repo` once; and then invokes `build.sh`. The build machine needs
internet access for this; **the later installation does not**. `make iso` is
started as a normal user and escalates itself for `pacman`/`mkarchiso` via
`sudo`. `build.sh` renders `profile/pacman.conf` with the absolute path to the
local repository.

Result: `out/angelos-<YYYY.MM.DD>-x86_64.iso`

---

## Usage

The ISO starts directly in the **AngelOS! installer** on tty1 by default. The
installer partitions the selected disk and installs AngelOS! Kernel 1.0
(Fable) and the complete package list from the **offline repository on the
ISO**. Neither an existing operating system nor a network connection is
required. The preset, themes, splash, Hyprland, kitty, and fastfetch design are
carried over to the target system. For the live system, select **Normal** in
the boot menu; the terminal window opens with AngelShell. The live user is
`angel` (autologin on tty1, `sudo` without a password — intended only for the
live system).

| Command | Effect |
| --- | --- |
| `angel center` | control center for all terminal apps |
| `angel vd <URL>` | AngelVD: video/audio through libVLC (also `angelVD <URL>`) |
| `angelVD stop` | stop a running AngelVD playback |
| `angel vencord` | set up Vencord for the existing Discord installation |
| `angel media` | media player (VLC rebuild) with mpv |
| `angel bt` | Bluetooth manager |
| `angel net` | Wi-Fi/LAN manager |
| `angel audio` | audio input/output and streams |
| `angel settings` | appearance, system, and preset settings |
| `angel preset status` | check the fastfetch/btop preset; `install` repairs it |
| `angel status` | system overview with CPU, RAM, GPU, network, and theme |
| `angel monitor` | live monitoring (btop) |
| `angel boot timeline` | boot phases and duration in milliseconds |
| `angel boot status` | mode, splash theme, opacity, and start sound |
| `angel theme set <name>` | shell, terminal, and Hyprland palette |
| `angel transparency 0.9` | opacity of terminal windows |
| `angel profile set admin` | switch shell profile |
| `angel config set KEY VALUE` | write a user setting |
| `angel doctor` | system diagnostics |
| `sudo angel install` | start the disk installer |
| `sudo angelos-install --user angel --extras firefox,vencord` | installer with fixed extra packages (without checklist) |
| `angel channel list` | list update channels |
| `sudo angel channel set preview` | switch channel, rewrite repository |
| `angel update` | update the system through the active channel |
| `angel-passwd` | change password with policy validation |
| `angellog -f` | live logging with colors and priorities |
| `angellog -p err -b` | only errors from the current boot |

The installer asks in the terminal for the **username**, the **root password**,
and the **user password**. It then opens a checklist for extra packages (yazi,
cava, firefox, discord, vencord, …). `btop`, `fastfetch`, `eza`, and `fzf` are
already part of the base system. For automation: `--user NAME`,
`--extras LIST`, or `--no-extras`; `--yes` skips the interactive package
selection. When `vencord` is selected, `discord` is added automatically; the
patch runs after the first Discord launch via `angel vencord`.

Global shortcuts: `SUPER+Return` terminal, `SUPER+SHIFT+C` control center,
`SUPER+ALT+M` media, `SUPER+ALT+B` Bluetooth, `SUPER+ALT+N` network,
`SUPER+ALT+A` audio, `SUPER+ALT+E` settings, `SUPER+ALT+F` Firefox,
`SUPER+ALT+D` Discord/Vencord, `SUPER+ALT+T` Telegram, `SUPER+D` monitor,
`SUPER+SHIFT+L` live log, `SUPER+B` change background, `SUPER+1…0`
workspaces, `SUPER+SHIFT+1…0` move window, `SUPER+F` fullscreen.

Configuration:

- System: `/etc/angelos/terminal.conf`, `/etc/angelos/boot.conf`
- User: `~/.config/angelos/settings.conf`
- Shell: `/etc/zsh/zshrc` + `/usr/share/angelos/shell/*.zsh`
- Hyprland: `~/.config/hypr/hyprland.lua` + `conf/*.lua`
- kitty: `~/.config/kitty/kitty.conf` + `angel-theme.conf`, `angel-opacity.conf`
- Themes: `/usr/share/angelos/themes/<name>/theme.conf`

---

## Status and limitations

**Implemented:** offline installer ISO with AngelOS! Kernel 1.0 (Fable) and the
complete target repository; archiso profile with UEFI boot and five boot modes
including the installer that starts directly; overlay daemon including
phase timing; AngelShell with prompt, autosuggestions, syntax colors, history,
command guard, and profiles; `angel` CLI; AngelLog; Hyprland Lua configuration;
kitty with transparency; background service for JPEG/MP4; installer for
disk-based systems (UEFI, ext4/btrfs, LUKS2); signed update channels with
keyring; `stable`/`preview`/`nightly`; 12-second MP4 background and start sound;
password policy via pam_pwquality and `angel-passwd`; branding from the bundled
banner; the built-in preset (fastfetch, btop, prompt, icons); five terminal apps
(media player, Bluetooth, network, audio, settings); the libVLC streaming
component AngelVD; optional desktop apps with transparent windows (Firefox,
Discord, Telegram, Thunderbird, Vencord helper); check scripts with `--selftest`
parsers and TUI smoke tests.

**Not run in this environment:** the kernel and ISO build (`make kernel` /
`make iso`; no Arch, no `mkarchiso`, no root privileges), the offline-repository
build, the overlay daemon on real DRM hardware, the Hyprland session, a real
installation run on a disk, the transparent GUI windows and the Vencord patch,
and the GPG/`repo-add` run (no `gpg`/`repo-add` in this environment). The five
apps were rendered and exited with parser self-tests and in a PTY with simulated
tools. AngelVD was verified with a parser self-test and in a PTY against a
mock libVLC interface; the engine was also loaded against the real Arch
libVLC 3.0.24 and initialized in both modes. Real playback, video output, sound,
subtitles, and Nerd Font rendering in the target terminal were not tested. Real
BlueZ, NetworkManager, and PipeWire hardware as well as mpv playback were also
not tested.

---

## Security

The live system grants `NOPASSWD` sudo to `angel` — exclusively for the live
session. The installer does not copy this rule: installed systems use
`%wheel ALL=(ALL:ALL) ALL` with a password.

The password policy (`minlen = 12`, three character classes, maxrepeat 3,
dictionary and username checks) applies through `pam_pwquality` for `passwd`,
`login`, and `chpasswd`; `angel-passwd` checks the same rules in advance. The
installer applies it to both the user and root.

## License

GPL-2.0-only, unless stated otherwise in individual files.
