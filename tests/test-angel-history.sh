#!/usr/bin/env bash
# shellcheck shell=bash
# Regression test for the Zsh extended-history parser in `angel history`.
set -euo pipefail

ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

cat >"$tmp/history" <<'EOF'
: 1700000000:0;echo hello
: 1700000060:5;echo a; echo b
: 1700000120:12;ls -la
: not-a-timestamp;ignored
EOF

cat >"$tmp/fzf" <<'EOF'
#!/usr/bin/env bash
cat >"$FZF_OUT"
EOF
chmod +x "$tmp/fzf"

export TZ=UTC
PATH="$tmp:$PATH" HISTFILE="$tmp/history" FZF_OUT="$tmp/formatted" \
  ANGELOS_CLI_CORE="$ROOT/profile/airootfs/usr/share/angelos/tools/angel-core" \
  bash "$ROOT/profile/airootfs/usr/local/bin/angel" history </dev/null >/dev/null

expected1=$(date -u -d @1700000000 '+%Y-%m-%d %H:%M')
expected2=$(date -u -d @1700000060 '+%Y-%m-%d %H:%M')
expected3=$(date -u -d @1700000120 '+%Y-%m-%d %H:%M')

grep -Fxq "$expected1  echo hello" "$tmp/formatted"
grep -Fxq "$expected2  echo a; echo b" "$tmp/formatted"
grep -Fxq "$expected3  ls -la" "$tmp/formatted"

if grep -q 'not-a-timestamp' "$tmp/formatted"; then
  printf 'history parser kept an invalid line\n' >&2
  exit 1
fi

printf 'angel history parser: ok\n'
