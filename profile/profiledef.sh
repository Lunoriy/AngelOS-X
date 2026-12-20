#!/usr/bin/env bash
# shellcheck disable=SC2034
#
# archiso profile for AngelOS! 1.0 (Auriel)
# Builds a UEFI-bootable, offline-installable live system with
# AngelOS! Kernel 1.0 (Fable) and a terminal-only desktop (Hyprland + kitty + Zsh).
#
# The AngelOS! suite (bar, launcher, shell, installer, players, configs) is
# installed as the package angelos-suite from the offline repository. Only
# live-only files and build artifacts stay in airootfs:
#   /etc/sudoers.d/angel            live user `angel` without password
#   getty autologin drop-in         live autologin on tty1
#   /usr/local/bin/angelbootd       compiled by `make angelbootd` (build.sh)
#   /usr/share/angelos/keys/        copied from keys/ (build.sh)
#   /usr/share/angelos/repo/        offline repository (build.sh)
#   /usr/share/angelos/splash/      rendered from branding/ (make assets)

iso_name="angelos"
iso_label="ANGELOS_$(date --date="@${SOURCE_DATE_EPOCH:-$(date +%s)}" +%Y%m)"
iso_publisher="AngelOS! Project <https://angelos.invalid>"
iso_application="AngelOS! 1.0 (Auriel) – Live system"
iso_version="$(date --date="@${SOURCE_DATE_EPOCH:-$(date +%s)}" +%Y.%m.%d)"
install_dir="arch"
buildmodes=('iso')
bootmodes=('uefi.systemd-boot')
arch="x86_64"
pacman_conf="pacman.conf"
airootfs_image_type="squashfs"
airootfs_image_tool_options=('-comp' 'zstd' '-Xcompression-level' '15' '-b' '1M' '-noappend')
kernel_params_x86_64="loglevel=6"

file_permissions=(
  ["/etc/shadow"]="0:0:400"
  ["/etc/gshadow"]="0:0:400"
  ["/root"]="0:0:750"
  ["/etc/sudoers.d/angel"]="0:0:440"
  # Build artifact from `make angelbootd`; not part of angelos-suite (arch=any).
  ["/usr/local/bin/angelbootd"]="0:0:755"
)
