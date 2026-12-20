#!/usr/bin/env bash
# shellcheck disable=SC2034
#
# archiso profile for AngelOS! 1.0 (Auriel)
# Builds a UEFI-bootable, offline-installable live system with
# AngelOS! Kernel 1.0 (Fable) and a terminal-only desktop (Hyprland + kitty + Zsh).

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
  ["/usr/local/bin/angel"]="0:0:755"
  ["/usr/local/bin/angellog"]="0:0:755"
  ["/usr/local/bin/angelboot"]="0:0:755"
  ["/usr/local/bin/angelbootd"]="0:0:755"
  ["/usr/local/bin/angelbg"]="0:0:755"
  ["/usr/local/bin/angel-session"]="0:0:755"
  ["/usr/local/bin/angel-boot-video"]="0:0:755"
  ["/usr/share/angelos/boot/angelos-orbital-loop.mp4"]="0:0:644"
  ["/usr/local/bin/mai"]="0:0:755"
  ["/Wings/Mai/mai"]="0:0:755"
  ["/Wings/Mai/assets/mai.png"]="0:0:644"
  ["/Wings/Mai/assets/mai-extra.png"]="0:0:644"
  ["/Wings/Mai/assets/mai.mono"]="0:0:644"
  ["/usr/local/bin/angel-user-setup"]="0:0:755"
  ["/usr/local/bin/angelos-install"]="0:0:755"
  ["/usr/local/bin/angelos-extra-packages"]="0:0:755"
  ["/usr/local/bin/angel-vencord"]="0:0:755"
  ["/usr/local/bin/angel-firefox-theme"]="0:0:755"
  ["/usr/local/bin/angel-passwd"]="0:0:755"
  ["/usr/local/bin/angelVD"]="0:0:755"
  ["/usr/local/bin/angelvd"]="0:0:755"
  ["/usr/local/bin/angel-vlc"]="0:0:755"
  ["/usr/local/bin/angel-media"]="0:0:755"
  ["/usr/local/bin/angel-bt"]="0:0:755"
  ["/usr/local/bin/angel-net"]="0:0:755"
  ["/usr/local/bin/angel-audio"]="0:0:755"
  ["/usr/local/bin/angel-settings"]="0:0:755"
  ["/usr/local/bin/angelos-settings"]="0:0:755"
  ["/usr/local/bin/angel-center"]="0:0:755"
  ["/usr/local/bin/angel-shot"]="0:0:755"
  ["/usr/local/bin/angel-record"]="0:0:755"
  ["/usr/local/bin/angel-clip"]="0:0:755"
  ["/usr/local/bin/angel-ls"]="0:0:755"
  ["/usr/local/bin/angel-tree"]="0:0:755"
  ["/usr/local/bin/angel-wingline"]="0:0:755"
  ["/usr/local/bin/angel-bar"]="0:0:755"
  ["/usr/local/bin/angel-launcher"]="0:0:755"
  ["/usr/local/bin/angel-monitors"]="0:0:755"
  ["/usr/local/bin/angel-keys"]="0:0:755"
  ["/usr/local/bin/angel-files"]="0:0:755"
  ["/usr/share/angelos/tools/angel-core-lib.sh"]="0:0:755"
  ["/etc/sudoers.d/angel"]="0:0:440"
)
