#!/usr/bin/env bash
# shellcheck shell=bash
# ============================================================================
#  build.sh - builds the AngelOS! live ISO (UEFI, terminal-only)
# Requirements: Arch Linux, archiso, pacman-contrib, base-devel, libdrm
# Before: make assets && make angelbootd && make iso-repo
# ============================================================================
set -euo pipefail

ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
PROFILE="$ROOT/profile"

if [[ ${EUID} -ne 0 ]]; then
  printf '>>> Root rights required for mkarchiso, restarting with sudo ...\n'
  exec sudo -E bash "$0" "$@"
fi

fail() {
  printf 'ERROR: %s\n' "$*" >&2
  exit 1
}

command -v mkarchiso >/dev/null 2>&1 ||
  fail "mkarchiso missing (pacman -S archiso)."

[[ -x "$ROOT/build/angelbootd" ]] ||
  fail "build/angelbootd missing - run 'make angelbootd'."

[[ -r "$PROFILE/repo/angelos-local.db.tar.zst" ]] ||
  fail "Offline repository missing - run 'make iso-repo'."
compgen -G "$PROFILE/repo/*.pkg.tar.zst" >/dev/null ||
  fail "No packages in the offline repository - run 'make iso-repo'."
compgen -G "$PROFILE/repo/linux-angel-*.pkg.tar.zst" >/dev/null ||
  fail "AngelOS! kernel missing from the offline repository - run 'make kernel'."
compgen -G "$PROFILE/repo/angelos-suite-*.pkg.tar.zst" >/dev/null ||
  fail "angelos-suite missing from the offline repository - run 'make suite'."

compgen -G "$PROFILE/airootfs/usr/share/angelos/splash/dark-angel/logo.rgba" >/dev/null ||
  fail "Splash assets missing - run 'make assets'."

SUITE_ROOT="$ROOT/packages/angelos-suite/rootfs"
[[ -s $SUITE_ROOT/usr/share/angelos/backgrounds/angelos-auriel.jpg ]] ||
  fail "Static wallpaper missing: packages/angelos-suite/rootfs/usr/share/angelos/backgrounds/angelos-auriel.jpg."
[[ -s $SUITE_ROOT/usr/share/angelos/backgrounds/angelos-auriel.mp4 ]] ||
  fail "MP4 background missing - run 'make media'."
[[ -s $SUITE_ROOT/usr/share/angelos/sounds/start.oga ]] ||
  fail "Startup sound missing - run 'make media'."

# Optional repository key for installed systems.
if [[ -r "$ROOT/keys/angelos-repo.asc" ]]; then
  install -Dm644 "$ROOT/keys/angelos-repo.asc" \
    "$PROFILE/airootfs/usr/share/angelos/keys/angelos-repo.asc"
fi

# Copy daemon into the live filesystem (build artifact, not in the repo).
install -Dm755 "$ROOT/build/angelbootd" \
  "$PROFILE/airootfs/usr/local/bin/angelbootd"

# Boot video: the Orbital loop is vendored in the angelos-suite package
# (rootfs/usr/share/angelos/boot/angelos-orbital-loop.mp4). A local recording at
# build/boot-video/angelos-orbital-loop.mp4 overrides it through airootfs, which
# mkarchiso copies over the installed package files. If neither exists, the
# current boot splash stays.
BOOT_VIDEO_SRC="$ROOT/build/boot-video/angelos-orbital-loop.mp4"
BOOT_VIDEO_DST="$SUITE_ROOT/usr/share/angelos/boot/angelos-orbital-loop.mp4"
BOOT_VIDEO_OVERRIDE="$PROFILE/airootfs/usr/share/angelos/boot/angelos-orbital-loop.mp4"
if [[ -s "$BOOT_VIDEO_SRC" ]]; then
  install -Dm644 "$BOOT_VIDEO_SRC" "$BOOT_VIDEO_OVERRIDE"
  printf '>>> Boot video override copied in: %s\n' "$BOOT_VIDEO_SRC"
elif [[ -s "$BOOT_VIDEO_DST" ]]; then
  printf '>>> Boot video from angelos-suite: %s\n' "$BOOT_VIDEO_DST"
else
  printf '>>> Note: boot video missing (%s) - boot splash stays unchanged.\n' "$BOOT_VIDEO_DST"
fi

# Put the complete offline repository into the live filesystem: contains
# AngelOS! Kernel 1.0 (Fable) and all target packages/dependencies. pacstrap
# installs from it without network and without an existing system on the
# target disk.
LIVE_REPO="$PROFILE/airootfs/usr/share/angelos/repo"
install -d "$LIVE_REPO"
rm -f "$LIVE_REPO"/*.pkg.tar.zst "$LIVE_REPO"/angelos-local.db*
cp "$PROFILE"/repo/*.pkg.tar.zst "$LIVE_REPO"/
(
  cd "$LIVE_REPO"
  repo-add angelos-local.db.tar.zst ./*.pkg.tar.zst >/dev/null
)

# Render pacman.conf with the absolute path to the local AngelOS repository.
sed "s|@ANGELOS_REPO@|$PROFILE/repo|g" \
  "$PROFILE/pacman.conf.in" > "$PROFILE/pacman.conf"

mkdir -p "$ROOT/out"
WORKDIR="$ROOT/work/$(date +%Y%m%d-%H%M%S)"
# mkarchiso resolves the work directory with realpath and requires it to exist.
mkdir -p "$WORKDIR"

printf '>>> Building AngelOS!\n'
printf '    Profile:  %s\n' "$PROFILE"
printf '    Work:     %s\n' "$WORKDIR"
printf '    Output:   %s\n\n' "$ROOT/out"

mkarchiso -v -m iso -w "$WORKDIR" -o "$ROOT/out" "$PROFILE"

printf '\n>>> Done. ISO(s) in %s:\n' "$ROOT/out"
find "$ROOT/out" -maxdepth 1 -name '*.iso' -printf '    %f (%s Bytes)\n'
