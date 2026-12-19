#!/usr/bin/env bash
# shellcheck shell=bash
# ============================================================================
#  tools/run-iso.sh – AngelOS! in QEMU starten (UEFI + virtio-gpu)
# ============================================================================
set -euo pipefail

ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
ISO=$(find "$ROOT/out" -maxdepth 1 -name '*.iso' -print -quit 2>/dev/null || true)

[[ -n $ISO ]] || { printf 'Keine ISO in %s – bitte make iso.\n' "$ROOT/out" >&2; exit 1; }
command -v qemu-system-x86_64 >/dev/null 2>&1 || { printf 'qemu-system-x86_64 fehlt.\n' >&2; exit 1; }

FIRMWARE=""
for candidate in \
  /usr/share/edk2/x64/OVMF_CODE.4m.fd \
  /usr/share/edk2/x64/OVMF_CODE.fd \
  /usr/share/ovmf/OVMF.fd; do
  [[ -r $candidate ]] && { FIRMWARE=$candidate; break; }
done

[[ -n $FIRMWARE ]] || { printf 'Keine UEFI-Firmware (edk2-ovmf) gefunden.\n' >&2; exit 1; }

args=(
  -m 4096
  -smp 4
  -drive "if=pflash,format=raw,readonly=on,file=$FIRMWARE"
  -drive "file=$ISO,media=cdrom,readonly=on"
  -device virtio-vga-gl
  -display "gtk,gl=on"
  -nic "user,model=virtio-net-pci"
  -boot d
)

if [[ -r /dev/kvm ]]; then
  args=(-enable-kvm -cpu host "${args[@]}")
else
  printf 'Hinweis: /dev/kvm nicht verfügbar, starte ohne KVM (langsam).\n' >&2
  args=(-cpu max "${args[@]}")
fi

printf '>>> Starte %s\n' "$(basename "$ISO")"
exec qemu-system-x86_64 "${args[@]}"
