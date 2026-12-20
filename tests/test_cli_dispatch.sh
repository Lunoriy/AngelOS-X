#!/usr/bin/env bash
# shellcheck shell=bash
# Offline checks for the angel front end and angel-core subcommand dispatch.
set -uo pipefail

ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
SUITE="$ROOT/packages/angelos-suite/rootfs"
CORE="$SUITE/usr/share/angelos/tools/angel-core"
ANGEL="$SUITE/usr/local/bin/angel"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
stubs="$tmp/bin"
mkdir -p "$stubs"
passed=0
failed=0

ok() { printf 'ok   %s\n' "$1"; passed=$((passed + 1)); }
bad() { printf 'FAIL %s: %s\n' "$1" "$2"; failed=$((failed + 1)); }
check_eq() {
  if [[ $2 == "$3" ]]; then ok "$1"; else bad "$1" "expected '$3', got '$2'"; fi
}
check_rc() {
  if [[ $2 == "$3" ]]; then ok "$1"; else bad "$1" "expected exit $3, got $2"; fi
}
check_contains() {
  if [[ $2 == *"$3"* ]]; then ok "$1"; else bad "$1" "'$3' missing in '$2'"; fi
}

cat > "$stubs/angel-vlc" <<'EOF'
#!/usr/bin/env bash
printf 'angel-vlc:%s\n' "$*" >> "$CALL_LOG"
exit 9
EOF
cat > "$stubs/mai" <<'EOF'
#!/usr/bin/env bash
printf 'mai:%s\n' "$*" >> "$CALL_LOG"
exit 6
EOF
cat > "$stubs/vlc" <<'EOF'
#!/usr/bin/env bash
printf 'plain-vlc:%s\n' "$*" >> "$CALL_LOG"
exit 42
EOF
chmod +x "$stubs/angel-vlc" "$stubs/mai" "$stubs/vlc"
: > "$tmp/calls"

out=$(PATH="$stubs:$PATH" CALL_LOG="$tmp/calls" bash "$CORE" vlc "film.mkv" --volume 3 2>&1)
rc=$?
check_rc "angel-core vlc dispatch exit" "$rc" 9
check_eq "angel-core vlc uses angel-vlc wrapper" "$(cat "$tmp/calls")" "angel-vlc:film.mkv --volume 3"

: > "$tmp/calls"
out=$(PATH="$stubs:$PATH" CALL_LOG="$tmp/calls" bash "$CORE" mai --status 2>&1)
rc=$?
check_rc "angel-core mai dispatch exit" "$rc" 6
check_eq "angel-core mai dispatch arguments" "$(cat "$tmp/calls")" "mai:--status"

out=$(ANGELOS_CLI_CORE="$CORE" "$ANGEL" help 2>&1)
rc=$?
check_rc "angel help exit" "$rc" 0
check_contains "angel help vlc line" "$out" \
  "  angel vlc [file|URL]      VLC with the AngelOS glass interface"
check_contains "angel help mai line" "$out" "  angel mai"

printf '\n%d passed, %d failed\n' "$passed" "$failed"
((failed == 0))
