#!/usr/bin/env bash
# shellcheck shell=bash
# Regression tests for the AngelOS! shell/system front ends that run without
# Arch or a desktop session: `angel`, `angel-boot-video`, the desktop tool
# wrappers, the bar/launcher/VLC starters and the installer copy list.
# External tools (mpv, grim, ...) are replaced with small stubs.
set -uo pipefail

ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
# The suite ships as package angelos-suite from this source tree.
SUITE="$ROOT/packages/angelos-suite/rootfs"
PROFILE="$ROOT/profile/airootfs"
BIN="$SUITE/usr/local/bin"
SHARE="$SUITE/usr/share/angelos"
TOOLS="$SHARE/tools"
CORE="$TOOLS/angel-core"
INSTALL_CORE="$TOOLS/angelos-install-core"
INSTALL_STEPS="$TOOLS/angelos-install-steps.sh"
BOOTVIDEO="$BIN/angel-boot-video"

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
stubs="$tmp/stubs"
mkdir -p "$stubs"

passed=0 failed=0 skipped=0
ok()   { passed=$((passed + 1)); printf 'ok   %s\n' "$1"; }
bad()  { failed=$((failed + 1)); printf 'FAIL %s: %s\n' "$1" "$2" >&2; }
skip() { skipped=$((skipped + 1)); printf 'SKIP %s: %s\n' "$1" "$2"; }

check_eq() { # name expected actual
  if [[ $3 == "$2" ]]; then ok "$1"; else bad "$1" "expected '$2', got '$3'"; fi
}
check_rc() { # name expected actual
  if [[ $3 == "$2" ]]; then ok "$1"; else bad "$1" "expected exit $2, got $3"; fi
}
check_contains() { # name needle haystack
  if [[ $3 == *"$2"* ]]; then ok "$1"; else bad "$1" "missing '$2' in: $3"; fi
}

test_angel_files_wrapper() {
  local wrap="$BIN/angel-files" out rc
  local d="$tmp/angel-files"
  local bin="$d/bin" home="$d/home" log="$d/kitty.log"
  mkdir -p "$bin" "$home/Downloads"
  echo hello > "$home/marker-file.txt"

  cat > "$bin/kitty" <<'EOF'
#!/usr/bin/env bash
printf '%s\n' "$@" > "$FAKE_KITTY_LOG"
while [ "$#" -gt 0 ]; do
  if [ "$1" = "-e" ]; then shift; break; fi
  shift
done
exec "$@"
EOF
  cat > "$bin/yazi" <<'EOF'
#!/usr/bin/env bash
printf 'yazi-args:%s\n' "$*"
printf 'yazi-term:%s %s %s\n' "$TERM" "$COLORTERM" "$TERM_PROGRAM"
EOF
  chmod +x "$bin/kitty" "$bin/yazi"

  out=$(env HOME="$home" ANGEL_FILES_KITTY="$bin/kitty" ANGEL_FILES_YAZI="$bin/yazi" \
    FAKE_KITTY_LOG="$log" "$wrap" "~/Downloads" 2>"$tmp/err"); rc=$?
  check_rc "angel-files launch exit" 0 "$rc"
  if grep -qx -- '--class' "$log" && grep -qx -- 'angel-files' "$log"; then
    ok "angel-files opens kitty with window class angel-files"
  else
    bad "angel-files window class" "kitty args: $(tr '\n' ' ' < "$log")"
  fi
  check_contains "angel-files opens yazi in the start path" \
    "yazi-args:$home/Downloads" "$out"
  check_contains "angel-files sets terminal features for yazi" \
    "yazi-term:xterm-kitty truecolor kitty" "$out"

  out=$(env HOME="$home" ANGEL_FILES_KITTY="$bin/kitty" ANGEL_FILES_YAZI="$d/missing-yazi" \
    FAKE_KITTY_LOG="$log" "$wrap" 2>"$tmp/err"); rc=$?
  check_rc "angel-files fallback without yazi exit" 0 "$rc"
  check_contains "angel-files fallback message" "yazi is not installed" "$(cat "$tmp/err")"
  check_contains "angel-files fallback lists the directory" "marker-file.txt" "$out"

  out=$(env HOME="$home" ANGEL_FILES_KITTY="$bin/kitty" ANGEL_FILES_YAZI="$bin/yazi" \
    FAKE_KITTY_LOG="$log" "$wrap" "$d/no-such-dir" 2>"$tmp/err"); rc=$?
  check_rc "angel-files missing directory exit" 2 "$rc"
  check_contains "angel-files missing directory message" "not a directory" "$(cat "$tmp/err")"
}

test_boot_verify_tool() {
  local out rc
  out=$(GITHUB_STEP_SUMMARY= python3 "$ROOT/tools/test-boot-verify.py" 2>&1); rc=$?
  check_rc "boot-verify offline tests exit" 0 "$rc"
  check_contains "boot-verify offline tests summary" "OK" "$out"

  out=$(GITHUB_STEP_SUMMARY= python3 "$ROOT/tools/boot-verify.py" --dry-run \
    --out "$tmp/boot-verify-out" 2>&1); rc=$?
  check_rc "boot-verify --dry-run exit" 0 "$rc"
  check_contains "boot-verify --dry-run headless plan" "-nographic" "$out"
}

test_file_modes() {
  local f missing=()
  for f in "$BIN"/* "$CORE"; do
    [[ -f $f ]] || continue
    [[ -x $f ]] || missing+=("${f#"$ROOT"/}")
  done
  if ((${#missing[@]} == 0)); then
    ok "all /usr/local/bin entries and angel-core are executable"
  else
    bad "file modes" "not executable: ${missing[*]}"
  fi
  for f in "$BIN/angel" "$BIN/angelos-install" "$BIN/angel-boot-video" \
           "$CORE" "$INSTALL_CORE"; do
    if bash -n "$f"; then
      ok "bash -n ${f#"$ROOT"/}"
    else
      bad "bash -n ${f#"$ROOT"/}" "syntax error"
    fi
  done
}

test_angel_frontend() {
  local out rc

  out=$(ANGELOS_CLI_CORE="$tmp/no-core" "$BIN/angel" version 2>"$tmp/err"); rc=$?
  check_rc "angel missing core exit" 1 "$rc"
  check_contains "angel missing core message" "missing CLI core" "$(cat "$tmp/err")"

  cat > "$stubs/fake-core" <<'EOF'
#!/usr/bin/env bash
printf 'core:%s\n' "$*" >> "$CALL_LOG"
printf 'core-output:%s\n' "$*"
exit "${CORE_RC:-0}"
EOF
  chmod +x "$stubs/fake-core"
  : > "$tmp/calls"
  out=$(ANGELOS_CLI_CORE="$stubs/fake-core" CALL_LOG="$tmp/calls" CORE_RC=7 \
    "$BIN/angel" status --brief 2>"$tmp/err"); rc=$?
  check_rc "angel forwards core exit code" 7 "$rc"
  check_contains "angel forwards core stdout" "core-output:status --brief" "$out"
  check_eq "angel forwards core arguments" "core:status --brief" "$(cat "$tmp/calls")"

  out=$(ANGELOS_CLI_CORE="$CORE" "$BIN/angel" help 2>"$tmp/err"); rc=$?
  check_rc "angel help exit" 0 "$rc"
  check_contains "angel help rewrites vlc line" \
    "  angel vlc [file|URL]      VLC with the AngelOS glass interface" "$out"

  cat > "$stubs/angel-vlc" <<'EOF'
#!/usr/bin/env bash
printf 'vlc:%s\n' "$*" >> "$CALL_LOG"
exit 9
EOF
  chmod +x "$stubs/angel-vlc"
  : > "$tmp/calls"
  out=$(PATH="$stubs:$PATH" ANGELOS_CLI_CORE="$tmp/no-core" CALL_LOG="$tmp/calls" \
    "$BIN/angel" vlc "a b.mkv" --volume 3 2>"$tmp/err"); rc=$?
  check_rc "angel vlc dispatch exit" 9 "$rc"
  check_eq "angel vlc dispatch arguments" "vlc:a b.mkv --volume 3" "$(cat "$tmp/calls")"

  if [[ -x /usr/local/bin/angel-shot && -x /usr/local/bin/angel-record \
        && -x /usr/local/bin/angel-clip ]]; then
    out=$(ANGELOS_CLI_CORE="$tmp/no-core" "$BIN/angel" shot --help 2>"$tmp/err"); rc=$?
    check_rc "angel screenshot dispatch exit" 0 "$rc"
    check_contains "angel screenshot help" "Capture the screen" "$out"
    out=$("$BIN/angel" record --help 2>"$tmp/err"); rc=$?
    check_rc "angel record dispatch exit" 0 "$rc"
    out=$("$BIN/angel" clip --help 2>"$tmp/err"); rc=$?
    check_rc "angel clip dispatch exit" 0 "$rc"
  else
    skip "angel shot/record/clip dispatch" \
      "requires installed /usr/local/bin/angel-{shot,record,clip}"
  fi
}

test_installer_frontend() {
  local out rc

  out=$(ANGELOS_INSTALL_CORE="$tmp/no-install" "$BIN/angelos-install" --help 2>"$tmp/err"); rc=$?
  check_rc "angelos-install missing core exit" 1 "$rc"
  check_contains "angelos-install missing core message" \
    "missing installer core" "$(cat "$tmp/err")"

  cat > "$stubs/fake-install" <<'EOF'
#!/usr/bin/env bash
printf 'install:%s\n' "$*" >> "$CALL_LOG"
exit "${CORE_RC:-0}"
EOF
  chmod +x "$stubs/fake-install"
  : > "$tmp/calls"
  out=$(ANGELOS_INSTALL_CORE="$stubs/fake-install" CALL_LOG="$tmp/calls" CORE_RC=4 \
    "$BIN/angelos-install" --dry-run --disk /dev/sda 2>"$tmp/err"); rc=$?
  check_rc "angelos-install forwards core exit code" 4 "$rc"
  check_eq "angelos-install forwards core arguments" "install:--dry-run --disk /dev/sda" \
    "$(cat "$tmp/calls")"
}

bv_env() { # dir args...
  local d=$1
  shift
  env ANGEL_BOOT_CONF="$d/boot.conf" \
      ANGEL_BOOT_VIDEO_CONF="$d/boot-video.conf" \
      ANGELBOOT_CMDLINE_FILE="$d/cmdline" \
      ANGELBOOT_VIDEO_DRM="$d/drm" \
      MPV="$d/mpv" MOCK_LOG="$d/mpv.log" MOCK_RC="${MOCK_RC:-0}" \
      "$BOOTVIDEO" "$@"
}

bv_make_ready() { # dir [fallback]
  local d=$1 fallback=${2:-on}
  mkdir -p "$d"
  echo videodata > "$d/asset.mp4"
  : > "$d/drm"
  : > "$d/cmdline"
  printf 'BOOT_VIDEO=on\nBOOT_VIDEO_FILE=%s\nBOOT_VIDEO_FALLBACK=%s\n' \
    "$d/asset.mp4" "$fallback" > "$d/boot-video.conf"
  cat > "$d/mpv" <<'EOF'
#!/usr/bin/env bash
printf '%s\n' "$@" > "$MOCK_LOG"
exit "${MOCK_RC:-0}"
EOF
  chmod +x "$d/mpv"
}

test_boot_video() {
  local out rc d

  d="$tmp/bv-default"
  mkdir -p "$d"
  out=$(bv_env "$d" --mode 2>"$tmp/err"); rc=$?
  check_rc "boot-video default mode exit" 0 "$rc"
  check_eq "boot-video default mode" "splash" "$out"
  bv_env "$d" --splash >/dev/null 2>&1; check_rc "boot-video --splash on splash" 0 "$?"
  bv_env "$d" --selected >/dev/null 2>&1; check_rc "boot-video --selected on splash" 1 "$?"
  bv_env "$d" --check >/dev/null 2>&1; check_rc "boot-video --check on splash" 1 "$?"
  out=$(bv_env "$d" play 2>"$tmp/err"); rc=$?
  check_rc "boot-video play on splash exit" 0 "$rc"
  check_contains "boot-video play on splash note" "static AngelBoot splash stays active" \
    "$(cat "$tmp/err")"
  [[ ! -e $d/mpv.log ]] && ok "boot-video does not call mpv on splash" \
    || bad "boot-video splash" "mpv was called"

  d="$tmp/bv-ready"
  bv_make_ready "$d"
  out=$(bv_env "$d" --mode 2>"$tmp/err"); rc=$?
  check_eq "boot-video ready mode" "video" "$out"
  bv_env "$d" --selected >/dev/null 2>&1; check_rc "boot-video --selected on video" 0 "$?"
  bv_env "$d" --splash >/dev/null 2>&1; check_rc "boot-video --splash on video" 1 "$?"
  bv_env "$d" --check >/dev/null 2>&1; check_rc "boot-video --check on video" 0 "$?"
  out=$(bv_env "$d" --status 2>"$tmp/err"); rc=$?
  check_rc "boot-video --status exit" 0 "$rc"
  check_contains "boot-video status playable" "playable: yes" "$out"
  check_contains "boot-video status asset" "asset exists: yes" "$out"
  check_contains "boot-video status drm" "drm node: $d/drm (found)" "$out"
  out=$(bv_env "$d" play 2>"$tmp/err"); rc=$?
  check_rc "boot-video play exit" 0 "$rc"
  local expected
  expected=$(cat <<EOF
--vo=drm
--drm-device=$d/drm
--no-config
--fs
--really-quiet
--no-osc
--no-input-default-bindings
--no-terminal
--keep-open=no
--length=20
--no-audio
--
$d/asset.mp4
EOF
)
  check_eq "boot-video mpv arguments" "$expected" "$(cat "$d/mpv.log")"

  out=$(bv_env "$d" --bogus 2>"$tmp/err"); rc=$?
  check_rc "boot-video unknown option exit" 2 "$rc"
  check_contains "boot-video unknown option message" "Unknown option: --bogus" "$(cat "$tmp/err")"
  out=$(bv_env "$d" --help 2>"$tmp/err"); rc=$?
  check_rc "boot-video --help exit" 0 "$rc"
  check_contains "boot-video --help text" "angel-boot-video" "$out"

  # Installer and recovery modes never play the video, even when it is ready.
  for mode in installer recovery; do
    d="$tmp/bv-$mode"
    bv_make_ready "$d"
    printf 'quiet angelos.boot=%s\n' "$mode" > "$d/cmdline"
    out=$(bv_env "$d" --mode 2>"$tmp/err"); rc=$?
    check_eq "boot-video $mode mode" "splash" "$out"
    bv_env "$d" --check >/dev/null 2>&1; check_rc "boot-video $mode --check" 1 "$?"
    out=$(bv_env "$d" --status 2>"$tmp/err")
    check_contains "boot-video $mode status playable" "playable: no" "$out"
    check_contains "boot-video $mode status reason" "installer/recovery boot mode" "$out"
    out=$(bv_env "$d" play 2>"$tmp/err"); rc=$?
    check_rc "boot-video $mode play exit" 0 "$rc"
    [[ ! -e $d/mpv.log ]] && ok "boot-video $mode does not call mpv" \
      || bad "boot-video $mode" "mpv was called"
  done

  # BOOT_VIDEO=off wins over a ready asset.
  d="$tmp/bv-off"
  mkdir -p "$d"
  echo videodata > "$d/asset.mp4"
  : > "$d/drm"
  : > "$d/cmdline"
  printf 'BOOT_VIDEO=off\nBOOT_VIDEO_FILE=%s\n' "$d/asset.mp4" > "$d/boot-video.conf"
  out=$(bv_env "$d" --mode 2>"$tmp/err"); rc=$?
  check_eq "boot-video disabled mode" "splash" "$out"
  out=$(bv_env "$d" --status 2>"$tmp/err")
  check_contains "boot-video disabled reason" "video disabled (BOOT_VIDEO=off)" "$out"

  # boot-video.conf overrides boot.conf for file, falls back for missing keys.
  d="$tmp/bv-config"
  bv_make_ready "$d"
  printf 'BOOT_VIDEO_AUDIO=on\nBOOT_VIDEO_FILE=%s/other.mp4\n' "$d" > "$d/boot.conf"
  out=$(bv_env "$d" --status 2>"$tmp/err")
  check_contains "boot-video config precedence" "BOOT_VIDEO_FILE: $d/asset.mp4" "$out"
  check_contains "boot-video config fallback" "audio: on" "$out"
  : > "$d/mpv.log"
  out=$(bv_env "$d" play 2>"$tmp/err"); rc=$?
  check_rc "boot-video audio play exit" 0 "$rc"
  if grep -Fxq -- "--no-audio" "$d/mpv.log"; then
    bad "boot-video audio args" "--no-audio passed while audio is on"
  else
    ok "boot-video audio on omits --no-audio"
  fi
  grep -Fxq -- "--length=20" "$d/mpv.log" && ok "boot-video default timeout" \
    || bad "boot-video default timeout" "expected --length=20"

  d="$tmp/bv-timeout"
  bv_make_ready "$d"
  printf 'BOOT_VIDEO=on\nBOOT_VIDEO_FILE=%s\nBOOT_VIDEO_FALLBACK=on\nBOOT_VIDEO_AUDIO=on\nBOOT_VIDEO_TIMEOUT=7\n' \
    "$d/asset.mp4" > "$d/boot-video.conf"
  out=$(bv_env "$d" play 2>"$tmp/err"); rc=$?
  check_rc "boot-video timeout play exit" 0 "$rc"
  grep -Fxq -- "--length=7" "$d/mpv.log" && ok "boot-video configured timeout" \
    || bad "boot-video configured timeout" "expected --length=7"
  printf 'BOOT_VIDEO=on\nBOOT_VIDEO_FILE=%s\nBOOT_VIDEO_FALLBACK=on\nBOOT_VIDEO_AUDIO=on\nBOOT_VIDEO_TIMEOUT=abc\n' \
    "$d/asset.mp4" > "$d/boot-video.conf"
  : > "$d/mpv.log"
  bv_env "$d" play >/dev/null 2>&1
  grep -Fxq -- "--length=20" "$d/mpv.log" && ok "boot-video invalid timeout falls back" \
    || bad "boot-video invalid timeout" "expected --length=20"

  # A failing mpv is reported with its real exit code.
  d="$tmp/bv-fail-fallback"
  bv_make_ready "$d" on
  out=$(MOCK_RC=5 bv_env "$d" play 2>"$tmp/err"); rc=$?
  check_rc "boot-video mpv failure with fallback exit" 0 "$rc"
  check_contains "boot-video mpv failure note" "mpv exited with status 5" "$(cat "$tmp/err")"
  check_contains "boot-video mpv failure fallback note" "static AngelBoot splash stays active" \
    "$(cat "$tmp/err")"

  d="$tmp/bv-fail-nofallback"
  bv_make_ready "$d" off
  out=$(MOCK_RC=5 bv_env "$d" play 2>"$tmp/err"); rc=$?
  check_rc "boot-video mpv failure without fallback exit" 5 "$rc"
  check_contains "boot-video mpv failure without fallback note" "mpv exited with status 5" \
    "$(cat "$tmp/err")"

  d="$tmp/bv-missing-nofallback"
  mkdir -p "$d"
  printf 'BOOT_VIDEO=on\nBOOT_VIDEO_FALLBACK=off\nBOOT_VIDEO_FILE=%s\n' "$d/missing.mp4" > "$d/boot-video.conf"
  out=$(bv_env "$d" play 2>"$tmp/err"); rc=$?
  check_rc "boot-video missing asset without fallback exit" 3 "$rc"
  check_contains "boot-video missing asset without fallback note" "fallback is off" \
    "$(cat "$tmp/err")"
}

test_desktop_wrappers() {
  local out rc file shots="$tmp/shots"

  cat > "$stubs/grim" <<'EOF'
#!/usr/bin/env bash
printf 'PNGDATA' > "${@: -1}"
EOF
  chmod +x "$stubs/grim"

  out=$(PATH="$stubs:$PATH" ANGELOS_TOOLS_DIR="$TOOLS" \
    "$BIN/angel-shot" screen --no-copy --dir "$shots" 2>"$tmp/err"); rc=$?
  check_rc "angel-shot screen exit" 0 "$rc"
  file=$(find "$shots" -maxdepth 1 -name 'AngelOS-Screenshot-*.png' 2>/dev/null | head -n1)
  if [[ -n $file && $(cat "$file") == PNGDATA && $out == "$file" ]]; then
    ok "angel-shot writes screenshot and prints its path"
  else
    bad "angel-shot output" "file='$file' stdout='$out'"
  fi

  out=$(ANGELOS_TOOLS_DIR="$TOOLS" ANGELOS_RUNTIME_DIR="$tmp/runtime" \
    "$BIN/angel-record" status 2>"$tmp/err"); rc=$?
  check_rc "angel-record status exit" 0 "$rc"
  check_eq "angel-record status output" "Not recording." "$out"

  out=$(ANGELOS_TOOLS_DIR="$TOOLS" "$BIN/angel-clip" --help 2>"$tmp/err"); rc=$?
  check_rc "angel-clip help exit" 0 "$rc"
  check_contains "angel-clip help output" "Usage: angel clip" "$out"
}

test_color_command() {
  local out rc home="$tmp/color-home" system_conf="$tmp/color-system.conf"
  mkdir -p "$home"
  : > "$system_conf"

  color_env() {
    env -u ANGELOS_COLOR_MODE HOME="$home" XDG_CONFIG_HOME="$home/.config" \
      ANGEL_THEME_SYSTEM_CONF="$system_conf" "$@"
  }

  out=$(color_env bash "$CORE" color show 2>"$tmp/err"); rc=$?
  check_rc "angel color show exit" 0 "$rc"
  check_eq "angel color show default" "color" "$out"

  out=$(ANGELOS_COLOR_MODE=mono bash "$CORE" color show 2>"$tmp/err"); rc=$?
  check_eq "angel color show env override" "mono" "$out"

  out=$(color_env bash "$CORE" color set mono 2>"$tmp/err"); rc=$?
  check_rc "angel color set mono exit" 0 "$rc"
  check_contains "angel color set mono message" "Color mode: mono" "$out"
  grep -qx 'COLOR_MODE=mono' "$home/.config/angelos/settings.conf" \
    && ok "angel color set writes COLOR_MODE" \
    || bad "angel color set" "COLOR_MODE=mono missing in settings.conf"
  grep -q 'Color Mode: Black-Grayscale-White' "$home/.config/kitty/angel-theme.conf" \
    && ok "angel color set regenerates kitty theme" \
    || bad "angel color set" "kitty angel-theme.conf was not regenerated in mono mode"

  out=$(color_env bash "$CORE" color show 2>"$tmp/err"); rc=$?
  check_eq "angel color show after set" "mono" "$out"

  rm -f "$home/.config/kitty/angel-theme.conf"
  out=$(color_env bash "$CORE" color apply 2>"$tmp/err"); rc=$?
  check_rc "angel color apply exit" 0 "$rc"
  [[ -s $home/.config/kitty/angel-theme.conf ]] \
    && ok "angel color apply writes kitty theme" \
    || bad "angel color apply" "kitty angel-theme.conf missing after apply"

  out=$(color_env bash "$CORE" color dawn 2>"$tmp/err"); rc=$?
  check_rc "angel color shortcut exit" 0 "$rc"
  out=$(color_env bash "$CORE" color show 2>"$tmp/err"); rc=$?
  check_eq "angel color shortcut switches mode" "color" "$out"

  out=$(color_env bash "$CORE" color bogus 2>"$tmp/err"); rc=$?
  check_rc "angel color invalid mode exit" 1 "$rc"
  check_contains "angel color invalid mode usage" "Usage: angel color" "$(cat "$tmp/err")"

  out=$(color_env ANGELOS_CLI_CORE="$CORE" "$BIN/angel" color list 2>"$tmp/err"); rc=$?
  check_rc "angel front end color list exit" 0 "$rc"
  check_eq "angel front end color list" "color" "$out"
}

test_angelbg_fallback() {
  local d="$tmp/angelbg" bg="$tmp/angelbg-images" stubs="$tmp/angelbg-stubs" out rc
  mkdir -p "$d/cfg/angelos" "$d/run" "$bg" "$stubs"
  printf 'BACKGROUND_MODE=video\nBACKGROUND_DIR=%s\nBACKGROUND_FILE=\n' "$bg" \
    > "$d/cfg/angelos/settings.conf"
  printf 'JPEG' > "$bg/pic.jpg"
  printf 'MP4' > "$bg/clip.mp4"
  cat > "$stubs/hyprctl" <<'EOF'
#!/usr/bin/env bash
printf '%s\n' "$*" >> "$ANGELBG_LOG"
exit 0
EOF
  cat > "$stubs/pgrep" <<'EOF'
#!/usr/bin/env bash
exit 0
EOF
  cat > "$stubs/hyprpaper" <<'EOF'
#!/usr/bin/env bash
exit 0
EOF
  chmod +x "$stubs/hyprctl" "$stubs/pgrep" "$stubs/hyprpaper"

  : > "$d/hyprctl.log"
  out=$(env PATH="$stubs:/usr/bin:/bin" XDG_CONFIG_HOME="$d/cfg" \
    XDG_RUNTIME_DIR="$d/run" ANGELBG_LOG="$d/hyprctl.log" \
    "$BIN/angelbg" start 2>"$tmp/err"); rc=$?
  check_rc "angelbg video fallback exit" 0 "$rc"
  check_contains "angelbg video fallback message" "mpvpaper is missing" "$(cat "$tmp/err")"
  grep -q "wallpaper ,$bg/pic.jpg,cover" "$d/hyprctl.log" \
    && ok "angelbg video fallback uses a static image" \
    || bad "angelbg fallback" "hyprpaper did not receive the image: $(cat "$d/hyprctl.log")"
  grep -Eq 'hyprpaper (preload|unload)' "$d/hyprctl.log" \
    && bad "angelbg fallback" "removed hyprpaper IPC was used" \
    || ok "angelbg uses the hyprpaper 0.8+ wallpaper IPC"
  grep -q 'clip.mp4' "$d/hyprctl.log" \
    && bad "angelbg fallback" "mp4 was passed to hyprpaper" \
    || ok "angelbg video fallback does not pass the mp4 to hyprpaper"
}

test_starters() {
  local out rc

  # angel-bar resolves the bar package relative to the script in the repo.
  out=$("$BIN/angel-bar" --version 2>"$tmp/err"); rc=$?
  check_rc "angel-bar repo layout --version exit" 0 "$rc"
  check_eq "angel-bar --version output" "angel-bar 1.0" "$out"

  mkdir -p "$tmp/appbar"
  cat > "$tmp/appbar/bar.py" <<'EOF'
import sys
def main():
    print("fake-bar " + " ".join(sys.argv[1:]))
    return 6
EOF
  out=$(ANGELOS_BAR_DIR="$tmp/appbar" "$BIN/angel-bar" one two 2>"$tmp/err"); rc=$?
  check_rc "angel-bar env override exit" 6 "$rc"
  check_eq "angel-bar env override output" "fake-bar one two" "$out"

  out=$(ANGELOS_LAUNCHER_DIR="$SHARE/launcher" "$BIN/angel-launcher" --version 2>"$tmp/err"); rc=$?
  check_rc "angel-launcher --version exit" 0 "$rc"
  check_eq "angel-launcher --version output" "angel-launcher 1.0" "$out"

  mkdir -p "$tmp/applauncher"
  cat > "$tmp/applauncher/launcher.py" <<'EOF'
import sys
def main():
    print("fake-launcher " + " ".join(sys.argv[1:]))
    return 3
EOF
  out=$(ANGELOS_LAUNCHER_DIR="$tmp/applauncher" "$BIN/angel-launcher" alpha 2>"$tmp/err"); rc=$?
  check_rc "angel-launcher env override exit" 3 "$rc"
  check_eq "angel-launcher env override output" "fake-launcher alpha" "$out"

  out=$(ANGELOS_APP_DIR="$SHARE" "$BIN/angel-vlc" --version 2>"$tmp/err"); rc=$?
  check_rc "angel-vlc --version exit" 0 "$rc"
  check_eq "angel-vlc --version output" "AngelOS! 1.0 (AngelOS VLC)" "$out"
  out=$(ANGELOS_APP_DIR="$SHARE" "$BIN/angel-vlc" --help 2>"$tmp/err"); rc=$?
  check_rc "angel-vlc --help exit" 0 "$rc"
  check_contains "angel-vlc --help lists selftest" "--selftest" "$out"

  mkdir -p "$tmp/appvlc/angelvlc"
  : > "$tmp/appvlc/angelvlc/__init__.py"
  cat > "$tmp/appvlc/angelvlc/__main__.py" <<'EOF'
import sys
def main():
    print("fake-vlc " + " ".join(sys.argv[1:]))
    return 8
EOF
  out=$(ANGELOS_APP_DIR="$tmp/appvlc" "$BIN/angel-vlc" video.mkv 2>"$tmp/err"); rc=$?
  check_rc "angel-vlc env override exit" 8 "$rc"
  check_eq "angel-vlc env override output" "fake-vlc video.mkv" "$out"
}

test_installer_copy_list() {
  local -a copied=() missing=() suite_copied=()
  local entry desktop

  # The installer copies only live-only files and ISO build artifacts. The
  # suite itself is installed as package angelos-suite via pacstrap.
  mapfile -t copied < <(awk '/^copy_live_assets\(\) \{/{f=1; next} f && /^}/{exit} f' "$INSTALL_CORE" \
    | awk '/for path in \\/{f=1; next} f && /; do/{exit} f' \
    | sed 's/[[:space:]\\]//g' | grep '^/' | sort -u)
  if ((${#copied[@]} == 0)); then
    bad "installer copy list" "no copy paths parsed from $INSTALL_CORE"
    return
  fi

  # No suite file may be copied loose. keys/ and splash/ are generated at ISO
  # build time, angelbootd is compiled by `make angelbootd`.
  for entry in "${copied[@]}"; do
    case $entry in
      /usr/local/bin/angelbootd) continue ;;
      /usr/share/angelos/keys/*|/usr/share/angelos/splash*) continue ;;
    esac
    case $entry in
      /usr/local/bin/*|/usr/share/angelos/*|/usr/share/applications/*|\
      /usr/share/doc/angelos*|/etc/angelos*|/etc/zsh*|/etc/skel*|/Wings/*)
        suite_copied+=("$entry") ;;
    esac
  done
  if ((${#suite_copied[@]} == 0)); then
    ok "installer copy list contains no suite files"
  else
    bad "installer copy list" "suite paths are still copied loose: ${suite_copied[*]}"
  fi

  # Every copied path must exist in the live tree: live-only files in
  # profile/airootfs, suite-root files only for generated artifacts.
  for entry in "${copied[@]}"; do
    case $entry in
      /usr/local/bin/angelbootd) continue ;; # built by make angelbootd, installed by build.sh
      /usr/share/angelos/keys/*) [[ -r $ROOT/keys/angelos-repo.asc ]] || missing+=("$entry (keys/angelos-repo.asc missing)") ;;
      /usr/share/angelos/splash*) continue ;; # rendered by make assets
      *) [[ -e $PROFILE$entry ]] || missing+=("$entry") ;;
    esac
  done
  if ((${#missing[@]} == 0)); then
    ok "installer copy list paths exist in the live tree"
  else
    bad "installer copy list" "paths missing from the live tree: ${missing[*]}"
  fi

  if grep -q 'for angelos_item in /usr/share/angelos/\*' "$INSTALL_CORE"; then
    bad "installer copy list" "the /usr/share/angelos glob copy is still present"
  else
    ok "installer no longer copies /usr/share/angelos/* loose"
  fi

  if grep -q 'readonly SUITE_PACKAGE="angelos-suite"' "$INSTALL_CORE" \
    && grep -q 'packages+=("$SUITE_PACKAGE")' "$INSTALL_STEPS"; then
    ok "installer installs package angelos-suite via pacstrap"
  else
    bad "installer suite package" "SUITE_PACKAGE is not added to the pacstrap package set"
  fi

  # The package must carry every shipped suite script and desktop entry, and
  # none of them may be left loose in the profile.
  local -a pkg_missing=() loose_bins=() loose_desktop=() desktop_missing=()
  for entry in $(ls "$BIN" | sort); do
    [[ -f $BIN/$entry && -x $BIN/$entry ]] || pkg_missing+=("$entry")
  done
  if ((${#pkg_missing[@]} == 0)); then
    ok "suite package ships all /usr/local/bin scripts as executables"
  else
    bad "suite package" "missing or not executable in usr/local/bin: ${pkg_missing[*]}"
  fi
  for entry in "$ROOT"/profile/airootfs/usr/local/bin/*; do
    [[ -e $entry ]] || continue
    loose_bins+=("${entry##*/}")
  done
  if ((${#loose_bins[@]} == 0)); then
    ok "profile has no loose /usr/local/bin suite scripts"
  else
    bad "suite package" "scripts still loose in profile/airootfs/usr/local/bin: ${loose_bins[*]}"
  fi
  for desktop in "$ROOT"/profile/airootfs/usr/share/applications/angel*.desktop; do
    [[ -e $desktop ]] && loose_desktop+=("${desktop##*/}")
  done
  if ((${#loose_desktop[@]} == 0)); then
    ok "profile has no loose desktop entries"
  else
    bad "suite package" "desktop entries still loose in profile: ${loose_desktop[*]}"
  fi
  local desktops=0
  for desktop in "$SUITE"/usr/share/applications/angel*.desktop; do
    [[ -f $desktop ]] && desktops=$((desktops + 1))
  done
  if ((desktops > 0)); then
    ok "desktop entries ship only in the package ($desktops files)"
  else
    bad "suite package" "no desktop entries found in the suite package"
  fi
}

test_update_command() {
  local out rc etc="$tmp/update-etc" conf="$tmp/update-repo.conf" helper="$TOOLS/angel-update.py"
  mkdir -p "$etc/channels"
  printf 'stable\n' > "$etc/channel"
  printf 'CHANNEL_NAME="stable"\nCHANNEL_SERVER="https://angelos.invalid/repo"\nCHANNEL_SIGLEVEL="Required DatabaseRequired"\n' \
    > "$etc/channels/stable.conf"

  out=$(ANGELOS_CLI_CORE="$CORE" ANGELOS_ETC="$etc" ANGELOS_REPO_CONF="$conf" \
    ANGELOS_UPDATE_TOOL="$helper" bash "$CORE" update check 2>"$tmp/err"); rc=$?
  check_rc "angel update check placeholder exit" 3 "$rc"
  check_contains "angel update check placeholder message" \
    "not configured for a real signed repository" "$(cat "$tmp/err")"

  printf 'CHANNEL_NAME="stable"\nCHANNEL_SERVER="https://repo.angelos-os.org/stable"\nCHANNEL_SIGLEVEL="Required DatabaseRequired"\n' \
    > "$etc/channels/stable.conf"
  rm -f "$conf"
  out=$(ANGELOS_CLI_CORE="$CORE" ANGELOS_ETC="$etc" ANGELOS_REPO_CONF="$conf" \
    ANGELOS_UPDATE_TOOL="$helper" bash "$CORE" update check 2>"$tmp/err"); rc=$?
  check_rc "angel update check missing repo conf exit" 3 "$rc"
  check_contains "angel update check missing repo conf message" \
    "Repository configuration missing" "$(cat "$tmp/err")"

  printf 'SigLevel = Optional TrustAll\nServer = https://repo.angelos-os.org/stable\n' > "$conf"
  out=$(ANGELOS_CLI_CORE="$CORE" ANGELOS_ETC="$etc" ANGELOS_REPO_CONF="$conf" \
    ANGELOS_UPDATE_TOOL="$helper" bash "$CORE" update check 2>"$tmp/err"); rc=$?
  check_rc "angel update check insecure repo conf exit" 3 "$rc"
  check_contains "angel update check insecure repo conf message" \
    "does not require signatures" "$(cat "$tmp/err")"

  cat > "$stubs/fake-update" <<'EOF'
#!/usr/bin/env python3
import os, sys
with open(os.environ["CALL_LOG"], "a", encoding="utf-8") as log:
    log.write("update:" + " ".join(sys.argv[1:]) + "\n")
sys.exit(int(os.environ.get("UPDATE_RC", "0")))
EOF
  chmod +x "$stubs/fake-update"
  : > "$tmp/calls"
  out=$(ANGELOS_CLI_CORE="$CORE" ANGELOS_UPDATE_TOOL="$stubs/fake-update" \
    CALL_LOG="$tmp/calls" UPDATE_RC=7 bash "$CORE" update apply --foo 2>"$tmp/err"); rc=$?
  check_rc "angel update apply exit" 7 "$rc"
  check_eq "angel update apply arguments" "update:apply --foo" "$(cat "$tmp/calls")"
  : > "$tmp/calls"
  out=$(ANGELOS_CLI_CORE="$CORE" ANGELOS_UPDATE_TOOL="$stubs/fake-update" \
    CALL_LOG="$tmp/calls" bash "$CORE" update 2>"$tmp/err"); rc=$?
  check_rc "angel update default exit" 0 "$rc"
  check_eq "angel update default action" "update:apply" "$(cat "$tmp/calls")"
  : > "$tmp/calls"
  out=$(ANGELOS_UPDATE_TOOL="$stubs/fake-update" CALL_LOG="$tmp/calls" \
    ANGELOS_CLI_CORE="$CORE" "$BIN/angel" update check 2>"$tmp/err"); rc=$?
  check_rc "angel front end update check exit" 0 "$rc"
  check_eq "angel front end update check action" "update:check" "$(cat "$tmp/calls")"
  out=$(ANGELOS_CLI_CORE="$CORE" ANGELOS_UPDATE_TOOL="$stubs/fake-update" \
    bash "$CORE" update bogus 2>"$tmp/err"); rc=$?
  check_rc "angel update unknown action exit" 3 "$rc"
  check_contains "angel update unknown action message" "Unknown update action" "$(cat "$tmp/err")"
}

test_angel_vlc_offline() {
  local out rc
  out=$(python3 "$ROOT/tools/test-angel-vlc.py" 2>&1); rc=$?
  check_rc "angel-vlc offline suite exit" 0 "$rc"
  check_contains "angel-vlc offline suite summary" "0 failures" "$out"
  if ((rc != 0)); then
    printf '%s\n' "$out" >&2
  fi
}

test_mai_cli() {
  local out rc
  out=$(python3 "$ROOT/tools/test-mai.py" 2>&1); rc=$?
  check_rc "Mai CLI offline suite exit" 0 "$rc"
  check_contains "Mai CLI offline suite summary" "0 failed" "$out"
  if ((rc != 0)); then
    printf '%s\n' "$out" >&2
  fi
  if bash -n "$BIN/mai" && bash -n "$SUITE/Wings/Mai/mai"; then
    ok "bash -n mai scripts"
  else
    bad "bash -n mai scripts" "syntax error"
  fi
}

test_installer_hardening() {
  local out rc
  out=$(bash "$ROOT/tests/test_installer_hardening.sh" 2>&1); rc=$?
  check_rc "installer hardening suite exit" 0 "$rc"
  check_contains "installer hardening suite summary" "0 failed" "$out"
  if (( rc != 0 )); then
    printf '%s\n' "$out" | grep '^FAIL' >&2 || true
  fi
}

test_boot_video_asset() {
  local asset="$SHARE/boot/angelos-orbital-loop.mp4" size digest
  if [[ ! -s $asset ]]; then
    bad "boot video asset" "missing: ${asset#"$ROOT"/}"
    return
  fi
  size=$(wc -c < "$asset" | tr -d ' ')
  check_eq "boot video asset size" "227479" "$size"
  digest=$(sha256sum "$asset" | awk '{print $1}')
  check_eq "boot video asset SHA-256" \
    "46791b26913455009aab7c09aaf152b6f01f5de496c00c5f195a27473fd02de0" "$digest"
  if find "$PROFILE/Wings/Orbital" "$SUITE/Wings/Orbital" -maxdepth 1 -type f -name '*.mp4' 2>/dev/null | grep -q .; then
    bad "boot video duplicate" "Wings/Orbital still contains an mp4 upload"
  else
    ok "boot video has no duplicate upload"
  fi
}

test_boot_video_asset
test_file_modes
test_angel_frontend
test_installer_frontend
test_boot_video
test_desktop_wrappers
test_color_command
test_angelbg_fallback
test_starters
test_installer_copy_list
test_mai_cli
test_angel_files_wrapper
test_update_command
test_boot_verify_tool
test_angel_vlc_offline
test_installer_hardening

printf '\n%d passed, %d failed, %d skipped\n' "$passed" "$failed" "$skipped"
if ((passed == 0)); then
  printf 'NO TESTS RAN\n' >&2
  exit 1
fi
((failed == 0))
