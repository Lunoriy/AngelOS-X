#!/usr/bin/env bash
# shellcheck shell=bash
# ============================================================================
#  make-iso-repo.sh - complete offline repository for the installer ISO
#
#  Takes the locally built angelos-suite and linux-angel packages and then
#  downloads all target packages, dependencies and optional installer packages
#  to profile/repo. build.sh copies this repository into the live system;
#  the installer and the live ISO install packages from it, including
#  angelos-suite. The loose suite files are no longer in the profile.
#
#  Requirements: Arch Linux, pacman, repo-add, internet only for the ISO build.
#  Run `make suite` and `make kernel` before this script.
# ============================================================================
set -Eeuo pipefail

ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
REPO="$ROOT/profile/repo"
TMP="$ROOT/build/iso-repo-root"
SUITE_DIR="$ROOT/packages/angelos-suite"
SUITE_PACKAGE="angelos-suite"
PACKAGE_LIST="$ROOT/packages/angelos-suite/rootfs/usr/share/angelos/install/packages"
EXTRA_CATALOG="$ROOT/packages/angelos-suite/rootfs/usr/share/angelos/install/extra-packages.tsv"
PACMAN_CONF=${PACMAN_CONF:-/etc/pacman.conf}

fail() {
  printf 'ERROR: %s\n' "$*" >&2
  exit 1
}

if [[ ${EUID} -ne 0 ]]; then
  printf '>>> Root rights required for the local package repository, restarting with sudo ...\n'
  exec sudo -E bash "$0" "$@"
fi

command -v pacman >/dev/null 2>&1 || fail "pacman missing."
command -v repo-add >/dev/null 2>&1 || fail "repo-add missing (pacman-contrib)."
[[ -r $PACKAGE_LIST ]] || fail "Package list missing: $PACKAGE_LIST"
[[ -r $EXTRA_CATALOG ]] || fail "Extra package catalog missing: $EXTRA_CATALOG"
[[ -r $PACMAN_CONF ]] || fail "pacman.conf missing: $PACMAN_CONF"
grep -qx 'linux-angel' "$PACKAGE_LIST" ||
  fail "linux-angel missing from $PACKAGE_LIST."

mapfile -t packages < <(
  sed -e 's/#.*//' -e 's/[[:space:]]//g' "$PACKAGE_LIST" | grep -v '^$'
)
# Also make all optional installer packages available offline. `vencord`
# is not a pacman package and is set up via the upstream installer.
mapfile -t extras < <(
  awk -F '\t' '!/^[[:space:]]*#/ && NF && $1 != "" && $1 != "vencord" { print $1 }' \
    "$EXTRA_CATALOG"
)
packages+=("${extras[@]}")
# The headers package is built with the kernel. Its dependencies are downloaded
# too so the installer can offer NVIDIA Open (DKMS) offline.
if compgen -G "$ROOT/kernel/linux-angel-headers-*.pkg.tar.zst" >/dev/null; then
  packages+=(linux-angel-headers)
fi
((${#packages[@]} > 0)) || fail "Package list is empty."

mapfile -t kernel_packages < <(
  find "$ROOT/kernel" -maxdepth 1 -type f -name 'linux-angel-*.pkg.tar.zst' -print | sort
)
((${#kernel_packages[@]} > 0)) ||
  fail "Kernel package missing - run 'make kernel' first."

mapfile -t suite_packages < <(
  find "$SUITE_DIR" -maxdepth 1 -type f -name 'angelos-suite-*.pkg.tar.zst' -print | sort
)
((${#suite_packages[@]} > 0)) ||
  fail "Suite package missing - run 'make suite' first."

# The suite package is installed into the live ISO and into the target. It is
# already local, so pacman gets it from the temporary repository below; its
# dependencies are resolved and downloaded like every other package.
if [[ " ${packages[*]} " != *" ${SUITE_PACKAGE} "* ]]; then
  packages+=("${SUITE_PACKAGE}")
fi

printf '>>> Preparing offline repository\n'
printf '    Kernel: %s\n' "$(basename "${kernel_packages[0]}")"
printf '    Suite:  %s\n' "$(basename "${suite_packages[0]}")"
printf '    Packages: %d entries from base, extra list and suite\n' "${#packages[@]}"

# The repository is rebuilt from scratch on every run so no stale or
# unneeded packages end up in the ISO.
shopt -s nullglob
rm -f "$REPO"/*.pkg.tar.* "$REPO"/angelos-local.db* "$REPO"/angelos-local.files*
rm -rf "${TMP:?}"
mkdir -p "$REPO" "$TMP/var/lib/pacman"
cp "${kernel_packages[@]}" "$REPO"/
cp "${suite_packages[@]}" "$REPO"/

# For dependency resolution of linux-angel and angelos-suite, a local
# repository with both packages is temporarily added to the pacman config.
CUSTOM_CONF="$TMP/pacman-custom.conf"
cp "$PACMAN_CONF" "$CUSTOM_CONF"
cat >>"$CUSTOM_CONF" <<EOF

[angelos-custom]
SigLevel = Optional TrustAll
Server = file://$REPO
EOF
repo-add "$REPO/angelos-custom.db.tar.zst" \
  "${kernel_packages[@]}" "${suite_packages[@]}" >/dev/null

printf '>>> Syncing package database (build machine)\n'
# An empty temporary DBPath simulates a target system not installed yet.
# So pacman resolves all dependencies again instead of treating packages
# already installed on the build machine as done.
pacman -Sy --noconfirm --dbpath "$TMP/var/lib/pacman" \
  --config "$CUSTOM_CONF"

printf '>>> Downloading target system and all dependencies to %s\n' "${REPO#"$ROOT"/}"
pacman -S --downloadonly --noconfirm \
  --dbpath "$TMP/var/lib/pacman" --cachedir "$REPO" \
  --config "$CUSTOM_CONF" "${packages[@]}"

# The stock kernel must not end up in the offline repository: it would
# replace linux-angel or lead pacstrap to pick the wrong kernel.
mapfile -t stock_kernels < <(
  find "$REPO" -maxdepth 1 -type f -name 'linux-[0-9]*.pkg.tar.*' -print
)
((${#stock_kernels[@]} == 0)) ||
  fail "Arch package linux was downloaded - linux-angel must stay the only kernel."

# The temporary database is not copied into the ISO.
rm -f "$REPO"/angelos-custom.db* "$REPO"/angelos-custom.files*

mapfile -t archives < <(
  find "$REPO" -maxdepth 1 -type f \
    \( -name '*.pkg.tar.zst' -o -name '*.pkg.tar.xz' \) -print | sort
)
((${#archives[@]} > 0)) || fail "No packages downloaded."

printf '>>> Creating local package database (%d packages)\n' "${#archives[@]}"
repo-add "$REPO/angelos-local.db.tar.zst" "${archives[@]}" >/dev/null

printf '\n>>> Offline repository ready:\n'
printf '    %s packages, %s\n' "${#archives[@]}" "$(du -sh "$REPO" | cut -f1)"
printf '    Kernel: %s\n' "$(basename "${kernel_packages[0]}")"
printf '    Suite:  %s\n' "$(basename "${suite_packages[0]}")"
printf '    The installer reads only file:///usr/share/angelos/repo.\n'
