#!/usr/bin/env python3
"""Offline tests for the unattended installer option and QEMU install helpers.

The installer tests source packages/angelos-suite/rootfs/.../angelos-install-core in bash,
replace system-dependent functions with stubs and run the real option parsing,
validation and dry-run installer logic. No root, block device or QEMU needed.
"""
from __future__ import annotations

import os
import shlex
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
ROOT = TOOLS.parent
SUITE = ROOT / "packages" / "angelos-suite" / "rootfs"
CORE = SUITE / "usr" / "share" / "angelos" / "tools" / "angelos-install-core"
ANGEL_PASSWD = SUITE / "usr" / "local" / "bin" / "angel-passwd"

sys.path.insert(0, str(TOOLS))

from qemu_install.esp import find_esp_offset, instrument_loader_entry  # noqa: E402
from qemu_install.main import _policy_ok, generate_password  # noqa: E402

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


class InstallerConfigTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.config = Path(self.tmp.name) / "install.conf"
        self.config.write_text(
            "# unattended test\n"
            'DISK="/dev/configdisk"\n'
            "HOSTNAME=config-host\n"
            "USER='cfguser'\n"
            "TIMEZONE=Europe/Paris\n"
            "LOCALE=fr_FR.UTF-8\n"
            "KEYMAP=fr\n"
            "NO_EXTRAS=yes\n"
            "ENCRYPT=no\n"
            "BOOTLOADER=systemd-boot\n"
            f"PASSWORD={GOOD_PASSWORD}\n"
            f"ROOT_PASSWORD={GOOD_PASSWORD}\n"
        )

    def test_defaults_unchanged(self) -> None:
        res = _bash(
            "printf 'HOSTNAME=%s\\nUSER=%s\\nFILESYSTEM=%s\\nTIMEZONE=%s\\n"
            "LOCALE=%s\\nKEYMAP=%s\\nENCRYPT=%s\\nUNATTENDED=%s\\n"
            "ASSUME_YES=%s\\nBOOTLOADER=%s\\n' "
            '"$HOSTNAME" "$USERNAME" "$FILESYSTEM" "$TIMEZONE" "$LOCALE" '
            '"$KEYMAP" "$ENCRYPT" "$UNATTENDED" "$ASSUME_YES" "$BOOTLOADER"')
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(
            res.stdout.strip().splitlines(),
            [
                "HOSTNAME=angelos",
                "USER=angel",
                "FILESYSTEM=ext4",
                "TIMEZONE=Europe/Berlin",
                "LOCALE=de_DE.UTF-8",
                "KEYMAP=de",
                "ENCRYPT=0",
                "UNATTENDED=0",
                "ASSUME_YES=0",
                "BOOTLOADER=systemd-boot",
            ],
        )

    def test_env_config_cli_precedence_and_unattended(self) -> None:
        res = _bash(
            "prepare_configuration \"$@\"\n"
            "printf 'DISK=%s\\nHOSTNAME=%s\\nUSER=%s\\nUSER_SET=%s\\n"
            "TIMEZONE=%s\\nLOCALE=%s\\nKEYMAP=%s\\nEXTRAS_MODE=%s\\n"
            "UNATTENDED=%s\\nASSUME_YES=%s\\nINTERACTIVE=%s\\n' "
            '"$DISK" "$HOSTNAME" "$USERNAME" "$USER_SET" "$TIMEZONE" "$LOCALE" '
            '"$KEYMAP" "$EXTRAS_MODE" "$UNATTENDED" "$ASSUME_YES" "$INTERACTIVE"',
            args=["--config", str(self.config), "--hostname", "from-cli",
                  "--unattended", "--dry-run"],
            env={"ANGELOS_INSTALL_DISK": "/dev/envdisk",
                 "ANGELOS_INSTALL_HOSTNAME": "from-env"},
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        values = dict(line.split("=", 1) for line in res.stdout.strip().splitlines())
        self.assertEqual(values["DISK"], "/dev/configdisk")
        self.assertEqual(values["HOSTNAME"], "from-cli")
        self.assertEqual(values["USER"], "cfguser")
        self.assertEqual(values["USER_SET"], "1")
        self.assertEqual(values["TIMEZONE"], "Europe/Paris")
        self.assertEqual(values["LOCALE"], "fr_FR.UTF-8")
        self.assertEqual(values["KEYMAP"], "fr")
        self.assertEqual(values["EXTRAS_MODE"], "off")
        self.assertEqual(values["UNATTENDED"], "1")
        self.assertEqual(values["ASSUME_YES"], "1")
        self.assertEqual(values["INTERACTIVE"], "0")

    def test_env_config_env_and_config_only(self) -> None:
        res = _bash(
            'prepare_configuration "$@"\nprintf "DISK=%s\\nHOSTNAME=%s\\n" '
            '"$DISK" "$HOSTNAME"',
            args=["--config", str(self.config)],
            env={"ANGELOS_INSTALL_DISK": "/dev/envdisk",
                 "ANGELOS_INSTALL_HOSTNAME": "from-env"},
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("DISK=/dev/configdisk", res.stdout)
        self.assertIn("HOSTNAME=config-host", res.stdout)

    def test_invalid_config_line_and_unknown_key(self) -> None:
        bad_line = Path(self.tmp.name) / "bad-line.conf"
        bad_line.write_text("not a key value line\n")
        res = _bash('prepare_configuration "$@"', args=["--config", str(bad_line)])
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("Invalid line 1", res.stderr)

        unknown = Path(self.tmp.name) / "unknown.conf"
        unknown.write_text("MYSTERY=value\n")
        res = _bash('prepare_configuration "$@"', args=["--config", str(unknown)])
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("Unknown key 'MYSTERY'", res.stderr)

        bad_bool = Path(self.tmp.name) / "bad-bool.conf"
        bad_bool.write_text("ENCRYPT=maybe\n")
        res = _bash('prepare_configuration "$@"', args=["--config", str(bad_bool)])
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("Invalid boolean value", res.stderr)

    def test_unattended_validation_errors(self) -> None:
        cases = [
            ({"DISK": "", "USER_PASS": GOOD_PASSWORD, "ROOT_PASS": GOOD_PASSWORD,
              "ENCRYPT": "0", "UNATTENDED": "1"},
             "requires a target disk"),
            ({"DISK": "/dev/vdb", "USER_PASS": "", "ROOT_PASS": GOOD_PASSWORD,
              "ENCRYPT": "0", "UNATTENDED": "1"},
             "requires a user password"),
            ({"DISK": "/dev/vdb", "USER_PASS": GOOD_PASSWORD, "ROOT_PASS": "",
              "ENCRYPT": "0", "UNATTENDED": "1"},
             "requires a root password"),
            ({"DISK": "/dev/vdb", "USER_PASS": GOOD_PASSWORD, "ROOT_PASS": GOOD_PASSWORD,
              "ENCRYPT": "1", "UNATTENDED": "1"},
             "requires a passphrase source"),
        ]
        for values, message in cases:
            env = {f"{key}": value for key, value in values.items()}
            assigns = "; ".join(f"{key}={value!r}" for key, value in values.items())
            res = _bash(f"{assigns}; validate_unattended", env=env)
            self.assertNotEqual(res.returncode, 0, values)
            self.assertIn(message, res.stderr)

        res = _bash(
            f"DISK=/dev/vdb; USER_PASS='{GOOD_PASSWORD}'; ROOT_PASS='{GOOD_PASSWORD}'; "
            "ENCRYPT=0; UNATTENDED=1; validate_unattended && echo VALID"
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("VALID", res.stdout)

        res = _bash(
            f"DISK=/dev/vdb; USER_PASS='{GOOD_PASSWORD}'; ROOT_PASS='{GOOD_PASSWORD}'; "
            "ENCRYPT=1; LUKS_PASSPHRASE_FILE=/tmp/luks.key; UNATTENDED=1; "
            "validate_unattended && echo VALID"
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("VALID", res.stdout)

    def test_unattended_password_policy_with_real_angel_passwd(self) -> None:
        res = _bash(
            f"UNATTENDED=1; USERNAME=angel; USER_PASS='{GOOD_PASSWORD}'; "
            f"ROOT_PASS='{GOOD_PASSWORD}'; prompt_passwords"
        )
        self.assertEqual(res.returncode, 0, res.stderr)

        res = _bash(
            "UNATTENDED=1; USERNAME=angel; USER_PASS='short'; "
            f"ROOT_PASS='{GOOD_PASSWORD}'; prompt_passwords"
        )
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("User password does not meet", res.stderr)

    def test_prompt_passwords_uses_configured_tool(self) -> None:
        ok = Path(self.tmp.name) / "passwd-ok"
        _write_exec(ok, "#!/usr/bin/env bash\nexit 0\n")
        bad = Path(self.tmp.name) / "passwd-bad"
        _write_exec(bad, "#!/usr/bin/env bash\necho rejected >&2\nexit 1\n")
        res = _bash(
            "UNATTENDED=1; USERNAME=angel; USER_PASS=x; ROOT_PASS=y; prompt_passwords",
            env={"ANGELOS_INSTALL_PASSWD_BIN": str(ok)},
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("Passwords were provided by the unattended configuration.", res.stdout)
        res = _bash(
            "UNATTENDED=1; USERNAME=angel; USER_PASS=x; ROOT_PASS=y; prompt_passwords",
            env={"ANGELOS_INSTALL_PASSWD_BIN": str(bad)},
        )
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("does not meet the AngelOS! password policy", res.stderr)

    def test_extras_expansion_with_config(self) -> None:
        extras_conf = Path(self.tmp.name) / "extras.conf"
        extras_conf.write_text(
            "EXTRAS=vencord,vencord,nvidia-open-dkms\n"
            "NO_EXTRAS=0\n"
        )
        res = _bash(
            'prepare_configuration "$@"\nparse_extras "$EXTRAS_RAW"\n'
            'printf "%s\\n" "${EXTRA_PACKAGES[*]}"',
            args=["--config", str(extras_conf)],
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(
            res.stdout.strip(),
            "vencord discord nvidia-open-dkms linux-angel-headers",
        )

    def test_main_dry_run_with_stubbed_system_functions(self) -> None:
        res = _bash(
            "check_prerequisites() { :; }\n"
            "choose_disk() { :; }\n"
            "install_packages() { echo STUB_INSTALL_PACKAGES; }\n"
            "copy_live_assets() { echo STUB_COPY_LIVE_ASSETS; }\n"
            "verify_design() { :; }\n"
            "configure_system() { echo STUB_CONFIGURE_SYSTEM; }\n"
            "create_layout() { echo STUB_CREATE_LAYOUT; }\n"
            "setup_vencord() { :; }\n"
            "main \"$@\"\n",
            args=["--unattended", "--config", str(self.config),
                  "--disk", "/dev/fake", "--dry-run"],
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        out = res.stdout
        self.assertIn("STUB_INSTALL_PACKAGES", out)
        self.assertIn("STUB_COPY_LIVE_ASSETS", out)
        self.assertIn("STUB_CONFIGURE_SYSTEM", out)
        self.assertIn("+ wipefs -a /dev/fake", out)
        self.assertIn("+ sgdisk -n 1:0:+1G -t 1:ef00 -c 1:ANGELOS-ESP /dev/fake", out)
        self.assertIn("+ mkfs.fat -F32 -n ANGELOS-ESP", out)
        self.assertIn("+ mount", out)
        self.assertIn("+ arch-chroot /mnt bootctl --esp-path=/boot install", out)
        self.assertIn("+ arch-chroot /mnt systemctl enable angelos-boot-video.service", out)
        self.assertIn("Dry run finished", out)
        self.assertNotIn(GOOD_PASSWORD, out)

    def test_unknown_bootloader_rejected(self) -> None:
        res = _bash(
            "check_prerequisites() {\n"
            "  [[ $BOOTLOADER == systemd-boot ]] ||\n"
            "    die \"Unsupported bootloader '$BOOTLOADER' (only systemd-boot is supported).\"\n"
            "}\n"
            "prepare_configuration --bootloader grub\n"
            "check_prerequisites\n"
        )
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("Unsupported bootloader 'grub'", res.stderr)


class EspHelperTests(unittest.TestCase):
    def test_find_esp_offset_from_synthetic_gpt(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            disk = Path(tmp) / "disk.raw"
            data = bytearray(1024 * 1024)
            data[510:512] = b"\x55\xaa"
            header = bytearray(92)
            header[:8] = b"EFI PART"
            header[72:80] = (2).to_bytes(8, "little")  # partition entry LBA
            header[80:84] = (128).to_bytes(4, "little")
            header[84:88] = (128).to_bytes(4, "little")
            data[512:512 + len(header)] = header
            entry = bytearray(128)
            entry[0:16] = bytes.fromhex("28732ac11ff8d211ba4b00a0c93ec93b")
            entry[32:40] = (2048).to_bytes(8, "little")
            entry[40:48] = (4095).to_bytes(8, "little")
            data[2 * 512:2 * 512 + len(entry)] = entry
            disk.write_bytes(data)
            self.assertEqual(find_esp_offset(disk), 2048 * 512)

    def test_find_esp_offset_rejects_non_gpt(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            disk = Path(tmp) / "disk.raw"
            disk.write_bytes(b"\0" * 4096)
            with self.assertRaises(RuntimeError):
                find_esp_offset(disk)

    def test_instrument_loader_entry(self) -> None:
        original = (
            "title   AngelOS! Kernel 1.0 (Fable)\n"
            "linux   /vmlinuz-linux-angel\n"
            "initrd  /initramfs-linux-angel.img\n"
            "options root=UUID=abcd rw quiet loglevel=6 console=ttyS1 angelos.boot=normal\n"
        )
        patched = instrument_loader_entry(original)
        self.assertIn("root=UUID=abcd", patched)
        self.assertIn("angelos.boot=normal", patched)
        self.assertIn("loglevel=6", patched)
        self.assertNotIn("quiet", patched)
        self.assertNotIn("console=ttyS1", patched)
        self.assertIn("console=tty0 console=ttyS0,115200n8", patched)
        self.assertTrue(patched.startswith("title   AngelOS!"))
        self.assertTrue(patched.endswith("\n"))

    def test_instrument_loader_entry_requires_options(self) -> None:
        with self.assertRaises(RuntimeError):
            instrument_loader_entry("title only\nlinux /vmlinuz\n")


class PasswordGeneratorTests(unittest.TestCase):
    def test_generate_password_passes_policy(self) -> None:
        for _ in range(20):
            password = generate_password("angel")
            self.assertTrue(_policy_ok(password, "angel"), password)
            res = subprocess.run(
                ["bash", str(ANGEL_PASSWD), "--check", "--user", "angel"],
                input=password + "\n", capture_output=True, text=True, timeout=30,
            )
            if ANGEL_PASSWD.is_file():
                self.assertEqual(res.returncode, 0, res.stderr + " " + password)

    def test_policy_rejects_bad_passwords(self) -> None:
        for bad in ("short", "alllowercaseletters", "ContainsAngel!234"):
            self.assertFalse(_policy_ok(bad, "angel"), bad)


if __name__ == "__main__":
    unittest.main()
