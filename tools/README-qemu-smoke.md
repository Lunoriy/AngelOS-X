# QEMU smoke test

Files:

- `.github/workflows/qemu-smoke.yml` - GitHub Actions job (ubuntu-latest).
- `tools/qemu-smoke-resolve.sh` - finds the ISO artifact `angelos-x-iso`
  (explicit run id, the triggering `iso-build` run, or the latest artifact).
  Writes a SKIP summary if no ISO exists. The screenshot workflow
  (`tools/README-screenshots.md`) reuses this script.
- `tools/qemu-smoke.py` - boots the ISO in QEMU/OVMF and checks the live system.

## How the ISO boots

The image is UEFI-only with systemd-boot (`profile/efiboot/loader/`).
Entries use `archisobasedir=arch archisosearchuuid=<uuid> angelos.boot=<mode>`.
tty1 autologins user `angel` (empty password, created by
`angelos-user-setup.service`); `/etc/zsh/zprofile` starts `angel-session` on
tty1, which starts Hyprland in `normal` mode.

The test does not change the ISO. It builds a small FAT test ESP from the ISO
files (`/EFI`, `/loader`, kernel, initramfs) with entries rewritten to add
`console=tty0 console=ttyS0,115200n8` and `angelos.boot=normal`. QEMU boots
that ESP through OVMF and attaches the ISO as a CD-ROM, so the initramfs finds
it through `archisosearchuuid`. Serial output is captured to `serial.log`, a
serial login as `angel` runs the checks, the QEMU monitor takes screenshots,
and the script writes a PASS/FAIL summary with the serial excerpt.

## Triggers

- `workflow_run` when `iso-build` completes (needs that workflow on `main`).
- `workflow_dispatch` inputs: `run_id` (ISO build run), `iso_artifact`
  (default `angelos-x-iso`), `iso_url` (direct link), `boot_timeout`.
- push to `feat/qemu-smoke`, pull requests to `main`.

## Run locally (dry run)

    python3 tools/qemu-smoke.py --dry-run
    python3 tools/qemu-smoke.py --iso out/angelos-*.iso --out qemu-smoke-out

Artifacts: `qemu-serial-log` (always, 5 days) and `qemu-screens` (5 days).
