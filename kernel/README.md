# AngelOS! Kernel 1.0 (Fable)

`linux-angel` is the AngelOS! kernel package. It is built from Linux 7.3.5 and
the official Arch kernel configuration, with an AngelOS! configuration fragment,
one patch and the `angelos_ident` module added. The package provides `linux` and
conflicts with the Arch package `linux`, so only one kernel is installed.

| Item | Value |
| --- | --- |
| Package | `linux-angel` 7.3.5-1, `x86_64` |
| Kernel release suffix | `-fable1` (`CONFIG_LOCALVERSION`) |
| Default host name | `angelos` |
| License | GPL-2.0-only |
| Build | `make kernel` (`makepkg -sf --cleanbuild --noconfirm` in `kernel/`) |

## Build

Building needs Arch Linux with `base-devel` and network access for the source
tarball and dependencies. `prepare()` takes the base configuration from
`/boot/config-linux` or from a verified `kernel/arch.config`, merges
`kernel/angelos.fragment` with `scripts/kconfig/merge_config.sh`, and runs
`make olddefconfig`. Options that do not exist in the source tree fall back to
the Arch default.

The package installs:

- `/boot/vmlinuz-linux-angel`, `/boot/config-linux-angel`,
  `/boot/System.map-linux-angel` and the modules under
  `/usr/lib/modules/<release>/`
- `/usr/lib/modules/<release>/updates/angelos/angelos_ident.ko` and the
  modules-load entry `angelos-ident.conf`
- `/etc/mkinitcpio.d/linux-angel.preset` (creates the default and fallback
  initramfs; the package hook runs `mkinitcpio -p linux-angel`)
- `/usr/share/angelos/kernel/angelos.fragment`, the patch archive and
  `/usr/share/angelos/VERSION`

The ISO's offline repository and the installed system both use this package.
`make iso` includes it in the image.

## Configuration fragment

`kernel/angelos.fragment` contains the AngelOS! overrides on top of the Arch
configuration:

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
| `0001-angelos-boot-announcement.patch` | prints `AngelOS! Kernel 1.0 (Fable) - terminal-optimiert` right after `linux_banner` in `init/main.c` |

`make check-patches` (or `tools/check-patches.sh`) downloads `init/main.c` and
`init/version.c` for the `pkgver` from git.kernel.org and runs `patch -p1
--dry-run` against them.

To add a patch: create it with `diff -Naur` or `git format-patch` against the
matching Linux source tree, place it next to `PKGBUILD` or in `patches/`, add
it to `source=()` and `sha256sums=()`, and run `make check-patches`.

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
