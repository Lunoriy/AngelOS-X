#!/usr/bin/env bash
# shellcheck shell=bash
# ============================================================================
#  tools/check-patches.sh - Test the AngelOS kernel patch series offline
#
#  Extracts the touched files from the vendored Linux source archive and
#  applies every kernel patch in order. No network access is needed.
# ============================================================================
set -euo pipefail

ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
VERSION=$(sed -n 's/^pkgver=\(.*\)$/\1/p' "$ROOT/kernel/PKGBUILD")
TARBALL="$ROOT/kernel/linux-${VERSION}.tar.xz"
WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT

if [[ ! -f $TARBALL ]]; then
  bash "$ROOT/kernel/source/assemble.sh"
fi

files=(
  init/main.c
  drivers/gpu/drm/i915/display/intel_dp.c
  kernel/fork.c
)
for file in "${files[@]}"; do
  mkdir -p "$WORK/tree/$(dirname "$file")"
  tar -xJf "$TARBALL" -C "$WORK/tree" "linux-${VERSION}/$file"
done
mv "$WORK/tree/linux-${VERSION}" "$WORK/src"

shopt -s nullglob
patches=("$ROOT"/kernel/[0-9][0-9][0-9][0-9]-*.patch "$ROOT"/kernel/patches/*.patch)
shopt -u nullglob
if (( ${#patches[@]} == 0 )); then
  printf 'No kernel patches found.\n'
  exit 0
fi

status=0
for patch in "${patches[@]}"; do
  [[ -f $patch ]] || continue
  printf '  - %s ... ' "${patch##*/}"
  if (cd "$WORK/src" && patch -Np1 --silent <"$patch"); then
    printf 'ok\n'
  else
    printf 'FAILED\n'
    status=1
  fi
done

if (( status == 0 )); then
  printf 'All patches apply cleanly to Linux %s.\n' "$VERSION"
fi
exit "$status"
