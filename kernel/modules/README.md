# AngelOS! Kernel 1.0 (Fable) – Module

Diese Module sind fester Bestandteil des Pakets `linux-angel` und werden mit
`make kernel` gegen den frisch gebauten Kernel gebaut. Das Modul
`angelos_ident` wird über `/usr/lib/modules-load.d/angelos-ident.conf` beim
Boot geladen.

Eigene Module liegen unter `kernel/modules/<name>/` und werden vom PKGBUILD
mit dem Kernel gebaut und nach `/usr/lib/modules/<kver>/updates/angelos/`
installiert. Sie bleiben damit unabhängig von `linux-firmware` und werden bei
`mkinitcpio` berücksichtigt.

## angelos_ident

Referenzmodul und Identitätsquelle:

- `/dev/angelos` (read-only): `AngelOS! Kernel 1.0 (Fable) - 7.3.5-fable1`
- `/sys/kernel/angelos/identity`: dieselbe Zeile
- `dmesg | grep angelos_ident` zeigt die Identität beim Laden

Bauen gegen den laufenden Kernel:

```bash
make -C kernel/modules/angelos_ident
sudo insmod kernel/modules/angelos_ident/angelos_ident.ko
cat /dev/angelos
sudo rmmod angelos_ident
```

DKMS: `dkms.conf` liegt bei; für eine Installation über DKMS das Verzeichnis
nach `/usr/src/angelos_ident-1.0/` kopieren und `dkms install` ausführen.

Neue Module: eigenes Unterverzeichnis mit `Kbuild` und Quellen anlegen und in
`kernel/PKGBUILD` in `build()`/`package()` ergänzen (Muster `angelos_ident`).
