#!/usr/bin/env bash
# shellcheck shell=bash
# ============================================================================
#  tools/kernel-fingerprint.sh - fingerprint for the AngelOS! kernel packages
#
#  Covers every input that determines the linux-angel and linux-angel-headers
#  packages: PKGBUILD, base config, fragment, patch series, preset, install
#  script, out-of-tree modules, source assembly script, the SHA-256 of every
#  vendored source part and the repository VERSION file.
#
#  Usage: tools/kernel-fingerprint.sh [REPO_ROOT]
#  Output: one 32-character hex fingerprint on stdout.
# ============================================================================
set -Eeuo pipefail

ROOT=${1:-$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)}
ROOT=$(cd -- "$ROOT" && pwd)

# Bump this when the bundle layout or the meaning of the fingerprint changes.
CACHE_SCHEMA="angelos-kernel-cache-v1"

die() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }

files=()

add_file() {
  local rel=$1
  [[ -f "$ROOT/$rel" ]] || die "fingerprint input missing: $rel"
  files+=("$rel")
}

add_file kernel/PKGBUILD
add_file kernel/angelos-base.config
add_file kernel/angelos.fragment
add_file kernel/linux-angel.preset
add_file kernel/linux-angel.install
add_file kernel/source/assemble.sh
add_file VERSION

# Patch series applied by prepare() (top-level NNNN-*.patch) and the
# optional kernel/patches/ directory.
shopt -s nullglob
patches=("$ROOT"/kernel/[0-9][0-9][0-9][0-9]-*.patch)
(( ${#patches[@]} > 0 )) || die "no kernel patch series (kernel/NNNN-*.patch) found"
for patch in "${patches[@]}" "$ROOT"/kernel/patches/*.patch; do
  files+=("${patch#"$ROOT"/}")
done
shopt -u nullglob

# Out-of-tree modules that are compiled into linux-angel.
moddir="$ROOT/kernel/modules"
[[ -d $moddir ]] || die "kernel/modules is missing"
while IFS= read -r -d '' entry; do
  files+=("${entry#"$ROOT"/}")
done < <(find "$moddir" -type f \
  ! -name '*.ko' ! -name '*.o' ! -name '*.mod' ! -name '*.mod.c' \
  ! -name '*.cmd' ! -name 'modules.order' ! -name 'Module.symvers' \
  -print0 | LC_ALL=C sort -z)

# Vendored Linux source archive: hash every part, not the assembled tarball.
shopt -s nullglob
parts=("$ROOT"/kernel/source/linux-*.tar.xz.part-*)
shopt -u nullglob
(( ${#parts[@]} > 0 )) || die "no kernel source parts (kernel/source/linux-*.tar.xz.part-*) found"
for part in "${parts[@]}"; do
  files+=("${part#"$ROOT"/}")
done

mapfile -t files < <(printf '%s\n' "${files[@]}" | LC_ALL=C sort -u)

{
  printf 'schema=%s\n' "$CACHE_SCHEMA"
  for rel in "${files[@]}"; do
    sum=$(sha256sum "$ROOT/$rel" | awk '{print $1}')
    printf '%s  %s\n' "$sum" "$rel"
  done
} | sha256sum | cut -c1-32
