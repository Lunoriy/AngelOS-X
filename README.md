![AngelOS!](docs/images/banner.png)

# AngelOS!

[![Arch Linux](https://img.shields.io/badge/base-Arch%20Linux-1793D1?logo=arch-linux&logoColor=white)](https://archlinux.org/)
[![Kernel](https://img.shields.io/badge/kernel-linux--angel%201.0%20%28Fable%29-555555?logo=linux&logoColor=white)](kernel/README.md)
[![License](https://img.shields.io/badge/license-GPL--2.0--only-blue)](https://www.gnu.org/licenses/old-licenses/gpl-2.0.html)

AngelOS! is a terminal-first operating system based on Arch Linux. The current
release is 1.0 "Auriel" with the AngelOS! Kernel 1.0 "Fable" (`linux-angel`,
Linux 7.3.5). It boots as a UEFI live ISO with an offline installer: the
kernel, target packages and optional extras sit in a local pacman repository on
the image, so installing to disk needs no network. The installed system starts
Hyprland with kitty and Zsh, the AngelOS! bar and launcher, desktop tools
(screenshots, recording, clipboard), a small set of terminal apps, Angel Player
(transparent glass player), AngelOS VLC (VLC with the AngelOS glass
interface), AngelVD TUI, Yazi, AngelBoot boot reporting, and AngelLog.

## Architecture

```mermaid
flowchart TD
    FW[UEFI firmware] --> SB[systemd-boot]
    SB --> K[linux-angel 7.3.5<br/>boot announcement + angelos_ident]
    K --> S[systemd + AngelBoot phases<br/>angelbootd DRM overlay]
    S --> SES[angel-session on tty1]
    SES --> H[Hyprland + kitty + Zsh<br/>AngelShell, angelbg]
    H --> BAR[angel-bar top bar + angel-launcher]
    H --> CLI[angel CLI]
    H --> TUI[angel center: media, Bluetooth, network, audio, settings]
    H --> VD[AngelVD player<br/>angelvd glass + angelVD TUI, libVLC]
    H --> DT[Desktop tools<br/>angel-shot, angel-record, angel-clip]
    H --> FM[Yazi + VLC]
    H --> LOG[angellog journalctl frontend]

    K --> R[make kernel: linux-angel + linux-angel-headers]
    SUITE[make suite: angelos-suite package] --> REPO[make iso-repo: offline repo]
    R --> REPO
    REPO --> ISO[make iso: mkarchiso]
    ISO --> INST[angelos-install on the live ISO]
    INST --> T[target: GPT, ESP, ext4/btrfs, optional LUKS2, systemd-boot]
    T --> UPD[Update channel<br/>angel channel/update, signed repo]
```

See [docs/architecture.md](docs/architecture.md) for the components, boot flow
and installer internals.

## Build

Build on Arch Linux with network access. The installation itself is offline.

```bash
sudo pacman -S --needed base-devel archiso pacman-contrib libdrm python \
  ffmpeg python-numpy python-pillow bc bison cpio flex gettext git kmod \
  libelf pahole perl tar xz zstd

make check-patches  # apply the kernel patches offline
make kernel         # build linux-angel and linux-angel-headers 1.0 (Fable)
make suite          # build the angelos-suite package and add it to profile/repo
make iso            # assets, media, overlay daemon, offline repo, ISO
```

The AngelOS! suite (bar, launcher, shell, installer, players, configs and
desktop entries) is the package `angelos-suite`, built from
`packages/angelos-suite/` by `make suite`. Its version comes from `VERSION`.
The live ISO and the installer take the suite from the offline repository as a
package; no suite file is copied loose from `profile/airootfs/`. See
[packages/angelos-suite/README.md](packages/angelos-suite/README.md) for the
file inventory and the package details.

The kernel source, base configuration and patches are vendored in `kernel/`;
`make kernel` needs no network access. It reassembles
`kernel/linux-7.3.5.tar.xz` from the four parts in `kernel/source/` with
`kernel/source/assemble.sh`, checks the pinned SHA-256 and builds
`linux-angel` plus the split `linux-angel-headers` package. `make iso` writes
`out/angelos-<YYYY.MM.DD>-x86_64.iso`. See [kernel/README.md](kernel/README.md)
for the layout and the kernel update workflow.

## Usage

The ISO boots to the installer on tty1 (the `Installer` entry). `Normal` starts
the live session as user `angel`.

```bash
sudo angel install          # offline disk installer
angel center                # control center for the terminal apps
angel glass                 # Angel Player: transparent glass libVLC player
angel vd <URL>              # AngelVD TUI: terminal libVLC player
angel files                 # Yazi file manager (aliases: files, y)
angel vlc                   # VLC with the AngelOS glass interface
angel status                # system overview
angel update                # update through the active channel
```

The installer asks for the user name, passwords and optional packages, then
wipes the selected disk and installs from the ISO's local repository. Yazi,
VLC and the GPU userspace stack are part of the base system; optional
`nvidia-open-dkms` automatically adds `linux-angel-headers`. All options are in
[docs/usage.md](docs/usage.md).

## Documentation

| Document | Content |
| --- | --- |
| [docs/usage.md](docs/usage.md) | Installation, boot modes, commands, terminal apps, configuration |
| [docs/architecture.md](docs/architecture.md) | Components, boot flow, installer, channels, repository layout |
| [docs/update-channels.md](docs/update-channels.md) | Update channels, repository signing and publishing |
| [packages/angelos-suite/README.md](packages/angelos-suite/README.md) | Suite package: file inventory, PKGBUILD, backup files, build and checks |
| [kernel/README.md](kernel/README.md) | Kernel packages, vendored source, configuration, patches, identity module |
| [branding/README.md](branding/README.md) | Brand assets and boot banner workflow |
| [keyring/README.md](keyring/README.md) | Repository signing and keyring package |

## License

GPL-2.0-only, unless stated otherwise in individual files.

[Wiki](https://github.com/Lunoriy/AngelOS-X/wiki)
