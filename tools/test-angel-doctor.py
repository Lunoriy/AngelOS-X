#!/usr/bin/env python3
"""Tests for `angel doctor`: read-only self-check with fake commands and files.

The tests run the real `angel-core doctor` against a fake system root
(ANGEL_DOCTOR_ROOT), a fake home directory and fake commands (uname, pacman,
systemctl, journalctl, wpctl) in PATH. They cover exit 0 (all OK), exit 1
(WARN only), exit 2 (FAIL), the JSON report, --quiet, --help, missing
commands and the read-only guarantee.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import stat
import subprocess
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SUITE = ROOT / "packages/angelos-suite/rootfs"
CORE = SUITE / "usr/share/angelos/tools/angel-core"
PKG_LIST = SUITE / "usr/share/angelos/install/packages"
LOGIND_DROPIN = SUITE / "etc/systemd/logind.conf.d/angelos-power.conf"

WRAPPERS = [
    "angel", "angelbg", "angel-session", "angelboot", "angellog", "angel-boot-video",
    "angel-passwd", "angelos-install", "angelos-extra-packages", "angel-vencord",
    "angel-firefox-theme", "angelVD", "angelvd", "angel-vlc", "angel-media",
    "angel-bt", "angel-net", "angel-audio", "angel-settings", "angelos-settings", "angel-center",
    "angel-shot", "angel-record", "angel-clip", "angel-ls", "angel-tree",
    "angel-wingline", "angel-bar", "angel-launcher", "angel-keys", "angel-files",
    "angel-find", "angel-game", "mai",
]
GAMING_PACKAGES = ["steam", "mangohud", "gamemode"]
SYSTEM_UNITS = [
    "NetworkManager.service", "bluetooth.service",
    "cups.service", "avahi-daemon.service",
    "angelos-boot-video.service", "angelos-update-check.service",
    "angelos-update-check.timer",
]
WANTS = {
    "NetworkManager.service": "multi-user.target.wants",
    "bluetooth.service": "multi-user.target.wants",
    "cups.service": "multi-user.target.wants",
    "avahi-daemon.service": "multi-user.target.wants",
    "angelos-boot-video.service": "multi-user.target.wants",
    "angelos-update-check.timer": "timers.target.wants",
}
DEFAULT_LPSTAT = (
    "printer PDF is idle.  enabled since Sun 20 Dec 2026 01:00:00 AM CET\n"
    "system default destination: PDF\n"
)
USER_UNITS = ["pipewire.service", "pipewire-pulse.service", "wireplumber.service"]

failures = 0
total = 0


def check(name: str, condition: bool, detail: str = "") -> None:
    global failures, total
    total += 1
    if condition:
        print(f"ok   {name}")
    else:
        failures += 1
        print(f"FAIL {name}{': ' + detail if detail else ''}")


def package_names() -> list[str]:
    names = []
    for raw in PKG_LIST.read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].strip()
        if line:
            names.append(line.split()[0])
    return names


def write(path: Path, text: str, mode: int = 0o644) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    path.chmod(mode)


def write_fake_commands(bin_dir: Path, db_path: Path, lpstat_path: Path, *,
                        systemctl_mode: str, uname_release: str) -> None:
    bin_dir.mkdir(parents=True, exist_ok=True)
    enabled_rc = 1 if systemctl_mode == "disabled" else 0
    active_state = "inactive" if systemctl_mode in ("inactive", "disabled") else "active"
    active_rc = 3 if active_state == "inactive" else 0

    write(bin_dir / "uname", f"""#!/bin/sh
if [ "$1" = "-r" ]; then
  echo "{uname_release}"
else
  echo Linux
fi
""", 0o755)
    write(bin_dir / "pacman", f"""#!/bin/sh
if [ "$1" = "-Qq" ]; then
  cat "{db_path}"
else
  echo "fake pacman: unsupported arguments: $*" >&2
  exit 1
fi
""", 0o755)
    write(bin_dir / "systemctl", f"""#!/bin/sh
case " $* " in
  *" is-enabled "*) exit {enabled_rc} ;;
  *" is-active "*) echo "{active_state}"; exit {active_rc} ;;
esac
exit 0
""", 0o755)
    write(bin_dir / "journalctl", """#!/bin/sh
exit 0
""", 0o755)
    write(bin_dir / "powerprofilesctl", """#!/bin/sh
case "$1" in
  get) echo balanced ;;
  list) printf '* balanced:\\n' ;;
  *) exit 1 ;;
esac
""", 0o755)
    write(bin_dir / "vulkaninfo", """#!/bin/sh
if [ "$1" = "--summary" ]; then
  echo "deviceName = Fake Vulkan Device"
  echo "driverName = fake"
  exit 0
fi
echo "fake vulkaninfo: unsupported arguments: $*" >&2
exit 1
""", 0o755)
    write(bin_dir / "wpctl", """#!/bin/sh
cat <<'EOF'
PipeWire status
Audio
 ├─ Devices:
 │      42. Built-in Audio Analog Stereo        [alsa]
 ├─ Sinks:
 │  *   51. Built-in Audio Analog Stereo        [vol: 0.40]
 ├─ Sources:
 │      52. Built-in Audio Analog Stereo        [vol: 1.00]
EOF
""", 0o755)
    write(bin_dir / "lpstat", f"""#!/bin/sh
cat "{lpstat_path}"
exit 0
""", 0o755)


def make_fixture(base: Path, *, packages: list[str] | None = None,
                 kernel: str = "7.3.5-fable1", gpu_vendor: str | None = "0x8086",
                 systemctl_mode: str = "good",
                 lpstat_output: str = DEFAULT_LPSTAT) -> tuple[Path, Path, Path]:
    root = base / "root"
    home = base / "home"
    bin_dir = base / "bin"

    write(root / "etc/os-release",
          'NAME="AngelOS!"\nPRETTY_NAME="AngelOS! 1.0 (Auriel)"\nID=angelos\nID_LIKE=arch\n')
    write(root / "etc/pacman.conf",
          "[options]\nHoldPkg     = pacman glibc\nArchitecture = auto\n\n"
          "[angelos]\nInclude = /etc/pacman.d/angelos-repo.conf\n\n"
          "[multilib]\nInclude = /etc/pacman.d/mirrorlist\n")
    write(root / "etc/pacman.d/angelos-repo.conf",
          "SigLevel = Required DatabaseRequired\nServer = https://repo.angelos.example/$arch\n")
    write(root / "etc/pacman.d/mirrorlist",
          "## Germany\nServer = https://geo.mirror.pkgbuild.com/$repo/os/$arch\n")
    write(root / "usr/share/angelos/keys/angelos-repo.asc",
          "-----BEGIN PGP PUBLIC KEY BLOCK-----\nfake\n-----END PGP PUBLIC KEY BLOCK-----\n")
    pkg_dest = root / "usr/share/angelos/install/packages"
    pkg_dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(PKG_LIST, pkg_dest)

    for unit in SYSTEM_UNITS:
        write(root / "etc/systemd/system" / unit, "[Unit]\nDescription=fake\n")
    for unit, target in WANTS.items():
        write(root / "etc/systemd/system" / target / unit, "")
    for unit in USER_UNITS:
        write(root / "usr/lib/systemd/user" / unit, "[Unit]\nDescription=fake\n")
        write(root / "etc/systemd/user/default.target.wants" / unit, "")

    write(root / "usr/share/angelos/boot/angelos-orbital-loop.mp4", "fake boot video data\n")
    for name in WRAPPERS:
        write(root / "usr/local/bin" / name, "#!/bin/sh\nexit 0\n", 0o755)

    write(root / "etc/systemd/logind.conf.d/angelos-power.conf",
          LOGIND_DROPIN.read_text(encoding="utf-8"))
    write(root / "sys/power/state", "freeze mem disk\n")
    write(root / "proc/swaps",
          "Filename\tType\tSize\tUsed\tPriority\n/swapfile\tfile\t8388608\t0\t-2\n")

    write(root / "etc/hostname", "angelos\n")
    write(root / "etc/hosts",
          "127.0.0.1\tlocalhost\n::1\t\tlocalhost\n127.0.1.1\tangelos.localdomain angelos\n")
    write(root / "etc/locale.conf", "LANG=en_US.UTF-8\n")
    write(root / "etc/locale.gen", "en_US.UTF-8 UTF-8\n#de_DE.UTF-8 UTF-8\n")
    write(root / "usr/share/zoneinfo/UTC", "fake timezone data\n")
    (root / "etc/localtime").parent.mkdir(parents=True, exist_ok=True)
    os.symlink("/usr/share/zoneinfo/UTC", root / "etc/localtime")

    write(root / "etc/skel/.config/hypr/hyprland.lua", "-- default Hyprland config\n")
    write(root / "etc/skel/.config/kitty/kitty.conf", "# default kitty config\n")
    write(root / "usr/share/angelos/themes/preset/theme.conf", "THEME=preset\n")
    write(root / "usr/share/angelos/themes/dark-angel/theme.conf", "THEME=dark-angel\n")
    write(root / "usr/share/angelos/backgrounds/angelos-auriel.jpg", "fake jpeg\n")

    write(home / ".config/hypr/hyprland.lua", "-- user Hyprland config\n")
    write(home / ".config/angelos/settings.conf", "THEME=preset\n")
    backup_archive = home / ".local/state/angelos/backups/angel-backup-test.tar.zst"
    write(backup_archive, "fake backup\n")
    write(home / ".local/state/angelos/backup-state.json", json.dumps({
        "last_backup": "2026-12-20T00:00:00Z",
        "last_backup_epoch": int(time.time()),
        "archive": str(backup_archive),
    }) + "\n")

    write(root / "etc/passwd",
          "root:x:0:0:root:/root:/bin/bash\n"
          "angel:x:1000:1000:AngelOS User:/home/angel:/bin/zsh\n")
    write(root / "etc/group",
          "root:x:0:\n"
          "wheel:x:10:angel\n"
          "video:x:986:angel\n"
          "audio:x:985:angel\n"
          "angel:x:1000:\n")
    write(root / "etc/shadow",
          "root:!*:19000:0:99999:7:::\n"
          "angel:$6$fakehash$fake:19000:0:99999:7:::\n")

    write(root / "proc/asound/cards", " 0 [PCH            ]: HDA-Intel - HDA Intel PCH\n")
    write(root / "proc/modules", "")
    (root / "sys/class/net/wlan0/wireless").mkdir(parents=True, exist_ok=True)
    (root / "run/systemd/system").mkdir(parents=True, exist_ok=True)
    (root / "var/log").mkdir(parents=True, exist_ok=True)
    if gpu_vendor:
        write(root / "sys/class/drm/card0/device/vendor", gpu_vendor + "\n")

    db_path = base / "pacman-db.txt"
    if packages is None:
        packages = package_names() + [p for p in GAMING_PACKAGES if p not in package_names()]
    db_path.write_text("\n".join(packages) + "\n", encoding="utf-8")
    lpstat_path = base / "lpstat.txt"
    lpstat_path.write_text(lpstat_output, encoding="utf-8")
    write_fake_commands(bin_dir, db_path, lpstat_path,
                        systemctl_mode=systemctl_mode, uname_release=kernel)
    return root, home, bin_dir


def run_doctor(root: Path, home: Path, bin_dir: Path, args: tuple[str, ...] = (),
               path: str | None = None) -> subprocess.CompletedProcess[str]:
    env = {
        "PATH": path if path is not None else f"{bin_dir}:/usr/bin:/bin",
        "HOME": str(home),
        "ANGEL_DOCTOR_ROOT": str(root),
        "ANGEL_DOCTOR_HOME": str(home),
        "ANGEL_DOCTOR_USER": "angel",
        "NO_COLOR": "1",
        "TERM": "dumb",
        "LC_ALL": "C",
    }
    return subprocess.run(
        ["/bin/bash", str(CORE), "doctor", *args],
        env=env, cwd=str(ROOT), capture_output=True, text=True, timeout=120,
    )


def snapshot(root: Path) -> dict[str, tuple]:
    entries: dict[str, tuple] = {}
    for path in sorted(root.rglob("*")):
        st = path.lstat()
        rel = str(path.relative_to(root))
        if path.is_dir():
            entries[rel] = ("dir", stat.S_IMODE(st.st_mode))
        else:
            data = path.read_bytes() if path.is_file() else b""
            entries[rel] = (
                "file", stat.S_IMODE(st.st_mode), st.st_size,
                hashlib.sha256(data).hexdigest(),
            )
    return entries


def make_min_bin(base: Path) -> Path:
    min_bin = base / "minbin"
    min_bin.mkdir(parents=True, exist_ok=True)
    for tool in ("grep", "awk", "sed", "cat", "basename"):
        found = shutil.which(tool)
        if found:
            os.symlink(found, min_bin / tool)
    return min_bin


def main() -> int:
    if not CORE.is_file():
        print(f"FAIL angel-core not found: {CORE}")
        return 1
    if not PKG_LIST.is_file():
        print(f"FAIL package list not found: {PKG_LIST}")
        return 1

    with tempfile.TemporaryDirectory(prefix="angel-doctor-test-") as tmp:
        base = Path(tmp)

        # ------------------------------------------------------------ all OK
        ok_dir = base / "ok"
        root, home, bin_dir = make_fixture(ok_dir / "sys")
        before = snapshot(root)
        res = run_doctor(root, home, bin_dir)
        after = snapshot(root)
        check("all OK: exit code 0", res.returncode == 0, f"rc={res.returncode} err={res.stderr!r}")
        check("all OK: no WARN or FAIL line", "[WARN]" not in res.stdout and "[FAIL]" not in res.stdout,
              res.stdout[:400])
        check("all OK: OK lines present", res.stdout.count("[ OK ]") >= 25,
              f"count={res.stdout.count('[ OK ]')}")
        check("all OK: summary says all passed", "Summary: " in res.stdout and "All checks passed." in res.stdout)
        check("read-only: system root unchanged", before == after)
        check("all OK: no 'command not found'", "command not found" not in res.stdout + res.stderr)

        # Inactive service -> WARN, still exit 1 (no FAIL).
        inactive_dir = base / "inactive"
        root_i, home_i, bin_i = make_fixture(inactive_dir / "sys", systemctl_mode="inactive")
        res_i = run_doctor(root_i, home_i, bin_i)
        check("inactive service: exit code 1", res_i.returncode == 1, f"rc={res_i.returncode}")
        check("inactive service: WARN with hint",
              "[WARN]" in res_i.stdout and "NetworkManager.service is enabled but not running" in res_i.stdout
              and "Hint:" in res_i.stdout, res_i.stdout[:600])
        check("inactive service: power.profile WARN when daemon is not active",
              "power-profiles-daemon is not running" in res_i.stdout, res_i.stdout[:900])

        # Hibernate without kernel disk state or swap -> WARN only (exit 1).
        hib_dir = base / "hibernate"
        root_h, home_h, bin_h = make_fixture(hib_dir / "sys")
        write(root_h / "sys/power/state", "freeze mem\n")
        res_h = run_doctor(root_h, home_h, bin_h)
        check("hibernate unavailable: exit code 1", res_h.returncode == 1, f"rc={res_h.returncode}")
        check("hibernate unavailable: WARN, not FAIL",
              "[WARN]" in res_h.stdout and "[FAIL]" not in res_h.stdout
              and "Hibernation is not available: the kernel does not offer the disk sleep state" in res_h.stdout,
              res_h.stdout[:900])
        root_h2, home_h2, bin_h2 = make_fixture(hib_dir / "sys2")
        write(root_h2 / "proc/swaps", "Filename\tType\tSize\tUsed\tPriority\n")
        res_h2 = run_doctor(root_h2, home_h2, bin_h2)
        check("hibernate without swap: WARN, not FAIL",
              res_h2.returncode == 1 and "[FAIL]" not in res_h2.stdout
              and "Hibernation is not available: no active swap space" in res_h2.stdout,
              res_h2.stdout[:900])

        # NVIDIA card without nvidia-open-dkms -> WARN only (exit 1).
        nv_dir = base / "nvidia"
        nv_pkgs = [p for p in package_names() if p != "nvidia-open-dkms"]
        root_n, home_n, bin_n = make_fixture(nv_dir / "sys", packages=nv_pkgs, gpu_vendor="0x10de")
        res_n = run_doctor(root_n, home_n, bin_n)
        check("NVIDIA without driver: exit code 1", res_n.returncode == 1, f"rc={res_n.returncode}")
        check("NVIDIA without driver: WARN with hint",
              "NVIDIA card found (nvidia)" in res_n.stdout
              and "nvidia-open-dkms is not installed" in res_n.stdout, res_n.stdout[:600])

        # ------------------------------------- printing: no default printer
        nodefault_dir = base / "nodefault"
        nodefault_lpstat = (
            "printer HP_LaserJet is idle.  enabled since Sun 20 Dec 2026 01:00:00 AM CET\n"
            "printer PDF disabled since Sun 20 Dec 2026 01:00:00 AM CET -\n"
            "\treason unknown\n"
        )
        root_nd, home_nd, bin_nd = make_fixture(
            nodefault_dir / "sys", lpstat_output=nodefault_lpstat)
        res_nd = run_doctor(root_nd, home_nd, bin_nd)
        check("printing without default: exit code 1", res_nd.returncode == 1, f"rc={res_nd.returncode}")
        check("printing without default: printers OK and default WARN",
              "2 printer(s) configured." in res_nd.stdout
              and "no default printer is set" in res_nd.stdout
              and "lpadmin -d" in res_nd.stdout, res_nd.stdout[:900])

        # ------------------------------------- printing: no printers at all
        noprint_dir = base / "noprint"
        root_np, home_np, bin_np = make_fixture(
            noprint_dir / "sys", lpstat_output="")
        res_np = run_doctor(root_np, home_np, bin_np)
        check("no printers: exit code 1", res_np.returncode == 1, f"rc={res_np.returncode}")
        check("no printers: WARN with hint",
              "No printer is configured." in res_np.stdout
              and "lpadmin -p <name>" in res_np.stdout, res_np.stdout[:900])
        # Gaming packages missing -> gaming.* WARN only, never FAIL.
        gp_dir = base / "gaming-missing"
        gp_pkgs = [p for p in package_names() + GAMING_PACKAGES if p != "steam"]
        root_g, home_g, bin_g = make_fixture(gp_dir / "sys", packages=gp_pkgs)
        res_g = run_doctor(root_g, home_g, bin_g)
        check("gaming missing Steam: exit code 1 (WARN)", res_g.returncode == 1,
              f"rc={res_g.returncode}")
        check("gaming missing Steam: no FAIL", "[FAIL]" not in res_g.stdout, res_g.stdout[:600])
        check("gaming missing Steam: WARN with hint",
              "Steam is not installed" in res_g.stdout and "angel game setup" in res_g.stdout,
              res_g.stdout[:600])
        res_gj = run_doctor(root_g, home_g, bin_g, ("--json",))
        try:
            gaming_checks = {c["id"]: c for c in json.loads(res_gj.stdout).get("checks", [])}
        except json.JSONDecodeError:
            gaming_checks = {}
        check("gaming missing Steam: JSON status WARN",
              gaming_checks.get("gaming.steam", {}).get("status") == "WARN",
              json.dumps(gaming_checks.get("gaming.steam")))

        # Multilib missing -> gaming.multilib WARN only.
        ml_dir = base / "multilib-missing"
        root_ml, home_ml, bin_ml = make_fixture(ml_dir / "sys")
        write(root_ml / "etc/pacman.conf",
              "[options]\nArchitecture = auto\n\n[angelos]\n"
              "Include = /etc/pacman.d/angelos-repo.conf\n")
        res_ml = run_doctor(root_ml, home_ml, bin_ml)
        check("multilib missing: exit code 1 and WARN",
              res_ml.returncode == 1 and "[multilib] is not enabled" in res_ml.stdout
              and "[FAIL]" not in res_ml.stdout, res_ml.stdout[:600])

        # No [angelos] section (no published release) -> clean OK, no FAIL.
        noang_dir = base / "no-angelos"
        root_na, home_na, bin_na = make_fixture(noang_dir / "sys")
        write(root_na / "etc/pacman.conf",
              "[options]\nArchitecture = auto\n\n[core]\n"
              "Include = /etc/pacman.d/mirrorlist\n\n[extra]\n"
              "Include = /etc/pacman.d/mirrorlist\n\n[multilib]\n"
              "Include = /etc/pacman.d/mirrorlist\n")
        (root_na / "etc/pacman.d/angelos-repo.conf").unlink()
        res_na = run_doctor(root_na, home_na, bin_na)
        check("no [angelos]: exit code 0 and no FAIL",
              res_na.returncode == 0 and "[FAIL]" not in res_na.stdout
              and "[WARN]" not in res_na.stdout, res_na.stdout[:900])
        check("no [angelos]: clean hint in pacman checks",
              "does not enable [angelos]" in res_na.stdout
              and "[angelos] is not configured" in res_na.stdout,
              res_na.stdout[:900])

        # [multilib] without an active HTTPS mirror -> WARN.
        nomirror_dir = base / "multilib-no-mirror"
        root_nm, home_nm, bin_nm = make_fixture(nomirror_dir / "sys")
        write(root_nm / "etc/pacman.d/mirrorlist", "# no servers\n")
        res_nm = run_doctor(root_nm, home_nm, bin_nm)
        check("multilib without mirror: WARN, not FAIL",
              res_nm.returncode == 1 and "[FAIL]" not in res_nm.stdout
              and "no active HTTPS Server line" in res_nm.stdout,
              res_nm.stdout[:900])

        # ------------------------------------------------- WARN only (exit 1)
        warn_dir = base / "warn"
        root_w, home_w, bin_w = make_fixture(warn_dir / "sys", systemctl_mode="disabled")
        (root_w / "etc/systemd/system/multi-user.target.wants/bluetooth.service").unlink()
        shutil.rmtree(root_w / "sys/class/net/wlan0")
        (root_w / "etc/systemd/logind.conf.d/angelos-power.conf").unlink()
        res_w = run_doctor(root_w, home_w, bin_w)
        check("WARN scenario: exit code 1", res_w.returncode == 1, f"rc={res_w.returncode}")
        check("WARN scenario: no FAIL", "[FAIL]" not in res_w.stdout, res_w.stdout[:600])
        check("WARN scenario: bluetooth warning with hint",
              "bluetooth.service is not enabled" in res_w.stdout
              and "sudo systemctl enable --now bluetooth.service" in res_w.stdout)
        check("WARN scenario: WLAN warning",
              "No WLAN device found" in res_w.stdout)
        check("WARN scenario: missing lid drop-in warning with hint",
              "logind drop-in /etc/systemd/logind.conf.d/angelos-power.conf is missing" in res_w.stdout
              and "sudo angel power lid suspend" in res_w.stdout, res_w.stdout[:1200])
        check("WARN scenario: summary shows warnings",
              "Summary:" in res_w.stdout and "warned." in res_w.stdout)

        # ------------------------------------------- users checks (WARN/FAIL)
        nopw_dir = base / "nopw"
        root_pw, home_pw, bin_pw = make_fixture(nopw_dir / "sys")
        shadow = root_pw / "etc/shadow"
        shadow.write_text(shadow.read_text(encoding="utf-8").replace(
            "angel:$6$fakehash$fake:19000", "angel::19000"), encoding="utf-8")
        shadow.chmod(0o600)
        res_pw = run_doctor(root_pw, home_pw, bin_pw)
        check("users password missing: exit code 1", res_pw.returncode == 1, f"rc={res_pw.returncode}")
        check("users password missing: WARN without FAIL",
              "User angel has no password set" in res_pw.stdout and "[FAIL]" not in res_pw.stdout,
              res_pw.stdout[:900])

        nowheel_dir = base / "nowheel"
        root_nw, home_nw, bin_nw = make_fixture(nowheel_dir / "sys")
        groups_file = root_nw / "etc/group"
        groups_file.write_text(groups_file.read_text(encoding="utf-8").replace(
            "wheel:x:10:angel\n", "wheel:x:10:\n"), encoding="utf-8")
        res_nw = run_doctor(root_nw, home_nw, bin_nw)
        check("users accounts without wheel user: exit code 2", res_nw.returncode == 2,
              f"rc={res_nw.returncode}")
        check("users accounts without wheel user: FAIL",
              "No regular user is in the wheel group" in res_nw.stdout, res_nw.stdout[:900])

        res_nohome = run_doctor(root_nw, base / "missing-home", bin_nw)
        check("users home missing: FAIL with message",
              "[FAIL]" in res_nohome.stdout and "Home directory is missing" in res_nohome.stdout,
              res_nohome.stdout[:900])

        # -------------------------------------------------- FAIL (exit 2)
        fail_dir = base / "fail"
        reduced = [p for p in package_names() if p not in ("hyprland", "libva-intel-driver", "intel-media-driver")]
        root_f, home_f, bin_f = make_fixture(fail_dir / "sys", packages=reduced, kernel="6.12.1-arch1")
        (root_f / "usr/local/bin/angel").chmod(0o644)
        res_f = run_doctor(root_f, home_f, bin_f)
        check("FAIL scenario: exit code 2", res_f.returncode == 2, f"rc={res_f.returncode}")
        check("FAIL scenario: kernel FAIL",
              "Running 6.12.1-arch1 instead of 7.3.5-fable1" in res_f.stdout, res_f.stdout[:800])
        check("FAIL scenario: missing package FAIL",
              "target packages are missing" in res_f.stdout and "hyprland" in res_f.stdout)
        check("FAIL scenario: wrapper not executable FAIL",
              "not executable: angel" in res_f.stdout)
        check("FAIL scenario: GPU driver FAIL",
              "intel-media-driver" in res_f.stdout and "Missing drivers for intel" in res_f.stdout)
        check("FAIL scenario: hints and summary",
              "Hint:" in res_f.stdout and "Summary:" in res_f.stdout and "check(s) failed." in res_f.stdout)
        check("FAIL scenario: no 'command not found'", "command not found" not in res_f.stdout + res_f.stderr)

        # ------------------------------------------------ backup hint check
        old_dir = base / "old-backup"
        root_b, home_b, bin_b = make_fixture(old_dir / "sys")
        old_state = home_b / ".local/state/angelos/backup-state.json"
        old_archive = home_b / ".local/state/angelos/backups/angel-backup-old.tar.zst"
        write(old_archive, "fake old backup\n")
        old_state.write_text(json.dumps({
            "last_backup": "2026-01-01T00:00:00Z",
            "last_backup_epoch": int(time.time()) - 40 * 86400,
            "archive": str(old_archive),
        }) + "\n", encoding="utf-8")
        res_old = run_doctor(root_b, home_b, bin_b)
        check("old backup: WARN, not FAIL",
              res_old.returncode == 1 and "[FAIL]" not in res_old.stdout
              and "older than 30 days" in res_old.stdout, res_old.stdout[:800])
        check("old backup: hint suggests angel backup",
              "angel backup" in res_old.stdout)
        res_old_json = run_doctor(root_b, home_b, bin_b, ("--json",))
        try:
            old_data = json.loads(res_old_json.stdout)
            old_by_id = {item.get("id"): item for item in old_data.get("checks", [])}
            check("old backup: JSON check is WARN",
                  old_by_id.get("backup", {}).get("status") == "WARN",
                  json.dumps(old_by_id.get("backup")))
        except json.JSONDecodeError as exc:
            check("old backup: JSON parses", False, str(exc))

        missing_bk_dir = base / "missing-backup"
        root_mb, home_mb, bin_mb = make_fixture(missing_bk_dir / "sys")
        (home_mb / ".local/state/angelos/backup-state.json").unlink()
        res_mb = run_doctor(root_mb, home_mb, bin_mb)
        check("missing backup: WARN with hint, not FAIL",
              res_mb.returncode == 1 and "[FAIL]" not in res_mb.stdout
              and "No AngelOS backup found" in res_mb.stdout
              and "angel backup" in res_mb.stdout, res_mb.stdout[:800])

        # ------------------------------------------------------------ JSON
        res_j = run_doctor(root, home, bin_dir, ("--json",))
        check("JSON OK: exit code 0", res_j.returncode == 0, f"rc={res_j.returncode}")
        check("JSON OK: no ANSI escapes", "\x1b[" not in res_j.stdout)
        try:
            data = json.loads(res_j.stdout)
            parsed = True
        except json.JSONDecodeError as exc:
            data = {}
            parsed = False
            check("JSON OK: parses", False, str(exc))
        if parsed:
            check("JSON OK: parses", True)
            ids = {item.get("id") for item in data.get("checks", [])}
            check("JSON OK: header fields",
                  data.get("tool") == "angel doctor" and data.get("status") == "OK"
                  and data.get("exit_code") == 0, json.dumps(data)[:300])
            check("JSON OK: summary counts match checks",
                  data.get("summary", {}).get("ok") == len(data.get("checks", []))
                  and data.get("summary", {}).get("fail") == 0
                  and data.get("summary", {}).get("warn") == 0)
            check("JSON OK: all statuses OK",
                  all(item.get("status") == "OK" for item in data.get("checks", [])))
            expected_ids = {"identity.kernel", "identity.os-release", "identity.arch-decoupled",
                            "packages", "services.networkmanager", "services.bluetooth",
                            "services.pipewire", "services.wireplumber", "services.update-timer",
                            "pacman.config", "pacman.repo", "keyring", "bootvideo.asset",
                            "bootvideo.service", "wrappers", "hypr", "skins", "wallpaper",
                            "printing.cups", "printing.avahi", "printing.printers",
                            "printing.default",
                            "gpu.drivers", "gaming.vulkan", "gaming.steam",
                            "gaming.multilib", "audio", "wlan", "power.profile",
                            "power.lid", "power.hibernate", "system.settings",
                            "home.write", "config.write", "backup", "users.accounts",
                            "users.home", "users.password", "logs"}
            check("JSON OK: expected check ids", expected_ids <= ids, str(sorted(expected_ids - ids)))
            check("JSON OK: each check has a message",
                  all(item.get("message") for item in data.get("checks", [])))

        res_jf = run_doctor(root_f, home_f, bin_f, ("--json",))
        check("JSON FAIL: exit code 2", res_jf.returncode == 2, f"rc={res_jf.returncode}")
        try:
            data_f = json.loads(res_jf.stdout)
            parsed_f = True
        except json.JSONDecodeError as exc:
            data_f = {}
            parsed_f = False
            check("JSON FAIL: parses", False, str(exc))
        if parsed_f:
            check("JSON FAIL: parses", True)
            by_id = {item.get("id"): item for item in data_f.get("checks", [])}
            check("JSON FAIL: status and exit code",
                  data_f.get("status") == "FAIL" and data_f.get("exit_code") == 2)
            check("JSON FAIL: packages check is FAIL with hint",
                  by_id.get("packages", {}).get("status") == "FAIL"
                  and bool(by_id.get("packages", {}).get("hint")), json.dumps(by_id.get("packages")))
            check("JSON FAIL: kernel check is FAIL",
                  by_id.get("identity.kernel", {}).get("status") == "FAIL")
            check("JSON FAIL: summary fail count matches",
                  data_f.get("summary", {}).get("fail")
                  == sum(1 for item in data_f.get("checks", []) if item.get("status") == "FAIL"))

        # ----------------------------------------------------------- quiet
        res_q = run_doctor(root_f, home_f, bin_f, ("--quiet",))
        check("quiet FAIL: exit code 2", res_q.returncode == 2, f"rc={res_q.returncode}")
        check("quiet FAIL: only FAIL lines",
              "[FAIL]" in res_q.stdout and "[ OK ]" not in res_q.stdout
              and "[WARN]" not in res_q.stdout and "Summary:" not in res_q.stdout,
              res_q.stdout[:500])
        check("quiet FAIL: hint shown", "Hint:" in res_q.stdout)
        res_qo = run_doctor(root, home, bin_dir, ("--quiet",))
        check("quiet OK: exit code 0 and empty output",
              res_qo.returncode == 0 and res_qo.stdout.strip() == "",
              f"rc={res_qo.returncode} out={res_qo.stdout[:200]!r}")

        # ----------------------------------- system settings consistency (WARN only)
        settings_dir = base / "settings"
        root_s, home_s, bin_s = make_fixture(settings_dir / "sys")
        write(root_s / "etc/hosts", "127.0.0.1\tlocalhost\n127.0.1.1\tother.localdomain other\n")
        (root_s / "etc/localtime").unlink()
        os.symlink("/usr/share/zoneinfo/Missing/Zone", root_s / "etc/localtime")
        res_s = run_doctor(root_s, home_s, bin_s)
        check("system settings: inconsistent files give exit 1", res_s.returncode == 1,
              f"rc={res_s.returncode}")
        check("system settings: WARN, not FAIL",
              "[WARN]" in res_s.stdout and "[FAIL]" not in res_s.stdout
              and "hostname angelos is not listed in /etc/hosts" in res_s.stdout
              and "timezone Missing/Zone is not valid" in res_s.stdout,
              res_s.stdout[:900])
        check("system settings: hint points to settings app",
              "angel settings" in res_s.stdout)
        write(root_s / "etc/locale.gen", "#en_US.UTF-8 UTF-8\n")
        write(root_s / "etc/locale.conf", "LANG=de_DE.UTF-8\n")
        res_l = run_doctor(root_s, home_s, bin_s, ("--json",))
        data_l = json.loads(res_l.stdout)
        by_id_l = {item.get("id"): item for item in data_l.get("checks", [])}
        check("system settings: JSON reports locale hint as WARN",
              by_id_l.get("system.settings", {}).get("status") == "WARN"
              and "de_DE.UTF-8 is not enabled" in by_id_l.get("system.settings", {}).get("message", ""),
              json.dumps(by_id_l.get("system.settings")))

        # ------------------------------------------------------------ help
        res_h = run_doctor(root, home, bin_dir, ("--help",))
        check("help: exit code 0", res_h.returncode == 0, f"rc={res_h.returncode}")
        check("help: usage and exit codes documented",
              "Usage: angel doctor" in res_h.stdout and "Exit codes: 0" in res_h.stdout
              and "--json" in res_h.stdout and "--quiet" in res_h.stdout)

        # --------------------------------------------- missing commands
        missing_dir = base / "missing"
        root_m, home_m, bin_m = make_fixture(missing_dir / "sys")
        min_bin = make_min_bin(missing_dir)
        res_m = run_doctor(root_m, home_m, bin_m, path=str(min_bin))
        out_m = res_m.stdout + res_m.stderr
        check("missing commands: does not exit 127", res_m.returncode != 127, f"rc={res_m.returncode}")
        check("missing commands: exit code 2 with FAILs", res_m.returncode == 2, f"rc={res_m.returncode}")
        check("missing commands: no 'command not found'", "command not found" not in out_m, out_m[:600])
        check("missing commands: pacman reported as FAIL",
              "pacman is not available" in res_m.stdout, res_m.stdout[:600])
        check("missing commands: still prints other checks",
              "Hyprland config" in res_m.stdout and "Home write access" in res_m.stdout)

        # -------------------------------------------- unknown option
        res_u = run_doctor(root, home, bin_dir, ("--bogus",))
        check("unknown option: exit code 2 with usage", res_u.returncode == 2 and "Usage: angel doctor" in res_u.stderr,
              f"rc={res_u.returncode}")

    print(f"\n{total} checks, {failures} failures")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
