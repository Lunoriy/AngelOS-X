#!/usr/bin/env bash
# shellcheck shell=bash
# Offline tests for the hardened installer error paths, dry run and boot entries.
# Uses real installer functions with stub tools; no root or block device needed.
set -uo pipefail

ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
SUITE="$ROOT/packages/angelos-suite/rootfs"
PROFILE="$ROOT/profile/airootfs"
BIN="$SUITE/usr/local/bin"
SHARE="$SUITE/usr/share/angelos"
TOOLS="$SHARE/tools"
CORE="$TOOLS/angel-core"
INSTALL_CORE="$TOOLS/angelos-install-core"

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
stubs="$tmp/stubs"
mkdir -p "$stubs"

passed=0 failed=0 skipped=0
ok()   { passed=$((passed + 1)); printf 'ok   %s\n' "$1"; }
bad()  { failed=$((failed + 1)); printf 'FAIL %s: %s\n' "$1" "$2" >&2; }
check_eq() { # name expected actual
  if [[ $3 == "$2" ]]; then ok "$1"; else bad "$1" "expected '$2', got '$3'"; fi
}
check_rc() { # name expected actual
  if [[ $3 == "$2" ]]; then ok "$1"; else bad "$1" "expected exit $2, got $3"; fi
}
check_contains() { # name needle haystack
  if [[ $3 == *"$2"* ]]; then ok "$1"; else bad "$1" "missing '$2' in: $3"; fi
}

  d="$tmp/installer-hardening"; out=""; rc=0
  mkdir -p "$d"
  config="$d/install.conf"; packages="$d/packages"; log="$d/install.log"
  envs=()
  cat > "$d/install.conf" <<'EOF'
DISK=/dev/configdisk
HOSTNAME=cfg-host
USER=cfguser
TIMEZONE=Europe/Paris
LOCALE=fr_FR.UTF-8
KEYMAP=fr
NO_EXTRAS=yes
ENCRYPT=no
BOOTLOADER=systemd-boot
PASSWORD=Qz7!mR4#vT9@kL2p
ROOT_PASSWORD=Qz7!mR4#vT9@kL2p
EOF
  cat > "$d/no-disk.conf" <<'EOF'
HOSTNAME=cfg-host
USER=cfguser
NO_EXTRAS=yes
PASSWORD=Qz7!mR4#vT9@kL2p
ROOT_PASSWORD=Qz7!mR4#vT9@kL2p
EOF
  printf 'not a setting\n' > "$d/bad.conf"
  printf '# test list\nbase\nlinux-angel\n' > "$packages"
  : > "$log"
  cat > "$stubs/install-passwd-ok" <<'EOF'
#!/usr/bin/env bash
exit 0
EOF
  chmod +x "$stubs/install-passwd-ok"
  envs=(env ANGELOS_INSTALL_PACKAGE_LIST="$packages" ANGELOS_INSTALL_LOG="$log" \
    ANGELOS_INSTALL_PASSWD_BIN="$stubs/install-passwd-ok")

  out=$("${envs[@]}" bash -c 'source "$1"; shift; main "$@"' install-test \
    "$INSTALL_CORE" --bogus 2>"$tmp/err"); rc=$?
  check_rc "installer unknown option exit 2" 2 "$rc"
  check_contains "installer unknown option message" "Unknown option" "$(cat "$tmp/err")"

  out=$("${envs[@]}" bash -c 'source "$1"; shift; main "$@"' install-test \
    "$INSTALL_CORE" --config "$d/bad.conf" --dry-run 2>"$tmp/err"); rc=$?
  check_rc "installer invalid config exit 2" 2 "$rc"
  check_contains "installer invalid config message" "Invalid line 1" "$(cat "$tmp/err")"

  out=$("${envs[@]}" bash -c \
    'source "$1"; shift; require_root() { :; }; check_prerequisites() { :; }; main "$@"' \
    install-test "$INSTALL_CORE" --config "$d/no-disk.conf" --unattended 2>"$tmp/err"); rc=$?
  check_rc "installer unattended without disk exit 2" 2 "$rc"
  check_contains "installer unattended without disk message" "requires a target disk" "$(cat "$tmp/err")"

  out=$("${envs[@]}" bash -c \
    'source "$1"; shift; require_root() { :; }; check_prerequisites() { :; }; main "$@"' \
    install-test "$INSTALL_CORE" --config "$config" --unattended \
    --disk /dev/definitely-not-a-device 2>"$tmp/err"); rc=$?
  check_rc "installer missing block device exit 4" 4 "$rc"
  check_contains "installer missing block device message" \
    "Not a block device: /dev/definitely-not-a-device" "$(cat "$tmp/err")"
  check_contains "installer missing block device does not partition" \
    "Not a block device" "$(cat "$tmp/err")"
  if [[ $out == *"+ wipefs"* ]]; then
    bad "installer missing block device" "dry-run commands were printed in a real run"
  else
    ok "installer missing block device never reaches wipefs"
  fi

  : > "$log"
  fake_target="$d/target"
  mkdir -p "$fake_target"
  out=$("${envs[@]}" bash -c \
    'source "$1"; shift; run() { log "+ $*"; [[ $1 == pacstrap ]] && return 42; echo "+ $*"; }; TARGET=$1; EXTRA_PACKAGES=(); install_packages' \
    install-test "$INSTALL_CORE" "$fake_target" 2>"$tmp/err"); rc=$?
  check_rc "installer pacstrap failure exit 5" 5 "$rc"
  check_contains "installer pacstrap failure message" \
    "pacstrap exited with status 42" "$(cat "$tmp/err")"
  check_contains "installer pacstrap failure logged" \
    "ERROR: Base system installation failed" "$(cat "$log")"

  : > "$log"
  out=$("${envs[@]}" bash -c \
    'source "$1"; shift; require_root() { :; }; check_prerequisites() { :; }; copy_live_assets() { echo STUB_COPY_ASSETS; }; verify_design() { :; }; configure_system() { :; }; create_layout() { :; }; setup_vencord() { :; }; main "$@"' \
    install-test "$INSTALL_CORE" --unattended --config "$config" \
    --disk /dev/fake --dry-run 2>"$tmp/err"); rc=$?
  check_rc "installer dry-run exit" 0 "$rc"
  check_contains "installer dry-run renders wipefs" "+ wipefs -a /dev/fake" "$out"
  check_contains "installer dry-run renders ESP partition" \
    "+ sgdisk -n 1:0:+1G -t 1:ef00 -c 1:ANGELOS-ESP /dev/fake" "$out"
  check_contains "installer dry-run renders root filesystem" \
    "+ mkfs.ext4 -F -L ANGELOS /dev/fake2" "$out"
  check_contains "installer dry-run renders mount" "+ mount /dev/fake2 /mnt" "$out"
  check_contains "installer dry-run renders bootctl" \
    "+ arch-chroot /mnt bootctl --esp-path=/boot install" "$out"
  check_contains "installer dry-run enables the update timer" \
    "+ arch-chroot /mnt systemctl enable angelos-update-check.timer" "$out"
  check_contains "installer dry-run finishes" "Dry run finished" "$out"
  if [[ $out == *"Qz7!mR4#vT9@kL2p"* || $(cat "$log") == *"Qz7!mR4#vT9@kL2p"* ]]; then
    bad "installer dry-run passwords" "a password was printed or logged"
  else
    ok "installer dry-run never prints or logs passwords"
  fi
  if [[ $out == *"AngelOS! is installed."* ]]; then
    bad "installer dry-run result" "dry run claimed a finished install"
  else
    ok "installer dry-run does not claim a finished install"
  fi
  check_contains "installer dry-run writes the log file" \
    "+ arch-chroot /mnt bootctl --esp-path=/boot install" "$(cat "$log")"

  boot_target="$d/boot-target"
  mkdir -p "$boot_target"
  out=$("${envs[@]}" bash -c \
    'source "$1"; shift; run() { :; }; DRY_RUN=0; ENCRYPT=0; ROOT_UUID=abcd-1234; TARGET=$1; configure_bootloader' \
    install-test "$INSTALL_CORE" "$boot_target" 2>"$tmp/err"); rc=$?
  check_rc "installer boot entries exit" 0 "$rc"
  check_contains "installer boot entry uses root UUID" \
    "root=UUID=abcd-1234" "$(cat "$boot_target/boot/loader/entries/angelos.conf" 2>/dev/null)"
  check_contains "installer fallback entry present" \
    "/initramfs-linux-angel-fallback.img" \
    "$(cat "$boot_target/boot/loader/entries/angelos-fallback.conf" 2>/dev/null)"
  out=$("${envs[@]}" bash -c \
    'source "$1"; shift; run() { :; }; DRY_RUN=0; ENCRYPT=0; ROOT_UUID=; TARGET=$1; configure_bootloader' \
    install-test "$INSTALL_CORE" "$d/boot-empty" 2>"$tmp/err"); rc=$?
  check_rc "installer boot entries without UUID exit 5" 5 "$rc"
  check_contains "installer boot entries without UUID message" \
    "Root identifier missing" "$(cat "$tmp/err")"

printf '\n%d passed, %d failed, %d skipped\n' "$passed" "$failed" "$skipped"
if (( passed == 0 )); then
  printf 'NO TESTS RAN\n' >&2
  exit 1
fi
(( failed == 0 ))
