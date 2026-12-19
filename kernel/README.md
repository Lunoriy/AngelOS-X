# AngelOS! Kernel 1.0 (Fable)

The `linux-angel` package builds the AngelOS kernel from material stored in
this repository. The build needs no network access and never fetches a
kernel from an upstream package source.

## Package contents

| Path | Purpose |
| --- | --- |
| `PKGBUILD` | Build recipe for the `linux-angel` package |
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

The kernel release string is `7.3.5-fable1` (set by
`CONFIG_LOCALVERSION="-fable1"` in `angelos.fragment`).

## Package identity

- Package name: `linux-angel`
- Provides `linux` and conflicts with `linux`, so only one kernel can be
  installed.
- Kernel files: `/boot/vmlinuz-linux-angel`, `/boot/config-linux-angel`,
  `/boot/System.map-linux-angel`, preset `/etc/mkinitcpio.d/linux-angel.preset`.
- Installed kernel module: `/usr/lib/modules/<kver>/updates/angelos/angelos_ident.ko`.

## Why the source is split into parts

GitHub rejects single files larger than 100 MB and recommends repositories
below 2 GB. The Linux 7.3.5 source archive is about 155 MB, and the unpacked
tree has tens of thousands of files. The archive is therefore split into
parts of 48 MB that are stored in `kernel/source/`. `assemble.sh` joins the
parts back into `kernel/linux-7.3.5.tar.xz` and verifies the pinned SHA-256
checksum:

```
8f293f83d54f0b7b9be56863ebc5e4ea79d73e530b4ae55c572be97ef39f0990  linux-7.3.5.tar.xz
```

The assembled archive is a build artifact and is ignored by git.

## Build

`make kernel` reassembles the source archive, then runs `makepkg` in
`kernel/`. Requirements are Arch build tools (`base-devel`, `makepkg`) and the
`makedepends` listed in the PKGBUILD.

```bash
make kernel         # builds linux-angel
make check-patches  # applies all patches to the vendored tree offline
make check          # repository consistency checks
```

If the source archive is missing, run `kernel/source/assemble.sh` or use
`make kernel`.

## Updating the kernel

1. Choose the new stable upstream version, for example `7.3.9`. Update
   `pkgver` in `PKGBUILD`, the checksum in `PKGBUILD`, and the version notes in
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
5. Run `make kernel`, boot the result, and run `make check`.

Do not add source URLs to `source=()` in the PKGBUILD. The build uses only the
vendored parts in this repository.
