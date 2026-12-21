#!/usr/bin/env bash
# shellcheck shell=bash
# ============================================================================
#  angelos-install-steps.sh - part of angelos-install (AngelOS! installer for disk systems)
#  Sourced by angelos-install-core; not meant to be run directly.
# ============================================================================

canonical_disk() {
  readlink -f -- "$1" 2>/dev/null || printf '%s' "$1"
}

derive_partitions() {
  local disk=$1
  if [[ $disk =~ [0-9]$ ]]; then
    ESP="${disk}p1"
    ROOT_PART="${disk}p2"
  else
    ESP="${disk}1"
    ROOT_PART="${disk}2"
  fi
}

live_medium_uses_disk() {
  # True when the disk carries the running live system (root or archiso mount).
  local disk=$1 src
  while IFS= read -r src; do
    [[ $src == /dev/* ]] || continue
    src=$(canonical_disk "$src")
    case $src in
      "$disk"|"$disk"[0-9]*|"$disk"p[0-9]*) return 0 ;;
    esac
  done < <(findmnt -rn -o SOURCE / /run/archiso /run/archiso/bootmnt 2>/dev/null || true)
  return 1
}

choose_disk() {
  local candidates
  if [[ -z $DISK ]]; then
    (( INTERACTIVE && ! UNATTENDED && ! ASSUME_YES )) ||
      die_disk "No target disk given. Pass --disk <device> (or config DISK / ANGELOS_INSTALL_DISK)."
    say ""
    say "Available disks:"
    lsblk -dpno NAME,SIZE,MODEL | sed 's/^/  /'
    say ""
    read -rp "Target device (full path, e.g. /dev/nvme0n1): " DISK ||
      die_disk "Cancelled: no target disk."
  fi
  [[ $DISK == /dev/* ]] ||
    die_disk "Target must be a device path under /dev (got '$DISK')."

  if (( DRY_RUN )); then
    DISK=$(canonical_disk "$DISK")
    derive_partitions "$DISK"
    say ""
    say "  Target:     $DISK (dry run; device not checked)"
    say "  Hostname:   $HOSTNAME"
    say "  User:       $USERNAME"
    say "  Filesystem: $FILESYSTEM"
    say "  Encryption: $([[ $ENCRYPT == 1 ]] && printf 'LUKS2' || printf 'no')"
    say "  Extra packages: $(extras_summary)"
    say "  Time zone:  $TIMEZONE"
    say "  ${C_WARN}Would erase all data on $DISK (dry run, nothing is changed).${C_RESET}"
    say ""
    return 0
  fi

  [[ -b $DISK ]] || die_disk "Not a block device: $DISK"
  DISK=$(canonical_disk "$DISK")
  [[ -b $DISK ]] || die_disk "Not a block device: $DISK"
  [[ $(lsblk -ndo TYPE "$DISK" 2>/dev/null || true) == disk ]] ||
    die_disk "$DISK is not a whole disk."
  derive_partitions "$DISK"

  candidates=$(lsblk -no MOUNTPOINT "$DISK" | grep -v '^[[:space:]]*$' || true)
  [[ -z $candidates ]] ||
    die_disk "$DISK has mounted partitions ($(printf '%s' "$candidates" | tr '\n' ' ' | sed 's/ $//')) – unmount them first."
  if live_medium_uses_disk "$DISK"; then
    die_disk "$DISK holds the running live system or a mounted system disk; choose another disk."
  fi

  local size_bytes size_gib
  size_bytes=$(lsblk -bdno SIZE "$DISK" 2>/dev/null || true)
  [[ $size_bytes =~ ^[0-9]+$ ]] || die_disk "Cannot read the size of $DISK."
  size_gib=$(( size_bytes / 1024 / 1024 / 1024 ))
  (( size_gib >= 20 )) || die_disk "Disk is too small (${size_gib} GiB, at least 20 GiB)."

  say ""
  say "  Device:     $DISK (${size_gib} GiB)"
  say "  Hostname:   $HOSTNAME"
  say "  User:       $USERNAME"
  say "  Filesystem: $FILESYSTEM"
  say "  Encryption: $([[ $ENCRYPT == 1 ]] && printf 'LUKS2' || printf 'no')"
  say "  Extra packages: $(extras_summary)"
  say "  Time zone:  $TIMEZONE"
  say ""
  warn "All data on $DISK will be erased irreversibly."
  if (( ! ASSUME_YES )); then
    (( INTERACTIVE )) ||
      die_disk "Refusing to erase $DISK without --yes (not an interactive terminal)."
    local answer
    read -rp "Type 'ERASE' to continue: " answer || die_disk "Cancelled."
    [[ $answer == ERASE ]] || die_disk "Cancelled."
  fi
}

partition_disk() {
  step "Partitioning $DISK"
  derive_partitions "$DISK"
  run wipefs -a "$DISK" || die_step "wipefs failed on $DISK (exit $?)."
  run sgdisk --zap-all "$DISK" || die_step "sgdisk --zap-all failed on $DISK (exit $?)."
  run sgdisk -n 1:0:+1G -t 1:ef00 -c 1:ANGELOS-ESP "$DISK" ||
    die_step "Could not create the ESP on $DISK (exit $?)."
  run sgdisk -n 2:0:0 -t 2:8300 -c 2:ANGELOS-ROOT "$DISK" ||
    die_step "Could not create the root partition on $DISK (exit $?)."
  run partprobe "$DISK" || warn "partprobe reported an error; waiting for the partitions anyway."
  (( DRY_RUN )) && return 0
  if command -v udevadm >/dev/null 2>&1; then
    run udevadm settle --timeout=15 || true
  fi

  local attempt
  for (( attempt = 0; attempt < 20; attempt++ )); do
    [[ -b $ESP && -b $ROOT_PART ]] && return 0
    sleep 0.25
  done
  die_step "Partitions did not appear (${ESP}, ${ROOT_PART})."
}

validate_luks_passphrase() {
  local pass=$1
  ((${#pass} >= LUKS_MIN_PASSPHRASE)) ||
    die_usage "LUKS passphrase is too short (at least $LUKS_MIN_PASSPHRASE characters)."
}

load_luks_passphrase_file() {
  local file=$LUKS_PASSPHRASE_FILE
  [[ -n $file ]] || die_usage "No LUKS passphrase file given."
  [[ -r $file ]] || die_usage "LUKS passphrase file is not readable: $file"
  LUKS_PASS=""
  IFS= read -r LUKS_PASS <"$file" || true
  LUKS_PASS=${LUKS_PASS%$'\r'}
  [[ -n $LUKS_PASS ]] || die_usage "LUKS passphrase file is empty: $file"
}

load_luks_passphrase_stdin() {
  LUKS_PASS=""
  IFS= read -r LUKS_PASS || true
  LUKS_PASS=${LUKS_PASS%$'\r'}
  [[ -n $LUKS_PASS ]] || die_usage "No LUKS passphrase on standard input."
}

prompt_luks_passphrase() {
  local first second
  while :; do
    read -rsp "LUKS passphrase: " first >&2 || die_usage "Cancelled."
    printf '\n' >&2
    read -rsp "Repeat passphrase: " second >&2 || die_usage "Cancelled."
    printf '\n' >&2
    if [[ $first != "$second" ]]; then
      warn "Passphrases do not match."
      continue
    fi
    if ((${#first} < LUKS_MIN_PASSPHRASE)); then
      warn "At least $LUKS_MIN_PASSPHRASE characters."
      continue
    fi
    LUKS_PASS=$first
    unset first second
    return 0
  done
}

prepare_passphrase() {
  # Read and check the LUKS passphrase before the disk is erased. The value is
  # kept in a shell variable only and is never passed as a command argument or
  # written to the log.
  (( ENCRYPT == 1 )) || return 0
  if (( DRY_RUN )); then
    if [[ -n $LUKS_PASSPHRASE_FILE ]]; then
      load_luks_passphrase_file
      validate_luks_passphrase "$LUKS_PASS"
      LUKS_PASS=""
      say "  LUKS passphrase: read from file (dry run)"
    else
      say "  LUKS passphrase: would be asked twice without echo (or read from file/stdin)"
    fi
    return 0
  fi
  if [[ -n $LUKS_PASSPHRASE_FILE ]] && (( LUKS_PASSPHRASE_STDIN == 1 )); then
    die_usage "Use either --passphrase-file or --passphrase-stdin, not both."
  fi
  if [[ -n $LUKS_PASSPHRASE_FILE ]]; then
    load_luks_passphrase_file
  elif (( LUKS_PASSPHRASE_STDIN == 1 )); then
    load_luks_passphrase_stdin
  elif (( INTERACTIVE && ! UNATTENDED )); then
    prompt_luks_passphrase
  else
    die_usage "Encrypted install needs a passphrase source: --passphrase-file <file> or --passphrase-stdin (never a command-line argument)."
  fi
  validate_luks_passphrase "$LUKS_PASS"
}

prepare_crypto() {
  [[ $ENCRYPT == 1 ]] || { ROOT_DEV=$ROOT_PART; return 0; }
  step "Encrypting ${ROOT_PART} with LUKS2 ($LUKS_NAME)"
  if (( DRY_RUN )); then
    say "  + cryptsetup luksFormat --type luks2 --batch-mode --key-file - $ROOT_PART"
    say "  + cryptsetup open --key-file - $ROOT_PART $LUKS_NAME"
    ROOT_DEV="/dev/mapper/$LUKS_NAME"
    LUKS_UUID="<luks-uuid>"
    return 0
  fi
  [[ -n $LUKS_PASS ]] || die_usage "No LUKS passphrase available."
  log "+ cryptsetup luksFormat --type luks2 --batch-mode --key-file - $ROOT_PART"
  if ! printf '%s' "$LUKS_PASS" |
    cryptsetup luksFormat --type luks2 --batch-mode --key-file - "$ROOT_PART"; then
    unset LUKS_PASS
    die_step "cryptsetup luksFormat failed on $ROOT_PART (exit $?)."
  fi
  # Mark the mapping as opened before open: cleanup then tries cryptsetup close
  # even when open fails partway.
  LUKS_OPENED=1
  log "+ cryptsetup open --key-file - $ROOT_PART $LUKS_NAME"
  if ! printf '%s' "$LUKS_PASS" |
    cryptsetup open --key-file - "$ROOT_PART" "$LUKS_NAME"; then
    unset LUKS_PASS
    die_step "cryptsetup open failed on $ROOT_PART (exit $?)."
  fi
  unset LUKS_PASS
  ROOT_DEV="/dev/mapper/$LUKS_NAME"
  LUKS_UUID=$(blkid -s UUID -o value "$ROOT_PART" 2>/dev/null || true)
  [[ -n $LUKS_UUID ]] || die_step "Could not read the LUKS UUID of $ROOT_PART."
  say "  LUKS UUID: $LUKS_UUID"
  log "LUKS UUID: $LUKS_UUID"
}

make_filesystems() {
  step "Creating filesystems"
  run mkfs.fat -F32 -n ANGELOS-ESP "$ESP" || die_step "mkfs.fat failed on $ESP (exit $?)."
  if [[ $FILESYSTEM == btrfs ]]; then
    run mkfs.btrfs -f -L ANGELOS "$ROOT_DEV" || die_step "mkfs.btrfs failed on $ROOT_DEV (exit $?)."
  else
    run mkfs.ext4 -F -L ANGELOS "$ROOT_DEV" || die_step "mkfs.ext4 failed on $ROOT_DEV (exit $?)."
  fi
  if (( DRY_RUN )); then
    say "  + root filesystem UUID will be read from $ROOT_DEV"
    return 0
  fi
  ROOT_UUID=$(blkid -s UUID -o value "$ROOT_DEV" 2>/dev/null || true)
  [[ -n $ROOT_UUID ]] || die_step "Could not read the filesystem UUID of $ROOT_DEV."
  say "  Root UUID: $ROOT_UUID"
  log "Root UUID: $ROOT_UUID"
}

mount_target() {
  step "Mounting target system at $TARGET"
  run mount "$ROOT_DEV" "$TARGET" || die_step "Could not mount $ROOT_DEV at $TARGET (exit $?)."
  (( DRY_RUN )) || TARGET_MOUNTED=1
  run mkdir -p "$TARGET/boot" || die_step "Could not create $TARGET/boot (exit $?)."
  run mount "$ESP" "$TARGET/boot" || die_step "Could not mount the ESP $ESP at $TARGET/boot (exit $?)."
  (( DRY_RUN )) || ESP_MOUNTED=1
}

refresh_package_databases() {
  step "Refreshing package databases for all dependencies"
  # The ISO contains the full target repository including
  # AngelOS! Kernel 1.0 (Fable). The sync reads only [angelos-local]; the
  # installation needs no network.
  run pacman -Sy --noconfirm --config "$PACMAN_LIVE" ||
    die_step "pacman -Sy failed (exit $?)."
  if (( ! DRY_RUN )); then
    pacman -Si --config "$PACMAN_LIVE" linux-angel >/dev/null 2>&1 ||
      die_env "linux-angel missing in the offline repository – ISO incomplete."
    pacman -Si --config "$PACMAN_LIVE" "$SUITE_PACKAGE" >/dev/null 2>&1 ||
      die_env "$SUITE_PACKAGE missing in the offline repository – ISO incomplete."
  fi
}

fstab_uuid_for() {
  local fstab=$1 mountpoint=$2
  awk -v mp="$mountpoint" '$1 !~ /^#/ && $2 == mp { print $1; exit }' "$fstab"
}

verify_fstab_uuids() {
  # / and /boot must be identified by UUID= in the target fstab.
  local fstab=$1 root_source esp_source
  [[ -s $fstab ]] || return 1
  root_source=$(fstab_uuid_for "$fstab" /)
  esp_source=$(fstab_uuid_for "$fstab" /boot)
  [[ $root_source == UUID=* && $esp_source == UUID=* ]]
}

install_packages() {
  step "Installing base system (pacstrap)"
  local -a packages=() all=()
  local -A seen=()
  local line package
  [[ -r $PACKAGE_LIST ]] || die_env "Package list missing: $PACKAGE_LIST"
  while IFS= read -r line; do
    line=${line%%#*}
    line=${line//[[:space:]]/}
    [[ -z $line ]] && continue
    packages+=("$line")
  done <"$PACKAGE_LIST"
  ((${#packages[@]} > 0)) || die_env "Package list is empty."
  # The AngelOS! suite is installed as a package from the offline repository
  # instead of copying loose files from the live system.
  packages+=("$SUITE_PACKAGE")

  for package in "${packages[@]}" "${EXTRA_PACKAGES[@]}"; do
    [[ -n ${seen[$package]:-} ]] && continue
    seen[$package]=1
    # vencord is an upstream installer, not a pacman package.
    is_pseudo_extra "$package" && continue
    all+=("$package")
  done
  ((${#all[@]} > 0)) || die_env "Package list is empty."
  say "  ${#all[@]} packages, of which ${#EXTRA_PACKAGES[@]} extra packages"
  run pacstrap -C "$PACMAN_LIVE" -K "$TARGET" "${all[@]}" ||
    die_step "Base system installation failed: pacstrap exited with status $? (see $LOG)."
  if (( DRY_RUN )); then
    say "  + genfstab -U $TARGET > $TARGET/etc/fstab"
    return 0
  fi
  [[ -d $TARGET/etc ]] || die_step "pacstrap did not create $TARGET/etc."
  [[ -x $TARGET/usr/share/angelos/tools/angel-core ]] ||
    die_step "$SUITE_PACKAGE was not installed into the target system."
  genfstab -U "$TARGET" >"$TARGET/etc/fstab" || die_step "genfstab failed (exit $?)."
  log "+ genfstab -U $TARGET > $TARGET/etc/fstab"
  verify_fstab_uuids "$TARGET/etc/fstab" ||
    die_step "$TARGET/etc/fstab has no UUID= sources for / and /boot."
  local fstab_root
  fstab_root=$(fstab_uuid_for "$TARGET/etc/fstab" /)
  [[ $fstab_root == "UUID=$ROOT_UUID" ]] ||
    die_step "Root UUID mismatch: fstab has ${fstab_root:-nothing}, filesystem has UUID=$ROOT_UUID."
  [[ -r $TARGET/boot/vmlinuz-linux-angel ]] ||
    die_step "Kernel missing in the target system ($TARGET/boot/vmlinuz-linux-angel)."
}

verify_copied_assets() {
  # The suite package files (timer, wrapper, yazi configuration, tools) and
  # the copied live files (key, splash) must really be there in the target.
  local target=$1 file
  local -a required=(
    /etc/angelos/boot.conf
    /etc/angelos/boot-video.conf
    /etc/angelos/session-user
    /etc/skel/.config/yazi/yazi.toml
    /etc/skel/.config/yazi/keymap.toml
    /etc/skel/.config/yazi/theme.toml
    /usr/local/bin/angelos-install
    /usr/local/bin/angel-files
    /usr/local/bin/angel-boot-video
    /usr/share/angelos/boot/angelos-orbital-loop.mp4
    /usr/share/angelos/tools/angelos-install-core
    /usr/share/angelos/tools/angelos-install-steps.sh
    /usr/share/angelos/tools/angelos-install-helpers.sh
    /usr/share/angelos/tools/angel-core-lib.sh
    /usr/share/angelos/keys/angelos-repo.asc
    /etc/systemd/system/angelos-update-check.timer
    /etc/systemd/system/angelos-update-check.service
    /etc/systemd/system/angelos-boot-video.service
  )
  for file in "${required[@]}"; do
    [[ -e "$target$file" ]] || die_step "File was not copied to the target system: $file"
  done
  for file in /usr/local/bin/angelos-install /usr/local/bin/angel-files \
    /usr/share/angelos/tools/angelos-install-core; do
    [[ -x "$target$file" ]] || die_step "Copied file is not executable in the target system: $file"
  done
}

verify_target_permissions() {
  local target=$1 mode
  mode=$(stat -c '%a' "$target/etc/sudoers.d/90-angelos" 2>/dev/null || true)
  [[ $mode == 440 ]] ||
    die_step "Wrong permissions on $target/etc/sudoers.d/90-angelos: ${mode:-missing} (expected 440)."
}

verify_design() {
  (( DRY_RUN )) && return 0
  step "Checking copied AngelOS! design"
  local design
  for design in "${DESIGN_PATHS[@]}"; do
    [[ -r "$TARGET$design" ]] || die_step "Design was not copied to the target system: $design"
  done
  say "  Preset, Hyprland, Kitty and fastfetch design exist in the target system."
}

boot_root_arg() {
  if (( ENCRYPT == 1 )); then
    [[ -n $LUKS_UUID && $LUKS_UUID != "<luks-uuid>" ]] || return 1
    printf 'cryptdevice=UUID=%s:%s root=/dev/mapper/%s' \
      "$LUKS_UUID" "$LUKS_NAME" "$LUKS_NAME"
  else
    [[ -n $ROOT_UUID ]] || return 1
    printf 'root=UUID=%s' "$ROOT_UUID"
  fi
}

boot_entry() {
  local title=$1 initrd=$2 root_arg=$3
  printf 'title   %s\nlinux   /vmlinuz-linux-angel\ninitrd  %s\noptions %s rw quiet loglevel=6 angelos.boot=normal\n' \
    "$title" "$initrd" "$root_arg"
}

configure_bootloader() {
  step "Setting up $BOOTLOADER"
  run arch-chroot "$TARGET" bootctl --esp-path=/boot install ||
    die_step "bootctl install failed (exit $?). The ESP was not made bootable."
  (( DRY_RUN )) && return 0

  local root_arg entry initrd title
  root_arg=$(boot_root_arg) ||
    die_step "Root identifier missing (UUID=${ROOT_UUID:-empty}); refusing to write boot entries."
  install -d "$TARGET/boot/loader/entries" ||
    die_step "Could not create $TARGET/boot/loader/entries (exit $?)."
  printf '%s\n' 'default  angelos.conf' 'timeout  4' 'console-mode max' 'editor   no' \
    >"$TARGET/boot/loader/loader.conf" ||
    die_step "Could not write loader.conf (exit $?)."
  for entry in angelos angelos-fallback; do
    initrd="/initramfs-linux-angel.img"
    title="AngelOS! Kernel 1.0 (Fable)"
    if [[ $entry == *fallback ]]; then
      initrd="/initramfs-linux-angel-fallback.img"
      title="AngelOS! Kernel 1.0 (Fable) Fallback"
    fi
    boot_entry "$title" "$initrd" "$root_arg" \
      >"$TARGET/boot/loader/entries/${entry}.conf" ||
      die_step "Could not write boot entry ${entry}.conf (exit $?)."
  done
  say "  Boot entries: angelos.conf and angelos-fallback.conf (${root_arg%% *})"
}

write_crypttab() {
  [[ -n $LUKS_UUID && $LUKS_UUID != "<luks-uuid>" ]] ||
    die_step "LUKS UUID missing; cannot write /etc/crypttab."
  printf '# <name> <device> <password> <options>\n%s UUID=%s none luks\n' \
    "$LUKS_NAME" "$LUKS_UUID" >"$TARGET/etc/crypttab" ||
    die_step "Could not write $TARGET/etc/crypttab (exit $?)."
  say "  /etc/crypttab: $LUKS_NAME UUID=$LUKS_UUID none luks"
}

update_mkinitcpio_crypto() {
  # Add encrypt (and lvm2 only for an LVM layout) before filesystems.
  local conf=$1 hooks
  [[ -r $conf ]] || die_step "mkinitcpio configuration missing: $conf"
  grep -Eq '^[[:space:]]*HOOKS=\(.*filesystems' "$conf" ||
    die_step "$conf has no HOOKS line with filesystems."
  if ! grep -Eq '^[[:space:]]*HOOKS=\(.*encrypt' "$conf"; then
    sed -i -E 's/^([[:space:]]*HOOKS=\(.*[[:space:]])filesystems/\1encrypt filesystems/' "$conf" ||
      die_step "Could not add the encrypt hook to $conf (exit $?)."
  fi
  if (( LUKS_USE_LVM )); then
    if ! grep -Eq '^[[:space:]]*HOOKS=\(.*lvm2' "$conf"; then
      sed -i -E 's/^([[:space:]]*HOOKS=\(.*[[:space:]])filesystems/\1lvm2 filesystems/' "$conf" ||
        die_step "Could not add the lvm2 hook to $conf (exit $?)."
    fi
  fi
  hooks=$(grep -E '^[[:space:]]*HOOKS=\(' "$conf" | head -n1)
  [[ $hooks == *encrypt*filesystems* ]] ||
    die_step "$conf: encrypt hook is not before filesystems ($hooks)."
  (( LUKS_USE_LVM == 0 )) ||
    [[ $hooks == *encrypt*lvm2*filesystems* ]] ||
      die_step "$conf: lvm2 hook is not between encrypt and filesystems ($hooks)."
  say "  mkinitcpio HOOKS: $hooks"
}

angelos_release_server() {
  local conf=/etc/angelos/channels/stable.conf server=""
  if [[ -r $conf ]]; then
    server=$(sed -n 's/^CHANNEL_SERVER="\([^"]*\)"[[:space:]]*$/\1/p' "$conf" | head -n1)
  fi
  [[ -n $server ]] || server="https://github.com/Lunoriy/AngelOS-X/releases/download/stable"
  printf '%s' "${server%/}"
}

angelos_release_available() {
  # A published repository is usable only when both the database and its
  # signature exist. A missing release (HTTP 404) or a network error returns 1.
  local server=$1 url
  command -v curl >/dev/null 2>&1 || return 1
  [[ $server == https://* ]] || return 1
  for url in "$server/angelos.db" "$server/angelos.db.sig"; do
    curl -fsSLI --max-time 20 --output /dev/null "$url" || return 1
  done
  return 0
}

configure_angelos_repository() {
  step "Configuring the AngelOS! update repository"
  local server repo_conf pacman_conf tmp
  server=$(angelos_release_server)
  repo_conf="$TARGET/etc/pacman.d/angelos-repo.conf"
  pacman_conf="$TARGET/etc/pacman.conf"
  if (( DRY_RUN )); then
    say "  + release check: $server/angelos.db and angelos.db.sig"
    say "  + add [angelos] to /etc/pacman.conf only when the release exists"
    return 0
  fi
  # The suite package ships /etc/pacman.d/angelos-repo.conf. Keep it only
  # when a published, signed repository exists; otherwise pacman would try
  # to fetch a missing database on every sync (HTTP 404).
  if angelos_release_available "$server"; then
    run install -Dm644 /dev/stdin "$repo_conf" <<EOF ||
# AngelOS! repository – published release verified by angelos-install.
SigLevel = Required DatabaseRequired
Server = $server
EOF
    die_step "Could not write $repo_conf (exit $?)."
    tmp=$(mktemp) || die_step "Could not create a temporary file for pacman.conf."
    awk -v section="[angelos]" \
      -v include="Include = /etc/pacman.d/angelos-repo.conf" \
      '!done && /^\[core\]/ {
         print section
         print include
         print ""
         done = 1
       }
       { print }' "$pacman_conf" > "$tmp" ||
      { rm -f "$tmp"; die_step "Could not render $pacman_conf (exit $?)."; }
    if ! grep -Eq '^[[:space:]]*\[angelos\]' "$tmp"; then
      rm -f "$tmp"
      die_step "$pacman_conf has no [core] section; [angelos] was not added."
    fi
    run install -m 644 "$tmp" "$pacman_conf" ||
      { rm -f "$tmp"; die_step "Could not write $pacman_conf (exit $?)."; }
    rm -f "$tmp"
    say "  Published repository found: $server – [angelos] configured."
    log "Published repository found: $server"
  else
    run rm -f "$repo_conf" || die_step "Could not remove $repo_conf (exit $?)."
    if grep -Eq '^[[:space:]]*\[angelos\]' "$pacman_conf"; then
      tmp=$(mktemp) || die_step "Could not create a temporary file for pacman.conf."
      awk '/^[[:space:]]*\[angelos\][[:space:]]*$/ { skip = 1; next }
           /^[[:space:]]*\[/ { skip = 0 }
           !skip { print }' "$pacman_conf" > "$tmp" ||
        { rm -f "$tmp"; die_step "Could not render $pacman_conf (exit $?)."; }
      run install -m 644 "$tmp" "$pacman_conf" ||
        { rm -f "$tmp"; die_step "Could not write $pacman_conf (exit $?)."; }
      rm -f "$tmp"
    fi
    say "  No published AngelOS! release at $server."
    say "  [angelos] is not configured; pacman uses the Arch repositories."
    log "No published AngelOS! release at $server; [angelos] omitted"
  fi
}

configure_system() {
  step "Configuring time zone, locale, keyring and initramfs"
  local key_file=/usr/share/angelos/keys/angelos-repo.asc key_fpr=""
  if (( DRY_RUN )); then
    if (( ENCRYPT == 1 )); then
      local hooks="encrypt"
      (( LUKS_USE_LVM )) && hooks="encrypt lvm2"
      say "  + /etc/crypttab: $LUKS_NAME UUID=<luks-uuid> none luks"
      say "  + $TARGET/etc/mkinitcpio.conf: add $hooks before filesystems"
    fi
    say "  + ln -sf /usr/share/zoneinfo/$TIMEZONE $TARGET/etc/localtime"
    say "  + arch-chroot $TARGET locale-gen"
    say "  + arch-chroot $TARGET pacman-key --init/--populate archlinux"
    if [[ -r $key_file ]]; then
      say "  + arch-chroot $TARGET pacman-key --add/--lsign-key"
    fi
    say "  + arch-chroot $TARGET systemd-machine-id-setup"
    say "  + arch-chroot $TARGET mkinitcpio -P"
    return 0
  fi
  configure_angelos_repository
  if (( ENCRYPT == 1 )); then
    write_crypttab
    update_mkinitcpio_crypto "$TARGET/etc/mkinitcpio.conf"
  fi
  run ln -sf "/usr/share/zoneinfo/$TIMEZONE" "$TARGET/etc/localtime" ||
    die_step "Could not set the time zone (exit $?)."
  run arch-chroot "$TARGET" hwclock --systohc ||
    warn "hwclock --systohc failed; the hardware clock was not updated."
  if [[ -f $TARGET/etc/locale.gen ]]; then
    run sed -i -E "s/^#[[:space:]]*(${LOCALE}[[:space:]])/\1/" "$TARGET/etc/locale.gen" ||
      die_step "Could not enable the locale in $TARGET/etc/locale.gen (exit $?)."
  fi
  run arch-chroot "$TARGET" locale-gen ||
    die_step "locale-gen failed (exit $?)."
  run arch-chroot "$TARGET" pacman-key --init ||
    die_step "pacman-key --init failed (exit $?)."
  # Trust the Arch Linux signing keys so pacman verifies packages from
  # [core], [extra] and [multilib]. Requires archlinux-keyring in the target.
  run arch-chroot "$TARGET" pacman-key --populate archlinux ||
    die_step "pacman-key --populate archlinux failed (exit $?)."
  if [[ -r $key_file ]]; then
    if command -v gpg >/dev/null 2>&1; then
      key_fpr=$(gpg --with-colons --import-options show-only --import "$key_file" 2>/dev/null |
        awk -F: '/^fpr:/ { print $10; exit }' || true)
    fi
    run arch-chroot "$TARGET" pacman-key --add "$key_file" ||
      die_step "pacman-key --add failed (exit $?)."
    if [[ -n $key_fpr ]]; then
      run arch-chroot "$TARGET" pacman-key --lsign-key "$key_fpr" ||
        die_step "pacman-key --lsign-key failed (exit $?)."
    else
      warn "Could not read the repository key fingerprint; key not locally signed."
    fi
  else
    warn "AngelOS! repository key missing; key was not added to the pacman keyring."
  fi
  run arch-chroot "$TARGET" systemd-machine-id-setup ||
    die_step "systemd-machine-id-setup failed (exit $?)."
  run arch-chroot "$TARGET" mkinitcpio -P ||
    die_step "mkinitcpio -P failed (exit $?)."
}

create_user() {
  step "Creating user $USERNAME"
  run arch-chroot "$TARGET" useradd --create-home --groups wheel \
    --shell /usr/bin/zsh "$USERNAME" || die_step "useradd failed for $USERNAME (exit $?)."
  if (( ! DRY_RUN )); then
    local group
    for group in networkmanager bluetooth lp lpadmin; do
      if arch-chroot "$TARGET" getent group "$group" >/dev/null 2>&1; then
        run arch-chroot "$TARGET" usermod -aG "$group" "$USERNAME" ||
          die_step "Could not add $USERNAME to group $group (exit $?)."
      fi
    done
    printf '%s\n' "$USER_PASS" |
      arch-chroot "$TARGET" /usr/local/bin/angel-passwd --user "$USERNAME" --password-stdin ||
      die_step "Could not set the password for $USERNAME (exit $?)."
    printf '%s\n' "$ROOT_PASS" |
      arch-chroot "$TARGET" /usr/local/bin/angel-passwd --user root --password-stdin ||
      die_step "Could not set the root password (exit $?)."
    if [[ -x $TARGET/usr/local/bin/angel-firefox-theme ]]; then
      run arch-chroot "$TARGET" /usr/local/bin/angel-firefox-theme on --user "$USERNAME" ||
        warn "angel-firefox-theme on failed; apply it later with 'angel firefox glass on'."
    fi
  fi
  unset USER_PASS ROOT_PASS
}

create_layout() {
  step "Creating the AngelOS directory layout"
  local dir uid gid
  local -a layout=(
    /boot/recovery
    /system/bin /system/lib /system/drivers /system/firmware /system/share
    /config/init /config/syscalls /config/network /config/services /config/trust
    /apps /libx/linux /local/bin /local/lib /local/share
    /srv/media /srv/web /share /Wings/Orbital /Wings/Mai
    /data/services /data/packages /data/containers /data/updates
    /logs /cache /run /tmp /volumes
  )
  if (( DRY_RUN )); then
    say "  + directory layout under $TARGET (${#layout[@]} system paths + home layout)"
    return 0
  fi
  for dir in "${layout[@]}"; do
    mkdir -p "$TARGET$dir" || die_step "Could not create $TARGET$dir (exit $?)."
  done
  # Runtime and temporary directories need mode 1777 in the target system.
  chmod 1777 "$TARGET/run" "$TARGET/tmp" ||
    die_step "Could not set the mode of $TARGET/run and $TARGET/tmp (exit $?)."
  mkdir -p "$TARGET/home/$USERNAME"/{Desktop,Documents,Downloads,Music,Pictures,Videos,.config,.data,.cache} ||
    die_step "Could not create the home directories for $USERNAME (exit $?)."
  uid=$(arch-chroot "$TARGET" id -u "$USERNAME") ||
    die_step "Could not read the uid of $USERNAME (exit $?)."
  gid=$(arch-chroot "$TARGET" id -g "$USERNAME") ||
    die_step "Could not read the gid of $USERNAME (exit $?)."
  [[ -n $uid && -n $gid ]] || die_step "Empty uid/gid for user $USERNAME."
  chown "$uid:$gid" "$TARGET/home/$USERNAME" ||
    die_step "Could not set the owner of /home/$USERNAME (exit $?)."
  chown "$uid:$gid" "$TARGET/home/$USERNAME"/{Desktop,Documents,Downloads,Music,Pictures,Videos,.config,.data,.cache} ||
    die_step "Could not set the owner of the home directories (exit $?)."
  chown "$uid:$gid" "$TARGET/home/$USERNAME/.config/angelos" \
    "$TARGET/home/$USERNAME/.config/kitty" "$TARGET/home/$USERNAME/.config/hypr" \
    "$TARGET/home/$USERNAME/.config/yazi" 2>/dev/null || true
}

setup_vencord() {
  extra_selected vencord || return 0
  step "Preparing Vencord"
  if (( DRY_RUN )); then
    say "  + Vencord helper for the first Discord start: angel vencord"
    return 0
  fi
  if [[ ! -x $TARGET/usr/local/bin/angel-vencord ]]; then
    warn "angel-vencord missing in the target system; Vencord must be installed manually."
    return 0
  fi
  say "  Discord is installed. Vencord needs the first Discord start,"
  say "  so that Discord creates its app files."
  say "  Then run in a terminal: angel vencord"
  say "  The official Vencord installer will be downloaded (internet + sudo)."
}

enable_services() {
  step "Enabling services"
  local unit
  for unit in NetworkManager.service bluetooth.service \
    cups.service cups.socket avahi-daemon.service \
    angelbootd.service angelos-boot-video.service angelos-bootmode.service \
    angelos-phase-hardware.service angelos-phase-filesystem.service \
    angelos-phase-services.service angelos-update-check.timer fstrim.timer; do
    run arch-chroot "$TARGET" systemctl enable "$unit" ||
      die_step "systemctl enable $unit failed (exit $?)."
  done
  run arch-chroot "$TARGET" systemctl --global enable \
    pipewire.service pipewire-pulse.service wireplumber.service ||
    die_step "systemctl --global enable pipewire/wireplumber failed (exit $?)."
}

finish() {
  step "Finishing installation"
  if (( DRY_RUN )); then
    run umount -R "$TARGET"
    if [[ $ENCRYPT == 1 ]]; then
      run cryptsetup close "$LUKS_NAME"
    fi
    say ""
    say "${C_WARN}Dry run finished – nothing was changed.${C_RESET}"
    return 0
  fi
  sync
  if (( ESP_MOUNTED )); then
    umount "$TARGET/boot" || die_step "Could not unmount $TARGET/boot (exit $?)."
    ESP_MOUNTED=0
  fi
  if ! umount -R "$TARGET"; then
    # Daemons started by arch-chroot inside the target (for example
    # gpg-agent/dirmngr from pacman-key) can keep files open and make the
    # mount busy. Stop processes holding files on the target, sync, and retry.
    if command -v fuser >/dev/null 2>&1; then
      fuser -km "$TARGET" >/dev/null 2>&1 || true
    fi
    sync
    sleep 1
    umount -R "$TARGET" || die_step "Could not unmount $TARGET (exit $?)."
  fi
  TARGET_MOUNTED=0
  CLEANUP_DONE=1
  if (( ENCRYPT == 1 )); then
    cryptsetup close "$LUKS_NAME" || warn "Could not close $LUKS_NAME."
    LUKS_OPENED=0
  fi
  say ""
  say "${C_OK}AngelOS! is installed.${C_RESET}"
  say "  User:      $USERNAME"
  say "  Hostname:  $HOSTNAME"
  say "  Extras:    $(extras_summary)"
  if extra_selected vencord; then
    say "  Vencord:   after the first Discord start run `angel vencord`"
  fi
  say "  Kernel:    AngelOS! Kernel 1.0 (Fable)"
  say "  Autologin: disabled (log in manually as $USERNAME on tty1)"
  say "  Log:       $LOG"
  say ""
  say "  After reboot: log in as $USERNAME on tty1 – the terminal session starts automatically."
  say ""
}

check_prerequisites() {
  local missing=() cmd design req
  for cmd in pacman sgdisk partprobe mkfs.fat mkfs.ext4 mkfs.btrfs pacstrap arch-chroot \
    genfstab blkid lsblk wipefs bootctl mkinitcpio; do
    command -v "$cmd" >/dev/null 2>&1 || missing+=("$cmd")
  done
  (( ENCRYPT == 0 )) || command -v cryptsetup >/dev/null 2>&1 || missing+=("cryptsetup")
  ((${#missing[@]} == 0)) || die_env "Missing tools: ${missing[*]}"
  [[ -d /sys/firmware/efi ]] || die_env "No UEFI system detected – AngelOS! installs only in UEFI mode."
  [[ -r $PACKAGE_LIST ]] || die_env "Package list missing: $PACKAGE_LIST"
  [[ -r $MKINITCPIO_TEMPLATE ]] || die_env "mkinitcpio template missing: $MKINITCPIO_TEMPLATE"
  [[ -r $PACMAN_TEMPLATE ]] || die_env "pacman template missing: $PACMAN_TEMPLATE"
  [[ -r $MIRRORLIST_TEMPLATE ]] || die_env "Arch mirror list template missing: $MIRRORLIST_TEMPLATE"
  [[ -r $PACMAN_LIVE ]] || die_env "Live pacman configuration missing: $PACMAN_LIVE"
  [[ -r /usr/share/angelos/repo/angelos-local.db.tar.zst ]] ||
    die_env "Offline repository missing in the live system – ISO incomplete."
  [[ -r /boot/vmlinuz-linux-angel || -r /boot/x86_64/vmlinuz-linux-angel ||
     -r /run/archiso/bootmnt/arch/boot/x86_64/vmlinuz-linux-angel ||
     -r /arch/boot/x86_64/vmlinuz-linux-angel ]] ||
    die_env "AngelOS! kernel missing in the live system – ISO incomplete."
  [[ -r /etc/mkinitcpio.d/linux-angel.preset ]] ||
    die_env "mkinitcpio preset for linux-angel missing in the live system."
  [[ -x /usr/local/bin/angel-passwd ]] || die_env "angel-passwd missing."
  for design in "${DESIGN_PATHS[@]}"; do
    [[ -r $design ]] || die_env "Design file missing in the live system: $design"
  done
  for req in \
    /etc/angelos/boot.conf \
    /etc/angelos/boot-video.conf \
    /etc/angelos/session-user \
    /etc/skel/.config/yazi/yazi.toml \
    /etc/skel/.config/yazi/keymap.toml \
    /etc/skel/.config/yazi/theme.toml \
    /etc/sudoers.d/angel \
    /usr/local/bin/angelos-install \
    /usr/local/bin/angel-files \
    /usr/share/angelos/tools/angelos-install-core \
    /usr/share/angelos/tools/angel-core-lib.sh \
    /usr/share/angelos/keys/angelos-repo.asc \
    /etc/systemd/system/angelos-update-check.timer \
    /etc/systemd/system/angelos-update-check.service \
    /etc/systemd/system/angelos-boot-video.service; do
    [[ -r $req ]] || die_env "Required live file missing: $req (ISO incomplete)."
  done
  [[ $FILESYSTEM == ext4 || $FILESYSTEM == btrfs ]] ||
    die_env "Filesystem must be ext4 or btrfs."
  [[ $BOOTLOADER == systemd-boot ]] ||
    die_env "Unsupported bootloader '$BOOTLOADER' (only systemd-boot is supported)."
  [[ $HOSTNAME =~ ^[a-zA-Z0-9][a-zA-Z0-9.-]{0,62}$ ]] || die_env "Invalid hostname."
  [[ $USERNAME =~ ^[a-z_][a-z0-9_-]{0,31}$ ]] || die_env "Invalid user name."
  [[ -e /usr/share/zoneinfo/$TIMEZONE ]] || die_env "Unknown time zone: $TIMEZONE"
  [[ " ${LOCALE} " =~ [[:space:]][A-Za-z_]+\.UTF-8[[:space:]] ]] ||
    die_env "Locale must end with .UTF-8."
  # The installation is offline by design (local repository on the ISO).
  # Report the network state but do not require a connection.
  if command -v ip >/dev/null 2>&1 && ip route show default 2>/dev/null | grep -q '^default'; then
    say "  Network:    default route present (not needed for the offline install)"
  else
    say "  Network:    offline (installation uses the repository on the ISO)"
  fi
}
