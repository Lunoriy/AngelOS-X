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

prepare_crypto() {
  [[ $ENCRYPT == 1 ]] || { ROOT_DEV=$ROOT_PART; return 0; }
  step "Encrypting ${ROOT_PART} with LUKS2"
  if (( DRY_RUN )); then
    say "  + cryptsetup luksFormat --type luks2 $ROOT_PART"
    say "  + cryptsetup open $ROOT_PART $LUKS_NAME"
    ROOT_DEV="/dev/mapper/$LUKS_NAME"
    LUKS_UUID="<luks-uuid>"
    return 0
  fi
  local first second
  while :; do
    read -rsp "LUKS passphrase: " first >&2 || die_usage "Cancelled."
    printf '\n' >&2
    read -rsp "Repeat: " second >&2 || die_usage "Cancelled."
    printf '\n' >&2
    [[ $first == "$second" ]] || { warn "Passphrases do not match."; continue; }
    ((${#first} >= 8)) || { warn "At least 8 characters."; continue; }
    break
  done
  printf '%s' "$first" | cryptsetup luksFormat --batch-mode --type luks2 \
    --key-file - "$ROOT_PART" ||
    die_step "cryptsetup luksFormat failed on $ROOT_PART (exit $?)."
  printf '%s' "$first" | cryptsetup open --key-file - "$ROOT_PART" "$LUKS_NAME" ||
    die_step "cryptsetup open failed on $ROOT_PART (exit $?)."
  LUKS_OPENED=1
  ROOT_DEV="/dev/mapper/$LUKS_NAME"
  LUKS_UUID=$(blkid -s UUID -o value "$ROOT_PART" 2>/dev/null || true)
  [[ -n $LUKS_UUID ]] || die_step "Could not read the LUKS UUID of $ROOT_PART."
  unset first second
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
    printf 'rd.luks.name=%s=%s root=/dev/mapper/%s' "$LUKS_UUID" "$LUKS_NAME" "$LUKS_NAME"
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
  if (( ESP_MOUNTED )); then
    umount "$TARGET/boot" || die_step "Could not unmount $TARGET/boot (exit $?)."
    ESP_MOUNTED=0
  fi
  umount -R "$TARGET" || die_step "Could not unmount $TARGET (exit $?)."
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
  [[ -r $PACMAN_LIVE ]] || die_env "Live pacman configuration missing: $PACMAN_LIVE"
  [[ -r /usr/share/angelos/repo/angelos-local.db.tar.zst ]] ||
    die_env "Offline repository missing in the live system – ISO incomplete."
  [[ -r /boot/vmlinuz-linux-angel || -r /boot/x86_64/vmlinuz-linux-angel ]] ||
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
