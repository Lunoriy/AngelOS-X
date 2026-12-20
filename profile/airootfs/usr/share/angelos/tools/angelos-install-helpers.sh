#!/usr/bin/env bash
# shellcheck shell=bash
# ============================================================================
#  angelos-install-helpers.sh - part of angelos-install (AngelOS! installer for disk systems)
#  Sourced by angelos-install-core; not meant to be run directly.
# ============================================================================

show_banner() {
  (( INTERACTIVE )) || return 0
  local codename=${ANGELOS_CODENAME:-Auriel}
  printf '\n'
  printf '%s  ✦  AngelOS!%s  %s · %s\n' "$C_ACCENT" "$C_RESET" "$VERSION" "$codename"
  printf '%s     Terminal installation · UEFI · GPT · systemd-boot%s\n' "$C_DIM" "$C_RESET"
  printf '%s     ─────────────────────────────────────────────%s\n\n' "$C_DIM" "$C_RESET"
}

usage() {
  cat <<'EOF'
angelos-install – install AngelOS! to a disk

  angelos-install [options]

  --disk <device>       Target device, e.g. /dev/nvme0n1 (will be fully erased)
  --hostname <name>     Hostname (default: angelos)
  --user <name>         User account (asked interactively otherwise)
  --filesystem <fs>     ext4 (default) or btrfs
  --encrypt             Encrypt the root partition with LUKS2 (mapper cryptroot)
  --passphrase-file <f> Non-interactive LUKS passphrase: first line of file
  --passphrase-stdin    Non-interactive LUKS passphrase: first line on stdin
                        (the passphrase is never accepted as an argument)
  --timezone <zone>     Time zone (default: Europe/Berlin)
  --locale <locale>     Locale (default: de_DE.UTF-8)
  --keymap <map>        Console keyboard layout (default: de)
  --extras <list>       Extra packages, e.g. 'yazi,cava' or 'firefox,vencord'
                        (comma/space separated; vencord adds discord automatically)
  --no-extras           Do not ask for extra packages
  --bootloader <name>   Bootloader to install (only: systemd-boot)
  --unattended          Never prompt. Require target disk and passwords from
                        --config or ANGELOS_INSTALL_* environment variables
  --config <file>       Read KEY=VALUE settings from a file (CLI wins)
  --yes                 Confirm erasing, skip user/package prompts
  --dry-run             Only show what would be done (no disk needed)
  --help                This help

Unattended configuration keys: DISK, HOSTNAME, USER (or USERNAME), FILESYSTEM,
ENCRYPT, LUKS_PASSPHRASE_FILE, TIMEZONE, LOCALE, KEYMAP, EXTRAS, NO_EXTRAS,
PASSWORD, ROOT_PASSWORD, BOOTLOADER, UNATTENDED. Environment variables use
the same names with the ANGELOS_INSTALL_ prefix (for example
ANGELOS_INSTALL_DISK, ANGELOS_INSTALL_LUKS_PASSPHRASE_FILE or
ANGELOS_INSTALL_LUKS_PASSPHRASE_STDIN=1). Passwords and the LUKS passphrase
are written only to the target system and never logged. Unattended encryption
needs --passphrase-file or --passphrase-stdin. TPM2 auto-unlock is not part
of this installer; unlock with the passphrase.

Without --extras and without --yes, the installer opens a checklist
for optional packages in the terminal (yazi, cava, firefox, discord, vencord, …).
btop, fastfetch, eza and fzf are always part of the base installation. Firefox,
Discord, Telegram and Thunderbird get transparent windows in the preset.
Vencord is patched after the first Discord start with `angel vencord`,
because it is not an official Arch package. NVIDIA Open (`nvidia-open-dkms`)
automatically pulls in the matching kernel headers (`linux-angel-headers`).

The device is repartitioned with GPT: 1 GiB ESP (FAT32, unencrypted) and the
rest as root. With --encrypt the root partition gets LUKS2, is opened as
cryptroot and holds the filesystem directly. The installer writes /etc/crypttab
and the encrypt hook into /etc/mkinitcpio.conf, sets up systemd-boot, the
AngelOS! Kernel 1.0 (Fable),
NetworkManager, AngelShell and the password policy. All packages are already on the
ISO; the installation needs neither an existing system nor a network.

Exit codes: 1 error, 2 invalid option or configuration, 3 prerequisite check
failed, 4 target disk rejected, 5 installation step failed. The log is written
to /var/log/angelos-install.log.
EOF
}

prompt_identity() {
  (( USER_SET || DRY_RUN || ASSUME_YES || UNATTENDED || ! INTERACTIVE )) && return 0
  local answer
  while :; do
    if ! read -rp "User name [$USERNAME]: " answer; then
      die_usage "Cancelled."
    fi
    answer=${answer:-$USERNAME}
    if [[ ! $answer =~ ^[a-z_][a-z0-9_-]{0,31}$ ]]; then
      warn "Invalid: lowercase letters, digits, _ and -; maximum 32 characters."
      continue
    fi
    if [[ $answer == root || $answer == toor ]]; then
      warn "root is not a valid login user account."
      continue
    fi
    USERNAME=$answer
    return 0
  done
}

valid_extra_name() {
  [[ ${1:-} =~ ^[a-z0-9@._+][a-z0-9@._+-]*$ ]]
}

add_extra() {
  local package=${1:-} existing
  valid_extra_name "$package" || die_usage "Invalid package name: $package"
  if ((${#EXTRA_PACKAGES[@]})); then
    for existing in "${EXTRA_PACKAGES[@]}"; do
      [[ $existing == "$package" ]] && return 0
    done
  fi
  EXTRA_PACKAGES+=("$package")
  if [[ $package == vencord ]]; then
    # Vencord patches the official Discord client; never selectable without it.
    add_extra discord
  fi
  if [[ $package == nvidia-open-dkms ]]; then
    # NVIDIA Open DKMS builds its kernel module at install time and needs the
    # matching headers package for linux-angel in the target system.
    add_extra linux-angel-headers
  fi
}

is_pseudo_extra() {
  [[ ${1:-} == vencord ]]
}

extra_selected() {
  local wanted=${1:-} package
  ((${#EXTRA_PACKAGES[@]})) || return 1
  for package in "${EXTRA_PACKAGES[@]}"; do
    [[ $package == "$wanted" ]] && return 0
  done
  return 1
}

parse_extras() {
  local raw=${1:-}
  local -a names=()
  [[ -n $raw ]] || return 0
  raw=${raw//,/ }
  read -r -a names <<<"$raw"
  local package
  for package in "${names[@]}"; do
    add_extra "$package"
  done
}

extras_summary() {
  if ((${#EXTRA_PACKAGES[@]})); then
    printf '%s' "${EXTRA_PACKAGES[*]}"
  else
    printf 'none'
  fi
}

choose_extras() {
  if [[ $EXTRAS_MODE == off ]]; then
    return 0
  fi
  if [[ $EXTRAS_MODE == explicit ]]; then
    say "  Extra packages: $(extras_summary)"
    return 0
  fi
  if (( DRY_RUN || ASSUME_YES || ! INTERACTIVE )); then
    say "  Extra packages: no selection (non-interactive)"
    return 0
  fi
  if [[ ! -r $EXTRA_CATALOG || ! -x $EXTRA_PICKER ]] ||
    ! command -v python3 >/dev/null 2>&1; then
    warn "Package selection not available – no extra packages will be installed."
    return 0
  fi

  local output initial package
  output=$(mktemp "${TMPDIR:-/tmp}/angelos-extras.XXXXXX") ||
    die "Could not create a temporary file for package selection."
  initial=""
  if ((${#EXTRA_PACKAGES[@]})); then
    initial=$(IFS=,; printf '%s' "${EXTRA_PACKAGES[*]}")
  fi
  if ! python3 "$EXTRA_PICKER" --catalog "$EXTRA_CATALOG" \
    --selected "$initial" --output "$output"; then
    rm -f "$output"
    die "Package selection cancelled."
  fi
  EXTRA_PACKAGES=()
  while IFS= read -r package; do
    [[ -n $package ]] && add_extra "$package"
  done <"$output"
  rm -f "$output"
  say "  Extra packages: $(extras_summary)"
}

prompt_passwords() {
  if (( UNATTENDED )); then
    step "Checking unattended credentials"
    validate_password_policy "$USERNAME" "$USER_PASS" "User"
    validate_password_policy root "$ROOT_PASS" "Root"
    say "  Passwords were provided by the unattended configuration."
    return 0
  fi
  (( DRY_RUN )) && return 0
  step "Setting passwords (policy: at least 12 characters, 3 character classes)"
  say "  User account: $USERNAME"
  ROOT_PASS=$(prompt_password "root" "Password for root")
  USER_PASS=$(prompt_password "$USERNAME" "Password for $USERNAME")
}

prompt_password() {
  local user=$1 prompt=$2 first second
  while :; do
    read -rsp "$prompt: " first || die_usage "Cancelled."
    printf '\n' >&2
    read -rsp "Repeat: " second || die_usage "Cancelled."
    printf '\n' >&2
    [[ $first == "$second" ]] || { warn "Passwords do not match."; continue; }
    if printf '%s\n' "$first" | "$ANGEL_PASSWD_BIN" --check --user "$user"; then
      printf '%s' "$first"
      return 0
    fi
  done
}
