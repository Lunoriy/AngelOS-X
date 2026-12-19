#!/usr/bin/env bash
# shellcheck shell=bash
# =============================================================================
#  tools/ci-iso-build.sh - non-interactive full ISO build for AngelOS!
#
#  Modes:
#    deps       install the required Arch packages (pacman -Syu)
#    free-disk  remove unused preinstalled tools from the runner host (CI only)
#    preflight  build the keyring package only and verify its contents
#    all        build the complete ISO (default)
#
#  Run as root on Arch Linux. The same script works in an archlinux:latest
#  container, in CI and on a local Arch machine:
#    sudo tools/ci-iso-build.sh deps
#    sudo tools/ci-iso-build.sh all
#
#  The checkout is copied to WORK_ROOT (default /tmp/angelos-build) so no
#  build artifact is written into the git working tree. The keyring package
#  uses the committed public key (keys/angelos-repo.asc). If that file is
#  missing, a throwaway test key is created inside $WORK_ROOT only.
#
#  Output:   $WORK_ROOT/out/angelos-*.iso
#  Timings:  $WORK_ROOT/timings.tsv
#  ISO info: $WORK_ROOT/iso-info.txt
# =============================================================================
set -Eeuo pipefail

SCRIPT_DIR=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
SRC_DIR=${SRC_DIR:-$(cd -- "$SCRIPT_DIR/.." && pwd)}
WORK_ROOT=${WORK_ROOT:-/tmp/angelos-build}
BUILD_USER=${BUILD_USER:-builduser}
TIMINGS_FILE="$WORK_ROOT/timings.tsv"
INFO_FILE="$WORK_ROOT/iso-info.txt"
MODE=${1:-all}

# Arch packages needed by the build chain:
# archiso/mkarchiso, kernel makedepends, media generation, keyring and repo tools.
DEPS=(
  base-devel archiso pacman-contrib sudo git
  python python-pillow python-numpy ffmpeg libdrm gnupg
  squashfs-tools mtools dosfstools libisoburn grub efibootmgr
  gptfdisk parted rsync
  bc bison cpio file flex gettext kmod libelf pahole perl tar xz zstd openssl
)

die() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }

# Build the keyring package in a throwaway directory. The checkout is not
# modified; the package is checked for the expected keyring path and content.
preflight() {
  [[ ${EUID} -eq 0 ]] || die "Run 'preflight' as root."
  local tool
  for tool in makepkg pacman bsdtar runuser sha256sum gpg; do
    command -v "$tool" >/dev/null 2>&1 || die "$tool is missing."
  done
  local preflight_dir
  preflight_dir=$(mktemp -d /tmp/angelos-keyring-preflight.XXXXXX)
  # shellcheck disable=SC2064
  trap "rm -rf '$preflight_dir'" EXIT
  if ! id -u "$BUILD_USER" >/dev/null 2>&1; then
    useradd --create-home --shell /bin/bash "$BUILD_USER"
  fi
  install -d "$preflight_dir/keyring"
  cp "$SRC_DIR/keyring/PKGBUILD" "$SRC_DIR/keyring/angelos-keyring.install" \
    "$preflight_dir/keyring/"
  if [[ -s "$SRC_DIR/keys/angelos-repo.asc" ]]; then
    printf '>>> Preflight uses the committed key keys/angelos-repo.asc\n'
    cp "$SRC_DIR/keys/angelos-repo.asc" "$preflight_dir/keyring/angelos-repo.gpg"
  else
    printf '>>> Preflight uses a throwaway key\n'
    install -d -m 0700 "$preflight_dir/gnupg"
    chown -R "$BUILD_USER:$BUILD_USER" "$preflight_dir"
    runuser -u "$BUILD_USER" -- bash -c \
      "export GNUPGHOME='$preflight_dir/gnupg'; gpg --batch --pinentry-mode loopback --passphrase '' --quick-generate-key 'AngelOS preflight <preflight@invalid>' ed25519 sign 0 >/dev/null 2>&1; fpr=\$(gpg --batch --with-colons --list-keys | awk -F: '/^fpr:/ { print \$10; exit }'); gpg --batch --armor --export \"\$fpr\" > '$preflight_dir/keyring/angelos-repo.gpg'"
    sed -i "s/^sha256sums=.*/sha256sums=('$(sha256sum "$preflight_dir/keyring/angelos-repo.gpg" | awk '{print $1}')')/" \
      "$preflight_dir/keyring/PKGBUILD"
  fi
  chown -R "$BUILD_USER:$BUILD_USER" "$preflight_dir"
  runuser -u "$BUILD_USER" -- bash -c \
    "cd '$preflight_dir/keyring' && makepkg --noconfirm --nodeps --force --cleanbuild"
  local pkg="" candidate
  for candidate in "$preflight_dir"/keyring/angelos-keyring-*.pkg.tar.zst; do
    if [[ -f $candidate ]]; then
      pkg=$candidate
      break
    fi
  done
  [[ -n $pkg && -s $pkg ]] || die "Keyring preflight built no package."
  pacman -Qip "$pkg" >/dev/null || die "pacman -Qip rejected $pkg."
  bsdtar -tf "$pkg" | grep -qx 'usr/share/pacman/keyrings/angelos-repo.gpg' ||
    die "Keyring package lacks usr/share/pacman/keyrings/angelos-repo.gpg."
  if bsdtar -tf "$pkg" | grep -q 'usr/share/pacman/keyrings/angelos-repo\.asc'; then
    die "Keyring package still contains the old .asc path."
  fi
  bsdtar -xOf "$pkg" usr/share/pacman/keyrings/angelos-repo.gpg |
    cmp -s - "$preflight_dir/keyring/angelos-repo.gpg" ||
    die "Keyring package content does not match the source key."
  printf '>>> Keyring preflight OK: %s\n' "$(basename "$pkg")"
}

if [[ $MODE == preflight ]]; then
  preflight
  exit 0
fi

# Free disk space on the runner host: the standard Ubuntu runner has only about
# 11 GB free, which is not enough for the 2 GB offline repository, the live
# root filesystem and the squashfs plus ISO images. This mode runs a small
# helper container through the mounted Docker socket that removes unused
# preinstalled toolchains (Android SDK, hosted tool cache, .NET, GHC, ...)
# from the host root filesystem. It only touches the throwaway CI runner.
if [[ $MODE == free-disk ]]; then
  [[ ${EUID} -eq 0 ]] || die "Run 'free-disk' as root."
  SOCK=/var/run/docker.sock
  if [[ ! -S $SOCK ]]; then
    printf '>>> No Docker socket at %s; skipping runner disk cleanup.\n' "$SOCK"
    exit 0
  fi
  IMAGE=${CLEANUP_IMAGE:-archlinux:latest}
  BEFORE=$(df -B1 --output=avail / | tail -n 1)
  printf '>>> Freeing disk space on the runner host (free on / before: %s bytes) ...\n' "$BEFORE"
  PAYLOAD=$(printf '{"Image":"%s","Cmd":["sh","-c","rm -rf /host/usr/local/lib/android /host/opt/hostedtoolcache /host/usr/share/dotnet /host/opt/ghc /host/usr/local/.ghcup /host/usr/local/share/powershell /host/usr/local/share/chromium"],"HostConfig":{"Binds":["/:/host"]}}' "$IMAGE")
  api() { curl -fsS --unix-socket "$SOCK" -H 'Content-Type: application/json' "$@"; }
  api -X POST "http://localhost/containers/create?name=ci-disk-cleanup" -d "$PAYLOAD" >/dev/null ||
    die "Could not create the disk cleanup container."
  api -X POST "http://localhost/containers/ci-disk-cleanup/start" >/dev/null ||
    die "Could not start the disk cleanup container."
  api -X POST "http://localhost/containers/ci-disk-cleanup/wait" >/dev/null || true
  api -X DELETE "http://localhost/containers/ci-disk-cleanup?force=1" >/dev/null || true
  AFTER=$(df -B1 --output=avail / | tail -n 1)
  printf '>>> Free disk space on / after cleanup: %s bytes\n' "$AFTER"
  df -h /
  exit 0
fi

if [[ $MODE == deps ]]; then
  [[ ${EUID} -eq 0 ]] || die "Run 'deps' as root."
  printf '>>> Installing build dependencies ...\n'
  pacman -Syu --noconfirm --needed "${DEPS[@]}"
  exit 0
fi
[[ $MODE == all ]] || die "Usage: $0 [deps|free-disk|preflight|all]"

[[ ${EUID} -eq 0 ]] || die "Run as root (mkarchiso and pacman need root)."
[[ -f $SRC_DIR/Makefile && -d $SRC_DIR/profile ]] ||
  die "SRC_DIR is not an AngelOS! checkout: $SRC_DIR"
for tool in make mkarchiso repo-add runuser rsync; do
  command -v "$tool" >/dev/null 2>&1 || die "$tool is missing (run '$0 deps' first)."
done

declare -a TIMINGS=()
CURRENT_PHASE=""
PHASE_START=0

flush_timings() {
  mkdir -p "$WORK_ROOT"
  : > "$TIMINGS_FILE"
  local entry
  for entry in "${TIMINGS[@]}"; do
    [[ -n $entry ]] && printf '%s\n' "$entry" >> "$TIMINGS_FILE"
  done
}

on_exit() {
  local rc=$?
  if (( rc != 0 )) && [[ -n $CURRENT_PHASE ]]; then
    TIMINGS+=("${CURRENT_PHASE}\tfailed\t$((SECONDS - PHASE_START))")
    CURRENT_PHASE=""
  fi
  flush_timings
  exit "$rc"
}
trap on_exit EXIT

begin_phase() {
  printf '\n================ [%s] %s ================\n' "$(date -u +%H:%M:%S)" "$1"
  CURRENT_PHASE=$1
  PHASE_START=$SECONDS
  if [[ -d $WORK_ROOT ]]; then
    df -h "$WORK_ROOT" | tail -n 1 || true
  fi
}

end_phase() {
  local secs=$((SECONDS - PHASE_START))
  TIMINGS+=("${CURRENT_PHASE}\tok\t${secs}")
  printf '================ [%s] %s finished in %ss ================\n' \
    "$(date -u +%H:%M:%S)" "${CURRENT_PHASE}" "$secs"
  CURRENT_PHASE=""
  flush_timings
}

# --- 1. Workspace and non-root build user ------------------------------------
begin_phase "prepare workspace and build user"
mkdir -p "$WORK_ROOT"
if ! id -u "$BUILD_USER" >/dev/null 2>&1; then
  useradd --create-home --shell /bin/bash "$BUILD_USER"
fi
install -d -m 0755 /etc/sudoers.d
printf '%s ALL=(ALL) NOPASSWD: ALL\n' "$BUILD_USER" \
  > /etc/sudoers.d/99-angelos-ci
chmod 0440 /etc/sudoers.d/99-angelos-ci
# Copy the checkout to WORK_ROOT; the git working tree stays untouched.
rsync -a --exclude .git --exclude out --exclude work --exclude build \
  --exclude profile/repo "$SRC_DIR"/ "$WORK_ROOT"/
chown -R "$BUILD_USER:$BUILD_USER" "$WORK_ROOT"
end_phase

# --- 2. Branding assets, overlay daemon and media ----------------------------
begin_phase "assets, angelbootd and media"
cd "$WORK_ROOT"
make assets
make angelbootd
test -x build/angelbootd || die "build/angelbootd was not built."
make media
test -s profile/airootfs/usr/share/angelos/backgrounds/angelos-auriel.mp4 ||
  die "MP4 background missing after 'make media'."
test -s profile/airootfs/usr/share/angelos/sounds/start.oga ||
  die "Start sound missing after 'make media'."
end_phase

# --- 3. Kernel source assembly ------------------------------------------------
begin_phase "kernel source assembly"
cd "$WORK_ROOT"
bash kernel/source/assemble.sh
ls -lh kernel/linux-*.tar.xz
end_phase

# --- 4. Kernel packages (linux-angel + linux-angel-headers) -------------------
begin_phase "kernel packages (makepkg)"
cd "$WORK_ROOT"
runuser -u "$BUILD_USER" -- bash -c \
  "cd '$WORK_ROOT/kernel' && MAKEFLAGS='-j$(nproc)' makepkg -sf --cleanbuild --noconfirm"
compgen -G "$WORK_ROOT/kernel/linux-angel-*.pkg.tar.zst" >/dev/null ||
  die "Kernel package build produced no package."
ls -lh "$WORK_ROOT"/kernel/*.pkg.tar.zst
# Free the assembled kernel source archive and the build tree; the packages
# are built and the runner disk is small.
rm -f "$WORK_ROOT"/kernel/linux-*.tar.xz
rm -rf "$WORK_ROOT/kernel/src" "$WORK_ROOT/kernel/pkg"
end_phase

# --- 5. Keyring package -------------------------------------------------------
begin_phase "keyring package"
cd "$WORK_ROOT"
if [[ -s "$WORK_ROOT/keys/angelos-repo.asc" ]]; then
  printf '>>> Using committed public key keys/angelos-repo.asc\n'
else
  printf '>>> No committed public key; generating a throwaway key in WORK_ROOT\n'
  runuser -u "$BUILD_USER" -- bash -c \
    "cd '$WORK_ROOT' && ./tools/sign-repo.sh init && ./tools/sign-repo.sh export"
fi
rm -f "$WORK_ROOT/keyring/angelos-repo.asc" "$WORK_ROOT/keyring/angelos-repo.gpg"
cp "$WORK_ROOT/keys/angelos-repo.asc" "$WORK_ROOT/keyring/angelos-repo.gpg"
runuser -u "$BUILD_USER" -- bash -c \
  "cd '$WORK_ROOT/keyring' && makepkg -sf --noconfirm"
compgen -G "$WORK_ROOT/keyring/angelos-keyring-*.pkg.tar.zst" >/dev/null ||
  die "Keyring package build produced no package."
ls -lh "$WORK_ROOT"/keyring/*.pkg.tar.zst
end_phase

# --- 6. Offline repository ----------------------------------------------------
begin_phase "offline repository (make-iso-repo)"
cd "$WORK_ROOT"
pacman -Scc --noconfirm >/dev/null 2>&1 || true
./tools/make-iso-repo.sh
# Also place the keyring package into the offline repository.
install -m 0644 "$WORK_ROOT"/keyring/angelos-keyring-*.pkg.tar.zst \
  "$WORK_ROOT/profile/repo/"
(cd "$WORK_ROOT/profile/repo" &&
  repo-add angelos-local.db.tar.zst angelos-keyring-*.pkg.tar.zst >/dev/null)
# build.sh on main still checks for angelos.db.tar.zst although make-iso-repo
# creates angelos-local.db.tar.zst. Provide an alias until that check is fixed.
cp -f "$WORK_ROOT/profile/repo/angelos-local.db.tar.zst" \
  "$WORK_ROOT/profile/repo/angelos.db.tar.zst"
end_phase

# --- 7. ISO image -------------------------------------------------------------
begin_phase "ISO image (mkarchiso)"
cd "$WORK_ROOT"
./build.sh
mapfile -t isos < <(find "$WORK_ROOT/out" -maxdepth 1 -type f -name '*.iso' | sort)
((${#isos[@]} > 0)) || die "mkarchiso produced no ISO."
iso=${isos[0]}
size=$(stat -c '%s' "$iso")
sha=$(sha256sum "$iso" | awk '{print $1}')
human=$(numfmt --to=iec --suffix=B "$size" 2>/dev/null || printf '%s B' "$size")
{
  printf 'ISO_PATH=%s\n' "$iso"
  printf 'ISO_NAME=%s\n' "$(basename "$iso")"
  printf 'ISO_SIZE_BYTES=%s\n' "$size"
  printf 'ISO_SIZE_HUMAN=%s\n' "$human"
  printf 'ISO_SHA256=%s\n' "$sha"
} > "$INFO_FILE"
printf '>>> ISO: %s\n>>> Size: %s (%s bytes)\n>>> SHA-256: %s\n' \
  "$iso" "$human" "$size" "$sha"
end_phase
