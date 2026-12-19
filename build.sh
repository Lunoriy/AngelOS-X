#!/usr/bin/env bash
# shellcheck shell=bash
# ============================================================================
#  build.sh – baut die AngelOS!-Live-ISO (UEFI, terminal-only)
# Voraussetzungen: Arch Linux, archiso, pacman-contrib, base-devel, libdrm
# Vorher: make assets && make angelbootd && make iso-repo
# ============================================================================
set -euo pipefail

ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
PROFILE="$ROOT/profile"

if [[ ${EUID} -ne 0 ]]; then
  printf '>>> Root-Rechte für mkarchiso erforderlich, starte mit sudo neu ...\n'
  exec sudo -E bash "$0" "$@"
fi

fail() {
  printf 'FEHLER: %s\n' "$*" >&2
  exit 1
}

command -v mkarchiso >/dev/null 2>&1 ||
  fail "mkarchiso fehlt (pacman -S archiso)."

[[ -x "$ROOT/build/angelbootd" ]] ||
  fail "build/angelbootd fehlt – bitte 'make angelbootd' ausführen."

[[ -r "$PROFILE/repo/angelos-local.db.tar.zst" ]] ||
  fail "Offline-Repository fehlt – bitte 'make iso-repo' ausführen."
compgen -G "$PROFILE/repo/*.pkg.tar.zst" >/dev/null ||
  fail "Keine Pakete im Offline-Repository – bitte 'make iso-repo' ausführen."
compgen -G "$PROFILE/repo/linux-angel-*.pkg.tar.zst" >/dev/null ||
  fail "AngelOS! Kernel fehlt im Offline-Repository – bitte 'make kernel' ausführen."

compgen -G "$PROFILE/airootfs/usr/share/angelos/splash/dark-angel/logo.rgba" >/dev/null ||
  fail "Splash-Assets fehlen – bitte 'make assets' ausführen."

[[ -s $PROFILE/airootfs/usr/share/angelos/backgrounds/angelos-auriel.mp4 ]] ||
  fail "MP4-Hintergrund fehlt – bitte 'make media' ausführen."
[[ -s $PROFILE/airootfs/usr/share/angelos/sounds/start.oga ]] ||
  fail "Startsound fehlt – bitte 'make media' ausführen."

# Optionaler Repository-Schlüssel für installierte Systeme.
if [[ -r "$ROOT/keys/angelos-repo.asc" ]]; then
  install -Dm644 "$ROOT/keys/angelos-repo.asc" \
    "$PROFILE/airootfs/usr/share/angelos/keys/angelos-repo.asc"
fi

# Daemon in das Live-Dateisystem übernehmen (Build-Artefakt, nicht im Repo).
install -Dm755 "$ROOT/build/angelbootd" \
  "$PROFILE/airootfs/usr/local/bin/angelbootd"

# Optionales Boot-Video aus der Aufnahme des alten AngelOS (build/boot-video/
# angelos-boot.mp4). Fehlt die Datei, bleibt der bisherige Boot-Splash aktiv.
BOOT_VIDEO_SRC="$ROOT/build/boot-video/angelos-boot.mp4"
BOOT_VIDEO_DST="$PROFILE/airootfs/usr/share/angelos/boot/angelos-boot.mp4"
if [[ -s "$BOOT_VIDEO_SRC" ]]; then
  install -Dm644 "$BOOT_VIDEO_SRC" "$BOOT_VIDEO_DST"
  printf '>>> Boot-Video übernommen: %s\n' "$BOOT_VIDEO_SRC"
elif [[ -s "$BOOT_VIDEO_DST" ]]; then
  printf '>>> Boot-Video aus dem Profil: %s\n' "$BOOT_VIDEO_DST"
else
  printf '>>> Hinweis: Boot-Video fehlt (%s) – Boot-Splash bleibt unverändert.\n' "$BOOT_VIDEO_SRC"
fi

# Vollständiges Offline-Repository ins Live-Dateisystem legen: enthält den
# AngelOS! Kernel 1.0 (Fable) und alle Zielpakete/Abhängigkeiten. pacstrap
# installiert daraus ohne Netzwerk und ohne ein bestehendes System auf der
# Zielplatte.
LIVE_REPO="$PROFILE/airootfs/usr/share/angelos/repo"
install -d "$LIVE_REPO"
rm -f "$LIVE_REPO"/*.pkg.tar.zst "$LIVE_REPO"/angelos-local.db*
cp "$PROFILE"/repo/*.pkg.tar.zst "$LIVE_REPO"/
(
  cd "$LIVE_REPO"
  repo-add angelos-local.db.tar.zst ./*.pkg.tar.zst >/dev/null
)

# pacman.conf mit absolutem Pfad zum lokalen AngelOS-Repository rendern.
sed "s|@ANGELOS_REPO@|$PROFILE/repo|g" \
  "$PROFILE/pacman.conf.in" > "$PROFILE/pacman.conf"

mkdir -p "$ROOT/out"
WORKDIR="$ROOT/work/$(date +%Y%m%d-%H%M%S)"

printf '>>> AngelOS! wird gebaut\n'
printf '    Profil:   %s\n' "$PROFILE"
printf '    Arbeit:   %s\n' "$WORKDIR"
printf '    Ausgabe:  %s\n\n' "$ROOT/out"

mkarchiso -v -m iso -w "$WORKDIR" -o "$ROOT/out" "$PROFILE"

printf '\n>>> Fertig. ISO(s) in %s:\n' "$ROOT/out"
find "$ROOT/out" -maxdepth 1 -name '*.iso' -printf '    %f (%s Bytes)\n'
