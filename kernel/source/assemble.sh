#!/usr/bin/env bash
# shellcheck shell=bash
# ============================================================================
#  kernel/source/assemble.sh - Reassemble the vendored kernel source tarball
#
#  The complete Linux source archive is stored in this directory as split
#  parts (linux-<pkgver>.tar.xz.part-*). This script joins them into
#  kernel/linux-<pkgver>.tar.xz and verifies the pinned SHA-256 checksum from
#  kernel/PKGBUILD. No network access is needed.
# ============================================================================
set -euo pipefail

ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)
PARTS_DIR="$ROOT/kernel/source"
VERSION=$(sed -n 's/^pkgver=\(.*\)$/\1/p' "$ROOT/kernel/PKGBUILD")
TARBALL="$ROOT/kernel/linux-${VERSION}.tar.xz"
EXPECTED=$(sed -n "s/^sha256sums=('\([0-9a-f]\{64\}\)'.*/\1/p" "$ROOT/kernel/PKGBUILD" | head -n 1)

if [[ -z $VERSION ]]; then
  printf 'ERROR: cannot read pkgver from kernel/PKGBUILD.\n' >&2
  exit 1
fi
if [[ -z $EXPECTED ]]; then
  printf 'ERROR: cannot read the source checksum from kernel/PKGBUILD.\n' >&2
  exit 1
fi

shopt -s nullglob
parts=("$PARTS_DIR"/linux-"${VERSION}".tar.xz.part-*)
shopt -u nullglob
if (( ${#parts[@]} == 0 )); then
  printf 'ERROR: no source parts for Linux %s in %s.\n' "$VERSION" "$PARTS_DIR" >&2
  exit 1
fi

if [[ -f $TARBALL ]] && printf '%s  %s\n' "$EXPECTED" "$TARBALL" | sha256sum --status -c -; then
  printf 'Kernel source already assembled: %s\n' "$TARBALL"
  exit 0
fi

printf 'Assembling kernel source from %d part(s) ...\n' "${#parts[@]}"
cat -- "${parts[@]}" > "$TARBALL.tmp"
printf '%s  %s\n' "$EXPECTED" "$TARBALL.tmp" | sha256sum --status -c - || {
  rm -f "$TARBALL.tmp"
  printf 'ERROR: assembled source checksum does not match PKGBUILD.\n' >&2
  exit 1
}
mv -f "$TARBALL.tmp" "$TARBALL"
printf 'Kernel source ready: %s\n' "$TARBALL"
