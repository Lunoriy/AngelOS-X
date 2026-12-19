#!/usr/bin/env bash
# shellcheck shell=bash
# ============================================================================
#  tools/publish-channel.sh – publish a signed repository to a release channel
#
#  usage: tools/publish-channel.sh <stable|preview|nightly> [options]
#
#  options:
#    --repo <dir>     signed repository directory (default: profile/repo)
#    --tag <name>     GitHub release tag (default: channel name)
#    --repo-slug <o/r> GitHub repository (default: Lunoriy/AngelOS-ArchISO)
#    --dry-run        prepare and list assets without uploading
# ============================================================================
set -euo pipefail

ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
cd "$ROOT"

log() { printf '  %s\n' "$*"; }
die() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }

usage() {
  sed -n '4,13p' "$0" | sed 's/^#  \{0,1\}//'
}

channel=""
repo="profile/repo"
tag=""
slug="${ANGELOS_GITHUB_SLUG:-Lunoriy/AngelOS-ArchISO}"
dry_run=0

while (($#)); do
  case $1 in
    --repo) [[ $# -ge 2 ]] || die "--repo requires a directory"; repo=$2; shift 2 ;;
    --tag) [[ $# -ge 2 ]] || die "--tag requires a name"; tag=$2; shift 2 ;;
    --repo-slug) [[ $# -ge 2 ]] || die "--repo-slug requires owner/repo"; slug=$2; shift 2 ;;
    --dry-run) dry_run=1; shift ;;
    -h|--help) usage; exit 0 ;;
    -*) die "Unknown option: $1" ;;
    *)
      [[ -z $channel ]] || die "Unexpected argument: $1"
      channel=$1; shift
      ;;
  esac
done

[[ -n $channel ]] || { usage >&2; exit 1; }
tag=${tag:-$channel}
conf="$ROOT/profile/airootfs/etc/angelos/channels/$channel.conf"
[[ -r $conf ]] || die "Unknown channel: $channel ($conf missing)."

# shellcheck source=/dev/null
source "$conf"

case ${CHANNEL_SERVER:-} in
  ''|*angelos.invalid*|*example.com*|*example.org*|*placeholder*|*PLACEHOLDER*|*'<'*|*'>'*)
    die "Channel $channel has a placeholder repository URL; refusing to publish." ;;
esac
[[ ${CHANNEL_SIGLEVEL:-} == "Required DatabaseRequired" ]] ||
  die "Channel $channel must use SigLevel Required DatabaseRequired."

[[ -d $repo ]] || die "Repository directory missing: $repo (run 'make repo')."
package_count=$(find "$repo" -maxdepth 1 -name '*.pkg.tar.zst' | wc -l)
((package_count > 0)) || die "No packages in $repo."

# Every package and the database must be signed before publishing.
missing=0
while IFS= read -r package; do
  [[ -f ${package}.sig ]] || { printf '  unsigned package: %s\n' "$(basename "$package")" >&2; missing=1; }
done < <(find "$repo" -maxdepth 1 -name '*.pkg.tar.zst' | sort)
[[ -f $repo/angelos.db.tar.zst ]] || die "Missing $repo/angelos.db.tar.zst (run repo-add)."
[[ -f $repo/angelos.db.tar.zst.sig ]] || { printf '  unsigned database: angelos.db.tar.zst\n' >&2; missing=1; }
((missing == 0)) || die "Run 'tools/sign-repo.sh sign' before publishing."

stage="$ROOT/build/publish/$tag"
rm -rf "$stage"
mkdir -p "$stage"

# Flat release assets for pacman: packages, signatures and database copies.
find "$repo" -maxdepth 1 -type f \( -name '*.pkg.tar.zst' -o -name '*.pkg.tar.zst.sig' \) \
  -exec cp -t "$stage" -- {} +
for base in angelos.db angelos.files; do
  if [[ -f $repo/$base.tar.zst ]]; then
    cp "$repo/$base.tar.zst" "$stage/$base"
    cp "$repo/$base.tar.zst" "$stage/$base.tar.zst"
    if [[ -f $repo/$base.tar.zst.sig ]]; then
      cp "$repo/$base.tar.zst.sig" "$stage/$base.tar.zst.sig"
      cp "$repo/$base.tar.zst.sig" "$stage/$base.sig"
    fi
  fi
done

ln -sfn "$stage" "$ROOT/build/publish/$tag"
log "Channel:   $channel"
log "Release:   $slug tag $tag"
log "Server:    $CHANNEL_SERVER"
log "Assets:    $(find "$stage" -maxdepth 1 -type f | wc -l) files in build/publish/$tag"

if ((dry_run)); then
  find "$stage" -maxdepth 1 -type f -printf '  %f\n' | sort
  log "Dry run; nothing uploaded."
  exit 0
fi

command -v gh >/dev/null 2>&1 || die "GitHub CLI (gh) missing."

if ! gh release view "$tag" --repo "$slug" >/dev/null 2>&1; then
  gh release create "$tag" --repo "$slug" \
    --title "AngelOS! $channel channel" \
    --notes "Signed AngelOS! packages for the $channel update channel."
  log "Created release tag: $tag"
fi

gh release upload "$tag" --repo "$slug" --clobber "$stage"/*
log "Published: https://github.com/$slug/releases/download/$tag"
