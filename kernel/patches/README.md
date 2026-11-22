# AngelOS! Kernel 1.0 (Fable) – Patches

Patches sind Bestandteil des Pakets `linux-angel` und werden bei `make kernel`
auf den Linux-Quellbaum angewendet. Zusammen mit der Arch-Konfiguration und dem
Fragment `angelos.fragment` bilden sie den AngelOS!-Kernel.

Der aktive Boot-Ankündigungspatch liegt als
`../0001-angelos-boot-announcement.patch` direkt neben dem `PKGBUILD`. Das ist
nötig, weil `makepkg` lokale `source=()`-Dateien im PKGBUILD-Verzeichnis
erwartet. Der `prepare()`-Schritt durchsucht zusätzlich dieses `patches/`-
Verzeichnis nach weiteren `*.patch`-Dateien; jede dort abgelegte Datei muss
ebenfalls in `source=()` und `sha256sums=()` eingetragen werden.

Patches werden in lexikografischer Reihenfolge auf den Linux-7.3.5-Quellbaum
angewendet (`prepare()` in `../PKGBUILD`).

Konvention:

- `NNNN-kurzbeschreibung.patch` – z. B. `0001-angelos-boot-announcement.patch`
- Erzeugt mit `diff -Naur` oder `git format-patch`, anwendbar mit `patch -p1`.
- Nur Änderungen am Kernelbaum; reine Konfiguration gehört in
  `../angelos.fragment`.

## Aktiv

| Patch | Wirkung |
| --- | --- |
| `0001-angelos-boot-announcement.patch` | Gibt direkt nach `linux_banner` die Zeile `AngelOS! Kernel 1.0 (Fable)` im Kernel-Log aus (`dmesg`, Boot-Konsole) |

Der Patch wurde gegen `init/main.c` aus Linux 7.3.5 erzeugt und geprüft:

```bash
make check-patches     # lädt init/main.c v7.3.5 und testet patch --dry-run
```

## Eigene Patches hinzufügen

1. Patch gegen den exakten `pkgver`-Baum erzeugen.
2. Datei neben dem `PKGBUILD` oder in diesem Verzeichnis ablegen und in
   `source=()` sowie `sha256sums=()` des PKGBUILD eintragen (oder `'SKIP'`
   verwenden).
3. `make check-patches` ausführen.
