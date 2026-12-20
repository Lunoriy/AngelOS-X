"""Validation, preflight checks and settings helpers for the QEMU install test."""
from __future__ import annotations

import re
import shutil
from pathlib import Path

from qemu_smoke.iso import find_ovmf

HEADING = "QEMU install test"
DEFAULT_SETTINGS = {
    "hostname": "angelos-test",
    "user": "angel",
    "timezone": "Europe/Berlin",
    "locale": "de_DE.UTF-8",
    "keymap": "de",
    "filesystem": "ext4",
    "bootloader": "systemd-boot",
    "encrypt": "no",
}
LUKS_KEY_PATH = "/tmp/angelos-luks.key"
HOST_TOOLS = ("qemu-system-x86_64", "qemu-img", "xorriso",
              "mkfs.vfat", "mmd", "mcopy")
HOSTNAME_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9.-]{0,62}$")
USER_RE = re.compile(r"^[a-z_][a-z0-9_-]{0,31}$")
LOCALE_RE = re.compile(r"^[A-Za-z_]+\.[A-Za-z0-9_-]+$")
KEYMAP_RE = re.compile(r"^[A-Za-z0-9_-]+$")
DISK_SIZE_RE = re.compile(r"^(\d+)([MG])$")
MIN_DISK_GIB = 20
INSTALLER_STEPS = (
    "preflight checks (UEFI, tools, live files, target disk)",
    "partition the target disk (GPT: 1 GiB ESP + root; optional LUKS2 cryptroot)",
    "make filesystems (FAT32 ESP, ext4/btrfs root) and read UUIDs",
    "mount the target at /mnt",
    "pacstrap the base system from the offline repository",
    "copy AngelOS! configuration, keyring, timer, wrapper and yazi config",
    "configure time zone, locale, keyring and initramfs (mkinitcpio -P)",
    "install systemd-boot and write angelos.conf / angelos-fallback.conf",
    "create the user and passwords, directory layout, services",
    "unmount the target and report the result",
)


def _policy_ok(password: str, user: str) -> bool:
    if not (12 <= len(password) <= 128):
        return False
    if any(ch.isspace() for ch in password):
        return False
    groups = sum(bool(re.search(p, password)) for p in
                 (r"[a-z]", r"[A-Z]", r"[0-9]", r"[^A-Za-z0-9]"))
    if groups < 3:
        return False
    if re.search(r"(.)\1{3,}", password):
        return False

    def char_class(ch: str) -> str:
        if "a" <= ch <= "z":
            return "lower"
        if "A" <= ch <= "Z":
            return "upper"
        if "0" <= ch <= "9":
            return "digit"
        return "other"

    run = 1
    for prev, cur in zip(password, password[1:]):
        run = run + 1 if char_class(prev) == char_class(cur) else 1
        if run > 4:
            return False
    seq = 1
    direction = 0
    for prev, cur in zip(password, password[1:]):
        diff = ord(cur) - ord(prev)
        if diff in (-1, 1):
            if direction == diff:
                seq += 1
            else:
                direction = diff
                seq = 2
            if seq > 4:
                return False
        else:
            seq = 1
            direction = 0
    lowered = password.lower()
    if user.lower() in lowered:
        return False
    if any(word in lowered for word in ("passwort", "password", "angelos", "auriel")):
        return False
    return True


def generate_password(user: str) -> str:
    """Create a random password that passes the AngelOS! password policy."""
    import secrets

    lower = "abcdefghijkmnpqrstuvwxyz"
    upper = "ABCDEFGHJKLMNPQRSTUVWXYZ"
    digits = "23456789"
    special = "!@#$%^&*?-+=_"
    alphabet = lower + upper + digits
    while True:
        chars = [
            secrets.choice(lower), secrets.choice(upper),
            secrets.choice(digits), secrets.choice(special),
        ]
        chars += [secrets.choice(alphabet) for _ in range(10)]
        chars += [secrets.choice(special), secrets.choice(upper),
                  secrets.choice(digits), secrets.choice(lower)]
        secrets.SystemRandom().shuffle(chars)
        candidate = "".join(chars)
        if _policy_ok(candidate, user):
            return candidate


def validate_settings(settings: dict[str, str]) -> list[str]:
    """Check installer settings before QEMU starts (same rules as the installer)."""
    errors: list[str] = []
    hostname = settings.get("hostname", "")
    if not HOSTNAME_RE.match(hostname):
        errors.append(f"invalid hostname {hostname!r}: use letters, digits, '.' and '-' (max 63)")
    user = settings.get("user", "")
    if not USER_RE.match(user) or user in ("root", "toor"):
        errors.append(f"invalid user {user!r}: lowercase letters, digits, '_' and '-' (max 32)")
    if not settings.get("timezone", "").strip():
        errors.append("timezone must not be empty")
    locale = settings.get("locale", "")
    if not LOCALE_RE.match(locale) or not locale.endswith(".UTF-8"):
        errors.append(f"invalid locale {locale!r}: expected something like de_DE.UTF-8")
    keymap = settings.get("keymap", "")
    if not KEYMAP_RE.match(keymap):
        errors.append(f"invalid keymap {keymap!r}")
    if settings.get("filesystem") not in ("ext4", "btrfs"):
        errors.append(f"unsupported filesystem {settings.get('filesystem')!r}: use ext4 or btrfs")
    if settings.get("bootloader") != "systemd-boot":
        errors.append(f"unsupported bootloader {settings.get('bootloader')!r}: only systemd-boot")
    if settings.get("encrypt", "no") not in ("yes", "no"):
        errors.append(f"unsupported encrypt value {settings.get('encrypt')!r}: use yes or no")
    return errors


def validate_disk_size(disk_size: str) -> str | None:
    """Return an error message when the qcow2 size is unusable, else None."""
    match = DISK_SIZE_RE.match(disk_size.strip())
    if not match:
        return f"invalid disk size {disk_size!r}: use a number with M or G, for example 24G"
    amount, unit = int(match.group(1)), match.group(2)
    gib = amount if unit == "G" else amount / 1024
    if gib < MIN_DISK_GIB:
        return (f"target disk too small ({disk_size}): the installer needs at least "
                f"{MIN_DISK_GIB} GiB")
    return None


def missing_host_tools(which=shutil.which, ovmf=find_ovmf) -> list[str]:
    """List missing host programs and firmware needed for a real QEMU run."""
    problems = [f"missing host tool: {tool}" for tool in HOST_TOOLS if not which(tool)]
    try:
        ovmf()
    except Exception as exc:  # missing OVMF firmware
        problems.append(f"OVMF firmware not usable: {exc}")
    return problems


def preflight_problems(*, settings: dict[str, str], disk_size: str, out: Path,
                       which=shutil.which, ovmf=find_ovmf,
                       usage=shutil.disk_usage) -> list[str]:
    """Everything that stops a real run, as clear messages (empty = ready)."""
    problems = missing_host_tools(which=which, ovmf=ovmf)
    problems.extend(validate_settings(settings))
    size_error = validate_disk_size(disk_size)
    if size_error:
        problems.append(size_error)
    else:
        amount, unit = DISK_SIZE_RE.match(disk_size.strip()).groups()  # type: ignore[union-attr]
        gib = int(amount) if unit == "G" else int(amount) / 1024
        needed = (gib + 2) * 1024 ** 3
        try:
            free = usage(out).free
        except OSError as exc:
            problems.append(f"cannot read free disk space in {out}: {exc}")
        else:
            if free < needed:
                problems.append(
                    f"not enough free space in {out}: {free // 1024 ** 3} GiB free, "
                    f"need about {gib + 2:.0f} GiB (target disk, raw copy and ISO)")
    return problems


def _installer_config(settings: dict[str, str], disk: str, user_pass: str,
                      root_pass: str, luks_key_path: str = LUKS_KEY_PATH) -> str:
    encrypted = settings.get("encrypt") == "yes"
    lines = [
        "# AngelOS! X unattended install test configuration",
        f"DISK={disk}",
        f"HOSTNAME={settings['hostname']}",
        f"USER={settings['user']}",
        f"FILESYSTEM={settings['filesystem']}",
        f"ENCRYPT={'1' if encrypted else '0'}",
    ]
    if encrypted:
        lines.append(f"LUKS_PASSPHRASE_FILE={luks_key_path}")
    lines += [
        f"TIMEZONE={settings['timezone']}",
        f"LOCALE={settings['locale']}",
        f"KEYMAP={settings['keymap']}",
        f"BOOTLOADER={settings['bootloader']}",
        "NO_EXTRAS=1",
        f"PASSWORD={user_pass}",
        f"ROOT_PASSWORD={root_pass}",
    ]
    return "\n".join(lines) + "\n"
