# AngelOS! Kernel 1.0 (Fable) — Patches

Patches are part of the `linux-angel` package and are applied to the Linux
source tree during `make kernel`. Together with the Arch configuration and the
`angelos.fragment` fragment, they form the AngelOS! kernel.

The active boot announcement patch is stored as
`../0001-angelos-boot-announcement.patch` directly next to the `PKGBUILD`. This
is necessary because `makepkg` expects local `source=()` files in the PKGBUILD
directory. The `prepare()` step also searches this `patches/` directory for
additional `*.patch` files; every file placed there must also be listed in
`source=()` and `sha256sums=()`.

Patches are applied to the Linux 7.3.5 source tree in lexicographic order
(`prepare()` in `../PKGBUILD`).

Convention:

- `NNNN-short-description.patch` — for example `0001-angelos-boot-announcement.patch`
- Created with `diff -Naur` or `git format-patch`, applicable with `patch -p1`.
- Changes to the kernel tree only; pure configuration belongs in
  `../angelos.fragment`.

## Active

| Patch | Effect |
| --- | --- |
| `0001-angelos-boot-announcement.patch` | Prints the line `AngelOS! Kernel 1.0 (Fable)` in the kernel log immediately after `linux_banner` (`dmesg`, boot console) |

The patch was created and verified against `init/main.c` from Linux 7.3.5:

```bash
make check-patches     # downloads init/main.c v7.3.5 and tests patch --dry-run
```

## Adding custom patches

1. Create the patch against the exact `pkgver` tree.
2. Place the file next to the `PKGBUILD` or in this directory and add it to
   `source=()` and `sha256sums=()` in the PKGBUILD (or use `'SKIP'`).
3. Run `make check-patches`.
