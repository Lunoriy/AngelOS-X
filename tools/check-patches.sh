#!/usr/bin/env bash
# shellcheck shell=bash
# ============================================================================
#  tools/check-patches.sh – Kernel-Patches gegen die echte Quelle prüfen
#  Lädt die betroffenen Dateien aus dem 7.3.5-Baum und testet patch --dry-run.
# ============================================================================
set -euo pipefail

ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
VERSION=$(sed -n 's/^pkgver=\(.*\)$/\1/p' "$ROOT/kernel/PKGBUILD")
WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT

files=(init/main.c init/version.c)
for file in "${files[@]}"; do
  mkdir -p "$WORK/$(dirname "$file")"
  url="https://git.kernel.org/pub/scm/linux/kernel/git/stable/linux.git/plain/${file}?h=v${VERSION}"
  if ! curl -fsSL --max-time 60 "$url" -o "$WORK/$file"; then
    printf 'FEHLER: %s konnte nicht geladen werden\n' "$file" >&2
    exit 1
  fi
done

status=0
for patch in "$ROOT"/kernel/*.patch "$ROOT"/kernel/patches/*.patch; do
  [[ -f $patch ]] || continue
  printf '  · %s ... ' "${patch##*/}"
  if (cd "$WORK" && patch -p1 --dry-run --silent <"$patch"); then
    printf 'ok\n'
  else
    printf 'FEHLGESCHLAGEN\n'
    status=1
  fi
done

if (( status == 0 )); then
  printf 'Alle Patches lassen sich auf Linux %s anwenden.\n' "$VERSION"
fi
exit "$status"
