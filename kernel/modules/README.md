# AngelOS! Kernel 1.0 (Fable) — Modules

These modules are a permanent part of the `linux-angel` package and are built
against the freshly built kernel by `make kernel`. The `angelos_ident` module is
loaded at boot through `/usr/lib/modules-load.d/angelos-ident.conf`.

Custom modules live under `kernel/modules/<name>/` and are built with the kernel
by the PKGBUILD and installed to
`/usr/lib/modules/<kver>/updates/angelos/`. They therefore remain independent
of `linux-firmware` and are considered by `mkinitcpio`.

## angelos_ident

Reference module and identity source:

- `/dev/angelos` (read-only): `AngelOS! Kernel 1.0 (Fable) - 7.3.5-fable1`
- `/sys/kernel/angelos/identity`: the same line
- `dmesg | grep angelos_ident` shows the identity when loading

Build against the running kernel:

```bash
make -C kernel/modules/angelos_ident
sudo insmod kernel/modules/angelos_ident/angelos_ident.ko
cat /dev/angelos
sudo rmmod angelos_ident
```

DKMS: `dkms.conf` is included; to install through DKMS, copy the directory to
`/usr/src/angelos_ident-1.0/` and run `dkms install`.

New modules: create a dedicated subdirectory with a `Kbuild` file and sources,
then add it to `build()`/`package()` in `kernel/PKGBUILD` (follow the
`angelos_ident` pattern).
