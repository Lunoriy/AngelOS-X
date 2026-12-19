#!/usr/bin/env bash
# shellcheck shell=bash
# ============================================================================
#  make-iso-repo.sh – vollständiges Offline-Repository für das Installer-ISO
#
#  Baut den AngelOS! Kernel 1.0 (Fable) aus dem Paket linux-angel und lädt
#  anschließend alle Zielpakete, Abhängigkeiten und optionalen Installer-Pakete
#  nach profile/repo. build.sh kopiert dieses Repository in das Live-System;
#  der Installer verwendet ausschließlich diese lokale Quelle.
#
#  Voraussetzungen: Arch Linux, pacman, repo-add, Internet nur beim ISO-Build.
# ============================================================================
set -Eeuo pipefail

ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
REPO="$ROOT/profile/repo"
TMP="$ROOT/build/iso-repo-root"
PACKAGE_LIST="$ROOT/profile/airootfs/usr/share/angelos/install/packages"
EXTRA_CATALOG="$ROOT/profile/airootfs/usr/share/angelos/install/extra-packages.tsv"
PACMAN_CONF=${PACMAN_CONF:-/etc/pacman.conf}

fail() {
  printf 'FEHLER: %s\n' "$*" >&2
  exit 1
}

if [[ ${EUID} -ne 0 ]]; then
  printf '>>> Root-Rechte für das lokale Paket-Repository erforderlich, starte mit sudo neu ...\n'
  exec sudo -E bash "$0" "$@"
fi

command -v pacman >/dev/null 2>&1 || fail "pacman fehlt."
command -v repo-add >/dev/null 2>&1 || fail "repo-add fehlt (pacman-contrib)."
[[ -r $PACKAGE_LIST ]] || fail "Paketliste fehlt: $PACKAGE_LIST"
[[ -r $EXTRA_CATALOG ]] || fail "Zusatzpaket-Katalog fehlt: $EXTRA_CATALOG"
[[ -r $PACMAN_CONF ]] || fail "pacman.conf fehlt: $PACMAN_CONF"
grep -qx 'linux-angel' "$PACKAGE_LIST" ||
  fail "linux-angel fehlt in $PACKAGE_LIST."

mapfile -t packages < <(
  sed -e 's/#.*//' -e 's/[[:space:]]//g' "$PACKAGE_LIST" | grep -v '^$'
)
# Auch alle optionalen Installer-Pakete offline verfügbar machen. `vencord`
# ist kein pacman-Paket und wird über den Upstream-Installer eingerichtet.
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
((${#packages[@]} > 0)) || fail "Paketliste ist leer."

mapfile -t kernel_packages < <(
  find "$ROOT/kernel" -maxdepth 1 -type f -name 'linux-angel-*.pkg.tar.zst' -print | sort
)
((${#kernel_packages[@]} > 0)) ||
  fail "Kernel-Paket fehlt – bitte zuerst 'make kernel' ausführen."

printf '>>> Bereite Offline-Repository vor\n'
printf '    Kernel: %s\n' "$(basename "${kernel_packages[0]}")"
printf '    Pakete: %d Einträge aus Basis- und Zusatzliste\n' "${#packages[@]}"

# Das Repository wird bei jedem Lauf vollständig neu aufgebaut, damit keine
# veralteten oder nicht mehr benötigten Pakete im ISO landen.
shopt -s nullglob
rm -f "$REPO"/*.pkg.tar.* "$REPO"/angelos-local.db* "$REPO"/angelos-local.files*
rm -rf "${TMP:?}"
mkdir -p "$REPO" "$TMP/var/lib/pacman"
cp "${kernel_packages[@]}" "$REPO"/

# Für die Abhängigkeitsauflösung von linux-angel wird vorübergehend ein
# lokales Repository mit dem Kernelpaket in die pacman-Konfiguration gehängt.
CUSTOM_CONF="$TMP/pacman-custom.conf"
cp "$PACMAN_CONF" "$CUSTOM_CONF"
cat >>"$CUSTOM_CONF" <<EOF

[angelos-custom]
SigLevel = Optional TrustAll
Server = file://$REPO
EOF
repo-add "$REPO/angelos-custom.db.tar.zst" "${kernel_packages[@]}" >/dev/null

printf '>>> Synchronisiere Paketdatenbank (Build-Rechner)\n'
# Ein leeres, temporäres DBPath simuliert ein noch nicht installiertes
# Zielsystem. Deshalb löst pacman alle Abhängigkeiten erneut auf, statt
# bereits auf dem Build-Rechner installierte Pakete als erledigt zu betrachten.
pacman -Sy --noconfirm --dbpath "$TMP/var/lib/pacman" \
  --config "$CUSTOM_CONF"

printf '>>> Lade Zielsystem und alle Abhängigkeiten nach %s\n' "${REPO#"$ROOT"/}"
pacman -S --downloadonly --noconfirm \
  --dbpath "$TMP/var/lib/pacman" --cachedir "$REPO" \
  --config "$CUSTOM_CONF" "${packages[@]}"

# Der Stock-Kernel darf nicht in das Offline-Repository gelangen: Er würde
# linux-angel ersetzen bzw. pacstrap zu einer falschen Kernelwahl verleiten.
mapfile -t stock_kernels < <(
  find "$REPO" -maxdepth 1 -type f -name 'linux-[0-9]*.pkg.tar.*' -print
)
((${#stock_kernels[@]} == 0)) ||
  fail "Arch-Paket linux wurde geladen – linux-angel muss alleiniger Kernel bleiben."

# Die temporäre Datenbank wird nicht in die ISO übernommen.
rm -f "$REPO"/angelos-custom.db* "$REPO"/angelos-custom.files*

mapfile -t archives < <(
  find "$REPO" -maxdepth 1 -type f \
    \( -name '*.pkg.tar.zst' -o -name '*.pkg.tar.xz' \) -print | sort
)
((${#archives[@]} > 0)) || fail "Keine Pakete heruntergeladen."

printf '>>> Erzeuge lokale Paketdatenbank (%d Pakete)\n' "${#archives[@]}"
repo-add "$REPO/angelos-local.db.tar.zst" "${archives[@]}" >/dev/null

printf '\n>>> Offline-Repository fertig:\n'
printf '    %s Pakete, %s\n' "${#archives[@]}" "$(du -sh "$REPO" | cut -f1)"
printf '    Kernel: %s\n' "$(basename "${kernel_packages[0]}")"
printf '    Der Installer liest ausschließlich file:///usr/share/angelos/repo.\n'
