#!/usr/bin/env bash
# shellcheck shell=bash
# ============================================================================
#  tools/sign-repo.sh – AngelOS!-Repository signieren
#
#  init     Signaturschlüssel erzeugen (ohne Passphrase, für Buildserver)
#  export   öffentlichen Schlüssel nach keys/angelos-repo.asc schreiben
#  sign     Pakete und repo-add-Datenbank signieren
#  verify   Signaturen der Pakete prüfen
# ============================================================================
set -euo pipefail

ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
REPO="${ANGELOS_REPO:-$ROOT/profile/repo}"
KEYS="$ROOT/keys"
export GNUPGHOME="${ANGELOS_GNUPGHOME:-$ROOT/build/gnupg}"
KEY_UID="AngelOS! Repository Signing Key <repo@angelos.invalid>"

log() { printf '  %s\n' "$*"; }
die() { printf 'FEHLER: %s\n' "$*" >&2; exit 1; }

need_gpg() {
  command -v gpg >/dev/null 2>&1 || die "gpg fehlt (pacman -S gnupg)."
  mkdir -p "$GNUPGHOME"
  chmod 700 "$GNUPGHOME"
}

key_id() {
  gpg --batch --list-keys --with-colons "$KEY_UID" 2>/dev/null |
    awk -F: '/^fpr:/ { print $10; exit }'
}

cmd_init() {
  need_gpg
  mkdir -p "$GNUPGHOME"
  chmod 700 "$GNUPGHOME"
  if [[ -n $(key_id) ]]; then
    log "Schlüssel existiert bereits: $(key_id)"
    return 0
  fi
  gpg --batch --pinentry-mode loopback --passphrase '' \
    --quick-generate-key "$KEY_UID" ed25519 sign 0
  log "Signaturschlüssel erzeugt: $(key_id)"
}

cmd_export() {
  need_gpg
  local key
  key=$(key_id)
  [[ -n $key ]] || die "Kein Schlüssel – zuerst 'sign-repo.sh init'."
  mkdir -p "$KEYS"
  gpg --batch --armor --export "$key" >"$KEYS/angelos-repo.asc"
  log "Öffentlicher Schlüssel: keys/angelos-repo.asc ($key)"
}

cmd_sign() {
  need_gpg
  command -v repo-add >/dev/null 2>&1 || die "repo-add fehlt (pacman)."
  local key
  key=$(key_id)
  [[ -n $key ]] || die "Kein Schlüssel – zuerst 'sign-repo.sh init'."

  local -a packages=()
  mapfile -t packages < <(find "$REPO" -maxdepth 1 -name '*.pkg.tar.zst' | sort)
  ((${#packages[@]} > 0)) || die "Keine Pakete in $REPO (make repo)."

  local package
  for package in "${packages[@]}"; do
    gpg --batch --yes --detach-sign --armor --local-user "$key" "$package"
    log "signiert: $(basename "$package")"
  done

  (cd "$REPO" && repo-add --sign --key "$key" angelos.db.tar.zst "${packages[@]}") ||
    die "repo-add ist fehlgeschlagen."
  log "Datenbank signiert: profile/repo/angelos.db.tar.zst"
}

cmd_verify() {
  need_gpg
  local package failed=0
  while IFS= read -r package; do
    if gpg --batch --verify "${package}.sig" "$package" >/dev/null 2>&1; then
      log "ok: $(basename "$package")"
    else
      log "FEHLT/UNGÜLTIG: $(basename "$package")"
      failed=1
    fi
  done < <(find "$REPO" -maxdepth 1 -name '*.pkg.tar.zst' | sort)
  return "$failed"
}

case ${1:-sign} in
  init) cmd_init ;;
  export) cmd_export ;;
  sign) cmd_export; cmd_sign ;;
  verify) cmd_verify ;;
  *) die "Verwendung: sign-repo.sh [init|export|sign|verify]" ;;
esac
