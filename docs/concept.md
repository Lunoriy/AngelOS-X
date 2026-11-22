# AngelOS! — Project concept

Status: 22 November 2026 · Release 1.0 “Auriel” · AngelOS! Kernel 1.0 (Fable)

## 1. Identity and vision

AngelOS! is an independent, Linux-based operating system with its own identity
and a consistently terminal-oriented interface. It does not feel like a classic
distribution with GNOME or KDE, but like a modern, elegant environment designed
entirely for working in the terminal. Custom components, custom design, custom
system tools, and AngelOS! Kernel 1.0 (Fable) as a solid foundation form the
basis.

Confirmed: a distinct OS identity (version names, codenames, logos, release
channels), AngelOS! Kernel 1.0 (Fable), AngelBoot, AngelShell, AngelTerminal UI,
AngelLog, the terminal-only concept, Zsh, transparent terminals, JPEG/MP4
backgrounds, and a Hyprland-based window manager.

## 2. Technical decisions

| Area | Decision | Rationale |
| --- | --- | --- |
| Base | Arch Linux (rolling) | latest kernel, Hyprland, and Mesa packages |
| Kernel | `linux-angel` 1.0 (Fable) | built from the official Arch kernel configuration; fully included in the offline repository |
| Kernel identity | `ANGELOS_KERNEL="fable"`, `ANGELOS_KERNEL_LOCALVERSION="-fable1"` | dedicated package name, `/dev/angelos`, and visible Fable identity |
| Compositor | Hyprland 0.57 with Lua configuration | modern Wayland management, transparency, blur, keyboard operation |
| Terminal | kitty | GPU-accelerated, true alpha transparency, remote control |
| Shell | Zsh | confirmed; autosuggestions, syntax colors, extensible widgets |
| Backgrounds | hyprpaper (JPEG), mpvpaper (MP4) | static and animated, per monitor |
| Boot overlay | custom DRM overlay daemon (C) | logo above real kernel messages, no covering splash screen |
| Logging | journald + AngelLog | single source, filters, and live mode |
| Bootloader | systemd-boot (UEFI) | five boot modes as entries including the installer, lightweight |

The candidates mentioned during the concept phase (Sway, WezTerm, foot,
Plymouth) were therefore resolved: Hyprland, kitty, and a custom overlay daemon
instead of Plymouth. Sway/foot remain possible alternatives for later.

### Offline installer

The installer ISO is self-contained: `make kernel` builds **AngelOS! Kernel 1.0
(Fable)** from the Arch configuration; `make iso-repo` downloads the kernel, the
target packages, all dependencies, and the optional installer packages to
`profile/repo`. `build.sh` copies this repository to
`/usr/share/angelos/repo` in the live system and creates the pacman database
there. The installer uses only `file:///usr/share/angelos/repo`; `pacman -Sy`
and `pacstrap` require neither `core`/`extra` nor an existing system on the
target disk. The AngelOS! kernel is installed along with the system, but the
offline repository itself is not permanently copied to the target system. Only
later updates through the project's own channels require a network connection
again.

The kernel deliberately remains a separate package, `linux-angel`: it provides
`linux`, conflicts with the Arch package `linux`, and can be updated through the
normal package tree without losing the AngelOS! changes.

### Kernel changes (Fable)

- **Identity:** `CONFIG_LOCALVERSION="-fable1"`, hostname `angelos`, boot
  announcement `AngelOS! Kernel 1.0 (Fable)`, and the identity module
  `angelos_ident` with `/dev/angelos` and `/sys/kernel/angelos/identity`.
- **System foundations:** cgroups, namespaces, seccomp, audit, epoll, eventfd,
  timerfd, inotify/fanotify, io_uring, and Unix/IPv4/IPv6 sockets for systemd,
  Wayland, and the terminal session.
- **Latency:** dynamic preemption, 1000 Hz, high-resolution timers, PSI,
  `sched_ext`, CPUFreq with `schedutil`, and the menu idle governor.
- **Memory:** ZRAM with ZSTD, ZSWAP, ZPOOL/ZBUD, and LZ4/XZ/ZSTD compression.
- **Storage:** NVMe/AHCI/SCSI, device mapper, LUKS2 (DM-Crypt), integrity,
  snapshots, and BFQ/Kyber I/O schedulers.
- **Filesystems:** ext4, btrfs, f2fs, XFS, FAT/VFAT, exFAT, NTFS3, ISO9660,
  SquashFS, EROFS, overlayfs, and FUSE for offline installation and ISO
  operation.
- **Graphics:** DRM/KMS, FBDEV emulation, SimplEDRM, and AMD, Intel, Nouveau,
  Virtio-GPU, Bochs, QXL, VMware, and VirtualBox for real hardware and QEMU.
- **Audio/network:** ALSA, USB audio, HDA, SoundWire, Virtio Sound, BBR/FQ,
  Wi-Fi, Bluetooth, and USB network drivers.
- **Security/diagnostics:** AppArmor, Yama, Landlock, lockdown, hardened usercopy,
  stack protector, KASLR, strict kernel/module permissions, Magic SysRq, PStore,
  Ftrace, and DebugFS.
- **Virtualization:** KVM guest, Virtio block/network/console/FS, 9p, and
  QEMU-FW-CFG for reproducible ISO testing.

## 3. AngelBoot

The system start is a visible part of the identity. There is no splash screen
that hides the boot process.

- Real kernel output remains visible (`loglevel=6`).
- The logo is an alpha-transparent DRM overlay above the console.
- Live hardware data: CPU, RAM, temperatures, detected devices (via `/sys`).
- Boot phases: firmware, kernel, hardware detection, filesystem, services.
- Per-phase timing in milliseconds, total duration at `SYSTEM READY`.
- Error screen: failed services and diagnostics in the rescue shell.
- Optional start sound, can be disabled.
- Boot modes: Installer (default), Normal, Verbose, Recovery, Debug.
- Splash themes: Minimal, Dark Angel, Technical HUD.

## 4. AngelShell

Zsh is the default shell, with a custom environment on top:

- Preset prompt with emblem, user, host, directory, Git status, project icons,
  command duration, and error block
- fastfetch with the AngelOS logo at first login (can be disabled)
- Nerd Font icons with ASCII fallback (`ANGELOS_ICONS=0`)
- Suggestions while typing, accepted with Tab
- Syntax highlighting for commands, arguments, paths, and errors
- Custom commands: `angel status`, `angel monitor`, `angel boot`, `angel config`
- Dashboard: live CPU, RAM, GPU, network, processes (`angel monitor` → btop)
- Searchable history with timestamps (fzf, `angel history`)
- Global shortcuts for windows, terminals, and workspaces
- Terminal multiplexer: kitty tabs and windows, Hyprland workspaces
- Shell themes matching the branding
- Notifications for updates, errors, and system warnings
- Command guard with confirmation before destructive actions
- Shell profiles: development, admin, monitoring, recovery

## 5. AngelTerminal UI

A complete graphical environment, exclusively for terminals:

- Zsh as the shell, kitty as the terminal, Hyprland as the window manager
- Transparent terminal windows with adjustable opacity
- JPEG backgrounds via hyprpaper, MP4 video via mpvpaper
- No desktop icons, no panel, no classic desktop shell
- Keyboard at the center, window arrangement through workspaces
- Terminal windows are the central user interface

## 6. Preset and terminal apps

The bundled preset is the binding default look: black/white, transparent, light
grays only, no background colors. It consists of fastfetch (text and image
logo), the btop theme `angelos`, and the Zsh prompt. Source files live under
`/usr/share/angelos/preset`, user copies under `/etc/skel/.config`;
`angel preset install` repairs them.

Five system apps use the same curses base (`/usr/share/angelos/tui/ui.py`):
box-drawing characters, grayscale 245–255, `use_default_colors()` for
transparency, Nerd Font icons with text fallback. Write actions are executed
via sudo only when permission is missing; the password is passed over stdin.
AngelVD uses the same base for media control.

| App | Technology | Scope |
| --- | --- | --- |
| **AngelPlayer** | mpv + JSON IPC | library, playlist, pause, seek, volume, repeat/shuffle; video in the mpv window |
| **Bluetooth** | bluetoothctl + PTY agent | power, scan, pairing (passkey/PIN), connect, trust, remove, battery |
| **Network** | nmcli | Wi-Fi scan/connect, LAN, saved connections, IP/gateway/DNS |
| **Audio** | wpctl | sinks, sources, streams, default device, volume, mute |
| **Settings** | angel CLI + systemd | theme, transparency, background, channel, hostname, timezone, password, preset |

Launch them through `angel center` or directly (`angel media`, `angel bt`,
`angel net`, `angel audio`, `angel settings`); Hyprland binds
`SUPER+SHIFT+C` and `SUPER+ALT+M/B/N/A/E`.

The installer also offers optional desktop apps: Firefox, Discord, Telegram
Desktop, and Thunderbird. Hyprland shows their windows transparently (active
0.92, inactive 0.88) and opaque in fullscreen; the rules are in
`conf/rules.lua`, and the launch shortcuts are `SUPER+ALT+F/D/T`. Vencord is not
an official Arch package: selecting it automatically adds Discord and sets up
the patch after the first Discord start with `angel vencord` through the
official upstream installer.

## 7. AngelVD — video and audio through libVLC

AngelVD is the media component for direct URLs and local files. It does not
invoke VLC as an external program; it binds the libVLC C API through `ctypes`.
Playback, keyboard control, and presentation therefore remain inside AngelOS!.
The required packages are the official `libvlc`, `vlc-plugins-base`,
`vlc-plugins-extra`, `vlc-plugins-video-output`, and `vlc-plugin-pulse`;
`python-vlc` from the AUR is not needed.

```bash
angelVD https://example.com/video.mp4
angelVD https://example.com/music.mp3
angelVD ~/Videos/movie.mp4
angelVD --audio https://example.com/music.mp3
angelVD --fullscreen https://example.com/video.mp4
angelVD stop
```

The TUI controls pause/resume, seeking, volume, mute, speed, fullscreen,
subtitle files, and the selection of audio, video, and subtitle tracks.
Graphical mode opens a libVLC video window; audio/terminal mode remains without
a video window and plays audio — visible video requires graphical mode.
HTTP/HTTPS and other VLC-compatible protocols are provided by the plugins.
External subtitles can be loaded with `--subtitle FILE`. Playback errors go to
AngelLog via `logger -t angelvd`; initial volume, speed, and mode come from
`ANGELVD_VOLUME`, `ANGELVD_SPEED`, and `ANGELVD_MODE` in AngelConfig.

## 8. AngelLog

One central place for system messages:

- Live logging (`angellog -f`)
- Timestamps with milliseconds
- Colors by priority
- Priorities (emerg through debug)
- Filter by unit, source, period, text, and boot
- Usable both during boot and while the system is running

## 9. Project status

| Area | Status |
| --- | --- |
| AngelOS! identity | Confirmed and implemented |
| AngelOS! Kernel 1.0 (Fable) | `linux-angel` in the offline repository; installation without network |
| AngelBoot | Confirmed; overlay, phases, modes, and themes implemented |
| AngelShell | Confirmed; modules and commands implemented |
| AngelTerminal UI | Confirmed; Hyprland/kitty/backgrounds implemented |
| AngelLog | Confirmed; filters and live mode implemented |
| Terminal-only concept | Confirmed |
| Zsh | Confirmed |
| Transparent terminals | Confirmed |
| JPEG/MP4 backgrounds | Confirmed (MP4 requires mpvpaper) |
| Hyprland window manager | Confirmed (0.57, Lua) |
| Installer | Implemented: UEFI, GPT, ext4/btrfs, LUKS2, systemd-boot |
| Kernel patch/module | Permanent part of `linux-angel`; boot announcement and `angelos_ident` |
| Signed update channels | Implemented: Ed25519, `.sig`, signed DB, keyring |
| Update channels | Implemented: `stable`, `preview`, `nightly` |
| MP4 + start sound | Implemented and bundled |
| Password policy | Implemented: pam_pwquality + `angel-passwd` |
| Preset | Implemented: fastfetch, btop, prompt, icons, `preset` theme |
| Terminal apps | Implemented: media, Bluetooth, network, audio, settings |
| AngelVD | Implemented: libVLC through ctypes, URL/file, controls, subtitles, tracks |
| Desktop apps | Optional: Firefox, Discord, Telegram, Thunderbird; transparent Hyprland windows |
| Vencord | Helper and official upstream installer; patch after the first Discord start |
| TUI verification | Parser self-tests + PTY smoke tests passed |

What remains is verification on real hardware: the overlay on DRM, a complete
installation run on an empty disk, Hyprland/mpvpaper, transparent GUI windows,
the Vencord patch, the offline-repository build (`make iso-repo`), optionally a
signed update-repository build with `repo-add`, and real BlueZ, NetworkManager,
and PipeWire devices. These steps require Arch Linux, root, and a target device,
and cannot be performed in the build environment.

## 10. Implementation 1.0

- **Installer:** `angelos-install` partitions GPT (1 GiB ESP, rest root),
  optionally LUKS2, installs via pacstrap from the local offline repository,
  and configures systemd-boot, NetworkManager, users, and passwords.
  Interactively it asks for the
  username, root password, and user password, plus a checklist for extra
  packages (`angelos-extra-packages`, catalog
  `install/extra-packages.tsv`). `--extras`, `--no-extras`, and `--user`
  automate the process; `--dry-run` shows all steps.
- **Kernel:** `make kernel` builds `linux-angel` from the official Arch kernel
  configuration and the fragment `kernel/angelos.fragment`. The package provides
  `linux`, replaces the Arch package, and contains the boot announcement patch
  and the identity module `angelos_ident`. The installer ISO includes this
  kernel and its initramfs.
- **Packages:** The installer ISO reads its local repository with
  `SigLevel = Optional TrustAll`; the remaining packages come from the official
  Arch repositories, the kernel from `linux-angel`. For the project's own update
  channels, `tools/sign-repo.sh` creates an Ed25519 key and signs packages and
  `angelos.db`; `keyring/` builds the corresponding keyring package.
- **Channels:** `/etc/angelos/channels/{stable,preview,nightly}.conf`;
  `angel channel set` writes `/etc/pacman.d/angelos-repo.conf`.
- **Media:** 12-second MP4 loop (H.264, 1280 × 720) and 3.4-second start sound
  (Vorbis).
- **Passwords:** `pam_pwquality` with 12 characters, three character classes,
  maxrepeat 3, dictionary and username checks; identical in `angel-passwd` and
  the installer.
- **Preset/apps:** fastfetch, btop theme, and prompt are standard; five curses
  apps share the palette, borders, and sudo escalation. `make check` verifies
  syntax, parser self-tests, and preset integration.
- **AngelVD:** custom libVLC binding through `ctypes` (no AUR package), TUI for
  URL and file playback, pause, seek, volume, speed, fullscreen, subtitles, and
  tracks; `angelVD stop` cleanly terminates the running instance.
- **Desktop apps:** Firefox, Discord, Telegram, and Thunderbird as optional
  installer packages; transparent Hyprland windows with opaque fullscreen and
  shortcuts. Vencord is set up as the official upstream installer via
  `angel vencord` after the first Discord start.
