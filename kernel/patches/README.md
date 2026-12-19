# AngelOS! Kernel 1.0 (Fable) - Patches

Patches are part of the `linux-angel` package and are applied to the vendored
Linux 7.3.5 source tree during `make kernel`. Together with the frozen base
configuration (`../angelos-base.config`) and the `angelos.fragment` fragment,
they form the AngelOS kernel.

Patches live next to the `PKGBUILD` in `kernel/` so that `makepkg` can link
them into `${srcdir}` as local sources. `prepare()` applies every
`NNNN-*.patch` file in lexicographic order with a direct glob. It does not use
`find -type f`, because local sources are symlinks in `${srcdir}`.

Every patch must be listed in `source=()` and `sha256sums=()` in `../PKGBUILD`.

Convention:

- `NNNN-short-description.patch` - for example `0001-angelos-boot-announcement.patch`
- Created with `diff -Naur` or `git format-patch`, applicable with `patch -p1`.
- Changes to the kernel tree only; pure configuration belongs in
  `../angelos.fragment`.

## Active

| Patch | Effect |
| --- | --- |
| `0000-angelos-base.patch` | Base patch inherited from the 7.3.5 base: wakes eDP sinks during Intel display init and adds the `unprivileged_userns_clone` sysctl |
| `0001-angelos-boot-announcement.patch` | Prints the line `AngelOS! Kernel 1.0 (Fable)` in the kernel log immediately after `linux_banner` (`dmesg`, boot console) |

Both patches were checked against `init/main.c`,
`drivers/gpu/drm/i915/display/intel_dp.c` and `kernel/fork.c` from Linux 7.3.5:

```bash
make check-patches     # extracts the files from kernel/linux-7.3.5.tar.xz and applies all patches
```

## Adding custom patches

1. Create the patch against the exact `pkgver` tree.
2. Place the file next to the `PKGBUILD` and add it to `source=()` and
   `sha256sums=()` in the PKGBUILD.
3. Run `make check-patches`.
