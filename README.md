# AngelOS!

**A terminal-first, Arch-based operating system with its own kernel.**

**1.0 “Auriel”** · **Kernel 1.0 “Fable”** · **Offline installer**

AngelOS! replaces the traditional desktop with a focused terminal environment.
Built from Arch Linux, it ships its own kernel, boot experience, shell,
installer, signed update channels, and five terminal apps — with no desktop
icons, panels, or unnecessary layers.

[Full project concept](docs/concept.md) · [Kernel](kernel/) · [Build](#build) · [Documentation](#documentation)

## Highlights

- **AngelOS! Kernel 1.0 (Fable)** — `linux-angel`, built from the official Arch
  kernel configuration with 1000 Hz scheduling, BBR/fq, ZRAM/ZSWAP, LUKS2, and
  AppArmor.
- **Offline installer** — install on an empty disk without an existing OS or a
  network connection. UEFI, systemd-boot, ext4/btrfs, and optional LUKS2.
- **Terminal-only interface** — Hyprland, kitty, and Zsh with transparent
  windows, JPEG/MP4 backgrounds, and a keyboard-first workflow.
- **AngelBoot** — an alpha-transparent DRM overlay that keeps the real kernel
  messages visible while the AngelOS! mark sits above them.
- **Preset and apps** — fastfetch, btop, Zsh prompt, and Nerd Font icons, plus
  AngelPlayer, Bluetooth, network, audio, settings, and the libVLC-based AngelVD.
- **Signed updates** — `stable`, `preview`, and `nightly` channels with Ed25519
  signatures and a dedicated keyring.

## Build

Requirements: Arch Linux with `base-devel`, `archiso`, `pacman-contrib`,
`libdrm`, `python`, `ffmpeg`, `python-numpy`, and `python-pillow`.

```bash
sudo pacman -S --needed base-devel archiso pacman-contrib libdrm python \
  ffmpeg python-numpy python-pillow

make check          # syntax and consistency checks
make kernel         # build AngelOS! Kernel 1.0 (Fable)
make iso            # assemble the offline installer ISO
```

The kernel needs `/boot/config-linux` or a verified `kernel/arch.config`. The
build machine needs internet access once; the resulting installation does not.

**Output:** `out/angelos-<YYYY.MM.DD>-x86_64.iso`

## Usage

The ISO boots directly into the installer on tty1. For the live system, choose
**Normal** in the systemd-boot menu; the live user is `angel`.

| Command | Purpose |
| --- | --- |
| `angel center` | control center for the terminal apps |
| `angel status` | system overview |
| `sudo angel install` | disk installer |
| `angel update` | update through the active channel |
| `angelVD <URL>` | play video/audio through libVLC |
| `angel-passwd` | change password with policy validation |

## Documentation

- [Project concept and technical decisions](docs/concept.md)
- [Kernel package and Fable configuration](kernel/) · [Kernel modules](kernel/modules/README.md) · [Kernel patches](kernel/patches/README.md)
- [Branding assets](branding/README.md) · [Repository signing](keyring/README.md) · [Public key](keys/README.md)
- [Installed quick reference](profile/airootfs/usr/share/doc/angelos/README.md)
- [Preset](profile/airootfs/usr/share/angelos/preset/README.md) · [Icon reference](profile/airootfs/usr/share/angelos/preset/ICONS.md)

## Status

The offline installer, Fable kernel package, boot overlay, shell, terminal UI,
installer, update channels, preset, and terminal apps are implemented. The
kernel and ISO build, real hardware installation, Hyprland session, and
hardware-specific BlueZ/NetworkManager/PipeWire tests cannot be run in this
environment; see the concept document for the full verification status.

## Security and license

The live session uses passwordless sudo for `angel`; installed systems do not.
Passwords follow a 12-character, three-class policy through `pam_pwquality`.

GPL-2.0-only, unless stated otherwise in individual files.
