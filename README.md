# AngelOS!

[![Python](https://img.shields.io/badge/Python-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![Shell](https://img.shields.io/badge/Shell-121011?logo=gnu-bash&logoColor=white)](https://www.gnu.org/software/bash/)
[![Arch Linux](https://img.shields.io/badge/Arch%20Linux-1793D1?logo=arch-linux&logoColor=white)](https://archlinux.org/)

Terminal-first, Arch-based installation image with its own kernel: **1.0 "Auriel"**, Kernel **1.0 "Fable"** (`linux-angel`), an offline installer, the AngelBoot boot overlay and signed update channels. UEFI, systemd-boot, ext4/btrfs, optional LUKS2.

## Build

Requires Arch Linux with `base-devel`, `archiso`, `pacman-contrib`, `libdrm`, `python`, `ffmpeg`, `python-numpy` and `python-pillow`.

```bash
sudo pacman -S --needed base-devel archiso pacman-contrib libdrm python \
  ffmpeg python-numpy python-pillow

make check      # syntax and consistency checks
make kernel     # AngelOS! Kernel 1.0 (Fable)
make iso        # out/angelos-<YYYY.MM.DD>-x86_64.iso
make run        # boot the ISO in QEMU (UEFI)
```

The kernel source, base configuration and patches are vendored in `kernel/`;
`make kernel` needs no network access. See [kernel/README.md](kernel/README.md)
for the layout and the kernel update workflow.

## Usage

The ISO boots into the installer on tty1. The live system is the **Normal** entry in the systemd-boot menu, user `angel`.

| Command | Purpose |
| --- | --- |
| `angel center` | control center for the terminal apps |
| `sudo angel install` | disk installer |
| `angel update` | update through the active channel |
| `angel status` | system overview |

## Documentation

- [Project concept](docs/concept.md) · [Kernel package](kernel/README.md) · [Branding](branding/README.md)
- [Repository signing](keyring/README.md) · [Public key](keys/README.md)

## Status

Kernel and ISO builds, real-hardware installation and hardware-specific audio/Bluetooth/network tests need an Arch host and a physical machine; see [docs/concept.md](docs/concept.md).

## License

GPL-2.0-only, unless stated otherwise in individual files.
