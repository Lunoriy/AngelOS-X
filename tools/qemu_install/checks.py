"""Checks executed inside the installed AngelOS! system via the serial shell."""
from __future__ import annotations

import re

from qemu_smoke.result import Result, extract_key_lines
from qemu_smoke.vm import Guest, QemuVm


def _lines(text: str) -> list[str]:
    return [line.strip() for line in text.replace("\r", "").splitlines() if line.strip()]


def run_target_checks(guest: Guest, vm: QemuVm, result: Result,
                      expected: dict[str, str]) -> None:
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
        "uuid=$(blkid -s UUID -o value \"$dev\" 2>/dev/null || true); "
        "echo \"DEV=$dev\"; echo \"FSTYPE=$fst\"; echo \"UUID=$uuid\"", 60)
    result.findings["Root filesystem"] = _lines(root)
    root_dev = re.search(r"^DEV=(\S+)", root, re.M)
    root_fst = re.search(r"^FSTYPE=(\S+)", root, re.M)
    root_uuid = re.search(r"^UUID=(\S+)", root, re.M)
    if root_dev and root_dev.group(1).startswith("/dev/"):
        result.add("PASS", "target/root-device", root_dev.group(1))
    else:
        result.fail("target/root-device", f"root is not a block device: {root[:200]}")
    if root_fst and root_fst.group(1) == filesystem:
        result.add("PASS", "target/root-filesystem", filesystem)
    else:
        result.fail("target/root-filesystem",
                    f"expected {filesystem}, got {root_fst.group(1) if root_fst else '?'}")
    if encrypted:
        _status, dm_out = guest.run(
            "src=$(findmnt -no SOURCE /); printf 'SRC=%s\\n' \"$src\"; "
            "printf 'TYPE=%s\\n' \"$(lsblk -ndo TYPE \"$src\" 2>/dev/null | head -n1)\"; "
            "echo '---CRYPTTAB---'; cat /etc/crypttab 2>&1; "
            "echo '---HOOKS---'; grep -E '^HOOKS=' /etc/mkinitcpio.conf 2>&1", 60)
        result.findings["Root encryption"] = dm_out.splitlines()
        dm_src = re.search(r"^SRC=(\S+)", dm_out, re.M)
        dm_type = re.search(r"^TYPE=(\S+)", dm_out, re.M)
        crypttab_text = dm_out.partition("---CRYPTTAB---")[2].partition("---HOOKS---")[0]
        hooks_text = dm_out.partition("---HOOKS---")[2]
        if (dm_src and dm_src.group(1) == "/dev/mapper/cryptroot"
                and dm_type and dm_type.group(1) == "crypt"):
            result.add("PASS", "target/root-encrypted",
                       "root is /dev/mapper/cryptroot (dm-crypt)")
        else:
            result.fail("target/root-encrypted",
                        f"root is not a dm-crypt mapping: {dm_out[:240]}")
        if re.search(r"^cryptroot\s+UUID=\S+\s+none\s+luks\b", crypttab_text, re.M):
            result.add("PASS", "target/crypttab", "cryptroot UUID=... none luks")
        else:
            result.fail("target/crypttab", f"unexpected crypttab: {crypttab_text.strip()[:240]}")
        hooks_m = re.search(r"HOOKS=\(([^)]*)\)", hooks_text)
        tokens = hooks_m.group(1).split() if hooks_m else []
        if ("encrypt" in tokens and "filesystems" in tokens
                and tokens.index("encrypt") < tokens.index("filesystems")):
            result.add("PASS", "target/mkinitcpio-hooks",
                       "encrypt hook before filesystems")
        else:
            result.fail("target/mkinitcpio-hooks", f"unexpected HOOKS: {hooks_text.strip()[:240]}")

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
        entry_crypt = re.search(r"cryptdevice=UUID=([0-9a-fA-F-]+):cryptroot", entry)
        cmd_crypt = re.search(r"cryptdevice=UUID=([0-9a-fA-F-]+):cryptroot", cmdline)
        if (entry_crypt and cmd_crypt and entry_crypt.group(1) == cmd_crypt.group(1)
                and "root=/dev/mapper/cryptroot" in entry
                and "root=/dev/mapper/cryptroot" in cmdline):
            result.add("PASS", "target/root-uuid",
                       f"cmdline and boot entry match LUKS UUID {entry_crypt.group(1)}")
        else:
            result.fail("target/root-uuid",
                        "cryptdevice UUID or root=/dev/mapper/cryptroot in cmdline and entry do not match")
    elif root_uuid and f"root=UUID={root_uuid.group(1)}" in cmdline and \
            f"root=UUID={root_uuid.group(1)}" in entry:
        result.add("PASS", "target/root-uuid",
                   f"cmdline and boot entry match root UUID {root_uuid.group(1)}")
    else:
        result.fail("target/root-uuid",
                    "root=UUID in cmdline, ESP entry and root block device do not match")
    if re.search(r"(^|\s)root=(UUID=|/dev/mapper/cryptroot)", entry):
        result.add("PASS", "target/esp-booted",
                   "systemd-boot loaded the entry from the target ESP")
    else:
        result.fail("target/esp-booted", "boot entry has no root= line")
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
        "NetworkManager.service", "bluetooth.service", "angelbootd.service",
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
        "/etc/zsh/zprofile",
        "/etc/skel/.config/yazi/yazi.toml",
        "/etc/skel/.config/yazi/keymap.toml",
        "/etc/skel/.config/yazi/theme.toml",
        "/usr/share/pacman/keyrings/angelos-repo.asc",
        "/etc/pacman.d/angelos-repo.conf",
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
        "stat -c '%a %n' /etc/sudoers.d/90-angelos "
        "/etc/skel/.config/yazi/yazi.toml /etc/skel/.config/yazi/keymap.toml "
        "/etc/skel/.config/yazi/theme.toml /etc/angelos/boot.conf "
        "/etc/angelos/boot-video.conf /etc/angelos/session-user "
        "/usr/local/bin/angel-files /usr/local/bin/angelos-install "
        "/usr/share/angelos/tools/angelos-install-core 2>&1", 60)
    result.findings["Target file modes"] = _lines(modes_out)
    modes: dict[str, str] = {}
    mode_errors: list[str] = []
    for line in _lines(modes_out):
        parts = line.split(None, 1)
        if len(parts) == 2 and re.fullmatch(r"[0-7]{3,4}", parts[0]):
            modes[parts[1]] = parts[0]
        else:
            mode_errors.append(line)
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
        "echo '---UUID---'; echo \"ROOT=$(blkid -s UUID -o value \"$(findmnt -no SOURCE /)\" 2>/dev/null)\"; "
        "echo \"BOOT=$(blkid -s UUID -o value \"$(findmnt -no SOURCE /boot 2>/dev/null)\" 2>/dev/null)\"; "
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

    # ---------------- dmesg and journal --------------------------------------
    status, dmesg_out = guest.run("dmesg --level=err,warn --no-pager 2>&1 | tail -n 80", 60)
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
