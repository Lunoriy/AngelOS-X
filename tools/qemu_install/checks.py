"""Checks executed inside the installed AngelOS! system via the serial shell."""
from __future__ import annotations

import re
import shlex

from qemu_smoke.result import Result, extract_key_lines
from qemu_smoke.vm import Guest, QemuVm, strip_ansi


def _lines(text: str) -> list[str]:
    return [line.strip() for line in text.replace("\r", "").splitlines() if line.strip()]


def _run_sudo(guest: Guest, command: str, password: str,
              timeout: float = 300) -> tuple[int, str]:
    """Run a command as root with an interactive sudo password prompt.

    The password is sent only when sudo asks for it, so it never appears in
    the echoed command line or the serial transcript.
    """
    vm = guest.vm
    guest.cmd_id += 1
    cid = guest.cmd_id
    line = (
        f"printf '\\n__QS''B_{cid}__\\n'; "
        f"{{ export LC_ALL=C; sudo -k -p '__QS''PW__' {command} ; }} 2>&1; "
        f"printf '\\n__QS''E_{cid}__=%s\\n' \"$?\"\n"
    )
    mark = len(vm.text())
    vm.send(line)
    if vm.wait_for(r"__QSPW__", 30, start=mark):
        vm.send(password + "\n")
    m = vm.wait_for(rf"__QSE_{cid}__:?=(\d+)", timeout, start=mark)
    if not m:
        return 124, f"<timeout after {int(timeout)}s waiting for sudo command>"
    status = int(m.group(1))
    chunk = vm.text()[mark:]
    b = re.search(rf"__QSB_{cid}__\r?\n", chunk)
    body = chunk[b.end():] if b else chunk
    e = re.search(r"\n?__QSE_{}__:?=".format(cid), body)
    if e:
        body = body[:e.start()]
    body = strip_ansi(body).replace("\r\n", "\n").replace("\r", "\n")
    body = re.sub(r"__QSPW__\s*", "", body)
    return status, body.strip("\n")


def run_target_checks(guest: Guest, vm: QemuVm, result: Result,
                      expected: dict[str, str], user_password: str = "") -> None:
    hostname = expected["hostname"]
    user = expected["user"]
    timezone = expected["timezone"]
    locale = expected["locale"]
    keymap = expected["keymap"]
    filesystem = expected["filesystem"]
    encrypted = expected.get("encrypt") == "yes"

    # ---------------- identity and kernel ------------------------------------
    _status, host = guest.run("hostname", 30)
    if host.strip() == hostname:
        result.add("PASS", "target/hostname", hostname)
    else:
        result.fail("target/hostname", f"expected {hostname}, got {host.strip()!r}")

    _status, who = guest.run("id -un; id", 30)
    who_lines = _lines(who)
    if who_lines and who_lines[0] == user:
        result.add("PASS", "target/user", user)
    else:
        result.fail("target/user", f"expected {user}: {who[:200]}")
    if re.search(r"\(wheel\)", who):
        result.add("PASS", "target/user-groups", "wheel")
    else:
        result.fail("target/user-groups", "user is not in group wheel")

    _status, kernel = guest.run("uname -r", 30)
    _status, pkg = guest.run(
        "pacman -Q linux-angel 2>&1 || echo 'linux-angel MISSING'", 60)
    result.findings["Kernel and package"] = [f"uname -r: {kernel.strip()}", pkg.strip()]
    if "linux-angel" in pkg and "MISSING" not in pkg:
        result.add("PASS", "target/kernel-package", pkg.strip())
    else:
        result.fail("target/kernel-package", pkg.strip() or "linux-angel not installed")

    # ---------------- root filesystem and bootloader -------------------------
    _status, cmdline = guest.run("cat /proc/cmdline", 30)
    result.findings["Target kernel cmdline"] = [cmdline.strip()]
    if encrypted:
        if (re.search(r"cryptdevice=UUID=[0-9a-fA-F-]+:cryptroot", cmdline)
                and "root=/dev/mapper/cryptroot" in cmdline
                and "angelos.boot=normal" in cmdline):
            result.add("PASS", "target/cmdline",
                       "cryptdevice=UUID=...:cryptroot, root=/dev/mapper/cryptroot and angelos.boot=normal")
        else:
            result.fail("target/cmdline", f"unexpected encrypted cmdline: {cmdline[:240]}")
    elif re.search(r"root=UUID=[0-9a-fA-F-]+", cmdline) and "angelos.boot=normal" in cmdline:
        result.add("PASS", "target/cmdline", "root=UUID=... and angelos.boot=normal")
    else:
        result.fail("target/cmdline", f"unexpected cmdline: {cmdline[:240]}")
    if "archiso" in cmdline:
        result.fail("target/not-live", "installed system still uses archiso cmdline")
    else:
        result.add("PASS", "target/not-live", "no archiso parameters on the installed system")

    _status, root = guest.run(
        "dev=$(findmnt -no SOURCE /); fst=$(findmnt -no FSTYPE /); "
        "uuid=$(lsblk -no UUID \"$dev\" 2>/dev/null | head -n1); "
        "echo \"DEV=$dev\"; echo \"FSTYPE=$fst\"; echo \"UUID=$uuid\"", 60)
    result.findings["Root filesystem"] = _lines(root)
    root_dev = re.search(r"^DEV=(\S+)", root, re.M)
    root_fst = re.search(r"^FSTYPE=(\S+)", root, re.M)
    root_uuid = re.search(r"^UUID=(\S+)", root, re.M)
    if encrypted:
        if root_dev and root_dev.group(1) == "/dev/mapper/cryptroot":
            result.add("PASS", "target/root-device", "/dev/mapper/cryptroot")
        else:
            result.fail("target/root-device",
                        f"encrypted root is not /dev/mapper/cryptroot: {root[:200]}")
    elif root_dev and root_dev.group(1).startswith("/dev/"):
        result.add("PASS", "target/root-device", root_dev.group(1))
    else:
        result.fail("target/root-device", f"root is not a block device: {root[:200]}")
    luks_uuid = ""
    if encrypted:
        luks_script = (
            "echo '---STATUS---'; cryptsetup status cryptroot 2>&1; "
            "echo '---BLKID---'; lsblk -no PATH,FSTYPE,UUID 2>&1 "
            "| grep -i crypto_LUKS; "
            "echo '---CRYPTTAB---'; cat /etc/crypttab 2>&1; "
            "echo '---HOOKS---'; grep -E '^HOOKS=' /etc/mkinitcpio.conf 2>&1; "
            "echo '---INITRAMFS---'; lsinitcpio /boot/initramfs-linux-angel.img 2>&1 "
            "| grep -E 'encrypt|cryptsetup' | head -n 10"
        )
        _status, luks_out = _run_sudo(
            guest, "bash -c " + shlex.quote(luks_script), user_password, 120)
        result.findings["LUKS root status"] = luks_out.splitlines()[-80:]
        status_part = luks_out.partition("---STATUS---")[2].partition("---BLKID---")[0]
        blkid_part = luks_out.partition("---BLKID---")[2].partition("---CRYPTTAB---")[0]
        crypttab_part = luks_out.partition("---CRYPTTAB---")[2].partition("---HOOKS---")[0]
        hooks_part = luks_out.partition("---HOOKS---")[2].partition("---INITRAMFS---")[0]
        if re.search(r"type:\s+LUKS2", status_part) and "is active and is in use" in status_part:
            result.add("PASS", "target/luks-active", "cryptroot is an active LUKS2 mapping")
        else:
            result.fail("target/luks-active",
                        "cryptroot is not an active LUKS2 mapping: " + status_part.strip()[:240])
        m = re.search(r"^\s*device:\s*(\S+)", status_part, re.M)
        if m:
            result.add("PASS", "target/luks-device", m.group(1))
        else:
            result.fail("target/luks-device", "cryptsetup status shows no backing device")
        m = re.search(r"crypto_LUKS\s+([0-9a-fA-F-]{36})", blkid_part)
        if m and "crypto_LUKS" in blkid_part:
            luks_uuid = m.group(1)
            result.add("PASS", "target/luks-uuid", luks_uuid)
        else:
            result.fail("target/luks-uuid", f"no crypto_LUKS UUID found: {blkid_part[:200]}")
        ct = re.search(r"^cryptroot\s+UUID=([0-9a-fA-F-]{36})\s+none\s+luks\b",
                       crypttab_part, re.M)
        if ct and (not luks_uuid or ct.group(1) == luks_uuid):
            result.add("PASS", "target/crypttab",
                       f"cryptroot UUID={ct.group(1)} none luks")
        else:
            result.fail("target/crypttab", f"unexpected /etc/crypttab: {crypttab_part.strip()[:200]}")
        hooks_match = re.search(r"^HOOKS=\((.*)\)", hooks_part, re.M)
        hooks_list = hooks_match.group(1).split() if hooks_match else []
        if "encrypt" in hooks_list and "filesystems" in hooks_list and \
                hooks_list.index("encrypt") < hooks_list.index("filesystems"):
            result.add("PASS", "target/mkinitcpio-hooks",
                       "encrypt hook is before filesystems: " + " ".join(hooks_list))
        else:
            result.fail("target/mkinitcpio-hooks",
                        f"encrypt hook missing or after filesystems: {hooks_part.strip()[:200]}")
        if re.search(r"cryptsetup|encrypt", luks_out.partition("---INITRAMFS---")[2]):
            result.add("PASS", "target/initramfs-crypto",
                       "initramfs contains encrypt/cryptsetup")
        else:
            result.add("WARN", "target/initramfs-crypto",
                       "lsinitcpio output has no encrypt/cryptsetup entry")
    if root_fst and root_fst.group(1) == filesystem:
        result.add("PASS", "target/root-filesystem", filesystem)
    else:
        result.fail("target/root-filesystem",
                    f"expected {filesystem}, got {root_fst.group(1) if root_fst else '?'}")

    _status, boot = guest.run(
        "dev=$(findmnt -no SOURCE /boot 2>/dev/null || true); "
        "fst=$(findmnt -no FSTYPE /boot 2>/dev/null || true); "
        "echo \"DEV=$dev\"; echo \"FSTYPE=$fst\"; "
        "echo '---ENTRY---'; cat /boot/loader/entries/angelos.conf 2>&1; "
        "echo '---FALLBACK---'; cat /boot/loader/entries/angelos-fallback.conf 2>&1; "
        "echo '---LOADERCONF---'; cat /boot/loader/loader.conf 2>&1; "
        "echo '---EFI---'; ls -R /boot/EFI 2>&1 | head -n 20", 60)
    result.findings["Target ESP and boot entries"] = boot.splitlines()[-80:]
    if re.search(r"^FSTYPE=vfat", boot, re.M):
        result.add("PASS", "target/boot-esp", "ESP mounted at /boot (vfat)")
    else:
        result.fail("target/boot-esp", "/boot is not a mounted vfat ESP")

    entry = boot.partition("---ENTRY---")[2].partition("---FALLBACK---")[0]
    fallback = boot.partition("---FALLBACK---")[2].partition("---LOADERCONF---")[0]
    if ("vmlinuz-linux-angel" in entry and "initramfs-linux-angel.img" in entry
            and "angelos.boot=normal" in entry):
        result.add("PASS", "target/boot-entry", "angelos.conf uses linux-angel and normal mode")
    else:
        result.fail("target/boot-entry", f"unexpected angelos.conf: {entry.strip()[:240]}")
    if "initramfs-linux-angel-fallback.img" in fallback:
        result.add("PASS", "target/boot-fallback", "angelos-fallback.conf present")
    else:
        result.fail("target/boot-fallback", "fallback entry missing or invalid")

    if encrypted:
        cmd_id = re.search(r"cryptdevice=UUID=([0-9a-fA-F-]{36}):cryptroot", cmdline)
        entry_id = re.search(r"cryptdevice=UUID=([0-9a-fA-F-]{36}):cryptroot", entry)
        if (cmd_id and entry_id and luks_uuid
                and cmd_id.group(1) == entry_id.group(1) == luks_uuid):
            result.add("PASS", "target/root-uuid",
                       f"cmdline, boot entry and LUKS device share UUID {luks_uuid}")
        else:
            result.fail("target/root-uuid",
                        "cryptdevice UUID in cmdline, ESP entry and LUKS device do not match")
        if (re.search(r"cryptdevice=UUID=[0-9a-fA-F-]{36}:cryptroot", entry)
                and "root=/dev/mapper/cryptroot" in entry):
            result.add("PASS", "target/esp-booted",
                       "systemd-boot loaded the encrypted entry from the target ESP")
        else:
            result.fail("target/esp-booted",
                        "boot entry has no cryptdevice/root=/dev/mapper/cryptroot lines")
    else:
        if root_uuid and f"root=UUID={root_uuid.group(1)}" in cmdline and \
                f"root=UUID={root_uuid.group(1)}" in entry:
            result.add("PASS", "target/root-uuid",
                       f"cmdline and boot entry match root UUID {root_uuid.group(1)}")
        else:
            result.fail("target/root-uuid",
                        "root=UUID in cmdline, ESP entry and root block device do not match")
        if re.search(r"(^|\s)root=UUID=", entry):
            result.add("PASS", "target/esp-booted", "systemd-boot loaded the entry from the target ESP")
        else:
            result.fail("target/esp-booted", "boot entry has no root=UUID= line")
    if "console=ttyS0" in entry:
        result.add("PASS", "target/esp-serial-instrumentation",
                   "test-only serial console option seen in target ESP entry")

    # ---------------- systemd state and services ------------------------------
    _status, systemd_state = guest.run(
        "systemctl is-system-running 2>&1; echo '---FAILED---'; "
        "systemctl --failed --no-legend --no-pager 2>&1 | head -n 20", 60)
    state_part, _, failed_part = systemd_state.partition("---FAILED---")
    state_part = state_part.strip()
    failed_units = [line for line in _lines(failed_part)]
    if state_part in ("running", "degraded"):
        result.add("PASS" if state_part == "running" else "WARN", "target/systemd-state",
                   state_part)
    else:
        result.add("WARN", "target/systemd-state", state_part[:200])
    if failed_units:
        result.findings["Failed systemd units"] = failed_units
        result.add("FAIL", "target/systemd-failed-units",
                   f"{len(failed_units)} unit(s): "
                   + ", ".join(unit.split()[0] for unit in failed_units[:6]))
    else:
        result.add("PASS", "target/systemd-failed-units", "none")

    units = (
        "NetworkManager.service", "bluetooth.service",
        "cups.service", "cups.socket", "avahi-daemon.service", "angelbootd.service",
        "angelos-boot-video.service", "angelos-bootmode.service",
        "angelos-phase-filesystem.service", "angelos-phase-hardware.service",
        "angelos-phase-services.service", "fstrim.timer",
        "angelos-update-check.timer",
    )
    unit_script = "; ".join(
        f"printf '%s=%s\\n' {unit} \"$(systemctl is-enabled {unit} 2>&1)\""
        for unit in units
    )
    _status, enabled_out = guest.run(unit_script, 90)
    result.findings["Enabled AngelOS services"] = _lines(enabled_out)
    not_enabled = [
        line for line in _lines(enabled_out)
        if not line.endswith("=enabled")
    ]
    if not_enabled:
        result.fail("target/services-enabled",
                    "not enabled: " + ", ".join(not_enabled[:8]))
    else:
        result.add("PASS", "target/services-enabled",
                   f"{len(units)} AngelOS services enabled")

    _status, active_out = guest.run(
        "for u in getty@tty1.service getty@ttyS0.service serial-getty@ttyS0.service; do "
        "printf '%s=%s\\n' \"$u\" \"$(systemctl is-active \"$u\" 2>&1)\"; done", 60)
    result.findings["Getty services"] = _lines(active_out)
    active = {}
    for line in _lines(active_out):
        if "=" in line:
            key, value = line.split("=", 1)
            active[key] = value
    if active.get("getty@tty1.service") == "active":
        result.add("PASS", "target/login-tty1", "getty@tty1.service is active (login prompt)")
    else:
        result.fail("target/login-tty1",
                    "getty@tty1.service is not active: "
                    f"{active.get('getty@tty1.service', 'missing')}")
    if active.get("getty@ttyS0.service") == "active" or \
            active.get("serial-getty@ttyS0.service") == "active":
        result.add("PASS", "target/login-serial", "serial getty is active on ttyS0")
    else:
        result.fail("target/login-serial", "serial getty on ttyS0 is not active")

    # ---------------- installed AngelOS files ---------------------------------
    files = (
        "/etc/angelos/boot-video.conf",
        "/etc/angelos/boot.conf",
        "/etc/systemd/system/getty@tty1.service.d/boot-video.conf",
        "/usr/share/angelos/boot/angelos-orbital-loop.mp4",
        "/usr/local/bin/angelvd",
        "/usr/local/bin/angel-session",
        "/usr/local/bin/angel-boot-video",
        "/Wings/Mai/README.md",
        "/usr/share/angelos/shell/aliases.zsh",
        "/etc/angelos/session-user",
        "/etc/skel/.config/hypr/hyprland.lua",
        "/etc/zsh/zshenv",
        "/etc/skel/.config/yazi/yazi.toml",
        "/etc/skel/.config/yazi/keymap.toml",
        "/etc/skel/.config/yazi/theme.toml",
        "/usr/share/pacman/keyrings/angelos-repo.asc",
        "/usr/local/bin/angel-files",
        "/usr/local/bin/angelos-install",
        "/usr/share/angelos/tools/angelos-install-core",
        "/etc/systemd/system/timers.target.wants/angelos-update-check.timer",
        "/etc/pacman.d/gnupg/trustdb.gpg",
    )
    file_script = "; ".join(
        f"if [ -e {path} ]; then echo 'PRESENT {path}'; else echo 'MISSING {path}'; fi"
        for path in files
    )
    file_script += (
        "; [ ! -e /etc/systemd/system/getty@tty1.service.d/autologin.conf ] "
        "&& echo AUTOLOGIN_ABSENT || echo AUTOLOGIN_PRESENT"
        "; [ -x /usr/local/bin/angelvd ] && echo ANGELVD_EXEC || echo ANGELVD_NOEXEC"
        "; for p in /usr/local/bin/angel-files /usr/local/bin/angelos-install "
        "/usr/share/angelos/tools/angelos-install-core; do "
        "[ -x \"$p\" ] && echo \"EXEC $p\" || echo \"NOEXEC $p\"; done"
        "; echo '---USER-YAZI---'; ls -l \"$HOME/.config/yazi/yazi.toml\" 2>&1"
        "; echo '---BOOTVIDEO---'; cat /etc/angelos/boot-video.conf"
        "; echo '---SESSIONUSER---'; cat /etc/angelos/session-user"
    )
    _status, files_out = guest.run(file_script, 60)
    result.findings["Installed AngelOS files"] = files_out.splitlines()
    missing = [line for line in _lines(files_out) if line.startswith("MISSING ")]
    if missing:
        result.fail("target/files", "missing: " + ", ".join(m.split(" ", 1)[1] for m in missing[:6]))
    else:
        result.add("PASS", "target/files", f"{len(files)} AngelOS files present")
    boot_video = files_out.partition("---BOOTVIDEO---")[2].partition("---SESSIONUSER---")[0]
    if re.search(r"^BOOT_VIDEO=on\b", boot_video, re.M):
        result.add("PASS", "target/boot-video-config", "BOOT_VIDEO=on")
    else:
        result.fail("target/boot-video-config", "boot-video.conf has no BOOT_VIDEO=on")
    session_user = files_out.partition("---SESSIONUSER---")[2].strip()
    if session_user == user:
        result.add("PASS", "target/session-user", user)
    else:
        result.fail("target/session-user", f"expected {user}, got {session_user!r}")
    if "AUTOLOGIN_ABSENT" in files_out:
        result.add("PASS", "target/autologin", "autologin drop-in removed (manual login)")
    else:
        result.fail("target/autologin", "autologin.conf is still present in the target")
    if "ANGELVD_EXEC" in files_out:
        result.add("PASS", "target/angelvd", "/usr/local/bin/angelvd executable")
    else:
        result.fail("target/angelvd", "/usr/local/bin/angelvd is missing or not executable")
    noexec = [line for line in _lines(files_out) if line.startswith("NOEXEC ")]
    if noexec:
        result.fail("target/wrapper-exec",
                    "not executable: " + ", ".join(x.split(" ", 1)[1] for x in noexec))
    else:
        result.add("PASS", "target/wrapper-exec",
                   "angel-files, angelos-install and installer core are executable")
    user_yazi = files_out.partition("---USER-YAZI---")[2].partition("---BOOTVIDEO---")[0]
    if ".config/yazi/yazi.toml" in user_yazi and "No such file" not in user_yazi:
        result.add("PASS", "target/user-yazi", f"~/.config/yazi/yazi.toml present for {user}")
    else:
        result.fail("target/user-yazi", f"~/.config/yazi/yazi.toml missing: {user_yazi.strip()[:160]}")

    _status, modes_out = guest.run(
        "stat -c '%a %n' "
        "/etc/skel/.config/yazi/yazi.toml /etc/skel/.config/yazi/keymap.toml "
        "/etc/skel/.config/yazi/theme.toml /etc/angelos/boot.conf "
        "/etc/angelos/boot-video.conf /etc/angelos/session-user "
        "/usr/local/bin/angel-files /usr/local/bin/angelos-install "
        "/usr/share/angelos/tools/angelos-install-core 2>&1", 60)
    _status, sudoer_mode = _run_sudo(
        guest, "stat -c '%a %n' /etc/sudoers.d/90-angelos", user_password, 60)
    modes_out = modes_out + "\n" + sudoer_mode
    result.findings["Target file modes"] = _lines(modes_out)
    modes: dict[str, str] = {}
    mode_errors: list[str] = []
    for line in _lines(modes_out):
        parts = line.split(None, 1)
        if len(parts) == 2 and re.fullmatch(r"[0-7]{3,4}", parts[0]):
            modes[parts[1]] = parts[0]
    expected_modes = {
        "/etc/sudoers.d/90-angelos": "440",
        "/etc/skel/.config/yazi/yazi.toml": "644",
        "/etc/skel/.config/yazi/keymap.toml": "644",
        "/etc/skel/.config/yazi/theme.toml": "644",
        "/etc/angelos/boot.conf": "644",
        "/etc/angelos/boot-video.conf": "644",
        "/etc/angelos/session-user": "644",
        "/usr/local/bin/angel-files": "755",
        "/usr/local/bin/angelos-install": "755",
        "/usr/share/angelos/tools/angelos-install-core": "755",
    }
    for path, want in expected_modes.items():
        got = modes.get(path)
        if got != want:
            mode_errors.append(f"{path}: expected {want}, got {got or 'missing'}")
    if mode_errors:
        result.fail("target/permissions", "; ".join(mode_errors[:6]))
    else:
        result.add("PASS", "target/permissions",
                   "sudoers 440, configs/skel 644, wrapper and installer core 755")

    _status, cfg = guest.run(
        "printf 'HOSTNAME=%s\\n' \"$(cat /etc/hostname 2>/dev/null)\"; "
        "printf 'LOCALE=%s\\n' \"$(cat /etc/locale.conf 2>/dev/null)\"; "
        "printf 'KEYMAP=%s\\n' \"$(cat /etc/vconsole.conf 2>/dev/null)\"; "
        "printf 'TIMEZONE=%s\\n' \"$(readlink -f /etc/localtime 2>/dev/null)\"; "
        "printf 'FSTAB=%s\\n' \"$([ -s /etc/fstab ] && echo present || echo MISSING)\"", 60)
    result.findings["Target system configuration"] = _lines(cfg)
    if re.search(rf"^HOSTNAME={re.escape(hostname)}$", cfg, re.M):
        result.add("PASS", "target/config-hostname", hostname)
    else:
        result.fail("target/config-hostname", f"/etc/hostname does not match {hostname}")
    if re.search(rf"^LOCALE=LANG={re.escape(locale)}$", cfg, re.M):
        result.add("PASS", "target/config-locale", locale)
    else:
        result.fail("target/config-locale", f"/etc/locale.conf does not set {locale}")
    if re.search(rf"^KEYMAP=KEYMAP={re.escape(keymap)}$", cfg, re.M):
        result.add("PASS", "target/config-keymap", keymap)
    else:
        result.fail("target/config-keymap", f"/etc/vconsole.conf does not set {keymap}")
    if re.search(rf"^TIMEZONE=.*/{re.escape(timezone)}$", cfg, re.M):
        result.add("PASS", "target/config-timezone", timezone)
    else:
        result.fail("target/config-timezone", f"/etc/localtime does not point to {timezone}")
    if "FSTAB=present" in cfg:
        result.add("PASS", "target/fstab", "/etc/fstab written")
    else:
        result.fail("target/fstab", "/etc/fstab is missing or empty")

    _status, fstab_out = guest.run(
        "echo '---UUID---'; echo \"ROOT=$(lsblk -no UUID \"$(findmnt -no SOURCE /)\" 2>/dev/null | head -n1)\"; "
        "echo \"BOOT=$(lsblk -no UUID \"$(findmnt -no SOURCE /boot 2>/dev/null)\" 2>/dev/null | head -n1)\"; "
        "echo '---FSTAB---'; cat /etc/fstab 2>&1", 60)
    result.findings["Target /etc/fstab"] = fstab_out.splitlines()[-40:]
    uuid_part = fstab_out.partition("---UUID---")[2].partition("---FSTAB---")[0]
    fstab_text = fstab_out.partition("---FSTAB---")[2]
    blkid_root = re.search(r"^ROOT=(\S+)", uuid_part, re.M)
    blkid_boot = re.search(r"^BOOT=(\S+)", uuid_part, re.M)
    fstab_entries: dict[str, str] = {}
    for line in fstab_text.splitlines():
        fields = line.split()
        if len(fields) >= 2 and not line.lstrip().startswith("#") and fields[1] in ("/", "/boot"):
            fstab_entries[fields[1]] = fields[0]
    uuid_errors: list[str] = []
    for mount, value in (("/", blkid_root), ("/boot", blkid_boot)):
        source = fstab_entries.get(mount, "")
        uuid = value.group(1) if value else ""
        if not uuid:
            uuid_errors.append(f"no blkid UUID for {mount}")
        elif source != f"UUID={uuid}":
            uuid_errors.append(f"{mount}: fstab has {source or 'no entry'}, expected UUID={uuid}")
    if uuid_errors:
        result.fail("target/fstab-uuids", "; ".join(uuid_errors))
    else:
        result.add("PASS", "target/fstab-uuids",
                   "fstab mounts / and /boot by the block device UUIDs")

    # ---------------- network, pacman sync and angel doctor -----------------
    _status, net_out = guest.run(
        "echo '---LINK---'; for d in /sys/class/net/*; do "
        "[ \"$(basename \"$d\")\" = lo ] && continue; "
        "echo \"$(basename \"$d\")=$(cat \"$d/operstate\" 2>/dev/null)\"; done; "
        "echo '---IP---'; ip -4 -o addr show scope global 2>&1; "
        "echo '---ROUTE---'; ip -4 route show default 2>&1; "
        "echo '---NM---'; systemctl is-active NetworkManager.service 2>&1; "
        "echo '---GATEWAY---'; ping -c 1 -W 5 10.0.2.2 2>&1 | tail -n 3", 90)
    result.findings["Network status"] = net_out.splitlines()
    ip_part = net_out.partition("---IP---")[2].partition("---ROUTE---")[0]
    route_part = net_out.partition("---ROUTE---")[2].partition("---NM---")[0]
    gw_part = net_out.partition("---GATEWAY---")[2]
    if re.search(r"inet \d+\.\d+\.\d+\.\d+/", ip_part) and \
            re.search(r"^default via \d+\.\d+\.\d+\.\d+", route_part, re.M):
        result.add("PASS", "target/network",
                   "non-loopback IPv4 address and default route present")
        if "1 received" in gw_part or "0% packet loss" in gw_part:
            result.add("PASS", "target/network-gateway", "QEMU user-net gateway 10.0.2.2 answers ping")
        else:
            result.add("WARN", "target/network-gateway",
                       "gateway ping unavailable: " + " ".join(gw_part.split())[-160:])
    else:
        result.fail("target/network",
                    "no IPv4 address or default route: " + " | ".join(net_out.splitlines()[-8:])[:300])

    # ---------------- pacman repositories, mirrors, sync and install --------
    _status, repo_out = guest.run(
        "echo '---PACMAN-CONF---'; cat /etc/pacman.conf 2>&1; "
        "echo '---REPO-CONF---'; if [ -e /etc/pacman.d/angelos-repo.conf ]; then "
        "cat /etc/pacman.d/angelos-repo.conf; else echo ABSENT; fi; "
        "echo '---MIRRORLIST---'; cat /etc/pacman.d/mirrorlist 2>&1; "
        "echo '---KEYRING---'; pacman -Q archlinux-keyring pacman-mirrorlist 2>&1; "
        "ls /usr/share/pacman/keyrings/ 2>&1; "
        "echo '---GPG---'; [ -e /etc/pacman.d/gnupg/trustdb.gpg ] && echo TRUSTDB_PRESENT "
        "|| echo TRUSTDB_MISSING", 90)
    result.findings["Target pacman repositories"] = _lines(repo_out)
    pacman_conf_text = repo_out.partition("---PACMAN-CONF---")[2].partition("---REPO-CONF---")[0]
    repo_conf_text = repo_out.partition("---REPO-CONF---")[2].partition("---MIRRORLIST---")[0]
    mirrorlist_text = repo_out.partition("---MIRRORLIST---")[2].partition("---KEYRING---")[0]
    keyring_text = repo_out.partition("---KEYRING---")[2].partition("---GPG---")[0]
    gpg_text = repo_out.partition("---GPG---")[2]
    active_conf = "\n".join(line.split("#", 1)[0] for line in pacman_conf_text.splitlines())
    active_mirrors = "\n".join(line.split("#", 1)[0] for line in mirrorlist_text.splitlines())
    has_angelos = bool(re.search(r"^\s*\[angelos\]", active_conf, re.M))
    missing_upstream = [
        name for name in ("core", "extra", "multilib")
        if not re.search(rf"^\s*\[{name}\]", active_conf, re.M)
    ]
    mirror_servers = re.findall(
        r"^\s*Server\s*=\s*(https://\S+)", active_mirrors, re.M)
    if not missing_upstream and mirror_servers:
        result.add("PASS", "target/pacman-repos-config",
                   "[core], [extra] and [multilib] enabled; mirrorlist has "
                   f"{len(mirror_servers)} HTTPS server(s)")
    else:
        detail = []
        if missing_upstream:
            detail.append("missing sections: " + ", ".join(missing_upstream))
        if not mirror_servers:
            detail.append("mirrorlist has no active HTTPS Server")
        result.fail("target/pacman-repos-config",
                    "; ".join(detail) + ": " + " | ".join(_lines(mirrorlist_text)[:4])[:250])

    repo_conf_absent = repo_conf_text.strip() == "ABSENT"
    if has_angelos:
        server_match = re.search(r"^\s*Server\s*=\s*(\S+)", repo_conf_text, re.M)
        if not server_match:
            result.fail("target/pacman-angelos-optional",
                        "[angelos] is enabled, but angelos-repo.conf has no Server line")
        else:
            server = server_match.group(1).rstrip("/")
            status, probe = guest.run(
                f"curl -fsSLI --max-time 20 --output /dev/null {shlex.quote(server + '/angelos.db')} "
                "&& echo RELEASE_REACHABLE || echo RELEASE_MISSING", 45)
            result.findings["AngelOS! release probe"] = probe.splitlines()[-5:]
            if status == 0 and "RELEASE_REACHABLE" in probe:
                result.add("PASS", "target/pacman-angelos-optional",
                           f"[angelos] configured with reachable release {server}")
            else:
                result.fail("target/pacman-angelos-optional",
                            f"[angelos] is configured, but {server}/angelos.db is not reachable")
    elif repo_conf_absent:
        result.add("PASS", "target/pacman-angelos-optional",
                   "no published AngelOS! release: [angelos] omitted and angelos-repo.conf absent")
    else:
        result.fail("target/pacman-angelos-optional",
                    "[angelos] is not enabled in pacman.conf, but angelos-repo.conf exists")

    keyring_ok = ("archlinux-keyring" in keyring_text and "pacman-mirrorlist" in keyring_text
                  and "archlinux.gpg" in keyring_text
                  and "TRUSTDB_PRESENT" in gpg_text)
    if keyring_ok:
        result.add("PASS", "target/pacman-keyring",
                   "archlinux-keyring and pacman-mirrorlist installed; pacman keyring initialized")
    else:
        result.fail("target/pacman-keyring",
                    "keyring incomplete: " + " | ".join(_lines(keyring_text)[:6])[:250]
                    + f" gpg={gpg_text.strip()[:60]}")

    for run_no in (1, 2):
        if user_password:
            _status, sy_out = _run_sudo(guest, "pacman -Sy --noconfirm", user_password, 300)
        else:
            _status, sy_out = guest.run("sudo -n pacman -Sy --noconfirm 2>&1", 300)
        result.findings[f"pacman -Sy run {run_no}"] = sy_out.splitlines()[-40:]
        if _status == 0 and "error" not in sy_out.lower() and re.search(
                r"synchronizing package databases|starting full system upgrade|there is nothing to do",
                sy_out, re.I):
            result.add("PASS", f"target/pacman-sy-{run_no}",
                       f"pacman -Sy run {run_no} synchronized the repository databases")
        else:
            result.fail(f"target/pacman-sy-{run_no}",
                        f"pacman -Sy run {run_no} failed (status {_status}): "
                        + " | ".join(sy_out.splitlines()[-5:])[:300])

    if user_password:
        _status, si_out = _run_sudo(guest, "pacman -Si nano", user_password, 120)
    else:
        _status, si_out = guest.run("sudo -n pacman -Si nano 2>&1", 120)
    result.findings["pacman -Si nano"] = si_out.splitlines()[-25:]
    repo_line = next((line for line in si_out.splitlines()
                      if line.lower().startswith("repository")), "")
    if _status == 0 and re.search(r"repository\s*:\s*(core|extra)", repo_line, re.I):
        result.add("PASS", "target/pacman-core-extra",
                   f"nano is offered by the upstream Arch repository ({repo_line.strip()})")
    else:
        result.fail("target/pacman-core-extra",
                    "nano not found in [core]/[extra] after sync: "
                    + " | ".join(_lines(si_out)[-5:])[:250])

    # Real package download proof: remove nano, then install it again from the
    # Arch repositories. pacman verifies the package signature with the
    # populated Arch keyring.
    if user_password:
        _status, rm_out = _run_sudo(guest, "pacman -R --noconfirm nano", user_password, 180)
    else:
        _status, rm_out = guest.run("sudo -n pacman -R --noconfirm nano 2>&1", 180)
    result.findings["pacman -R nano (before reinstall)"] = rm_out.splitlines()[-20:]
    if user_password:
        _status, nano_out = _run_sudo(
            guest, "pacman -S --noconfirm --needed nano", user_password, 300)
    else:
        _status, nano_out = guest.run("sudo -n pacman -S --noconfirm --needed nano 2>&1", 300)
    result.findings["pacman -S --noconfirm --needed nano"] = nano_out.splitlines()[-40:]
    nano_low = nano_out.lower()
    if _status == 0 and "error" not in nano_low and "downloading" in nano_low and \
            "checking package integrity" in nano_low and "installing nano" in nano_low:
        result.add("PASS", "target/pacman-install-nano",
                   "downloaded, signature-checked and installed nano from the Arch repositories")
    else:
        result.fail("target/pacman-install-nano",
                    f"nano install failed (status {_status}): "
                    + " | ".join(nano_out.splitlines()[-6:])[:300])
    status, nano_q = guest.run("pacman -Q nano 2>&1", 60)
    result.findings["pacman -Q nano"] = nano_q.splitlines()[-5:]
    if status == 0 and nano_q.strip().startswith("nano "):
        result.add("PASS", "target/pacman-nano-present", nano_q.strip()[:120])
    else:
        result.fail("target/pacman-nano-present", f"nano not installed: {nano_q.strip()[:200]}")

    _status, doctor_out = guest.run("angel doctor 2>&1", 180)
    result.findings["angel doctor"] = doctor_out.splitlines()[-80:]
    fail_lines = [ln for ln in doctor_out.splitlines() if "[FAIL]" in ln]
    warn_count = len([ln for ln in doctor_out.splitlines() if "[WARN]" in ln])
    ok_count = len([ln for ln in doctor_out.splitlines() if "[ OK ]" in ln])
    if fail_lines:
        result.fail("target/angel-doctor",
                    f"{len(fail_lines)} FAIL: " + "; ".join(
                        " ".join(x.split()) for x in fail_lines[:3])[:300])
    elif "All checks passed." in doctor_out or "check(s) warned." in doctor_out:
        result.add("PASS" if warn_count == 0 else "WARN", "target/angel-doctor",
                   f"{ok_count} OK, {warn_count} WARN, 0 FAIL")
    else:
        result.fail("target/angel-doctor",
                    f"no usable output (status {_status}): {doctor_out[:240]}")

    # ---------------- dmesg and journal --------------------------------------
    status, dmesg_out = guest.run("dmesg --level=err,warn 2>&1 | tail -n 80", 60)
    result.findings["dmesg (err/warn)"] = dmesg_out.splitlines()[-80:]
    if status != 0 and "Operation not permitted" in dmesg_out:
        result.add("WARN", "target/dmesg", "dmesg not readable as normal user")
    else:
        crash = extract_key_lines(
            dmesg_out, r"Kernel panic|Call Trace|Oops|BUG:|general protection", 20)
        if crash:
            result.findings["Kernel errors"] = crash
            result.fail("target/dmesg-crash", crash[0][:200])
        else:
            result.add("PASS", "target/dmesg-crash", "no panic/oops/BUG in dmesg output")

    status, journal_err = guest.run(
        "journalctl -p err -b --no-pager 2>&1 | tail -n 60", 90)
    if status != 0 and ("Permission denied" in journal_err or "not seeing messages" in journal_err):
        result.add("WARN", "target/journal", "journal errors not readable as normal user")
    else:
        noise = ("-- ", "Hint:", "No journal files were found", "not seeing messages")
        journal_lines = [
            line for line in journal_err.splitlines()
            if line.strip() and not line.startswith(noise)
        ]
        if journal_lines:
            result.findings["journal errors (target boot)"] = journal_lines[-60:]
            result.add("WARN", "target/journal",
                       f"{len(journal_lines)} error line(s), see excerpt")
        else:
            result.add("PASS", "target/journal", "no journal errors")
