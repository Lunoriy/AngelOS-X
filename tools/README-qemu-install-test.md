# QEMU install test

Files:

- `.github/workflows/qemu-install-test.yml` - GitHub Actions job (ubuntu-latest).
- `tools/qemu-install-test.py` - entry point for the install flow.
- `tools/qemu_install/` - target disk ESP helpers, installed-system checks and flow.
- `tools/qemu-smoke-resolve.sh` - shared ISO artifact resolver (`angelos-x-iso`).
  Writes a SKIP summary if no ISO exists.
- `tools/test-qemu-install.py` - offline tests for the installer logic and ESP helpers.

The QEMU driver, UEFI/OVMF setup, ISO boot ESP and serial guest shell are reused
from `tools/qemu_smoke/` (see `tools/README-qemu-smoke.md`).

## Flow

1. Boot the live ISO with `angelos.boot=installer` and a second qcow2 disk
   (default 24 GiB).
2. Log in on ttyS0 as `angel`, write an unattended installer configuration to
   `/tmp/angelos-unattended.conf` and run
   `angelos-install --unattended --config /tmp/angelos-unattended.conf`.
   A random password that passes the AngelOS! policy is generated for each run.
3. Check the target partitions and the installer log, then shut the live system
   down with `systemctl poweroff`.
4. Check `target.qcow2` with `qemu-img check`, convert it to a sparse raw disk,
   and add `console=tty0 console=ttyS0,115200n8` (and remove `quiet`) in the
   test copy of `/boot/loader/entries/angelos.conf` and `angelos-fallback.conf`
   with mtools. This is test instrumentation only so the serial console shows
   the installed system's boot and login prompt.
5. Boot the installed disk through OVMF/systemd-boot on a fresh OVMF variable
   store. Wait for the kernel, systemd and the login prompt, log in on ttyS0
   with the generated password and run the installed-system checks:
   hostname/user, kernel package, root and ESP mounts, boot entries and root
   UUID, enabled AngelOS services, getty on tty1, autologin removed,
   `/etc/angelos/boot-video.conf`, boot-video drop-in, `/usr/local/bin/angelvd`,
   `/Wings/Mai`, session layout, locale/keymap/timezone and dmesg errors.

## Installer unattended mode

`angelos-install` keeps its interactive behaviour and defaults
(`de_DE.UTF-8`, keymap `de`, `Europe/Berlin`, `ext4`, `systemd-boot`).
New options:

```
angelos-install --unattended --config /path/to/install.conf
```

Configuration file keys (also available as `ANGELOS_INSTALL_<KEY>` environment
variables; CLI options win over the file, the file wins over the environment):
`DISK`, `HOSTNAME`, `USER`/`USERNAME`, `FILESYSTEM`, `ENCRYPT`, `TIMEZONE`,
`LOCALE`, `KEYMAP`, `EXTRAS`, `NO_EXTRAS`, `PASSWORD`, `ROOT_PASSWORD`,
`BOOTLOADER`, `LUKS_PASSPHRASE_FILE`, `UNATTENDED`. `--unattended` requires a
target disk and both passwords, validates them with `angel-passwd --check` and
skips all prompts. For LUKS2 it also needs `LUKS_PASSPHRASE_FILE` (or
`ANGELOS_INSTALL_LUKS_PASSPHRASE_STDIN=1`); the passphrase is never a command
argument.

## Encrypted scenario

`python3 tools/qemu-install-test.py --iso out/angelos-*.iso --encrypt` runs the
same flow with a LUKS2 root. The driver generates a passphrase, writes it as a
mode-0600 file `/tmp/angelos-luks.key` in the live guest and sets
`ENCRYPT=1` plus `LUKS_PASSPHRASE_FILE` in the unattended config. The live
checks expect `crypto_LUKS` on `ANGELOS-ROOT` and a `cryptroot` mapping, and
assert that the passphrase is not in installer output or the log. The target
boot waits for the initramfs prompt (`Enter passphrase`) and sends the
passphrase over the serial console. The installed-system checks then verify
`cryptdevice=UUID=...:cryptroot root=/dev/mapper/cryptroot`, the dm-crypt root,
`/etc/crypttab` and the `encrypt` hook. Without `--encrypt` the flow is
unchanged. `--dry-run --encrypt` shows the planned encrypted config without
starting QEMU.

## Triggers and artifacts

- `workflow_run` when `iso-build` completes (needs that workflow on `main`).
- `workflow_dispatch` inputs: `run_id`, `iso_artifact`, `iso_url`,
  `boot_timeout`, `install_timeout`, `target_timeout`.
- pull requests to `main`, pushes to `feat/qemu-install-test`.

The result is written to the step summary and `qemu-install-out/summary.md`.
The artifact `qemu-install-test` keeps the summary, live/target serial logs,
QEMU logs and target screenshots for 5 days. The workflow has only
`contents: read` and `actions: read` and pushes nothing.

If OVMF or the bootloader cannot write/boot the target disk, the summary and
the target QEMU/serial logs show the actual error (for example `bootctl`
output in the installer log or the OVMF boot screen in `target/screens/`).

## Run locally

    python3 tools/qemu-install-test.py --dry-run
    python3 tools/qemu-install-test.py --iso out/angelos-*.iso --out qemu-install-out
    python3 tools/test-qemu-install.py -v
