#!/usr/bin/env python3
"""Offline tests for the encrypted (LUKS2) install path.

The tests source the real installer core and run its functions with fake
command-line tools (cryptsetup, blkid, mkfs.*, mount, umount, pacstrap,
genfstab, arch-chroot, losetup) in PATH. No root, block device, cryptsetup or
QEMU is needed. They cover:

  * option parsing and passphrase input (file, stdin, interactive prompt)
  * rejection of short or missing passphrases before the disk is touched
  * the command sequence without and with --encrypt
  * /etc/crypttab, mkinitcpio HOOKS and the bootloader command line
  * cleanup (umount, cryptsetup close, loop devices) after a failure
  * the passphrase never appears in output, the log or command arguments
"""
from __future__ import annotations

import os
import shlex
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CORE = ROOT / "profile" / "airootfs" / "usr" / "share" / "angelos" / "tools" / "angelos-install-core"
ANGEL_PASSWD = ROOT / "profile" / "airootfs" / "usr" / "local" / "bin" / "angel-passwd"
MKINITCPIO_TEMPLATE = ROOT / "profile" / "airootfs" / "usr" / "share" / "angelos" / "install" / "mkinitcpio.conf"

GOOD_PASSWORD = "Qz7!mR4#vT9@kL2p"
LUKS_PASS = "Correct-Horse-7!Battery"
LUKS_UUID = "1111-2222-3333-4444"
ROOT_FS_UUID = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
ESP_UUID = "AAAA-BBBB"


def _write_exec(path: Path, content: str) -> None:
    path.write_text(content)
    path.chmod(path.stat().st_mode | stat.S_IXUSR)


def _bash(body: str, args: list[str] | None = None,
          env: dict[str, str] | None = None,
          stdin: str | None = None) -> subprocess.CompletedProcess[str]:
    full_env = dict(os.environ)
    with tempfile.TemporaryDirectory(prefix="angel-passwd-") as tmp:
        wrapper = Path(tmp) / "angel-passwd"
        _write_exec(wrapper,
                    "#!/usr/bin/env bash\nexec bash "
                    f"{shlex.quote(str(ANGEL_PASSWD))} \"$@\"\n")
        full_env["ANGELOS_INSTALL_PASSWD_BIN"] = str(wrapper)
        if env:
            full_env.update(env)
        cmd = ["bash", "-c", 'source "$1"\nshift\n' + body, "installer-test",
               str(CORE), *(args or [])]
        return subprocess.run(cmd, capture_output=True, text=True, env=full_env,
                              input=stdin, timeout=120)


class FakeTools:
    """Fake system commands that record their calls and keep the passphrase."""

    def __init__(self, base: Path) -> None:
        self.base = base
        self.bin = base / "bin"
        self.bin.mkdir(parents=True, exist_ok=True)
        self.log = base / "calls.log"
        self.log.write_text("", encoding="utf-8")
        self.state = base / "state"
        self.state.mkdir()
        self.target = base / "target"
        self.target.mkdir()
        self.packages = base / "packages"
        self.packages.write_text("# test\nbase\nlinux-angel\n", encoding="utf-8")
        self.pacman_live = base / "pacman-live.conf"
        self.pacman_live.write_text("[angelos-local]\n", encoding="utf-8")
        self.install_log = base / "install.log"
        self.install_log.write_text("", encoding="utf-8")
        self.passfile = base / "luks.pass"
        self.passfile.write_text(LUKS_PASS + "\n", encoding="utf-8")
        self.passfile.chmod(0o600)
        self._write_scripts()

    def _log_line(self, name: str) -> str:
        return f'echo "{name} $*" >> "$FAKE_LOG"'

    def _write_scripts(self) -> None:
        log = self.log
        state = self.state
        scripts: dict[str, str] = {}

        scripts["cryptsetup"] = f"""#!/usr/bin/env bash
{self._log_line("cryptsetup")}
if [[ "${{FAKE_FAIL_OPEN:-0}}" == 1 && " $* " == *" open "* ]]; then
  exit 1
fi
if [[ " $* " == *" luksFormat "* ]]; then
  cat > "{state}/passphrase"
  touch "{state}/luks"
elif [[ " $* " == *" open "* ]]; then
  cat > "{state}/open_passphrase"
fi
exit 0
"""
        scripts["blkid"] = f"""#!/usr/bin/env bash
{self._log_line("blkid")}
dev="${{@: -1}}"
case $dev in
  /dev/vdb2)
    if [[ -e "{state}/luks" ]]; then
      echo "{LUKS_UUID}"
    else
      echo "{ROOT_FS_UUID}"
    fi
    ;;
  /dev/mapper/cryptroot) echo "{ROOT_FS_UUID}" ;;
  /dev/vdb1) echo "{ESP_UUID}" ;;
esac
exit 0
"""
        for name in ("mkfs.fat", "mkfs.ext4", "mkfs.btrfs"):
            scripts[name] = f"""#!/usr/bin/env bash
{self._log_line(name)}
if [[ "${{FAKE_FAIL_MKFS:-0}}" == 1 && " $* " == *" mkfs.ext4 "* ]]; then
  exit 1
fi
exit 0
"""
            # The installer calls mkfs.ext4, not "mkfs.ext4 -t ...".
        scripts["mkfs.fat"] = f"""#!/usr/bin/env bash
{self._log_line("mkfs.fat")}
exit 0
"""
        scripts["mkfs.ext4"] = f"""#!/usr/bin/env bash
{self._log_line("mkfs.ext4")}
if [[ "${{FAKE_FAIL_MKFS:-0}}" == 1 ]]; then
  exit 1
fi
exit 0
"""
        scripts["mkfs.btrfs"] = f"""#!/usr/bin/env bash
{self._log_line("mkfs.btrfs")}
exit 0
"""
        for name in ("mount", "umount", "wipefs", "sgdisk", "partprobe"):
            scripts[name] = f"""#!/usr/bin/env bash
{self._log_line(name)}
exit 0
"""
        scripts["losetup"] = f"""#!/usr/bin/env bash
{self._log_line("losetup")}
exit 0
"""
        scripts["udevadm"] = f"""#!/usr/bin/env bash
{self._log_line("udevadm")}
exit 0
"""
        scripts["pacstrap"] = f"""#!/usr/bin/env bash
{self._log_line("pacstrap")}
if [[ "${{FAKE_FAIL_PACSTRAP:-0}}" == 1 ]]; then
  exit 1
fi
target="$4"
mkdir -p "$target/etc" "$target/boot"
: > "$target/etc/locale.gen"
printf '#de_DE.UTF-8 UTF-8\\n' > "$target/etc/locale.gen"
: > "$target/boot/vmlinuz-linux-angel"
exit 0
"""
        scripts["genfstab"] = f"""#!/usr/bin/env bash
{self._log_line("genfstab")}
cat <<EOF
# test fstab
UUID={ROOT_FS_UUID} / ext4 rw,relatime 0 1
UUID={ESP_UUID} /boot vfat defaults 0 2
EOF
exit 0
"""
        scripts["arch-chroot"] = f"""#!/usr/bin/env bash
{self._log_line("arch-chroot")}
exit 0
"""
        scripts["pacman"] = f"""#!/usr/bin/env bash
{self._log_line("pacman")}
exit 0
"""
        for name, content in scripts.items():
            _write_exec(self.bin / name, content)

    def env(self, extra: dict[str, str] | None = None) -> dict[str, str]:
        values = {
            "PATH": f"{self.bin}:/usr/bin:/bin",
            "FAKE_LOG": str(self.log),
            "FAKE_STATE": str(self.state),
            "ANGELOS_INSTALL_LOG": str(self.install_log),
            "ANGELOS_INSTALL_TARGET": str(self.target),
            "ANGELOS_INSTALL_PACKAGE_LIST": str(self.packages),
            "ANGELOS_INSTALL_PACMAN_LIVE": str(self.pacman_live),
            "ANGELOS_INSTALL_MKINITCPIO_TEMPLATE": str(MKINITCPIO_TEMPLATE),
        }
        if extra:
            values.update(extra)
        return values

    def calls(self) -> list[str]:
        return self.log.read_text(encoding="utf-8").splitlines()

    def find_call(self, needle: str) -> int:
        for index, line in enumerate(self.calls()):
            if needle in line:
                return index
        return -1


def _run_install_stages(fake: FakeTools, *, encrypt: int, extra_env: dict[str, str] | None = None,
                        stop_before: str = "") -> subprocess.CompletedProcess[str]:
    template = fake.target / "etc" / "mkinitcpio.conf"
    template.parent.mkdir(parents=True, exist_ok=True)
    template.write_text(MKINITCPIO_TEMPLATE.read_text(encoding="utf-8"), encoding="utf-8")
    stop = f"{stop_before} && return 0\n" if stop_before else ""
    body = f"""
set -Eeuo pipefail
DRY_RUN=0
ENCRYPT={encrypt}
LUKS_USE_LVM=0
DISK=/dev/vdb
HOSTNAME=test-host
USERNAME=angel
USER_PASS={shlex.quote(GOOD_PASSWORD)}
ROOT_PASS={shlex.quote(GOOD_PASSWORD)}
EXTRAS_MODE=off
EXTRA_PACKAGES=()
TARGET={shlex.quote(str(fake.target))}
LOG={shlex.quote(str(fake.install_log))}
PACKAGE_LIST={shlex.quote(str(fake.packages))}
PACMAN_LIVE={shlex.quote(str(fake.pacman_live))}
MKINITCPIO_TEMPLATE={shlex.quote(str(MKINITCPIO_TEMPLATE))}
LUKS_PASSPHRASE_FILE={shlex.quote(str(fake.passfile))}
INTERACTIVE=0
UNATTENDED=1
ASSUME_YES=1
derive_partitions "$DISK"
prepare_passphrase
prepare_crypto
{stop}make_filesystems
{stop}mount_target
{stop}install_packages
{stop}configure_system
{stop}configure_bootloader
{stop}finish
"""
    return _bash(body, env=fake.env(extra_env))


class PassphraseTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.passfile = self.dir / "luks.pass"
        self.passfile.write_text(LUKS_PASS + "\n", encoding="utf-8")
        self.passfile.chmod(0o600)

    def test_encrypt_default_is_off(self) -> None:
        res = _bash('prepare_configuration "$@"\nprintf "ENCRYPT=%s\\n" "$ENCRYPT"',
                    args=["--dry-run"])
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(res.stdout.strip(), "ENCRYPT=0")

    def test_passphrase_from_file_non_interactive(self) -> None:
        res = _bash(
            'prepare_configuration "$@"; INTERACTIVE=0; prepare_passphrase\n'
            'printf "PASS=%s\\n" "$LUKS_PASS"',
            args=["--encrypt", "--passphrase-file", str(self.passfile)],
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(res.stdout.strip(), f"PASS={LUKS_PASS}")

    def test_passphrase_from_stdin_non_interactive(self) -> None:
        res = _bash(
            'prepare_configuration "$@"; INTERACTIVE=0; prepare_passphrase\n'
            'printf "PASS=%s\\n" "$LUKS_PASS"',
            args=["--encrypt", "--passphrase-stdin"],
            stdin=LUKS_PASS + "\n",
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(res.stdout.strip(), f"PASS={LUKS_PASS}")

    def test_short_passphrase_file_fails(self) -> None:
        short = self.dir / "short.pass"
        short.write_text("short\n", encoding="utf-8")
        res = _bash(
            'prepare_configuration "$@"; INTERACTIVE=0; prepare_passphrase',
            args=["--encrypt", "--passphrase-file", str(short)],
        )
        self.assertEqual(res.returncode, 2, res.stderr)
        self.assertIn("too short", res.stderr)
        self.assertIn("at least 8 characters", res.stderr)
        self.assertNotIn("short", res.stdout)

    def test_short_passphrase_stdin_fails(self) -> None:
        res = _bash(
            'prepare_configuration "$@"; INTERACTIVE=0; prepare_passphrase',
            args=["--encrypt", "--passphrase-stdin"],
            stdin="tiny\n",
        )
        self.assertEqual(res.returncode, 2, res.stderr)
        self.assertIn("too short", res.stderr)

    def test_empty_and_missing_passphrase_file_fail(self) -> None:
        empty = self.dir / "empty.pass"
        empty.write_text("\n", encoding="utf-8")
        res = _bash(
            'prepare_configuration "$@"; INTERACTIVE=0; prepare_passphrase',
            args=["--encrypt", "--passphrase-file", str(empty)],
        )
        self.assertEqual(res.returncode, 2, res.stderr)
        self.assertIn("empty", res.stderr)

        res = _bash(
            'prepare_configuration "$@"; INTERACTIVE=0; prepare_passphrase',
            args=["--encrypt", "--passphrase-file", str(self.dir / "missing.pass")],
        )
        self.assertEqual(res.returncode, 2, res.stderr)
        self.assertIn("not readable", res.stderr)

    def test_both_file_and_stdin_rejected(self) -> None:
        res = _bash(
            'prepare_configuration "$@"; INTERACTIVE=0; prepare_passphrase',
            args=["--encrypt", "--passphrase-file", str(self.passfile),
                  "--passphrase-stdin"],
            stdin=LUKS_PASS + "\n",
        )
        self.assertEqual(res.returncode, 2, res.stderr)
        self.assertIn("not both", res.stderr)

    def test_passphrase_as_argument_is_rejected(self) -> None:
        secret = "Secret-On-Commandline-9!"
        res = _bash('prepare_configuration "$@"',
                    args=["--encrypt", "--passphrase", secret])
        self.assertEqual(res.returncode, 2)
        self.assertIn("Unknown option", res.stderr)
        self.assertNotIn(secret, res.stdout + res.stderr)

    def test_interactive_prompt_twice_no_echo(self) -> None:
        res = _bash(
            'INTERACTIVE=1; UNATTENDED=0; DRY_RUN=0; ENCRYPT=1; '
            'LUKS_PASSPHRASE_FILE=; LUKS_PASSPHRASE_STDIN=0; prepare_passphrase\n'
            'printf "PASS=%s\\n" "$LUKS_PASS"',
            stdin="first-one\nsecond-one\nshort\nshort\n"
                  f"{LUKS_PASS}\n{LUKS_PASS}\n",
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("Passphrases do not match.", res.stderr)
        self.assertIn("At least 8 characters.", res.stderr)
        self.assertEqual(res.stdout.strip(), f"PASS={LUKS_PASS}")
        # The prompts are read without echo; the secret is not echoed by bash.
        self.assertNotIn("first-one", res.stdout)

    def test_unattended_encrypt_needs_passphrase_source(self) -> None:
        res = _bash(
            f"DISK=/dev/vdb; USER_PASS={shlex.quote(GOOD_PASSWORD)}; "
            f"ROOT_PASS={shlex.quote(GOOD_PASSWORD)}; ENCRYPT=1; UNATTENDED=1; "
            "LUKS_PASSPHRASE_FILE=; LUKS_PASSPHRASE_STDIN=0; validate_unattended"
        )
        self.assertEqual(res.returncode, 2, res.stderr)
        self.assertIn("requires a passphrase source", res.stderr)

        res = _bash(
            f"DISK=/dev/vdb; USER_PASS={shlex.quote(GOOD_PASSWORD)}; "
            f"ROOT_PASS={shlex.quote(GOOD_PASSWORD)}; ENCRYPT=1; UNATTENDED=1; "
            f"LUKS_PASSPHRASE_FILE={shlex.quote(str(self.passfile))}; validate_unattended "
            "&& echo VALID"
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("VALID", res.stdout)


class EncryptedFlowTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.fake = FakeTools(Path(self.tmp.name))

    def test_unencrypted_sequence_has_no_luks(self) -> None:
        res = _run_install_stages(self.fake, encrypt=0)
        self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
        calls = self.fake.calls()
        log_text = "\n".join(calls)

        self.assertNotIn("cryptsetup", log_text)
        self.assertFalse((self.fake.target / "etc" / "crypttab").exists())
        hooks_line = next(line for line in (self.fake.target / "etc" / "mkinitcpio.conf").read_text().splitlines()
                          if line.startswith("HOOKS="))
        self.assertNotIn("encrypt", hooks_line)
        self.assertNotIn("lvm2", hooks_line)

        self.assertGreaterEqual(self.fake.find_call("mkfs.fat -F32 -n ANGELOS-ESP /dev/vdb1"), 0)
        self.assertGreaterEqual(self.fake.find_call("mkfs.ext4 -F -L ANGELOS /dev/vdb2"), 0)
        self.assertGreaterEqual(self.fake.find_call(f"mount /dev/vdb2 {self.fake.target}"), 0)
        self.assertGreaterEqual(self.fake.find_call(f"mount /dev/vdb1 {self.fake.target}/boot"), 0)
        self.assertGreaterEqual(self.fake.find_call(f"pacstrap -C"), 0)
        self.assertGreaterEqual(self.fake.find_call(f"arch-chroot {self.fake.target} mkinitcpio -P"), 0)
        entry = (self.fake.target / "boot" / "loader" / "entries" / "angelos.conf").read_text()
        self.assertIn(f"root=UUID={ROOT_FS_UUID}", entry)
        self.assertIn("angelos.boot=normal", entry)
        self.assertNotIn("cryptdevice=", entry)
        # finish unmounts the ESP and the target, in this order.
        umount_boot = self.fake.find_call(f"umount {self.fake.target}/boot")
        umount_root = self.fake.find_call(f"umount -R {self.fake.target}")
        self.assertGreaterEqual(umount_boot, 0)
        self.assertGreater(umount_root, umount_boot)
        self.assertIn("AngelOS! is installed.", res.stdout)
        self.assertNotIn(GOOD_PASSWORD, res.stdout + res.stderr + self.fake.install_log.read_text())

    def test_encrypted_sequence(self) -> None:
        res = _run_install_stages(self.fake, encrypt=1)
        self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
        calls = self.fake.calls()

        fmt = self.fake.find_call("cryptsetup luksFormat --type luks2 --batch-mode --key-file - /dev/vdb2")
        opn = self.fake.find_call("cryptsetup open --key-file - /dev/vdb2 cryptroot")
        mkfs = self.fake.find_call("mkfs.ext4 -F -L ANGELOS /dev/mapper/cryptroot")
        mount_root = self.fake.find_call(f"mount /dev/mapper/cryptroot {self.fake.target}")
        mount_boot = self.fake.find_call(f"mount /dev/vdb1 {self.fake.target}/boot")
        pacstrap = self.fake.find_call("pacstrap -C")
        mkinitcpio = self.fake.find_call(f"arch-chroot {self.fake.target} mkinitcpio -P")
        bootctl = self.fake.find_call(f"arch-chroot {self.fake.target} bootctl --esp-path=/boot install")
        close = self.fake.find_call("cryptsetup close cryptroot")
        self.assertGreaterEqual(fmt, 0, "\n".join(calls))
        self.assertGreater(opn, fmt)
        self.assertGreater(mkfs, opn)
        self.assertGreater(mount_root, mkfs)
        self.assertGreater(mount_boot, mount_root)
        self.assertGreater(pacstrap, mount_boot)
        self.assertGreater(mkinitcpio, pacstrap)
        self.assertGreater(bootctl, mkinitcpio)
        self.assertGreater(close, bootctl)

        # The fake cryptsetup received the passphrase only on standard input.
        self.assertEqual((self.fake.state / "passphrase").read_text(), LUKS_PASS)
        self.assertEqual((self.fake.state / "open_passphrase").read_text(), LUKS_PASS)
        for line in calls:
            self.assertNotIn(LUKS_PASS, line)

        crypttab = (self.fake.target / "etc" / "crypttab").read_text()
        self.assertIn(f"cryptroot UUID={LUKS_UUID} none luks", crypttab)

        hooks_line = next(
            line for line in (self.fake.target / "etc" / "mkinitcpio.conf").read_text().splitlines()
            if line.startswith("HOOKS=")
        )
        hooks = hooks_line.split("(", 1)[1].split(")", 1)[0].split()
        self.assertIn("encrypt", hooks)
        self.assertIn("filesystems", hooks)
        self.assertLess(hooks.index("encrypt"), hooks.index("filesystems"))
        self.assertNotIn("lvm2", hooks)

        entry = (self.fake.target / "boot" / "loader" / "entries" / "angelos.conf").read_text()
        self.assertIn(
            f"options cryptdevice=UUID={LUKS_UUID}:cryptroot root=/dev/mapper/cryptroot "
            "rw quiet loglevel=6 angelos.boot=normal", entry)
        fallback = (self.fake.target / "boot" / "loader" / "entries" / "angelos-fallback.conf").read_text()
        self.assertIn("cryptdevice=UUID=", fallback)
        self.assertIn("root=/dev/mapper/cryptroot", fallback)

        # No passphrase in installer output, log, or command arguments.
        for text in (res.stdout, res.stderr, self.fake.install_log.read_text(),
                     "\n".join(calls)):
            self.assertNotIn(LUKS_PASS, text)
        self.assertIn("LUKS UUID: " + LUKS_UUID, res.stdout)

    def test_mkinitcpio_lvm2_only_when_enabled(self) -> None:
        conf = self.fake.target / "etc" / "mkinitcpio.conf"
        conf.parent.mkdir(parents=True, exist_ok=True)
        conf.write_text(MKINITCPIO_TEMPLATE.read_text(encoding="utf-8"), encoding="utf-8")
        res = _bash(
            "ENCRYPT=1; LUKS_USE_LVM=1; "
            f"update_mkinitcpio_crypto {shlex.quote(str(conf))}",
            env=self.fake.env(),
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        hooks_line = next(line for line in conf.read_text().splitlines()
                          if line.startswith("HOOKS="))
        hooks = hooks_line.split("(", 1)[1].split(")", 1)[0].split()
        self.assertIn("encrypt", hooks)
        self.assertIn("lvm2", hooks)
        self.assertIn("filesystems", hooks)
        self.assertLess(hooks.index("encrypt"), hooks.index("lvm2"))
        self.assertLess(hooks.index("lvm2"), hooks.index("filesystems"))

        # Default (no LVM): only encrypt, before filesystems.
        conf2 = self.fake.target / "etc" / "mkinitcpio-plain.conf"
        conf2.write_text(MKINITCPIO_TEMPLATE.read_text(encoding="utf-8"), encoding="utf-8")
        res = _bash(
            "ENCRYPT=1; LUKS_USE_LVM=0; "
            f"update_mkinitcpio_crypto {shlex.quote(str(conf2))}",
            env=self.fake.env(),
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        hooks2 = next(line for line in conf2.read_text().splitlines()
                      if line.startswith("HOOKS="))
        tokens = hooks2.split("(", 1)[1].split(")", 1)[0].split()
        self.assertNotIn("lvm2", tokens)
        self.assertLess(tokens.index("encrypt"), tokens.index("filesystems"))

    def test_pacstrap_failure_cleans_up_mounts_and_cryptsetup(self) -> None:
        res = _run_install_stages(self.fake, encrypt=1, stop_before="",
                                  extra_env={"FAKE_FAIL_PACSTRAP": "1"})
        self.assertNotEqual(res.returncode, 0)
        self.assertEqual(res.returncode, 5, res.stderr)
        self.assertIn("Base system installation failed", res.stderr)
        calls = self.fake.calls()
        close = self.fake.find_call("cryptsetup close cryptroot")
        umount_boot = self.fake.find_call(f"umount {self.fake.target}/boot")
        umount_root = self.fake.find_call(f"umount -R {self.fake.target}")
        self.assertGreaterEqual(close, 0, "\n".join(calls))
        self.assertGreaterEqual(umount_boot, 0, "\n".join(calls))
        self.assertGreater(umount_root, umount_boot)
        self.assertGreater(close, umount_root)
        for text in (res.stdout, res.stderr, self.fake.install_log.read_text(),
                     "\n".join(calls)):
            self.assertNotIn(LUKS_PASS, text)

    def test_cryptsetup_open_failure_still_closes(self) -> None:
        res = _run_install_stages(self.fake, encrypt=1,
                                  extra_env={"FAKE_FAIL_OPEN": "1"})
        self.assertEqual(res.returncode, 5, res.stderr)
        self.assertIn("cryptsetup open failed", res.stderr)
        self.assertGreaterEqual(self.fake.find_call("cryptsetup close cryptroot"), 0,
                                "\n".join(self.fake.calls()))
        self.assertNotIn(LUKS_PASS, res.stdout + res.stderr + self.fake.install_log.read_text())

    def test_cleanup_detaches_loop_devices_and_mounts(self) -> None:
        res = _bash(
            "DRY_RUN=0; "
            f"TARGET={shlex.quote(str(self.fake.target))}; "
            "ESP_MOUNTED=1; TARGET_MOUNTED=1; LUKS_OPENED=1; "
            "CLEANUP_DONE=0; LOOP_DEVICES=(/dev/loop7); cleanup_target",
            env=self.fake.env(),
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        calls = self.fake.calls()
        self.assertGreaterEqual(self.fake.find_call(f"umount {self.fake.target}/boot"), 0,
                                "\n".join(calls))
        self.assertGreaterEqual(self.fake.find_call(f"umount -R {self.fake.target}"), 0)
        self.assertGreaterEqual(self.fake.find_call("cryptsetup close cryptroot"), 0)
        self.assertGreaterEqual(self.fake.find_call("losetup -d /dev/loop7"), 0)


class DryRunSequenceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.passfile = self.dir / "luks.pass"
        self.passfile.write_text(LUKS_PASS + "\n", encoding="utf-8")
        self.passfile.chmod(0o600)
        self.config = self.dir / "install.conf"
        self.target = self.dir / "target"
        self.target.mkdir()
        self.log = self.dir / "install.log"
        self.log.write_text("", encoding="utf-8")

    def _run_dry(self, encrypt: str) -> subprocess.CompletedProcess[str]:
        self.config.write_text(
            "DISK=/dev/fake\nHOSTNAME=cfg-host\nUSER=cfguser\n"
            "TIMEZONE=Europe/Paris\nLOCALE=fr_FR.UTF-8\nKEYMAP=fr\n"
            "NO_EXTRAS=yes\nBOOTLOADER=systemd-boot\n"
            f"ENCRYPT={encrypt}\n"
            f"LUKS_PASSPHRASE_FILE={self.passfile}\n"
            f"PASSWORD={GOOD_PASSWORD}\nROOT_PASSWORD={GOOD_PASSWORD}\n",
            encoding="utf-8",
        )
        body = (
            "require_root() { :; }\n"
            "check_prerequisites() { :; }\n"
            "copy_live_assets() { echo STUB_COPY_ASSETS; }\n"
            "verify_design() { :; }\n"
            "create_layout() { :; }\n"
            "setup_vencord() { :; }\n"
            'main "$@"\n'
        )
        return _bash(body, args=["--unattended", "--config", str(self.config),
                                "--dry-run"],
                     env={"ANGELOS_INSTALL_LOG": str(self.log),
                          "ANGELOS_INSTALL_TARGET": str(self.target),
                          "ANGELOS_INSTALL_PACKAGE_LIST": str(ROOT / "profile/airootfs/usr/share/angelos/install/packages"),
                          "ANGELOS_INSTALL_MKINITCPIO_TEMPLATE": str(MKINITCPIO_TEMPLATE)})

    def test_dry_run_without_encrypt_unchanged(self) -> None:
        res = self._run_dry("no")
        self.assertEqual(res.returncode, 0, res.stderr)
        out = res.stdout
        self.assertIn("+ wipefs -a /dev/fake", out)
        self.assertIn("+ sgdisk -n 2:0:0 -t 2:8300 -c 2:ANGELOS-ROOT /dev/fake", out)
        self.assertIn("+ mkfs.ext4 -F -L ANGELOS /dev/fake2", out)
        self.assertIn(f"+ mount /dev/fake2 {self.target}", out)
        self.assertIn(f"+ mount /dev/fake1 {self.target}/boot", out)
        self.assertNotIn("cryptsetup luksFormat", out)
        self.assertNotIn("cryptsetup open", out)
        self.assertNotIn("cryptsetup close", out)
        self.assertNotIn("crypttab", out)

    def test_dry_run_with_encrypt_luks_order(self) -> None:
        res = self._run_dry("yes")
        self.assertEqual(res.returncode, 0, res.stderr)
        out = res.stdout
        steps = [
            "+ sgdisk -n 2:0:0 -t 2:8300 -c 2:ANGELOS-ROOT /dev/fake",
            "+ cryptsetup luksFormat --type luks2 --batch-mode --key-file - /dev/fake2",
            "+ cryptsetup open --key-file - /dev/fake2 cryptroot",
            "+ mkfs.fat -F32 -n ANGELOS-ESP /dev/fake1",
            "+ mkfs.ext4 -F -L ANGELOS /dev/mapper/cryptroot",
            f"+ mount /dev/mapper/cryptroot {self.target}",
            f"+ mount /dev/fake1 {self.target}/boot",
            "+ pacstrap -C",
            "/etc/crypttab: cryptroot UUID=<luks-uuid> none luks",
            "add encrypt before filesystems",
            f"+ arch-chroot {self.target} mkinitcpio -P",
            f"+ arch-chroot {self.target} bootctl --esp-path=/boot install",
        ]
        positions = []
        for needle in steps:
            index = out.find(needle)
            self.assertGreaterEqual(index, 0, f"missing {needle!r} in:\n{out}")
            positions.append(index)
        self.assertEqual(positions, sorted(positions), out)
        self.assertIn("Dry run finished", out)
        self.assertNotIn(LUKS_PASS, out)
        self.assertNotIn(LUKS_PASS, res.stderr)
        self.assertNotIn(LUKS_PASS, self.log.read_text())

    def test_boot_root_arg_encrypted(self) -> None:
        res = _bash(
            f"ENCRYPT=1; LUKS_UUID={LUKS_UUID}; boot_root_arg"
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(
            res.stdout.strip(),
            f"cryptdevice=UUID={LUKS_UUID}:cryptroot root=/dev/mapper/cryptroot",
        )


if __name__ == "__main__":
    unittest.main()
