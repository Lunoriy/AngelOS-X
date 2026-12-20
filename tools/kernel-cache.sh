#!/usr/bin/env bash
# shellcheck shell=bash
# =============================================================================
#  tools/kernel-cache.sh - kernel package cache bundle helpers
#
#  Sourced by tools/ci-iso-build.sh. Expects these variables from the caller:
#    WORK_ROOT          build directory (contains kernel/)
#    KERNEL_CACHE_DIR   directory that holds angelos-kernel-<fp>.tar.zst
#    BUILD_USER         non-root build user that owns the kernel packages
#    CACHE_RESULT_FILE  file that receives the cache result
#    CACHE_SCHEMA       bundle schema identifier
#
#  Bundle format: zstd-compressed tar archive with manifest.txt and the
#  linux-angel*.pkg.tar.zst packages. manifest.txt contains:
#    schema=angelos-kernel-cache-v1
#    fingerprint=<32 hex characters>
#    <sha256>  <package file name>
# =============================================================================

# Validate a cache bundle and copy its packages into $WORK_ROOT/kernel.
# Returns 1 when the bundle is not usable and writes the reason to
# $WORK_ROOT/kernel-cache-reason.txt.
restore_kernel_bundle() {
  local bundle=$1 fingerprint=$2
  local tmp
  tmp=$(mktemp -d "$WORK_ROOT/kernel-cache-restore.XXXXXX") || return 1
  local reason=""

  _validate() {
    local entry count extracted has_main has_headers i line sum name actual
    local -a lines=() names=()

    if ! tar --zstd -tf "$bundle" > "$tmp/list.txt" 2>/dev/null; then
      reason="bundle is not a readable zstd tar archive"
      return 1
    fi
    while IFS= read -r entry; do
      [[ -n $entry ]] || continue
      if [[ ! $entry =~ ^[A-Za-z0-9._+-]+$ ]]; then
        reason="unsafe bundle entry: $entry"
        return 1
      fi
      if [[ $entry != manifest.txt && ( $entry != linux-angel-*.pkg.tar.zst ) ]]; then
        reason="unexpected bundle entry: $entry"
        return 1
      fi
    done < "$tmp/list.txt"

    mkdir -p "$tmp/x"
    if ! tar --zstd -xf "$bundle" -C "$tmp/x" 2>/dev/null; then
      reason="bundle could not be extracted"
      return 1
    fi
    if [[ ! -s $tmp/x/manifest.txt ]]; then
      reason="bundle has no manifest.txt"
      return 1
    fi
    mapfile -t lines < "$tmp/x/manifest.txt"
    if (( ${#lines[@]} < 3 )); then
      reason="manifest is incomplete"
      return 1
    fi
    if [[ ${lines[0]} != "schema=$CACHE_SCHEMA" ]]; then
      reason="manifest schema mismatch: ${lines[0]}"
      return 1
    fi
    if [[ ${lines[1]} != "fingerprint=$fingerprint" ]]; then
      reason="manifest fingerprint mismatch: ${lines[1]}"
      return 1
    fi

    for (( i = 2; i < ${#lines[@]}; i++ )); do
      line=${lines[i]}
      if [[ ! $line =~ ^([0-9a-f]{64})\ \ ([A-Za-z0-9._+-]+)$ ]]; then
        reason="malformed manifest line: $line"
        return 1
      fi
      sum=${BASH_REMATCH[1]}
      name=${BASH_REMATCH[2]}
      if [[ ! -f $tmp/x/$name ]]; then
        reason="manifest lists a missing package: $name"
        return 1
      fi
      actual=$(sha256sum "$tmp/x/$name" | awk '{print $1}')
      if [[ $actual != "$sum" ]]; then
        reason="checksum mismatch for $name"
        return 1
      fi
      names+=("$name")
    done

    has_main=0
    has_headers=0
    count=0
    for name in "${names[@]}"; do
      case "$name" in
        linux-angel-headers-*.pkg.tar.zst) has_headers=1 ;;
        linux-angel-[0-9]*.pkg.tar.zst) has_main=1 ;;
        *) reason="unexpected package in manifest: $name"; return 1 ;;
      esac
      count=$((count + 1))
    done
    extracted=$(find "$tmp/x" -maxdepth 1 -type f ! -name manifest.txt | wc -l)
    if (( extracted != count )); then
      reason="bundle contains packages that are not in the manifest"
      return 1
    fi
    if (( has_main != 1 || has_headers != 1 )); then
      reason="bundle must contain linux-angel and linux-angel-headers"
      return 1
    fi
    return 0
  }

  if _validate; then
    rm -f "$WORK_ROOT"/kernel/linux-angel-*.pkg.tar.zst
    cp "$tmp/x"/*.pkg.tar.zst "$WORK_ROOT/kernel/" || { rm -rf "$tmp"; return 1; }
    chown "$BUILD_USER:$BUILD_USER" "$WORK_ROOT"/kernel/linux-angel-*.pkg.tar.zst 2>/dev/null || true
    rm -rf "$tmp"
    return 0
  fi
  printf '>>> Kernel cache bundle rejected: %s\n' "$reason" >&2
  printf '%s\n' "$reason" > "$WORK_ROOT/kernel-cache-reason.txt"
  rm -rf "$tmp"
  return 1
}

# Pack the freshly built packages into a cache bundle. Never fails the build.
create_kernel_bundle() {
  local fingerprint=$1 bundle=$2
  local -a pkgs=() names=()
  local tmp pkg name
  shopt -s nullglob
  pkgs=("$WORK_ROOT"/kernel/linux-angel-*.pkg.tar.zst)
  shopt -u nullglob
  if (( ${#pkgs[@]} < 2 )); then
    printf '>>> Warning: kernel cache bundle skipped (packages missing).\n' >&2
    return 1
  fi
  tmp=$(mktemp -d "$WORK_ROOT/kernel-bundle.XXXXXX") || return 1
  for pkg in "${pkgs[@]}"; do
    name=${pkg##*/}
    cp "$pkg" "$tmp/$name" || { rm -rf "$tmp"; return 1; }
    names+=("$name")
  done
  {
    printf 'schema=%s\n' "$CACHE_SCHEMA"
    printf 'fingerprint=%s\n' "$fingerprint"
    (cd "$tmp" && sha256sum "${names[@]}")
  } > "$tmp/manifest.txt" || { rm -rf "$tmp"; return 1; }
  mkdir -p "$KERNEL_CACHE_DIR" || { rm -rf "$tmp"; return 1; }
  if ! tar --zstd -cf "$bundle.tmp" -C "$tmp" manifest.txt "${names[@]}"; then
    rm -rf "$tmp" "$bundle.tmp"
    return 1
  fi
  mv -f "$bundle.tmp" "$bundle" || { rm -rf "$tmp" "$bundle.tmp"; return 1; }
  rm -rf "$tmp"
  return 0
}

write_cache_result() {
  local status=$1 fingerprint=$2 reason=${3:-}
  mkdir -p "$WORK_ROOT"
  {
    printf 'KERNEL_CACHE_STATUS=%q\n' "$status"
    printf 'KERNEL_CACHE_FINGERPRINT=%q\n' "$fingerprint"
    printf 'KERNEL_CACHE_REASON=%q\n' "$reason"
  } > "$CACHE_RESULT_FILE"
  if [[ -n ${GITHUB_OUTPUT:-} ]]; then
    {
      printf 'kernel_cache_status=%s\n' "$status"
      printf 'kernel_cache_fingerprint=%s\n' "$fingerprint"
      printf 'kernel_cache_reason=%s\n' "$reason"
    } >> "$GITHUB_OUTPUT"
  fi
}

# Kernel phase: restore a valid bundle for the fingerprint, or assemble the
# source and build the packages with makepkg. Uses begin_phase/end_phase/die
# from the caller.
kernel_phase() {
  [[ -d $WORK_ROOT/kernel && -f $WORK_ROOT/Makefile ]] ||
    die "WORK_ROOT is not prepared - run prepare first."
  local fingerprint=${KERNEL_FINGERPRINT:-}
  if [[ -z $fingerprint ]]; then
    fingerprint=$(bash "$WORK_ROOT/tools/kernel-fingerprint.sh" "$WORK_ROOT")
  fi
  [[ $fingerprint =~ ^[0-9a-f]{32}$ ]] ||
    die "Invalid kernel fingerprint: $fingerprint"
  local bundle="$KERNEL_CACHE_DIR/angelos-kernel-${fingerprint}.tar.zst"
  local status="" reason=""

  rm -f "$WORK_ROOT"/kernel/linux-angel-*.pkg.tar.zst "$WORK_ROOT/kernel-cache-reason.txt"

  if [[ -s $bundle ]]; then
    begin_phase "kernel packages (cache restore)"
    if restore_kernel_bundle "$bundle" "$fingerprint"; then
      status=hit
      printf '>>> Kernel cache hit: %s\n' "$bundle"
      end_phase
    else
      reason=$(cat "$WORK_ROOT/kernel-cache-reason.txt" 2>/dev/null || printf 'bundle validation failed')
      status=invalid
      printf '>>> Kernel cache invalid (%s); rebuilding.\n' "$reason" >&2
      # A restore hit cannot be overwritten in the same key; remove the local
      # copy so the rebuild writes a fresh local bundle.
      rm -f "$bundle"
      end_phase
    fi
  else
    status=miss
    reason="no bundle for fingerprint $fingerprint"
    printf '>>> Kernel cache miss: %s\n' "$reason"
  fi

  if [[ $status != hit ]]; then
    begin_phase "kernel source assembly"
    cd "$WORK_ROOT" || die "cannot enter $WORK_ROOT"
    bash kernel/source/assemble.sh
    ls -lh "$WORK_ROOT"/kernel/linux-*.tar.xz
    end_phase

    begin_phase "kernel packages (makepkg)"
    cd "$WORK_ROOT" || die "cannot enter $WORK_ROOT"
    runuser -u "$BUILD_USER" -- bash -c \
      "cd '$WORK_ROOT/kernel' && MAKEFLAGS='-j$(nproc)' makepkg -sf --cleanbuild --noconfirm"
    compgen -G "$WORK_ROOT/kernel/linux-angel-*.pkg.tar.zst" >/dev/null ||
      die "Kernel package build produced no package."
    ls -lh "$WORK_ROOT"/kernel/*.pkg.tar.zst
    # Free the assembled kernel source archive and the build tree; the packages
    # are built and the runner disk is small.
    rm -f "$WORK_ROOT"/kernel/linux-*.tar.xz
    rm -rf "$WORK_ROOT/kernel/src" "$WORK_ROOT/kernel/pkg"
    end_phase

    begin_phase "kernel cache bundle"
    if create_kernel_bundle "$fingerprint" "$bundle"; then
      printf '>>> Kernel cache bundle written: %s\n' "$bundle"
      ls -lh "$bundle"
    else
      printf '>>> Warning: kernel cache bundle was not written.\n' >&2
    fi
    end_phase
  fi

  write_cache_result "$status" "$fingerprint" "$reason"
}
