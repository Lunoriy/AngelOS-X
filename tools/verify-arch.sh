#!/usr/bin/env bash
# shellcheck shell=bash
# ============================================================================
#  tools/verify-arch.sh - Run static and packaging checks in an Arch environment
#
#  This script must run in an Arch Linux environment (for example the
#  archlinux:latest container in GitHub Actions). It does NOT build the ISO
#  and does NOT build the kernel.
#
#  Checks:
#    (a) every package name in profile/packages.x86_64 and the installer
#        package lists exists in the Arch sync repositories
#    (b) kernel/PKGBUILD, keyring/PKGBUILD and packages/angelos-suite/PKGBUILD
#        pass `makepkg --printsrcinfo`
#    (c) the kernel patch series applies to the vendored Linux source
#        (only when all source parts are present in the checkout)
#    (d) bash -n, zsh -n, lua syntax check and py_compile for all scripts,
#        plus the available tests (shell tests, tools/test-*.py)
#    (e) `make assets` (tools/make-branding.py) and a check of the generated
#        splash files
#    (f) a final report: what passed, what failed, what was skipped and why
#
#  Environment:
#    PACMAN=<cmd>   pacman binary to use (default: pacman; useful for tests)
#    VERIFY_TIMEOUT=<seconds>  timeout for long sub-steps (default: 600)
# ============================================================================
set -uo pipefail

ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
cd "$ROOT" || exit 1

PACMAN=${PACMAN:-pacman}
STEP_TIMEOUT=${VERIFY_TIMEOUT:-600}

# Packages that are intentionally not in the official Arch repositories.
# linux-angel is built from kernel/PKGBUILD in this repository.
# vencord is installed with the official upstream installer (see
# usr/share/angelos/install/extra-packages.tsv).
KNOWN_PSEUDO_PACKAGES=("linux-angel" "vencord")

PASS=0
FAIL=0
SKIP=0
declare -a REPORT_LINES=()

ok() {
  PASS=$((PASS + 1))
  REPORT_LINES+=("OK   | $*")
  printf '  [ OK ]   %s\n' "$*"
}

fail() {
  FAIL=$((FAIL + 1))
  REPORT_LINES+=("FAIL | $*")
  printf '  [FAIL]   %s\n' "$*"
}

skip() {
  SKIP=$((SKIP + 1))
  REPORT_LINES+=("SKIP | $*")
  printf '  [SKIP]   %s\n' "$*"
}

section() {
  printf '\n== %s ==\n' "$*"
}

is_known_pseudo() {
  local candidate=$1 entry
  for entry in "${KNOWN_PSEUDO_PACKAGES[@]}"; do
    [[ $candidate == "$entry" ]] && return 0
  done
  return 1
}

# ---------------------------------------------------------------------------
# (a) Package lists against the Arch sync repositories
# ---------------------------------------------------------------------------
check_packages() {
  section "Package lists (Arch repositories)"
  local -a list_files=()
  local -A pkg_sources=()
  local -a sorted_pkgs=()
  local list_file line stripped pkg name existing

  if [[ -f profile/packages.x86_64 ]]; then
    list_files+=(profile/packages.x86_64)
  else
    fail "profile/packages.x86_64 is missing"
  fi

  local install_dir=packages/angelos-suite/rootfs/usr/share/angelos/install
  if [[ -d $install_dir ]]; then
    while IFS= read -r existing; do
      list_files+=("$existing")
    done < <(find "$install_dir" -maxdepth 1 -type f \
      \( -name 'packages*' -o -name 'extra-packages*' \) | sort)
  fi

  if ((${#list_files[@]} == 0)); then
    fail "no package lists found"
    return
  fi

  for list_file in "${list_files[@]}"; do
    line=0
    while IFS= read -r stripped || [[ -n $stripped ]]; do
      line=$((line + 1))
      stripped=${stripped%%#*}
      stripped=${stripped#"${stripped%%[![:space:]]*}"}
      stripped=${stripped%"${stripped##*[![:space:]]}"}
      [[ -z $stripped ]] && continue
      if [[ $list_file == *extra-packages* ]]; then
        pkg=${stripped%%$'\t'*}
        pkg=${pkg%"${pkg##*[![:space:]]}"}
      else
        pkg=${stripped%%[[:space:]]*}
      fi
      [[ -z $pkg ]] && continue
      if [[ -z ${pkg_sources[$pkg]:-} ]]; then
        pkg_sources[$pkg]="$list_file:$line"
      else
        pkg_sources[$pkg]="${pkg_sources[$pkg]}, $list_file:$line"
      fi
    done < "$list_file"
    printf '  list: %s\n' "$list_file"
  done

  mapfile -t sorted_pkgs < <(printf '%s\n' "${!pkg_sources[@]}" | sort)
  if ((${#sorted_pkgs[@]} == 0)); then
    fail "package lists contain no entries"
    return
  fi

  if ! command -v "$PACMAN" >/dev/null 2>&1; then
    fail "pacman not found ($PACMAN); cannot check ${#sorted_pkgs[@]} package names"
    return
  fi

  # Refresh the sync databases. If this fails, pacman -Si can still work
  # against databases that are already present in the container.
  if timeout "$STEP_TIMEOUT" "$PACMAN" -Sy --noconfirm >/dev/null 2>&1; then
    ok "pacman -Sy refreshed the sync databases"
  else
    fail "pacman -Sy failed (no network or bad mirror)"
  fi

  local -a missing=()
  local -a allowed=()
  local count=0
  for pkg in "${sorted_pkgs[@]}"; do
    count=$((count + 1))
    if "$PACMAN" -Si "$pkg" >/dev/null 2>&1 ||
       "$PACMAN" -Sp --print-format '%n' "$pkg" >/dev/null 2>&1; then
      continue
    fi
    if is_known_pseudo "$pkg"; then
      allowed+=("$pkg (${pkg_sources[$pkg]})")
    else
      missing+=("$pkg (${pkg_sources[$pkg]})")
    fi
  done

  printf '  checked %d unique package names from %d list file(s)\n' \
    "$count" "${#list_files[@]}"

  local item
  for item in "${allowed[@]}"; do
    ok "known non-repo package allowed: $item"
  done

  if ((${#missing[@]} == 0)); then
    ok "all package names exist in the Arch repositories (${count} checked)"
  else
    for item in "${missing[@]}"; do
      fail "package not found in Arch repositories: $item"
    done
    printf '  missing packages: %d\n' "${#missing[@]}"
  fi
}

# ---------------------------------------------------------------------------
# (b) PKGBUILD syntax check via makepkg --printsrcinfo
# ---------------------------------------------------------------------------
MKS_USER=""

prepare_makepkg_user() {
  # makepkg refuses to run as root. Create an unprivileged helper user once.
  if ((EUID != 0)); then
    return 0
  fi
  if id archverify >/dev/null 2>&1; then
    MKS_USER=archverify
  elif command -v useradd >/dev/null 2>&1; then
    if useradd -m -s /bin/bash archverify >/dev/null 2>&1; then
      MKS_USER=archverify
    fi
  fi
  [[ -n $MKS_USER ]]
}

run_as_makepkg_user() {
  local dir=$1
  shift
  if ((EUID != 0)); then
    (cd "$dir" && timeout "$STEP_TIMEOUT" "$@")
  elif [[ -n $MKS_USER ]]; then
    (cd "$dir" && timeout "$STEP_TIMEOUT" runuser -u "$MKS_USER" -- "$@")
  else
    return 127
  fi
}

check_pkgbuilds() {
  section "PKGBUILD syntax (makepkg --printsrcinfo)"
  local dir tmp out rc
  for dir in kernel keyring packages/angelos-suite; do
    if [[ ! -f $dir/PKGBUILD ]]; then
      skip "$dir/PKGBUILD not present"
      continue
    fi
    if ! bash -n "$dir/PKGBUILD"; then
      fail "$dir/PKGBUILD failed bash -n"
      continue
    fi
    if ! command -v makepkg >/dev/null 2>&1; then
      skip "$dir/PKGBUILD: makepkg not installed (needs base-devel)"
      continue
    fi
    tmp=$(mktemp -d)
    if [[ $dir == packages/angelos-suite ]]; then
      # This PKGBUILD reads ../../VERSION and installs rootfs/ next to it.
      mkdir -p "$tmp/packages/angelos-suite"
      cp -p VERSION "$tmp/"
      find "$dir" -maxdepth 1 -type f -size -2M -exec cp -p {} "$tmp/packages/angelos-suite/" \;
      tmp="$tmp/packages/angelos-suite"
    else
      # makepkg checks referenced files such as the install script, so copy the
      # package files (skip large source archives) next to the PKGBUILD.
      find "$dir" -maxdepth 1 -type f -size -2M -exec cp -p {} "$tmp/" \;
    fi
    if ((EUID == 0)); then
      if ! prepare_makepkg_user; then
        rm -rf "$tmp"
        skip "$dir/PKGBUILD: cannot create unprivileged user for makepkg"
        continue
      fi
      chown -R "$MKS_USER" "$tmp"
    fi
    out=$(run_as_makepkg_user "$tmp" makepkg --printsrcinfo 2>&1)
    rc=$?
    rm -rf "$tmp"
    if ((rc != 0)); then
      fail "$dir/PKGBUILD: makepkg --printsrcinfo failed (rc=$rc): $(printf '%s' "$out" | tail -n 3 | tr '\n' ' ')"
    elif ! grep -q '^pkgbase = ' <<<"$out"; then
      fail "$dir/PKGBUILD: makepkg --printsrcinfo did not print a pkgbase"
    else
      ok "$dir/PKGBUILD: makepkg --printsrcinfo succeeded"
    fi
  done
}

# ---------------------------------------------------------------------------
# (c) Kernel patch series against the vendored Linux source (offline)
# ---------------------------------------------------------------------------
check_kernel_patches() {
  section "Kernel patches (offline)"
  local pkgbuild=kernel/PKGBUILD
  local version expected tmp parts=()
  local patch patches=() src status

  if [[ ! -f $pkgbuild ]]; then
    skip "kernel/PKGBUILD not present"
    return
  fi
  if ! command -v patch >/dev/null 2>&1; then
    skip "patch not installed"
    return
  fi

  version=$(sed -n 's/^pkgver=\(.*\)$/\1/p' "$pkgbuild" | head -n 1)
  expected=$(sed -n "s/^sha256sums=('\([0-9a-f]\{64\}\)'.*/\1/p" "$pkgbuild" | head -n 1)
  if [[ -z $version || -z $expected ]]; then
    fail "cannot read pkgver or source checksum from kernel/PKGBUILD"
    return
  fi

  # Sort the parts: compgen -G does not guarantee lexical order
  # (00, 01, 02, 03 is required to rebuild the archive).
  mapfile -t parts < <(compgen -G "kernel/source/linux-${version}.tar.xz.part-*" | sort || true)
  if ((${#parts[@]} != 4)); then
    skip "kernel patches: expected 4 source parts for Linux ${version}, found ${#parts[@]} (source archive not in checkout)"
    return
  fi

  tmp=$(mktemp -d)
  printf '  assembling %d source parts ...\n' "${#parts[@]}"
  if ! cat -- "${parts[@]}" > "$tmp/linux.tar.xz"; then
    rm -rf "$tmp"
    fail "could not assemble kernel source archive"
    return
  fi

  local actual
  actual=$(sha256sum "$tmp/linux.tar.xz" | awk '{print $1}')
  if [[ $actual != "$expected" ]]; then
    rm -rf "$tmp"
    fail "assembled kernel source checksum mismatch (expected $expected, got $actual)"
    return
  fi
  ok "kernel source archive checksum matches kernel/PKGBUILD (Linux ${version})"

  if ! tar -xJf "$tmp/linux.tar.xz" -C "$tmp" \
      "linux-${version}/init/main.c" \
      "linux-${version}/drivers/gpu/drm/i915/display/intel_dp.c" \
      "linux-${version}/kernel/fork.c" 2>"$tmp/tar.err"; then
    rm -rf "$tmp"
    fail "could not extract touched files from kernel source: $(tail -n 2 "$tmp/tar.err" 2>/dev/null | tr '\n' ' ')"
    return
  fi
  mv "$tmp/linux-${version}" "$tmp/src"
  rm -f "$tmp/linux.tar.xz" "$tmp/tar.err"

  while IFS= read -r patch; do
    patches+=("$patch")
  done < <(
    shopt -s nullglob
    for patch in "$ROOT"/kernel/[0-9][0-9][0-9][0-9]-*.patch \
                   "$ROOT"/kernel/patches/*.patch; do
      [[ -f $patch ]] && printf '%s\n' "$patch"
    done
  )
  if ((${#patches[@]} == 0)); then
    rm -rf "$tmp"
    skip "no kernel patches found"
    return
  fi

  status=0
  for patch in "${patches[@]}"; do
    if (cd "$tmp/src" && patch -Np1 --silent < "$patch"); then
      ok "patch applies: ${patch#"$ROOT"/}"
    else
      fail "patch does not apply: ${patch#"$ROOT"/}"
      status=1
    fi
  done
  rm -rf "$tmp"
  if ((status == 0)); then
    ok "all ${#patches[@]} kernel patches apply cleanly to Linux ${version}"
  fi
}

# ---------------------------------------------------------------------------
# (d) Syntax checks and existing tests
# ---------------------------------------------------------------------------
collect_files() {
  # Collect regular files matching the given find expression, skipping
  # generated and VCS directories.
  find . \
    \( -path ./.git -o -path ./build -o -path ./out -o -path ./work \
       -o -path ./profile/repo -o -path ./profile/airootfs/usr/share/angelos/repo \
       -o -path '*/__pycache__' \) -prune -o \
    -type f "$@" -print | sort
}

check_bash_syntax() {
  section "Shell syntax (bash -n)"
  local file bad=0 count=0
  while IFS= read -r file; do
    count=$((count + 1))
    if ! bash -n "$file" 2>/tmp/verify-bash.err; then
      bad=$((bad + 1))
      fail "bash -n failed: $file: $(tail -n 1 /tmp/verify-bash.err)"
    fi
  done < <(collect_files -name '*.sh')
  rm -f /tmp/verify-bash.err
  ((bad == 0)) && ok "bash -n passed for $count file(s)"
}

check_zsh_syntax() {
  section "Zsh syntax (zsh -n)"
  if ! command -v zsh >/dev/null 2>&1; then
    skip "zsh not installed; zsh -n skipped"
    return
  fi
  local file bad=0 count=0
  while IFS= read -r file; do
    count=$((count + 1))
    if ! zsh -n "$file" 2>/tmp/verify-zsh.err; then
      bad=$((bad + 1))
      fail "zsh -n failed: $file: $(tail -n 1 /tmp/verify-zsh.err)"
    fi
  done < <(
    {
      collect_files -name '*.zsh'
      collect_files -path './packages/angelos-suite/rootfs/etc/zsh/*' ! -name '.gitkeep'
      collect_files -path './packages/angelos-suite/rootfs/etc/skel/*' \( -name '.zshrc' -o -name '.zshenv' -o -name '.zprofile' \)
    } | sort -u
  )
  rm -f /tmp/verify-zsh.err
  ((bad == 0)) && ok "zsh -n passed for $count file(s)"
}

check_lua_syntax() {
  section "Lua syntax (luac -p)"
  local lua_bin="" file bad=0 count=0
  if command -v luac >/dev/null 2>&1; then
    lua_bin=luac
  elif command -v luac5.4 >/dev/null 2>&1; then
    lua_bin=luac5.4
  elif command -v luac5.3 >/dev/null 2>&1; then
    lua_bin=luac5.3
  fi
  if [[ -z $lua_bin ]] && ! command -v lua >/dev/null 2>&1; then
    skip "no lua/luac installed; lua syntax check skipped"
    return
  fi
  while IFS= read -r file; do
    count=$((count + 1))
    if [[ -n $lua_bin ]]; then
      if ! "$lua_bin" -p "$file" 2>/tmp/verify-lua.err; then
        bad=$((bad + 1))
        fail "lua syntax failed: $file: $(tail -n 1 /tmp/verify-lua.err)"
      fi
    else
      if ! lua -e 'assert(loadfile(arg[1]))' -- "$file" 2>/tmp/verify-lua.err; then
        bad=$((bad + 1))
        fail "lua syntax failed: $file: $(tail -n 1 /tmp/verify-lua.err)"
      fi
    fi
  done < <(collect_files -name '*.lua')
  rm -f /tmp/verify-lua.err
  ((bad == 0)) && ok "lua syntax passed for $count file(s)"
}

check_python_syntax() {
  section "Python syntax (py_compile)"
  local file bad=0 count=0
  while IFS= read -r file; do
    count=$((count + 1))
    if ! python3 -m py_compile "$file" 2>/tmp/verify-py.err; then
      bad=$((bad + 1))
      fail "py_compile failed: $file: $(tail -n 1 /tmp/verify-py.err)"
    fi
  done < <(collect_files -name '*.py')
  rm -f /tmp/verify-py.err
  ((bad == 0)) && ok "py_compile passed for $count file(s)"
}

run_test_file() {
  local label=$1 script=$2
  local out rc
  out=$(timeout "$STEP_TIMEOUT" python3 "$script" 2>&1)
  rc=$?
  if ((rc == 0)); then
    ok "test passed: $label"
  else
    fail "test failed: $label (rc=$rc): $(printf '%s' "$out" | tail -n 3 | tr '\n' ' ')"
  fi
}

check_tests() {
  section "Existing tests"
  local suite_root=packages/angelos-suite/rootfs
  local shell_test=$suite_root/usr/share/angelos/shell/tests/test_shell.py
  if [[ -f $shell_test ]]; then
    if [[ -f $suite_root/usr/share/angelos/shell/wingline.py ]]; then
      run_test_file "$shell_test" "$shell_test"
    else
      skip "$shell_test: shell modules missing"
    fi
  else
    skip "shell test not present"
  fi

  local file found=0
  while IFS= read -r file; do
    found=1
    run_test_file "$file" "$file"
  done < <(compgen -G "tools/test-*.py" || true)
  while IFS= read -r file; do
    found=1
    run_test_file "$file" "$file"
  done < <(compgen -G "tests/test_*.py" || true)
  if ((found == 0)); then
    skip "no tools/test-*.py or tests/test_*.py present"
  fi
}

# ---------------------------------------------------------------------------
# (e) Branding and splash assets
# ---------------------------------------------------------------------------
check_rgba_file() {
  local file=$1 label=$2 magic size dims width height
  if [[ ! -s $file ]]; then
    fail "$label missing or empty: $file"
    return
  fi
  size=$(wc -c < "$file")
  magic=$(head -c 4 "$file")
  if [[ $magic != "ANGR" ]]; then
    fail "$label has wrong magic: $file"
    return
  fi
  dims=$(od -An -tu4 -j4 -N8 --endian=little "$file" 2>/dev/null | tr -s ' ' | sed 's/^ //')
  width=${dims%% *}
  height=${dims##* }
  if [[ -z ${width:-} || -z ${height:-} || $width -eq 0 || $height -eq 0 ]]; then
    fail "$label has invalid header: $file"
    return
  fi
  ok "$label ok: $file (${width}x${height}, ${size} bytes)"
}

check_assets() {
  section "Branding and splash assets (make assets)"
  local did_generate=0

  if [[ ! -f tools/make-branding.py ]]; then
    skip "tools/make-branding.py not present"
  elif [[ ! -f branding/boot-splash.png ]]; then
    skip "branding/boot-splash.png not present; cannot run make assets"
  elif ! command -v python3 >/dev/null 2>&1; then
    skip "python3 not installed; cannot run make assets"
  else
    local out rc
    out=$(timeout "$STEP_TIMEOUT" python3 tools/make-branding.py 2>&1)
    rc=$?
    if ((rc != 0)); then
      fail "make assets failed (rc=$rc): $(printf '%s' "$out" | tail -n 3 | tr '\n' ' ')"
    else
      ok "make assets succeeded (python3 tools/make-branding.py)"
      did_generate=1
    fi
  fi

  local theme
  local -a themes=(minimal dark-angel technical-hud)
  local splash_root=profile/airootfs/usr/share/angelos/splash
  local missing=0
  for theme in "${themes[@]}"; do
    if [[ ! -e "$splash_root/$theme/banner.rgba" || ! -e "$splash_root/$theme/logo.rgba" ]]; then
      missing=$((missing + 1))
    fi
  done
  if ((missing == ${#themes[@]})) && ((did_generate == 0)); then
    skip "splash .rgba files are not present (generated by make assets)"
    return
  fi

  for theme in "${themes[@]}"; do
    check_rgba_file "$splash_root/$theme/banner.rgba" "splash banner ($theme)"
    check_rgba_file "$splash_root/$theme/logo.rgba" "splash logo ($theme)"
  done

  local branding_file
  for branding_file in branding/angelos-logo.png branding/angelos-wordmark.png \
                      branding/boot-splash-preview.png; do
    if [[ -s $branding_file ]]; then
      ok "branding output present: $branding_file"
    else
      fail "branding output missing or empty: $branding_file"
    fi
  done
}

# ---------------------------------------------------------------------------
# Run all checks and print the report
# ---------------------------------------------------------------------------
printf 'AngelOS! Arch verification\n'
printf 'Repository: %s\n' "$ROOT"
printf 'Date (UTC): %s\n' "$(date -u '+%Y-%m-%d %H:%M:%S')"

check_packages
check_pkgbuilds
check_kernel_patches
check_bash_syntax
check_zsh_syntax
check_lua_syntax
check_python_syntax
check_tests
check_assets

section "Verification report"
printf 'Passed: %d  Failed: %d  Skipped: %d\n' "$PASS" "$FAIL" "$SKIP"
printf '%s\n' "${REPORT_LINES[@]}"
printf '\nNot covered by this run:\n'
printf '  - full ISO build (mkarchiso)\n'
printf '  - kernel and package builds (make kernel, makepkg builds)\n'
printf '  - media generation (make media, needs ffmpeg and numpy)\n'
printf '  - hardware, boot and desktop runtime tests\n'

if ((FAIL > 0)); then
  printf '\nRESULT: FAILED (%d failure(s))\n' "$FAIL"
  exit 1
fi
printf '\nRESULT: OK\n'
