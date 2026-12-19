#!/usr/bin/env bash
# shellcheck shell=bash
# ============================================================================
#  tools/sign-repo.sh – sign the AngelOS! repository
#
#  init     create the signing key (no passphrase, for build servers)
#  export   export the public key to keys/angelos-repo.asc
#  sign     sign packages and the repo-add database
#  verify   verify package and database signatures
#  backup   create an encrypted backup of GNUPGHOME (build/gnupg)
# ============================================================================
set -euo pipefail

ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
cd "$ROOT"
REPO=${ANGELOS_REPO:-profile/repo}
KEYS=keys
export GNUPGHOME=${ANGELOS_GNUPGHOME:-$ROOT/build/gnupg}
KEY_UID="AngelOS! Repository Signing Key <repo@angelos-os.org>"

log() { printf '  %s\n' "$*"; }
die() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }

usage() {
  printf 'Usage: tools/sign-repo.sh [init|export|sign|verify|backup [file]]\n'
}

need_gpg() {
  command -v gpg >/dev/null 2>&1 || die "gpg missing (pacman -S gnupg)."
  mkdir -p "$GNUPGHOME"
  chmod 700 "$GNUPGHOME"
}

key_id() {
  gpg --batch --list-keys --with-colons "$KEY_UID" 2>/dev/null |
    awk -F: '/^fpr:/ { print $10; exit }'
}

cmd_init() {
  need_gpg
  if [[ -n $(key_id) ]]; then
    log "Signing key already exists: $(key_id)"
    return 0
  fi
  gpg --batch --pinentry-mode loopback --passphrase '' \
    --quick-generate-key "$KEY_UID" ed25519 sign 0
  log "Signing key created: $(key_id)"
}

cmd_export() {
  need_gpg
  local key
  key=$(key_id)
  [[ -n $key ]] || die "No key found – run 'tools/sign-repo.sh init' first."
  mkdir -p "$KEYS"
  gpg --batch --armor --export "$key" >"$KEYS/angelos-repo.asc"
  log "Public key: $KEYS/angelos-repo.asc ($key)"
}

cmd_sign() {
  need_gpg
  command -v repo-add >/dev/null 2>&1 || die "repo-add missing (pacman)."
  local key
  key=$(key_id)
  [[ -n $key ]] || die "No key found – run 'tools/sign-repo.sh init' first."
  [[ -d $REPO ]] || die "Repository directory missing: $REPO (run make repo)."

  local -a packages=() names=()
  mapfile -t packages < <(find "$REPO" -maxdepth 1 -name '*.pkg.tar.zst' | sort)
  ((${#packages[@]} > 0)) || die "No packages in $REPO (run make repo)."

  local package name
  for package in "${packages[@]}"; do
    name=$(basename "$package")
    gpg --batch --yes --detach-sign --armor --local-user "$key" "$package"
    names+=("$name")
    log "signed: $name"
  done

  (cd "$REPO" && repo-add --sign --key "$key" angelos.db.tar.zst "${names[@]}") ||
    die "repo-add failed."
  log "Database signed: $REPO/angelos.db.tar.zst"
}

cmd_verify() {
  need_gpg
  local package failed=0
  while IFS= read -r package; do
    if gpg --batch --verify "${package}.sig" "$package" >/dev/null 2>&1; then
      log "ok: $(basename "$package")"
    else
      log "MISSING/INVALID: $(basename "$package")"
      failed=1
    fi
  done < <(find "$REPO" -maxdepth 1 -name '*.pkg.tar.zst' | sort)

  if [[ -f $REPO/angelos.db.tar.zst ]]; then
    if gpg --batch --verify "$REPO/angelos.db.tar.zst.sig" "$REPO/angelos.db.tar.zst" \
      >/dev/null 2>&1; then
      log "ok: angelos.db.tar.zst"
    else
      log "MISSING/INVALID: angelos.db.tar.zst"
      failed=1
    fi
  fi
  return "$failed"
}

cmd_backup() {
  need_gpg
  local out=${1:-build/backup/angelos-gnupg-$(date +%Y%m%d-%H%M%S).tar.gz.gpg}
  mkdir -p "$(dirname "$out")"
  tar -C "$GNUPGHOME" -czf - . |
    gpg --yes --symmetric --cipher-algo AES256 --output "$out"
  chmod 600 "$out"
  log "Encrypted key backup: $out"
}

case ${1:-sign} in
  init) cmd_init ;;
  export) cmd_export ;;
  sign) cmd_export; cmd_sign ;;
  verify) cmd_verify ;;
  backup) shift; cmd_backup "${1:-}" ;;
  -h|--help|help) usage ;;
  *) usage >&2; die "Unknown command: $1" ;;
esac
