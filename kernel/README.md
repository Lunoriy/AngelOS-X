# AngelOS! Kernel 1.0 (Fable)

The `linux-angel` package builds the AngelOS! kernel from material stored in
this repository. The split package `linux-angel-headers` provides the matching
build tree for DKMS modules such as `nvidia-open-dkms`. The build needs no
network access and never fetches a kernel from an upstream package source.

## Package contents

| Path | Purpose |
| --- | --- |
| `PKGBUILD` | Build recipe for `linux-angel` and `linux-angel-headers` |
| `source/assemble.sh` | Reassembles the vendored source archive and checks its SHA-256 |
| `source/linux-7.3.5.tar.xz.part-*` | Complete pinned Linux 7.3.5 source archive, split into parts |
| `angelos-base.config` | Frozen base kernel configuration (x86_64) |
| `angelos.fragment` | AngelOS configuration fragment merged on top of the base |
| `0000-angelos-base.patch` | Base patch (eDP sink wake fix and `unprivileged_userns_clone` sysctl) |
| `0001-angelos-boot-announcement.patch` | Prints the AngelOS kernel banner at boot |
| `linux-angel.preset` | mkinitcpio preset for the package |
| `linux-angel.install` | Pacman hook that rebuilds the initramfs |
| `modules/` | Out-of-tree AngelOS modules (`angelos_ident`) |
| `patches/README.md` | Patch policy and naming rules |

| Item | Value |
| --- | --- |
| Packages | `linux-angel` 7.3.5-1, `linux-angel-headers` 7.3.5-1, `x86_64` |
| Kernel release | `7.3.5-fable1` (`CONFIG_LOCALVERSION="-fable1"` in `angelos.fragment`) |
| License | GPL-2.0-only |
| Build | `make kernel` (reassembles source, then `makepkg -sf --cleanbuild --noconfirm` in `kernel/`) |

## Why the source is split into parts

GitHub rejects single files larger than 100 MB and recommends repositories
below 2 GB. The Linux 7.3.5 source archive is about 155 MB, and the unpacked
tree has tens of thousands of files. The archive is therefore split into parts
of 48 MB that are stored in `kernel/source/`. `assemble.sh` joins the parts
back into `kernel/linux-7.3.5.tar.xz` and verifies the pinned SHA-256
checksum:

```
8f293f83d54f0b7b9be56863ebc5e4ea79d73e530b4ae55c572be97ef39f0990  linux-7.3.5.tar.xz
```

The assembled archive is a build artifact and is ignored by git.

## Build

`make kernel` reassembles the source archive, then runs `makepkg` in
`kernel/`. Requirements are Arch build tools (`base-devel`, `makepkg`) and the
`makedepends` listed in the PKGBUILD. The installation target of `make iso`
uses this package in the offline repository.

```bash
make kernel-source  # reassemble kernel/linux-7.3.5.tar.xz and verify its checksum
make kernel         # builds linux-angel and linux-angel-headers
make check-patches  # applies all patches to the vendored tree offline
```

`prepare()` copies `angelos-base.config`, layers `angelos.fragment` with
`scripts/kconfig/merge_config.sh` and runs `make olddefconfig`. Options that do
not exist in the source tree fall back to the base value. Patch files are
located with explicit globs; makepkg links local sources as symlinks into
`${srcdir}`, so `find -type f` is not suitable for finding them.

The main package `linux-angel` provides `linux` and conflicts with the Arch
package `linux`, so only one kernel is installed. It installs:

- `/boot/vmlinuz-linux-angel`, `/boot/config-linux-angel`,
  `/boot/System.map-linux-angel` and the modules under
  `/usr/lib/modules/<release>/`
- `/usr/lib/modules/<release>/updates/angelos/angelos_ident.ko` and the
  modules-load entry `angelos-ident.conf`
- `/etc/mkinitcpio.d/linux-angel.preset` (creates the default and fallback
  initramfs; the package hook runs `mkinitcpio -p linux-angel`)
- `/usr/share/angelos/kernel/angelos.fragment`, the patch archive and
  `/usr/share/angelos/VERSION`

The split package `linux-angel-headers` provides `linux-headers` and installs
the build tree under `/usr/lib/modules/<release>/build` with the compatibility
link `/usr/src/linux-angel-headers`. It is used by DKMS modules such as
`nvidia-open-dkms`; the installer adds it automatically when that driver is
selected, and `tools/make-iso-repo.sh` downloads its dependencies into the
offline repository.

## Configuration fragment

`kernel/angelos.fragment` contains the AngelOS! overrides on top of the frozen
base configuration:

- Identity: `CONFIG_LOCALVERSION="-fable1"`, default host name `angelos`,
  `IKCONFIG`, timestamps and caller information in printk.
- Latency: dynamic preemption, 1000 Hz, high-resolution timers, `no_hz_idle`,
  PSI, `sched_ext`, `SCHED_CORE`, `schedutil` CPU frequency governor and the
  menu idle governor.
- System basics: cgroups, namespaces, seccomp, audit, epoll, eventfd, signalfd,
  timerfd, AIO, `io_uring`, Unix/IPv4/IPv6 sockets.
- Memory: swap, ZSWAP, ZRAM with ZSTD, ZPOOL/ZBUD, ZSTD/LZ4/XZ decompression.
- Storage and LUKS2: loop, NVMe, AHCI, SCSI, device mapper, DM-Crypt, DM
  integrity, DM snapshot, AES/XTS/SHA, Kyber and BFQ schedulers.
- File systems: ext4, btrfs, f2fs, XFS, FAT/VFAT, exFAT, NTFS3, FUSE,
  overlayfs, SquashFS (ZSTD/XZ), EROFS, ISO9660, UDF.
- Boot and console: initramfs with GZIP/ZSTD, ZSTD kernel compression, EFI stub
  and mixed mode, devtmpfs, framebuffer console, VT and serial console.
- Graphics: DRM/KMS, FBDEV emulation, framebuffer console, SimpleDRM, and
  drivers for AMD, Intel, Nouveau, Virtio-GPU, Bochs, QXL, VMware, VirtualBox
  and MGAG200.
- Input and hardware: evdev, HID, USB HID, USB storage, MMC/SDHCI, ACPI, thermal,
  sensors, watchdog, hibernation and suspend.
- Audio: ALSA, HDA (including HDMI), USB audio and SOF.
- Network: BBR as default TCP congestion control, `fq` as default queueing
  discipline, netfilter, wired NIC drivers, `cfg80211`/`mac80211` and USB
  network drivers; Bluetooth HCI USB/UART/HIDP.
- Virtualization: Virtio block/network/console/FS, 9p, KVM guest,
  `QEMU_FW_CFG`.
- Security: AppArmor (default LSM), Yama, Landlock, lockdown LSM,
  `HARDENED_USERCOPY`, `FORTIFY_SOURCE`, stack protector, KASLR, strict
  kernel/module W^X, init on alloc/free, slab freelist hardening and randomized
  kmalloc caches.
- Diagnostics: Magic SysRq, PStore, debugfs, ftrace and function tracer.

## Patches

Patches live next to `PKGBUILD` or in `kernel/patches/` and are applied in
lexicographic order by `prepare()`. Every patch must also be listed in
`source=()` and `sha256sums=()` in `kernel/PKGBUILD`.

| Patch | Effect |
| --- | --- |
| `0000-angelos-base.patch` | eDP sink wake fix and `unprivileged_userns_clone` sysctl |
| `0001-angelos-boot-announcement.patch` | prints `AngelOS! Kernel 1.0 (Fable) - terminal-optimiert` right after `linux_banner` in `init/main.c` |

`make check-patches` (or `tools/check-patches.sh`) extracts the touched files
from the vendored source archive and applies every patch in order offline. No
network access is needed.

To add a patch: create it with `diff -Naur` or `git format-patch` against the
matching Linux source tree, place it next to `PKGBUILD` or in `patches/`, add
it to `source=()` and `sha256sums=()`, and run `make check-patches`.

## Updating the kernel

1. Choose the new stable upstream version, for example `7.3.9`. Update
   `pkgver` in `PKGBUILD`, the checksums in `PKGBUILD`, and the version notes in
   `VERSION` if the AngelOS kernel release changes.
2. Replace the vendored source. On a maintainer machine, download the release
   archive once from kernel.org and verify its checksum:
   ```bash
   curl -fLO https://cdn.kernel.org/pub/linux/kernel/v7.x/linux-7.3.9.tar.xz
   curl -fLO https://cdn.kernel.org/pub/linux/kernel/v7.x/sha256sums.asc
   sha256sum linux-7.3.9.tar.xz
   ```
   Split the archive into parts smaller than 100 MB and replace the old parts:
   ```bash
   rm -f kernel/source/linux-7.3.5.tar.xz.part-*
   split -b 48M -d -a 2 linux-7.3.9.tar.xz kernel/source/linux-7.3.9.tar.xz.part-
   ```
   Commit the new parts with the updated `PKGBUILD` in one change.
3. Rebase the patch series on the new tree. Regenerate
   `0000-angelos-base.patch` and `0001-angelos-boot-announcement.patch` as
   needed and run `make check-patches`.
4. Update `angelos.fragment` if the new tree renames or removes options.
   `make olddefconfig` resolves unknown options to the base value.
5. Run `make kernel` and boot the result.

Do not add source URLs to `source=()` in the PKGBUILD. The build uses only the
vendored parts in this repository.

## Modules

Custom modules live under `kernel/modules/<name>/`. `kernel/PKGBUILD` builds
them against the freshly built tree and installs them to
`/usr/lib/modules/<release>/updates/angelos/`, independent of
`linux-firmware`.

### `angelos_ident`

The reference module provides the kernel identity:

- `/dev/angelos` (read-only, mode 0444)
- `/sys/kernel/angelos/identity`

Both return a line like `AngelOS! Kernel 1.0 (Fable) - 7.3.5-fable1`. The
package loads the module at boot through
`/usr/lib/modules-load.d/angelos-ident.conf`. To check it:

```bash
cat /dev/angelos
cat /sys/kernel/angelos/identity
dmesg | grep angelos_ident
```

Build against the running kernel and load it manually:

```bash
make -C kernel/modules/angelos_ident
sudo insmod kernel/modules/angelos_ident/angelos_ident.ko
sudo rmmod angelos_ident
```

`kernel/modules/angelos_ident/dkms.conf` is included. To install through DKMS,
copy the directory to `/usr/src/angelos_ident-1.0` and run `sudo dkms install
-m angelos_ident -v 1.0`.

To add a module, create a subdirectory with a `Kbuild` file and sources, then
add it to `build()` and `package()` in `kernel/PKGBUILD` following the
`angelos_ident` pattern.
