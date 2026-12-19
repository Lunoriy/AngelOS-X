#!/usr/bin/env bash
set -Eeuo pipefail

ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)

bash -n "$ROOT/tools/ci-iso-build.sh"
bash -n "$ROOT/keyring/angelos-keyring.install"
bash -n "$ROOT/profile/airootfs/usr/local/bin/angelos-install"
python3 "$ROOT/tools/test-keyring.py"

printf 'shell tool tests: ok\n'
