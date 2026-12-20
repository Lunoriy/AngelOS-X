#!/usr/bin/env python3
"""Offline tests for the hardened installer error paths and the QEMU install driver.

Covers invalid configuration, missing target device, a simulated pacstrap
failure, dry-run rendering, fstab/bootloader UUID handling, the QEMU host
preflight checks and the driver's --dry-run summary. No root, block device,
QEMU or ISO needed.
"""
from __future__ import annotations

import contextlib
import io
import os
import shlex
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

TOOLS = Path(__file__).resolve().parent
ROOT = TOOLS.parent
CORE = ROOT / "profile" / "airootfs" / "usr" / "share" / "angelos" / "tools" / "angelos-install-core"
ANGEL_PASSWD = ROOT / "profile" / "airootfs" / "usr" / "local" / "bin" / "angel-passwd"

sys.path.insert(0, str(TOOLS))

from qemu_install.main import (DEFAULT_SETTINGS, HOST_TOOLS, _policy_ok,  # noqa: E402
                               generate_password, main as qemu_main,
                               missing_host_tools, preflight_problems,
                               validate_disk_size, validate_settings)
from qemu_install.preflight import LUKS_KEY_PATH, _installer_config  # noqa: E402

GOOD_PASSWORD = "Qz7!mR4#vT9@kL2p"
OTHER_PASSWORD = "Wm8@nB3$xC6&pJ5r"


def _bash(body: str, args: list[str] | None = None,
          env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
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
                              timeout=60)


def _write_exec(path: Path, content: str) -> None:
    path.write_text(content)
    path.chmod(path.stat().st_mode | stat.S_IXUSR)


class InstallerHardeningTests(unittest.TestCase):
    """Offline tests for the hardened error paths, UUID handling and dry run."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.config = self.dir / "install.conf"
        self.config.write_text(
            "DISK=/dev/configdisk\nHOSTNAME=cfg-host\nUSER=cfguser\n"
            "TIMEZONE=Europe/Paris\nLOCALE=fr_FR.UTF-8\nKEYMAP=fr\n"
            "NO_EXTRAS=yes\nENCRYPT=no\nBOOTLOADER=systemd-boot\n"
            f"PASSWORD={GOOD_PASSWORD}\nROOT_PASSWORD={GOOD_PASSWORD}\n"
        )
        self.packages = self.dir / "packages.x86_64"
        self.packages.write_text("# test list\nbase\nlinux-angel\n")
        self.log = self.dir / "install.log"
        self.log.write_text("")
        self.base_env = {
            "ANGELOS_INSTALL_PACKAGE_LIST": str(self.packages),
            "ANGELOS_INSTALL_LOG": str(self.log),
        }

    def test_unknown_option_and_invalid_config_exit_2(self) -> None:
        res = _bash('main "$@"', ["--bogus"], env=self.base_env)
        self.assertEqual(res.returncode, 2, res.stderr)
        self.assertIn("Unknown option", res.stderr)

        bad = self.dir / "bad.conf"
        bad.write_text("this is not a setting\n")
        res = _bash('main "$@"', ["--config", str(bad), "--dry-run"],
                    env=self.base_env)
        self.assertEqual(res.returncode, 2, res.stderr)
        self.assertIn("Invalid line 1", res.stderr)

    def test_missing_target_device_is_rejected(self) -> None:
        res = _bash(
            "require_root() { :; }\ncheck_prerequisites() { :; }\n"
            "main \"$@\"\n",
            ["--config", str(self.config), "--unattended",
             "--disk", "/dev/definitely-not-a-device"],
            env=self.base_env,
        )
        self.assertEqual(res.returncode, 4, res.stderr)
        self.assertIn("Not a block device: /dev/definitely-not-a-device", res.stderr)
        self.assertNotIn("+ wipefs", res.stdout)

        no_disk = self.dir / "no-disk.conf"
        no_disk.write_text(
            "HOSTNAME=cfg-host\nUSER=cfguser\nNO_EXTRAS=yes\n"
            f"PASSWORD={GOOD_PASSWORD}\nROOT_PASSWORD={GOOD_PASSWORD}\n"
        )
        res = _bash(
            "require_root() { :; }\ncheck_prerequisites() { :; }\n"
            "main \"$@\"\n",
            ["--config", str(no_disk), "--unattended"],
            env=self.base_env,
        )
        self.assertEqual(res.returncode, 2, res.stderr)
        self.assertIn("requires a target disk", res.stderr)

        res = _bash(
            "INTERACTIVE=0; UNATTENDED=0; ASSUME_YES=0; DISK=; choose_disk"
        )
        self.assertEqual(res.returncode, 4, res.stderr)
        self.assertIn("No target disk given", res.stderr)

        res = _bash(
            "INTERACTIVE=0; UNATTENDED=1; ASSUME_YES=0; DISK=relative/disk; "
            "choose_disk"
        )
        self.assertEqual(res.returncode, 4, res.stderr)
        self.assertIn("Target must be a device path under /dev", res.stderr)

    def test_pacstrap_failure_reports_step_exit_5(self) -> None:
        target = self.dir / "target"
        target.mkdir()
        res = _bash(
            "run() {\n"
            "  log \"+ $*\"\n"
            "  [[ $1 == pacstrap ]] && return 42\n"
            "  echo \"+ $*\"\n"
            "}\n"
            f"TARGET={shlex.quote(str(target))}\n"
            "EXTRA_PACKAGES=(); install_packages\n",
            env=self.base_env,
        )
        self.assertEqual(res.returncode, 5, res.stderr)
        self.assertIn("pacstrap exited with status 42", res.stderr)
        log_text = self.log.read_text()
        self.assertIn("ERROR: Base system installation failed", log_text)
        self.assertIn("+ pacstrap", log_text)
        self.assertFalse((target / "etc").exists())

    def test_fstab_uuid_verification_and_lookup(self) -> None:
        good = self.dir / "good.fstab"
        good.write_text(
            "# test fstab\n"
            "UUID=1111-2222 /boot vfat defaults 0 2\n"
            "UUID=abcd-1234 / ext4 rw,relatime 0 1\n"
        )
        res = _bash(
            "verify_fstab_uuids \"$1\" && echo VALID\n"
            "printf 'ROOT=%s\\n' \"$(fstab_uuid_for \"$1\" /)\"\n",
            args=[str(good)],
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("VALID", res.stdout)
        self.assertIn("ROOT=UUID=abcd-1234", res.stdout)

        bad = self.dir / "bad.fstab"
        bad.write_text("/dev/sda2 / ext4 rw 0 1\nUUID=1111-2222 /boot vfat defaults 0 2\n")
        res = _bash("verify_fstab_uuids \"$1\" && echo VALID || echo REJECTED",
                    args=[str(bad)])
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("REJECTED", res.stdout)
        self.assertNotIn("VALID", res.stdout)

        res = _bash("verify_fstab_uuids \"$1\" && echo VALID || echo REJECTED",
                    args=[str(self.dir / "missing.fstab")])
        self.assertIn("REJECTED", res.stdout)

    def test_boot_root_arg_uses_uuids(self) -> None:
        res = _bash("ENCRYPT=0; ROOT_UUID=; boot_root_arg && echo SET || echo MISSING")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("MISSING", res.stdout)
        self.assertNotIn("root=UUID", res.stdout)

        res = _bash("ENCRYPT=0; ROOT_UUID=abcd-1234; boot_root_arg")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(res.stdout.strip(), "root=UUID=abcd-1234")

        res = _bash("ENCRYPT=1; LUKS_UUID=1111-2222; boot_root_arg")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(
            res.stdout.strip(),
            "cryptdevice=UUID=1111-2222:cryptroot root=/dev/mapper/cryptroot",
        )

        res = _bash(
            "ENCRYPT=1; LUKS_UUID=; "
            "boot_root_arg && echo SET || echo MISSING"
        )
        self.assertIn("MISSING", res.stdout)

    def test_configure_bootloader_writes_uuid_entries(self) -> None:
        target = self.dir / "target"
        target.mkdir()
        res = _bash(
            "run() { echo \"+ $*\"; }\n"
            "DRY_RUN=0; ENCRYPT=0; ROOT_UUID=abcd-1234; "
            f"TARGET={shlex.quote(str(target))}; configure_bootloader\n"
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        loader = target / "boot" / "loader"
        self.assertEqual(
            (loader / "loader.conf").read_text().splitlines(),
            ["default  angelos.conf", "timeout  4", "console-mode max", "editor   no"],
        )
        entry = (loader / "entries" / "angelos.conf").read_text()
        self.assertIn("linux   /vmlinuz-linux-angel", entry)
        self.assertIn("initrd  /initramfs-linux-angel.img", entry)
        self.assertIn("root=UUID=abcd-1234", entry)
        self.assertIn("angelos.boot=normal", entry)
        fallback = (loader / "entries" / "angelos-fallback.conf").read_text()
        self.assertIn("initrd  /initramfs-linux-angel-fallback.img", fallback)
        self.assertIn("root=UUID=abcd-1234", fallback)

        empty = self.dir / "target-empty"
        empty.mkdir()
        res = _bash(
            "run() { :; }\n"
            "DRY_RUN=0; ENCRYPT=0; ROOT_UUID=; "
            f"TARGET={shlex.quote(str(empty))}; configure_bootloader\n"
        )
        self.assertEqual(res.returncode, 5, res.stderr)
        self.assertIn("Root identifier missing", res.stderr)
        self.assertFalse((empty / "boot" / "loader" / "entries" / "angelos.conf").exists())

    def test_main_dry_run_renders_steps_and_writes_log(self) -> None:
        res = _bash(
            "require_root() { :; }\n"
            "check_prerequisites() { :; }\n"
            "copy_live_assets() { echo STUB_COPY_ASSETS; }\n"
            "verify_design() { :; }\n"
            "configure_system() { :; }\n"
            "create_layout() { :; }\n"
            "setup_vencord() { :; }\n"
            "main \"$@\"\n",
            ["--unattended", "--config", str(self.config),
             "--disk", "/dev/fake", "--dry-run"],
            env=self.base_env,
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        out = res.stdout
        for expected in (
            "+ wipefs -a /dev/fake",
            "+ sgdisk --zap-all /dev/fake",
            "+ sgdisk -n 1:0:+1G -t 1:ef00 -c 1:ANGELOS-ESP /dev/fake",
            "+ sgdisk -n 2:0:0 -t 2:8300 -c 2:ANGELOS-ROOT /dev/fake",
            "+ mkfs.fat -F32 -n ANGELOS-ESP /dev/fake1",
            "+ mkfs.ext4 -F -L ANGELOS /dev/fake2",
            "+ mount /dev/fake2 /mnt",
            "+ mount /dev/fake1 /mnt/boot",
            "+ pacstrap -C",
            "+ genfstab -U /mnt > /mnt/etc/fstab",
            "+ arch-chroot /mnt bootctl --esp-path=/boot install",
            "+ arch-chroot /mnt systemctl enable angelos-boot-video.service",
            "+ arch-chroot /mnt systemctl enable angelos-update-check.timer",
            "STUB_COPY_ASSETS",
            "Dry run finished",
        ):
            self.assertIn(expected, out)
        self.assertNotIn(GOOD_PASSWORD, out)
        self.assertNotIn("AngelOS! is installed.", out)

        log_text = self.log.read_text()
        self.assertIn("==> Partitioning /dev/fake", log_text)
        self.assertIn("+ wipefs -a /dev/fake", log_text)
        self.assertIn("+ arch-chroot /mnt bootctl --esp-path=/boot install", log_text)
        self.assertNotIn(GOOD_PASSWORD, log_text)


class QemuPreflightTests(unittest.TestCase):
    """Host preflight, settings validation and the driver's dry run."""

    def test_validate_settings(self) -> None:
        self.assertEqual(validate_settings(DEFAULT_SETTINGS), [])
        cases = [
            ({"hostname": "bad host"}, "invalid hostname"),
            ({"hostname": ""}, "invalid hostname"),
            ({"user": "root"}, "invalid user"),
            ({"user": "Angel"}, "invalid user"),
            ({"locale": "de_DE"}, "invalid locale"),
            ({"locale": "de_DE.ISO-8859-1"}, "invalid locale"),
            ({"keymap": "de;rm"}, "invalid keymap"),
            ({"filesystem": "xfs"}, "unsupported filesystem"),
            ({"bootloader": "grub"}, "unsupported bootloader"),
            ({"encrypt": "maybe"}, "unsupported encrypt value"),
            ({"timezone": ""}, "timezone"),
        ]
        for override, message in cases:
            settings = dict(DEFAULT_SETTINGS, **override)
            errors = validate_settings(settings)
            self.assertTrue(any(message in e for e in errors), (override, errors))

    def test_encrypt_settings_and_installer_config(self) -> None:
        settings = dict(DEFAULT_SETTINGS, encrypt="yes")
        self.assertEqual(validate_settings(settings), [])
        config = _installer_config(settings, "/dev/vdb", GOOD_PASSWORD, OTHER_PASSWORD)
        self.assertIn("ENCRYPT=1\n", config)
        self.assertIn(f"LUKS_PASSPHRASE_FILE={LUKS_KEY_PATH}\n", config)
        plain = _installer_config(DEFAULT_SETTINGS, "/dev/vdb",
                                  GOOD_PASSWORD, OTHER_PASSWORD)
        self.assertIn("ENCRYPT=0\n", plain)
        self.assertNotIn("LUKS_PASSPHRASE_FILE", plain)

    def test_validate_disk_size(self) -> None:
        self.assertIsNone(validate_disk_size("24G"))
        self.assertIsNone(validate_disk_size("20G"))
        self.assertIsNone(validate_disk_size("21504M"))
        for bad in ("10G", "2M", "", "big", "24GB", "-24G"):
            self.assertIsNotNone(validate_disk_size(bad), bad)
        self.assertIn("at least 20 GiB", validate_disk_size("10G") or "")

    def test_preflight_problems_ready_and_missing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            ready = preflight_problems(
                settings=DEFAULT_SETTINGS, disk_size="24G", out=out,
                which=lambda tool: f"/usr/bin/{tool}",
                ovmf=lambda: "/usr/share/ovmf/OVMF_CODE.fd",
                usage=lambda path: SimpleNamespace(free=100 * 1024 ** 3),
            )
            self.assertEqual(ready, [])

            missing = preflight_problems(
                settings=DEFAULT_SETTINGS, disk_size="24G", out=out,
                which=lambda tool: None,
                ovmf=lambda: (_ for _ in ()).throw(RuntimeError("OVMF not found")),
                usage=lambda path: SimpleNamespace(free=100 * 1024 ** 3),
            )
            for tool in HOST_TOOLS:
                self.assertIn(f"missing host tool: {tool}", missing)
            self.assertTrue(any("OVMF firmware not usable: OVMF not found" in m for m in missing))

            low = preflight_problems(
                settings=DEFAULT_SETTINGS, disk_size="24G", out=out,
                which=lambda tool: f"/usr/bin/{tool}",
                ovmf=lambda: "/usr/share/ovmf/OVMF_CODE.fd",
                usage=lambda path: SimpleNamespace(free=5 * 1024 ** 3),
            )
            self.assertEqual(len(low), 1)
            self.assertIn("not enough free space", low[0])

            invalid = preflight_problems(
                settings=dict(DEFAULT_SETTINGS, hostname="bad host"),
                disk_size="10G", out=out,
                which=lambda tool: f"/usr/bin/{tool}",
                ovmf=lambda: "/usr/share/ovmf/OVMF_CODE.fd",
                usage=lambda path: SimpleNamespace(free=100 * 1024 ** 3),
            )
            self.assertTrue(any("invalid hostname" in m for m in invalid))
            self.assertTrue(any("at least 20 GiB" in m for m in invalid))

    def test_missing_host_tools_lists_all(self) -> None:
        tools = missing_host_tools(which=lambda tool: None,
                                   ovmf=lambda: "/ovmf/OVMF_CODE.fd")
        self.assertEqual(len(tools), len(HOST_TOOLS))

    def test_driver_dry_run_and_invalid_settings(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "out"
            buf = io.StringIO()
            old_argv = sys.argv
            try:
                sys.argv = ["qemu-install-test.py", "--dry-run", "--out", str(out)]
                with contextlib.redirect_stdout(buf):
                    code = qemu_main()
            finally:
                sys.argv = old_argv
            self.assertEqual(code, 0, buf.getvalue())
            summary = (out / "summary.md").read_text()
            self.assertIn("**Result:** SKIP", summary)
            self.assertIn("Planned installer steps (dry run)", summary)
            self.assertIn("<generated user password>", summary)
            self.assertIn("dry run - QEMU was not started", summary)
            self.assertNotIn("| **FAIL** |", summary)
            self.assertIn("encrypt=no", summary)

            enc_out = Path(tmp) / "out-enc"
            buf = io.StringIO()
            try:
                sys.argv = ["qemu-install-test.py", "--dry-run", "--encrypt",
                            "--out", str(enc_out)]
                with contextlib.redirect_stdout(buf):
                    code = qemu_main()
            finally:
                sys.argv = old_argv
            self.assertEqual(code, 0, buf.getvalue())
            enc_summary = (enc_out / "summary.md").read_text()
            self.assertIn("encrypt=yes", enc_summary)
            self.assertIn("ENCRYPT=1", enc_summary)
            self.assertIn(f"LUKS_PASSPHRASE_FILE={LUKS_KEY_PATH}", enc_summary)
            self.assertIn("| **SKIP** |", enc_summary)
            self.assertNotIn("Correct-Horse", enc_summary)

            bad_out = Path(tmp) / "bad-out"
            buf = io.StringIO()
            try:
                sys.argv = ["qemu-install-test.py", "--dry-run", "--out", str(bad_out),
                            "--hostname", "bad host"]
                with contextlib.redirect_stdout(buf):
                    code = qemu_main()
            finally:
                sys.argv = old_argv
            self.assertEqual(code, 1, buf.getvalue())
            bad_summary = (bad_out / "summary.md").read_text()
            self.assertIn("invalid hostname", bad_summary)
            self.assertIn("| **FAIL** | settings |", bad_summary)

            bad_disk = Path(tmp) / "bad-disk"
            buf = io.StringIO()
            try:
                sys.argv = ["qemu-install-test.py", "--dry-run", "--out", str(bad_disk),
                            "--disk-size", "5G"]
                with contextlib.redirect_stdout(buf):
                    code = qemu_main()
            finally:
                sys.argv = old_argv
            self.assertEqual(code, 1, buf.getvalue())
            self.assertIn("at least 20 GiB", (bad_disk / "summary.md").read_text())


if __name__ == "__main__":
    unittest.main()
