#!/usr/bin/env bash
# shellcheck shell=bash
# ============================================================================
#  tools/check.sh – Syntax- und Konsistenzprüfungen für AngelOS!
#  Prüft nur, was ohne Arch-Build-Umgebung prüfbar ist. Fehlende optionale
#  Werkzeuge werden als SKIP gemeldet, nicht als Erfolg.
# ============================================================================
set -uo pipefail

ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
cd "$ROOT" || exit 1

if [[ -t 1 ]]; then
  C_OK=$'\e[32m' C_FAIL=$'\e[31m' C_SKIP=$'\e[33m' C_DIM=$'\e[2m' C_RST=$'\e[0m'
else
  C_OK="" C_FAIL="" C_SKIP="" C_DIM="" C_RST=""
fi

FAILED=0
PASSED=0

pass() { printf '  %s✓%s %s\n' "$C_OK" "$C_RST" "$1"; PASSED=$((PASSED + 1)); }
fail() { printf '  %s✗%s %s\n' "$C_FAIL" "$C_RST" "$1"; FAILED=$((FAILED + 1)); }
skip() { printf '  %s–%s %s %s(%s)%s\n' "$C_SKIP" "$C_RST" "$1" "$C_DIM" "${2:-Werkzeug fehlt}" "$C_RST"; }

section() { printf '\n%s%s%s\n' "$C_DIM" "$1" "$C_RST"; }

# ---------------------------------------------------------------------------
section "Bash-Syntax"
bash_files=()
while IFS= read -r file; do
  bash_files+=("$file")
done < <(find build.sh tools kernel profile keyring -type f \
  \( -name '*.sh' -o -name 'PKGBUILD' -o -name '*.install' \) 2>/dev/null |
  sort)

# Skripte ohne .sh-Endung, aber mit Bash-Shebang
while IFS= read -r file; do
  head -n 1 "$file" 2>/dev/null | grep -q '^#!/usr/bin/env bash' && bash_files+=("$file")
done < <(find profile/airootfs/usr/local/bin -type f 2>/dev/null)

for file in "${bash_files[@]}"; do
  if bash -n "$file" 2>/dev/null; then
    pass "bash -n $file"
  else
    fail "bash -n $file"
    bash -n "$file" 2>&1 | sed 's/^/      /'
  fi
done

# ---------------------------------------------------------------------------
section "ShellCheck"
# PKGBUILD und .install werden von makepkg gesourct, nicht direkt ausgeführt;
# dafür genügt die bash -n-Prüfung oben.
sc_files=()
for file in "${bash_files[@]}"; do
  case $file in
    */PKGBUILD | *.install) continue ;;
  esac
  sc_files+=("$file")
done

if command -v shellcheck >/dev/null 2>&1; then
  for file in "${sc_files[@]}"; do
    if shellcheck -x -S warning -e SC1091 "$file" >/dev/null 2>&1; then
      pass "shellcheck $file"
    else
      fail "shellcheck $file"
      shellcheck -x -S warning -e SC1091 "$file" 2>&1 | sed -n '1,12p' | sed 's/^/      /'
    fi
  done
else
  skip "ShellCheck" "shellcheck nicht installiert"
fi

# ---------------------------------------------------------------------------
section "Zsh-Syntax"
if command -v zsh >/dev/null 2>&1; then
  while IFS= read -r file; do
    if zsh -n "$file" 2>/dev/null; then
      pass "zsh -n ${file#"$ROOT"/}"
    else
      fail "zsh -n ${file#"$ROOT"/}"
      zsh -n "$file" 2>&1 | sed 's/^/      /'
    fi
  done < <(find profile/airootfs/etc/zsh profile/airootfs/usr/share/angelos/shell -type f | sort)
else
  skip "Zsh-Syntaxprüfung" "zsh nicht installiert"
fi

# ---------------------------------------------------------------------------
section "Lua-Syntax (Hyprland)"
if command -v luac >/dev/null 2>&1; then
  while IFS= read -r file; do
    if luac -p "$file" 2>/dev/null; then
      pass "luac -p ${file#"$ROOT"/}"
    else
      fail "luac -p ${file#"$ROOT"/}"
      luac -p "$file" 2>&1 | sed 's/^/      /'
    fi
  done < <(find profile/airootfs -name '*.lua' -type f | sort)
else
  skip "Lua-Syntaxprüfung" "luac nicht installiert"
fi

# ---------------------------------------------------------------------------
section "Python"
if command -v python3 >/dev/null 2>&1; then
  for file in tools/make-branding.py tools/make-media.py tools/splash-import.py \
    profile/airootfs/usr/local/bin/angellog \
    profile/airootfs/usr/local/bin/angel-ls \
    profile/airootfs/usr/local/bin/angel-tree \
    profile/airootfs/usr/local/bin/angel-wingline \
    profile/airootfs/usr/share/angelos/shell/angel_colors.py \
    profile/airootfs/usr/share/angelos/shell/wingline.py \
    profile/airootfs/usr/share/angelos/shell/wingline_base.py \
    profile/airootfs/usr/share/angelos/shell/wingline_model.py \
    profile/airootfs/usr/share/angelos/shell/wingline_view.py \
    profile/airootfs/usr/share/angelos/shell/wingline_track.py \
    profile/airootfs/usr/share/angelos/shell/wingline_bar.py \
    profile/airootfs/usr/share/angelos/shell/wingline_io.py \
    profile/airootfs/usr/share/angelos/shell/wingline_writer.py \
    profile/airootfs/usr/share/angelos/shell/wingline_cli.py; do
    if python3 -m py_compile "$file" 2>/dev/null; then
      pass "py_compile ${file#"$ROOT"/}"
    else
      fail "py_compile ${file#"$ROOT"/}"
      python3 -m py_compile "$file" 2>&1 | sed 's/^/      /'
    fi
  done
  find . -name '__pycache__' -type d -prune -exec rm -rf {} + 2>/dev/null || true
else
  skip "Python" "python3 fehlt"
fi

# ---------------------------------------------------------------------------
section "Terminal-Apps (TUI)"
tui_dir="profile/airootfs/usr/share/angelos/tui"
if command -v python3 >/dev/null 2>&1; then
  for file in "$tui_dir"/*.py \
    profile/airootfs/usr/local/bin/angelVD \
    profile/airootfs/usr/local/bin/angel-media \
    profile/airootfs/usr/local/bin/angel-bt \
    profile/airootfs/usr/local/bin/angel-net \
    profile/airootfs/usr/local/bin/angel-audio \
    profile/airootfs/usr/local/bin/angel-settings \
    profile/airootfs/usr/local/bin/angel-center \
    profile/airootfs/usr/local/bin/angelos-extra-packages; do
    if [[ -r $file ]] && python3 -m py_compile "$file" 2>/dev/null; then
      pass "py_compile ${file#"$ROOT"/}"
    else
      fail "py_compile ${file#"$ROOT"/}"
    fi
  done
  for app in media bt net audio settings; do
    if ANGELOS_TUI_DIR="$ROOT/$tui_dir" python3 \
      "profile/airootfs/usr/local/bin/angel-$app" --selftest >/tmp/angel-tui-$app.log 2>&1; then
      pass "angel-$app --selftest"
    else
      fail "angel-$app --selftest"
      sed -n '1,8p' /tmp/angel-tui-$app.log | sed 's/^/      /'
    fi
    rm -f "/tmp/angel-tui-$app.log"
  done
  if ANGELOS_TUI_DIR="$ROOT/$tui_dir" python3 \
    profile/airootfs/usr/local/bin/angelVD --selftest >/tmp/angel-tui-angelvd.log 2>&1; then
    pass "angelVD --selftest"
  else
    fail "angelVD --selftest"
    sed -n '1,8p' /tmp/angel-tui-angelvd.log | sed 's/^/      /'
  fi
  rm -f /tmp/angel-tui-angelvd.log
  if ANGELOS_TUI_DIR="$ROOT/$tui_dir" python3 \
    profile/airootfs/usr/local/bin/angelos-extra-packages --selftest >/tmp/angel-extras.log 2>&1; then
    pass "angelos-extra-packages --selftest"
  else
    fail "angelos-extra-packages --selftest"
    sed -n '1,8p' /tmp/angel-extras.log | sed 's/^/      /'
  fi
  rm -f /tmp/angel-extras.log
  if [[ -r profile/airootfs/usr/share/angelos/install/extra-packages.tsv ]] &&
    [[ -x profile/airootfs/usr/local/bin/angelos-extra-packages ]] &&
    grep -q '^yazi[[:space:]]' profile/airootfs/usr/share/angelos/install/extra-packages.tsv; then
    pass "Zusatzpaket-Katalog vorhanden"
  else
    fail "Zusatzpaket-Katalog fehlt"
  fi
  find . -name '__pycache__' -type d -prune -exec rm -rf {} + 2>/dev/null || true
else
  skip "TUI-Prüfung" "python3 fehlt"
fi

# ---------------------------------------------------------------------------
section "C (angelbootd)"
drm_cflags=""
if [[ -n ${LIBDRM_CFLAGS:-} ]]; then
  drm_cflags=$LIBDRM_CFLAGS
elif command -v pkg-config >/dev/null 2>&1 && pkg-config --exists libdrm 2>/dev/null; then
  drm_cflags=$(pkg-config --cflags libdrm)
fi

if command -v gcc >/dev/null 2>&1 && [[ -n $drm_cflags ]]; then
  # shellcheck disable=SC2086
  if gcc -std=c11 -Wall -Wextra -Wno-unused-parameter -fsyntax-only \
    $drm_cflags src/angelbootd/angelbootd.c 2>/tmp/angelbootd-cc.log; then
    pass "gcc -fsyntax-only src/angelbootd/angelbootd.c"
  else
    fail "gcc -fsyntax-only src/angelbootd/angelbootd.c"
    sed 's/^/      /' /tmp/angelbootd-cc.log
  fi
  rm -f /tmp/angelbootd-cc.log
else
  skip "C-Syntaxprüfung" "gcc oder libdrm-Header fehlen"
fi

# ---------------------------------------------------------------------------
section "Konsistenz"

if grep -q '^linux-angel$' profile/packages.x86_64 &&
  grep -q '^linux-angel$' profile/airootfs/usr/share/angelos/install/packages &&
  ! grep -q '^linux$' profile/packages.x86_64 &&
  ! grep -q '^linux$' profile/airootfs/usr/share/angelos/install/packages; then
  pass "AngelOS! Kernel in Live- und Zielsystem"
else
  fail "linux-angel fehlt oder das Arch-Paket linux ist noch eingetragen"
fi

if [[ $(sed -n 's/^ANGELOS_KERNEL="\(.*\)"$/\1/p' VERSION) == fable ]] &&
  grep -q '^ANGELOS_KERNEL="fable"$' profile/airootfs/etc/angelos/release &&
  grep -q '^ANGELOS_KERNEL_CODENAME="Fable"$' VERSION &&
  grep -q '^ANGELOS_KERNEL_LOCALVERSION="-fable1"$' VERSION; then
  pass "Release-Identität verwendet AngelOS! Kernel 1.0 (Fable)"
else
  fail "Release-Identität verweist nicht auf AngelOS! Kernel 1.0 (Fable)"
fi

if grep -q '^pkgbase=linux-angel$' kernel/PKGBUILD &&
  grep -q 'provides=("linux=${pkgver}")' kernel/PKGBUILD &&
  grep -q "conflicts=('linux')" kernel/PKGBUILD &&
  grep -q 'angelos.fragment' kernel/PKGBUILD &&
  grep -q 'modules/angelos_ident' kernel/PKGBUILD; then
  pass "Kernel-Paket linux-angel ersetzt linux und baut Identitätsmodul"
else
  fail "Kernel-Paket linux-angel unvollständig"
fi

if grep -q 'CONFIG_LOCALVERSION="-fable1"' kernel/angelos.fragment &&
  grep -q 'AngelOS! Kernel 1.0 (Fable)' kernel/angelos.fragment &&
  grep -q 'CONFIG_PREEMPT_DYNAMIC=y' kernel/angelos.fragment &&
  grep -q 'CONFIG_DM_CRYPT=m' kernel/angelos.fragment &&
  grep -q 'CONFIG_DRM=y' kernel/angelos.fragment; then
  pass "AngelOS! Kernel-Fragment: Fable, Latenz, LUKS2 und DRM"
else
  fail "AngelOS! Kernel-Fragment unvollständig"
fi

for entry in profile/efiboot/loader/entries/*.conf; do
  if grep -q 'archisobasedir=%INSTALL_DIR%' "$entry" &&
    grep -q 'archisosearchuuid=%ARCHISO_UUID%' "$entry" &&
    grep -q 'vmlinuz-linux-angel' "$entry" &&
    grep -q 'initramfs-linux-angel.img' "$entry" &&
    ! grep -qE 'vmlinuz-linux([[:space:]]|$)' "$entry"; then
    pass "Boot-Entry ${entry##*/}"
  else
    fail "Boot-Entry ${entry##*/} unvollständig"
  fi
done

installer_entry=profile/efiboot/loader/entries/00-angelos-installer.conf
if grep -q 'angelos.boot=installer' "$installer_entry" 2>/dev/null &&
  grep -q 'default[[:space:]]*00-angelos-installer.conf' profile/efiboot/loader/loader.conf &&
  grep -q 'installer' profile/airootfs/usr/local/bin/angelboot &&
  grep -q 'MODE == installer' profile/airootfs/usr/local/bin/angel-session; then
  pass "Installer ist Standard-Booteintrag und startet auf tty1"
else
  fail "Installer-Booteintrag oder tty1-Start fehlt"
fi

if grep -q '^iso: assets media angelbootd iso-repo$' Makefile &&
  grep -q '^iso-repo: kernel$' Makefile &&
  grep -q 'make-iso-repo.sh' Makefile; then
  pass "make iso baut Kernel und vollständiges Offline-Repository"
else
  fail "make iso baut Kernel oder Offline-Repository nicht"
fi

if [[ -x tools/make-iso-repo.sh ]] &&
  grep -q 'pacman -S --downloadonly' tools/make-iso-repo.sh &&
  grep -q 'extra-packages.tsv' tools/make-iso-repo.sh &&
  grep -q 'linux-angel' tools/make-iso-repo.sh &&
  grep -q 'angelos-custom' tools/make-iso-repo.sh &&
  grep -q 'repo-add' tools/make-iso-repo.sh; then
  pass "Offline-Repository lädt Kernel, Pakete und erzeugt pacman-Datenbank"
else
  fail "Offline-Repository-Skript unvollständig"
fi

if grep -q 'DESIGN_PATHS' profile/airootfs/usr/local/bin/angelos-install &&
  grep -q 'verify_design' profile/airootfs/usr/local/bin/angelos-install &&
  grep -q 'refresh_package_databases' profile/airootfs/usr/local/bin/angelos-install &&
  grep -q 'pacman -Sy' profile/airootfs/usr/local/bin/angelos-install; then
  pass "Installer prüft Design und aktualisiert Paketdatenbanken"
else
  fail "Design-/Paketdatenbank-Prüfung im Installer fehlt"
fi

for package in sof-firmware alsa-ucm-conf xdg-desktop-portal fontconfig; do
  if grep -q "^${package}$" profile/packages.x86_64 &&
    grep -q "^${package}$" profile/airootfs/usr/share/angelos/install/packages; then
    pass "Abhängigkeit $package live und im Zielsystem"
  else
    fail "Abhängigkeit $package fehlt"
  fi
done

for theme in minimal dark-angel technical-hud; do
  file="profile/airootfs/usr/share/angelos/themes/$theme/theme.conf"
  if grep -q '^ACCENT=' "$file" && grep -q '^BG=' "$file" &&
    grep -q '^SPLASH_ALPHA=' "$file"; then
    pass "Theme $theme vollständig"
  else
    fail "Theme $theme unvollständig"
  fi

  splash="profile/airootfs/usr/share/angelos/splash/$theme/logo.rgba"
  if [[ ! -e $splash ]]; then
    skip "Splash-Daten $theme" "nicht gebaut – make assets"
  elif [[ -r $splash ]] && [[ $(head -c 4 "$splash") == "ANGR" ]]; then
    pass "Splash-Daten $theme"
  else
    fail "Splash-Daten $theme ungültig (make assets / make splash)"
  fi
done

if grep -q 'Splash-Theme' profile/airootfs/usr/local/bin/angelboot &&
  grep -q 'set_conf SPLASH_THEME' profile/airootfs/usr/local/bin/angelboot; then
  pass "AngelBoot-Splash-Umschaltung vorhanden"
else
  fail "AngelBoot-Splash-Umschaltung fehlt"
fi

# --- Branding aus dem Banner ------------------------------------------------
if [[ -r branding/boot-splash.png ]]; then
  pass "Boot-Banner branding/boot-splash.png vorhanden"
else
  fail "Boot-Banner branding/boot-splash.png fehlt"
fi

for asset in branding/angelos-logo.png branding/angelos-wordmark.png; do
  if [[ -s $asset ]]; then
    pass "Branding-Asset ${asset#branding/}"
  elif [[ ! -e $asset ]]; then
    skip "Branding-Asset ${asset#branding/}" "nicht gebaut – make assets"
  else
    fail "Branding-Asset $asset ist leer (make assets)"
  fi
done

if compgen -G 'branding/angelos-logo-*.png' >/dev/null ||
  compgen -G 'branding/angelos-logo-*.svg' >/dev/null; then
  fail "Alte Theme-Logos vorhanden – nur das Banner-Branding ist erlaubt"
else
  pass "Keine separat gezeichneten Theme-Logos"
fi

for theme in minimal dark-angel technical-hud; do
  banner="profile/airootfs/usr/share/angelos/splash/$theme/banner.rgba"
  if [[ ! -e $banner ]]; then
    skip "Splash-Banner $theme" "nicht gebaut – make assets"
  elif [[ -s $banner ]] && [[ $(head -c 4 "$banner") == "ANGR" ]]; then
    pass "Splash-Banner $theme"
  else
    fail "Splash-Banner $theme ungültig (make assets)"
  fi
done

# --- Installer, Kanäle, Passwortrichtlinie ---------------------------------
if grep -q -- '--dry-run' profile/airootfs/usr/local/bin/angelos-install &&
  grep -q 'pacstrap -C' profile/airootfs/usr/local/bin/angelos-install &&
  grep -q 'angel-passwd' profile/airootfs/usr/local/bin/angelos-install &&
  grep -q 'prompt_identity' profile/airootfs/usr/local/bin/angelos-install &&
  grep -q -- '--extras' profile/airootfs/usr/local/bin/angelos-install &&
  grep -q 'angelos-extra-packages' profile/airootfs/usr/local/bin/angelos-install; then
  pass "Installer mit Benutzername, Passwörtern und Paketauswahl"
else
  fail "Installer unvollständig"
fi

if [[ -r profile/airootfs/usr/share/angelos/install/pacman-live.conf ]] &&
  grep -q 'Server = file:///usr/share/angelos/repo' \
    profile/airootfs/usr/share/angelos/install/pacman-live.conf &&
  ! grep -qE '^\[(core|extra)\]$' profile/airootfs/usr/share/angelos/install/pacman-live.conf &&
  grep -q 'angelos-local' build.sh; then
  pass "Installer nutzt ausschließlich das lokale Offline-Repository"
else
  fail "Live-Repository für pacstrap ist nicht offline"
fi

if grep -q 'initramfs-linux-angel.img' profile/airootfs/usr/local/bin/angelos-install &&
  grep -q 'vmlinuz-linux-angel' profile/airootfs/usr/local/bin/angelos-install &&
  ! grep -qE 'vmlinuz-linux([[:space:]]|$)' profile/airootfs/usr/local/bin/angelos-install &&
  grep -q 'mkinitcpio -P' profile/airootfs/usr/local/bin/angelos-install; then
  pass "Ziel-Booteinträge verwenden AngelOS! Kernel 1.0 (Fable)"
else
  fail "Ziel-Booteinträge verwenden nicht den AngelOS! Kernel"
fi

for channel in stable preview nightly; do
  file="profile/airootfs/etc/angelos/channels/$channel.conf"
  if [[ -r $file ]] && grep -q '^CHANNEL_SERVER=' "$file"; then
    pass "Update-Kanal $channel"
  else
    fail "Update-Kanal $channel fehlt"
  fi
done

active_channel=$(<profile/airootfs/etc/angelos/channel)
if [[ -r profile/airootfs/etc/angelos/channels/${active_channel}.conf ]] &&
  grep -q 'cmd_channel' profile/airootfs/usr/local/bin/angel; then
  pass "Aktiver Kanal und Umschaltung ($active_channel)"
else
  fail "Aktiver Kanal oder Umschaltung fehlt"
fi

if grep -q '^minlen = 12' profile/airootfs/etc/security/pwquality.conf &&
  grep -q 'pam_pwquality.so' profile/airootfs/etc/pam.d/system-auth &&
  grep -q 'MINLEN=12' profile/airootfs/usr/local/bin/angel-passwd; then
  pass "Passwortrichtlinie konsistent (PAM, pwquality, angel-passwd)"
else
  fail "Passwortrichtlinie inkonsistent"
fi

# --- Kernel-Patch, Modul, Medien ------------------------------------------
if [[ -r kernel/0001-angelos-boot-announcement.patch ]] &&
  grep -q '0001-angelos-boot-announcement.patch' kernel/PKGBUILD; then
  pass "Kernel-Patch vorhanden und im PKGBUILD eingetragen"
else
  fail "Kernel-Patch fehlt oder ist nicht eingetragen"
fi

if [[ -r kernel/modules/angelos_ident/angelos_ident.c ]] &&
  grep -q 'angelos_ident' kernel/PKGBUILD; then
  pass "Kernel-Modul angelos_ident eingebunden"
else
  fail "Kernel-Modul angelos_ident fehlt"
fi

if [[ -s profile/airootfs/usr/share/angelos/backgrounds/angelos-auriel.mp4 ]] &&
  [[ $(head -c 12 profile/airootfs/usr/share/angelos/backgrounds/angelos-auriel.mp4 | tail -c 8) == 'ftypisom' ||
    $(head -c 12 profile/airootfs/usr/share/angelos/backgrounds/angelos-auriel.mp4 | tail -c 8) == 'ftypmp42' ]]; then
  pass "MP4-Hintergrund vorhanden"
else
  fail "MP4-Hintergrund fehlt oder ist kein MP4"
fi

if [[ -s profile/airootfs/usr/share/angelos/sounds/start.oga ]] &&
  [[ $(head -c 4 profile/airootfs/usr/share/angelos/sounds/start.oga) == "OggS" ]]; then
  pass "Startsound vorhanden"
else
  fail "Startsound fehlt oder kein Ogg"
fi

# --- Preset und Terminal-Apps ---------------------------------------------
preset_dir="profile/airootfs/usr/share/angelos/preset"
for file in README.md ICONS.md test-icons.sh \
  fastfetch/config.jsonc fastfetch/config-plain.jsonc fastfetch/config-image.jsonc \
  fastfetch/config-system.jsonc fastfetch/angelos.txt fastfetch/angelos.png \
  btop/angelos.theme zsh/angelos.zsh zsh/icons.zsh; do
  if [[ -r "$preset_dir/$file" ]]; then
    pass "Preset-Datei $file"
  else
    fail "Preset-Datei fehlt: $file"
  fi
done

if [[ -x $preset_dir/test-icons.sh ]]; then
  pass "Preset-Icon-Test ausführbar"
else
  fail "Preset-Icon-Test nicht ausführbar"
fi

if grep -q '^ACCENT="#f0f0f0"' profile/airootfs/usr/share/angelos/themes/preset/theme.conf &&
  grep -q '^THEME=preset' profile/airootfs/etc/angelos/terminal.conf &&
  grep -q '^THEME=preset' profile/airootfs/etc/skel/.config/angelos/settings.conf; then
  pass "Preset-Theme ist Standard (Shell, Kitty, Benutzer)"
else
  fail "Preset-Theme ist nicht durchgehend Standard"
fi

if grep -q '^color_theme = "angelos"' profile/airootfs/etc/skel/.config/btop/btop.conf &&
  grep -q '^theme_background = False' profile/airootfs/etc/skel/.config/btop/btop.conf &&
  grep -q '^theme\[main_fg\]=' "$preset_dir/btop/angelos.theme"; then
  pass "btop-Preset konfiguriert (transparent, Graustufen)"
else
  fail "btop-Preset unvollständig"
fi

if grep -q 'source /usr/share/angelos/shell/${_angel_module}.zsh' profile/airootfs/etc/zsh/zshrc &&
  grep -q 'themes profiles icons prompt plugins aliases history keys guard banner' profile/airootfs/etc/zsh/zshrc &&
  [[ -r profile/airootfs/usr/share/angelos/shell/icons.zsh ]] &&
  [[ -r profile/airootfs/usr/share/angelos/shell/aliases.zsh ]] &&
  grep -q 'fastfetch' profile/airootfs/usr/share/angelos/shell/banner.zsh; then
  pass "AngelShell lädt Icons, Preset-Prompt und fastfetch"
else
  fail "AngelShell-Preset ist nicht eingebunden"
fi

for app in media bt net audio settings center; do
  if [[ -x profile/airootfs/usr/local/bin/angel-$app ]]; then
    pass "Starter angel-$app ausführbar"
  else
    fail "Starter angel-$app fehlt oder ist nicht ausführbar"
  fi
done

if [[ -x profile/airootfs/usr/local/bin/angelVD ]]; then
  pass "Starter angelVD ausführbar"
else
  fail "Starter angelVD fehlt oder ist nicht ausführbar"
fi

if grep -q 'ctypes.CDLL' profile/airootfs/usr/share/angelos/tui/angelvd.py &&
  grep -q 'libvlc_media_player_play' profile/airootfs/usr/share/angelos/tui/angelvd.py &&
  grep -q 'libvlc_media_player_set_pause' profile/airootfs/usr/share/angelos/tui/angelvd.py &&
  ! grep -q 'subprocess.Popen.*vlc' profile/airootfs/usr/share/angelos/tui/angelvd.py; then
  pass "AngelVD nutzt libVLC direkt über ctypes"
else
  fail "AngelVD-Anbindung ist keine direkte libVLC-Nutzung"
fi

if grep -q '^libvlc$' profile/packages.x86_64 &&
  grep -q '^vlc-plugins-base$' profile/packages.x86_64 &&
  grep -q '^vlc-plugins-extra$' profile/packages.x86_64 &&
  grep -q '^vlc-plugins-video-output$' profile/packages.x86_64 &&
  grep -q '^vlc-plugin-pulse$' profile/packages.x86_64 &&
  grep -q '^libvlc$' profile/airootfs/usr/share/angelos/install/packages &&
  grep -q '^vlc-plugins-extra$' profile/airootfs/usr/share/angelos/install/packages; then
  pass "libVLC und VLC-Plugins in Live- und Zielsystem"
else
  fail "libVLC-/VLC-Plugin-Pakete fehlen"
fi

if grep -q 'vd | video | angelvd | angelVD) shift; exec angelVD' profile/airootfs/usr/local/bin/angel &&
  grep -q 'angelVD' profile/airootfs/usr/local/bin/angelos-install &&
  grep -q 'angelVD' profile/profiledef.sh &&
  grep -q '^ANGELVD_VOLUME=80' profile/airootfs/etc/angelos/terminal.conf &&
  grep -q '^ANGELVD_VOLUME=80' profile/airootfs/etc/skel/.config/angelos/settings.conf; then
  pass "AngelVD in Shell, Installer, Profil und AngelConfig"
else
  fail "AngelVD-Integration unvollständig"
fi

if grep -q '^firefox[[:space:]]' profile/airootfs/usr/share/angelos/install/extra-packages.tsv &&
  grep -q '^discord[[:space:]]' profile/airootfs/usr/share/angelos/install/extra-packages.tsv &&
  grep -q '^telegram-desktop[[:space:]]' profile/airootfs/usr/share/angelos/install/extra-packages.tsv &&
  grep -q '^thunderbird[[:space:]]' profile/airootfs/usr/share/angelos/install/extra-packages.tsv &&
  grep -q '^vencord[[:space:]]' profile/airootfs/usr/share/angelos/install/extra-packages.tsv; then
  pass "Desktop-Apps im Zusatzpaket-Katalog"
else
  fail "Desktop-App-Einträge fehlen im Zusatzpaket-Katalog"
fi

if [[ -x profile/airootfs/usr/local/bin/angel-vencord ]] &&
  grep -q 'angel-vencord' profile/airootfs/usr/local/bin/angelos-install &&
  grep -q 'is_pseudo_extra "$package"' profile/airootfs/usr/local/bin/angelos-install &&
  grep -q 'angel-vencord' profile/profiledef.sh &&
  grep -q 'vencord | venCord) shift; exec angel-vencord' profile/airootfs/usr/local/bin/angel; then
  pass "Vencord-Helfer in Installer, Profil und angel-CLI"
else
  fail "Vencord-Integration unvollständig"
fi

if grep -q 'angelos-desktop-transparency' profile/airootfs/etc/skel/.config/hypr/conf/rules.lua &&
  grep -q 'opacity = "0.92 override 0.88 override 1.0 override"' profile/airootfs/etc/skel/.config/hypr/conf/rules.lua &&
  grep -q 'angelos-firefox-glass' profile/airootfs/etc/skel/.config/hypr/conf/rules.lua &&
  grep -q 'blur    = true' profile/airootfs/etc/skel/.config/hypr/conf/rules.lua &&
  ! grep -q 'class = "^(firefox|' profile/airootfs/etc/skel/.config/hypr/conf/rules.lua; then
  pass "Transparente Desktop-Fenster und Firefox-Blur in Hyprland"
else
  fail "Hyprland-Transparenzregel fehlt"
fi

if [[ -r profile/airootfs/usr/share/angelos/firefox/theme/user.js ]] &&
  grep -q 'toolkit.legacyUserProfileCustomizations.stylesheets' profile/airootfs/usr/share/angelos/firefox/theme/user.js &&
  grep -q 'background: transparent' profile/airootfs/usr/share/angelos/firefox/theme/chrome/userChrome.css &&
  [[ -x profile/airootfs/usr/local/bin/angel-firefox-theme ]]; then
  pass "Firefox-Profiltheme (AngelOS Glass) vorhanden"
else
  fail "Firefox-Profiltheme fehlt"
fi

if grep -q 'ALT + F.*firefox' profile/airootfs/etc/skel/.config/hypr/conf/keybinds.lua &&
  grep -q 'ALT + D.*discord' profile/airootfs/etc/skel/.config/hypr/conf/keybinds.lua &&
  grep -q 'ALT + T.*telegram-desktop' profile/airootfs/etc/skel/.config/hypr/conf/keybinds.lua; then
  pass "Desktop-App-Shortcuts in Hyprland"
else
  fail "Desktop-App-Shortcuts fehlen"
fi

if ANGELOS_TUI_DIR="$ROOT/profile/airootfs/usr/share/angelos/tui" \
  profile/airootfs/usr/local/bin/angel-vencord --help >/tmp/angel-vencord-help.log 2>&1; then
  pass "angel-vencord --help"
else
  fail "angel-vencord --help"
  sed -n '1,8p' /tmp/angel-vencord-help.log | sed 's/^/      /'
fi
rm -f /tmp/angel-vencord-help.log

if grep -q 'media | player) shift; exec angel-media' profile/airootfs/usr/local/bin/angel &&
  grep -q 'bt | bluetooth) shift; exec angel-bt' profile/airootfs/usr/local/bin/angel &&
  grep -q 'net | network | wlan) shift; exec angel-net' profile/airootfs/usr/local/bin/angel &&
  grep -q 'audio | sound | mixer) shift; exec angel-audio' profile/airootfs/usr/local/bin/angel &&
  grep -q 'settings | einstellungen) shift; exec angel-settings' profile/airootfs/usr/local/bin/angel &&
  grep -q 'center | apps) shift; exec angel-center' profile/airootfs/usr/local/bin/angel &&
  grep -q 'cmd_preset' profile/airootfs/usr/local/bin/angel; then
  pass "angel-CLI bindet Center, Apps und Preset ein"
else
  fail "angel-CLI: Unterkommandos fehlen"
fi

if grep -q 'fastfetch' profile/packages.x86_64 &&
  grep -q 'eza' profile/packages.x86_64 &&
  grep -q 'bluez-utils' profile/packages.x86_64 &&
  grep -q 'fastfetch' profile/airootfs/usr/share/angelos/install/packages &&
  grep -q 'bluez' profile/airootfs/usr/share/angelos/install/packages; then
  pass "Preset-/Bluetooth-Pakete in Live- und Zielsystem"
else
  fail "Preset-/Bluetooth-Pakete fehlen"
fi

if [[ -L profile/airootfs/etc/systemd/system/multi-user.target.wants/bluetooth.service ]] &&
  grep -q 'systemctl enable bluetooth.service' profile/airootfs/usr/local/bin/angelos-install; then
  pass "bluetooth.service live und installiert aktiviert"
else
  fail "bluetooth.service wird nicht aktiviert"
fi

if [[ -L profile/airootfs/etc/systemd/user/default.target.wants/pipewire.service ]] &&
  [[ -L profile/airootfs/etc/systemd/user/default.target.wants/pipewire-pulse.service ]] &&
  [[ -L profile/airootfs/etc/systemd/user/default.target.wants/wireplumber.service ]] &&
  grep -q 'systemctl --global enable pipewire.service pipewire-pulse.service wireplumber.service' profile/airootfs/usr/local/bin/angelos-install; then
  pass "PipeWire/WirePlumber als Benutzerdienste aktiviert"
else
  fail "PipeWire/WirePlumber-Benutzerdienste fehlen"
fi

if grep -q 'angel center' profile/airootfs/etc/skel/.config/hypr/conf/keybinds.lua &&
  grep -q 'angel media' profile/airootfs/etc/skel/.config/hypr/conf/keybinds.lua &&
  grep -q 'angel net' profile/airootfs/etc/skel/.config/hypr/conf/keybinds.lua; then
  pass "Hyprland-Tastenkürzel für die Apps"
else
  fail "Hyprland-Tastenkürzel für die Apps fehlen"
fi

if grep -q 'angel-center' profile/airootfs/usr/local/bin/angelos-install &&
  grep -q 'angel-media' profile/airootfs/usr/local/bin/angelos-install &&
  grep -q 'angel-settings' profile/profiledef.sh; then
  pass "Installer und Profil übernehmen die App-Starter"
else
  fail "Installer/Profil: App-Starter fehlen"
fi

if grep -q 'use_default_colors' profile/airootfs/usr/share/angelos/tui/ui.py &&
  grep -q 'GRAY_STRONG = 255' profile/airootfs/usr/share/angelos/tui/ui.py &&
  grep -q 'ANGELOS_ICONS' profile/airootfs/usr/share/angelos/tui/ui.py; then
  pass "TUI-Design: transparente Graustufen und Icon-Fallback"
else
  fail "TUI-Design weicht vom Preset ab"
fi

if grep -q 'PRESET_ICONS=1' profile/airootfs/etc/skel/.config/angelos/settings.conf &&
  grep -q 'PRESET_FETCH=on' profile/airootfs/etc/skel/.config/angelos/settings.conf; then
  pass "Benutzer-Preset standardmäßig aktiv"
else
  fail "Benutzer-Preset nicht aktiv"
fi

# --- Shell-Look, Wingline und Farbmodi ------------------------------------
for bin in angel-ls angel-tree angel-wingline; do
  if [[ -f profile/airootfs/usr/local/bin/$bin ]] && grep -q "$bin" profile/profiledef.sh &&
    grep -q "$bin" profile/airootfs/usr/local/bin/angelos-install; then
    pass "$bin ist eingebunden"
  else
    fail "$bin fehlt oder ist nicht eingebunden"
  fi
done

if grep -q 'COLOR_MODE=color' profile/airootfs/etc/angelos/terminal.conf &&
  grep -q 'COLOR_MODE=color' profile/airootfs/etc/skel/.config/angelos/settings.conf &&
  grep -q 'cmd_color' profile/airootfs/usr/local/bin/angel &&
  grep -q 'cmd_color set' profile/airootfs/usr/local/bin/angel; then
  pass "Farbmodi (Color/Mono) in Config und angel-CLI"
else
  fail "Farbmodi nicht durchgehend eingebunden"
fi

if grep -q 'ANGEL_THEMES' profile/airootfs/usr/share/angelos/shell/themes.zsh &&
  grep -q 'black-grayscale-white' profile/airootfs/usr/share/angelos/shell/themes.zsh &&
  grep -q 'Dawn' profile/airootfs/usr/share/angelos/shell/themes.zsh &&
  grep -q 'THEMES = {"color": DAWN, "mono": MONO}' profile/airootfs/usr/share/angelos/shell/angel_colors.py; then
  pass "Theme-Objekt mit Dawn und Black-Grayscale-White"
else
  fail "Theme-Objekt unvollständig"
fi

if grep -q 'via' profile/airootfs/usr/share/angelos/shell/prompt.zsh &&
  grep -q 'no write' profile/airootfs/usr/share/angelos/shell/prompt.zsh &&
  grep -q '╭─' profile/airootfs/usr/share/angelos/shell/prompt.zsh &&
  grep -q '_angelos_dir_writable' profile/airootfs/usr/share/angelos/shell/prompt.zsh &&
  ! grep -q 'writable_as' profile/airootfs/usr/share/angelos/shell/prompt.zsh; then
  pass "Prompt-Format und Verzeichnis-Schreibprüfung"
else
  fail "Prompt weicht von der Spezifikation ab"
fi

if grep -q 'listing' profile/airootfs/etc/zsh/zshrc &&
  grep -q 'angel-ls' profile/airootfs/usr/share/angelos/shell/listing.zsh &&
  grep -q 'angel-tree' profile/airootfs/usr/share/angelos/shell/listing.zsh; then
  pass "ls/tree über die Terminal-Suite eingebunden"
else
  fail "ls/tree-Anbindung fehlt"
fi

for dir in boot/recovery system/bin system/share config/init config/trust \
  apps libx/linux local/bin local/share srv/media srv/web share \
  Wings/Orbital Wings/Mai data/services data/updates logs cache volumes; do
  if [[ -d profile/airootfs/$dir ]]; then
    pass "Layout-Verzeichnis /$dir"
  else
    fail "Layout-Verzeichnis fehlt: /$dir"
  fi
done

for dir in Desktop Documents Downloads Music Pictures Videos .config .data .cache; do
  if [[ -d profile/airootfs/etc/skel/$dir ]]; then
    pass "Skel-Home /$dir"
  else
    fail "Skel-Home fehlt: $dir"
  fi
done

if grep -q 'create_layout' profile/airootfs/usr/local/bin/angelos-install &&
  grep -q '/Wings/Orbital' profile/airootfs/usr/local/bin/angelos-install; then
  pass "Installer legt das Verzeichnislayout an"
else
  fail "Installer-Layout fehlt"
fi

if grep -q 'angel-wingline run' profile/airootfs/usr/local/bin/angel &&
  grep -q 'FINISH_FLASH' profile/airootfs/usr/share/angelos/shell/wingline_base.py &&
  grep -q 'STALL_ETA' profile/airootfs/usr/share/angelos/shell/wingline_base.py; then
  pass "Wingline für Downloads/Updates eingebunden"
else
  fail "Wingline-Anbindung fehlt"
fi

if command -v python3 >/dev/null 2>&1; then
  if PYTHONPATH="$ROOT/profile/airootfs/usr/share/angelos/shell" \
    python3 profile/airootfs/usr/share/angelos/shell/tests/test_shell.py >/tmp/angel-shell-tests.log 2>&1; then
    pass "Shell-Tests (ls/tree/Wingline/Farbmodi)"
  else
    fail "Shell-Tests (ls/tree/Wingline/Farbmodi)"
    sed -n '1,12p' /tmp/angel-shell-tests.log | sed 's/^/      /'
  fi
  rm -f /tmp/angel-shell-tests.log
else
  skip "Shell-Tests" "python3 fehlt"
fi

section "Regressionstests"
if bash tests/test-angel-history.sh >/tmp/angel-history-test.log 2>&1; then
  pass "angel history parser"
else
  fail "angel history parser"
  sed 's/^/      /' /tmp/angel-history-test.log
fi
rm -f /tmp/angel-history-test.log

# ---------------------------------------------------------------------------
printf '\n%s%d Prüfungen bestanden, %d fehlgeschlagen.%s\n' \
  "$([[ $FAILED -eq 0 ]] && printf '%s' "$C_OK" || printf '%s' "$C_FAIL")" \
  "$PASSED" "$FAILED" "$C_RST"

exit $(( FAILED > 0 ? 1 : 0 ))
