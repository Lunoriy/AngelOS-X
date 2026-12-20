#!/usr/bin/env python3
"""Offline tests for `angel game`: status, setup, launch and multilib detection.

Fake `vulkaninfo`, `pacman`, `steam`, `gamemoderun`, `mangohud`, `pkexec` and
`sudo` scripts are placed first in PATH. No Arch system, network, Steam account
or display is needed.
"""

from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GAME = ROOT / "packages/angelos-suite/rootfs/usr/local/bin/angel-game"
PACMAN_LIVE = ROOT / "profile/pacman.conf.in"
PACMAN_TARGET = ROOT / "packages/angelos-suite/rootfs/usr/share/angelos/install/pacman.conf"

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


def write(path: Path, text: str, mode: int = 0o755) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    path.chmod(mode)


def make_env(base: Path, *, steam: bool = True, pacman_db: list[str] | None = None,
             vulkan_ok: bool = True, steam_rc: int = 0) -> tuple[dict[str, str], Path, Path]:
    bin_dir = base / "bin"
    home = base / "home"
    home.mkdir(parents=True, exist_ok=True)
    calls = base / "calls.log"
    calls.write_text("", encoding="utf-8")
    db = base / "pacman-db.txt"
    if pacman_db is None:
        pacman_db = ["steam", "gamemode", "mangohud"] if steam else ["base"]
    db.write_text("\n".join(pacman_db) + "\n", encoding="utf-8")

    write(bin_dir / "pacman", f"""#!/bin/sh
printf 'pacman:%s\\n' "$*" >> "{calls}"
if [ "$1" = "-Qq" ]; then
  cat "{db}"
  exit 0
fi
echo "fake pacman installed gaming packages"
exit 0
""")
    write(bin_dir / "vulkaninfo", f"""#!/bin/sh
if [ "$1" != "--summary" ]; then exit 1; fi
{"echo 'deviceName = Fake Vulkan GPU'; echo 'driverName = radv'; exit 0" if vulkan_ok else "echo 'ERROR: vkCreateInstance failed' >&2; exit 1"}
""")
    write(bin_dir / "pkexec", f"""#!/bin/sh
printf 'pkexec:%s\\n' "$*" >> "{calls}"
exec "$@"
""")
    write(bin_dir / "sudo", f"""#!/bin/sh
printf 'sudo:%s\\n' "$*" >> "{calls}"
exec "$@"
""")
    if steam:
        write(bin_dir / "steam", f"""#!/bin/sh
printf 'steam:%s\\n' "$*" >> "{calls}"
exit {steam_rc}
""")
        write(bin_dir / "gamemoderun", f"""#!/bin/sh
printf 'gamemoderun\\n' >> "{calls}"
exec "$@"
""")
        write(bin_dir / "mangohud", f"""#!/bin/sh
printf 'mangohud\\n' >> "{calls}"
exec "$@"
""")
    env = {
        "PATH": f"{bin_dir}:/usr/bin:/bin",
        "HOME": str(home),
        "ANGEL_GAME_PACMAN_CONF": str(PACMAN_TARGET),
        "NO_COLOR": "1",
        "LC_ALL": "C",
    }
    return env, calls, home


def run_game(args: list[str], env: dict[str, str], stdin: str = "") -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(GAME), *args],
        env=env, input=stdin, capture_output=True, text=True, timeout=60,
    )


def main() -> int:
    if not GAME.is_file():
        print(f"FAIL angel-game not found: {GAME}")
        return 1
    if not PACMAN_LIVE.is_file() or not PACMAN_TARGET.is_file():
        print("FAIL pacman.conf files missing")
        return 1

    with tempfile.TemporaryDirectory(prefix="angel-game-test-") as tmp:
        base = Path(tmp)

        # ---------------------------------------------- multilib detection
        for label, conf in (("live pacman.conf", PACMAN_LIVE), ("target pacman.conf", PACMAN_TARGET)):
            env, _calls, _home = make_env(base / label.replace(" ", "-").replace(".", "-"))
            env["ANGEL_GAME_PACMAN_CONF"] = str(conf)
            res = run_game(["status", "--json"], env)
            try:
                data = json.loads(res.stdout)
            except json.JSONDecodeError:
                data = {}
            check(f"multilib enabled in {label}", data.get("multilib") is True,
                  f"rc={res.returncode} out={res.stdout[:200]!r} err={res.stderr[:200]!r}")

        no_ml = base / "pacman-no-multilib.conf"
        no_ml.write_text("[options]\nArchitecture = auto\n\n[angelos]\n"
                         "Include = /etc/pacman.d/angelos-repo.conf\n"
                         "#[multilib]\n#Include = /etc/pacman.d/mirrorlist\n", encoding="utf-8")
        env, _calls, _home = make_env(base / "no-multilib")
        env["ANGEL_GAME_PACMAN_CONF"] = str(no_ml)
        res = run_game(["status", "--json"], env)
        data = json.loads(res.stdout)
        check("commented [multilib] is not detected", data.get("multilib") is False, res.stdout[:200])
        check("status text reports disabled multilib", "Multilib:    disabled" in
              run_game(["status"], env).stdout)

        # ---------------------------------------------- status without Steam
        env, _calls, home = make_env(base / "without-steam", steam=False, pacman_db=["base"])
        res = run_game(["status"], env)
        check("status without Steam exits 0", res.returncode == 0, res.stderr)
        check("status without Steam says not installed",
              "Steam:       not installed" in res.stdout and "angel game setup" in res.stdout,
              res.stdout)
        check("status reports Vulkan from fake vulkaninfo",
              "Fake Vulkan GPU" in res.stdout and "ok" in res.stdout, res.stdout)
        data = json.loads(run_game(["status", "--json"], env).stdout)
        check("status JSON: steam false, vulkan ok",
              data["steam"] is False and data["vulkan_ok"] is True and "steam" in data["missing_packages"],
              json.dumps(data))

        # ---------------------------------------------- status with Steam
        env, _calls, home = make_env(base / "with-steam", steam=True)
        protons = home / ".steam/steam/steamapps/common"
        (protons / "Proton 9.0-4").mkdir(parents=True)
        (home / ".steam/root/compatibilitytools.d/GE-Proton9-20").mkdir(parents=True)
        res = run_game(["status"], env)
        check("status with Steam exits 0", res.returncode == 0, res.stderr)
        check("status with Steam says installed", "Steam:       installed" in res.stdout, res.stdout)
        check("status lists Proton versions",
              "Proton 9.0-4" in res.stdout and "GE-Proton9-20" in res.stdout, res.stdout)
        data = json.loads(run_game(["status", "--json"], env).stdout)
        check("status JSON: steam true and Proton list",
              data["steam"] is True and "Proton 9.0-4" in data["proton"]
              and data["gamemode"] is True and data["mangohud"] is True, json.dumps(data))

        env_vk, _calls, _home = make_env(base / "vulkan-fail", vulkan_ok=False)
        res = run_game(["status", "--json"], env_vk)
        data = json.loads(res.stdout)
        check("status reports broken Vulkan", data["vulkan_ok"] is False and "failed" in data["vulkan"],
              json.dumps(data))

        # ---------------------------------------------- setup confirmation
        env, calls, _home = make_env(base / "setup-yes", steam=False, pacman_db=["base"])
        res = run_game(["setup"], env, stdin="y\n")
        log = calls.read_text(encoding="utf-8")
        check("setup confirmed exits 0", res.returncode == 0, res.stderr)
        check("setup asks before installing", "Install gaming packages now? [y/N]" in res.stdout)
        check("setup runs pacman with --S --needed --noconfirm",
              "pacman:-S --needed --noconfirm" in log, log)
        for pkg in ("steam", "lib32-vulkan-icd-loader", "lib32-mesa", "vulkan-icd-loader",
                    "vulkan-tools", "mesa-utils", "gamemode", "lib32-gamemode", "mangohud",
                    "lib32-mangohud", "gamescope", "wine-staging", "winetricks"):
            check(f"setup installs {pkg}", f" {pkg}" in log, log)
        check("setup does not contain passwords", "password" not in log.lower())

        # ---------------------------------------------- setup abort
        env, calls, _home = make_env(base / "setup-no", steam=False, pacman_db=["base"])
        res = run_game(["setup"], env, stdin="n\n")
        log = calls.read_text(encoding="utf-8")
        check("setup abort exits 0 with message",
              res.returncode == 0 and "Cancelled" in res.stdout, res.stdout + res.stderr)
        check("setup abort does not call pacman", log.strip() == "", log)
        env, calls, _home = make_env(base / "setup-empty", steam=False, pacman_db=["base"])
        res = run_game(["setup"], env, stdin="")
        check("setup with empty answer aborts",
              res.returncode == 0 and "Cancelled" in res.stdout and calls.read_text() == "",
              res.stdout)

        # ---------------------------------------------- setup without multilib
        env, calls, _home = make_env(base / "setup-no-ml", steam=False)
        env["ANGEL_GAME_PACMAN_CONF"] = str(no_ml)
        res = run_game(["setup"], env, stdin="y\n")
        check("setup refuses without multilib",
              res.returncode == 3 and "multilib is not enabled" in res.stderr and
              calls.read_text() == "", res.stderr)

        # ---------------------------------------------- launch command
        env, calls, _home = make_env(base / "launch", steam=True)
        res = run_game(["launch", "570"], env)
        log = calls.read_text(encoding="utf-8").splitlines()
        check("launch exits 0", res.returncode == 0, res.stderr)
        check("launch order: gamemoderun, mangohud, steam -applaunch 570",
              log == ["gamemoderun", "mangohud", "steam:-applaunch 570"], str(log))

        env, calls, _home = make_env(base / "launch-no-mh", steam=True)
        res = run_game(["launch", "570", "--no-mangohud"], env)
        log = calls.read_text(encoding="utf-8").splitlines()
        check("launch --no-mangohud omits mangohud",
              res.returncode == 0 and log == ["gamemoderun", "steam:-applaunch 570"], str(log))

        env, calls, _home = make_env(base / "launch-no-gm", steam=True)
        res = run_game(["launch", "570", "--no-gamemode"], env)
        log = calls.read_text(encoding="utf-8").splitlines()
        check("launch --no-gamemode omits gamemoderun",
              res.returncode == 0 and log == ["mangohud", "steam:-applaunch 570"], str(log))

        env, calls, _home = make_env(base / "launch-plain", steam=True)
        bins = Path(env["PATH"].split(":")[0])
        (bins / "gamemoderun").unlink()
        (bins / "mangohud").unlink()
        res = run_game(["launch", "570"], env)
        log = calls.read_text(encoding="utf-8").splitlines()
        check("launch without gamemode/mangohud still starts Steam",
              res.returncode == 0 and log == ["steam:-applaunch 570"], str(log))
        check("launch notes missing helpers", "mangohud is not installed" in res.stdout
              and "gamemode is not installed" in res.stdout, res.stdout)

        # ---------------------------------------------- launch errors
        env, calls, _home = make_env(base / "launch-bad", steam=False)
        res = run_game(["launch", "abc"], env)
        check("launch rejects non-numeric App ID",
              res.returncode == 2 and "must be a number" in res.stderr and calls.read_text() == "",
              res.stderr)
        res = run_game(["launch"], env)
        check("launch without App ID shows usage", res.returncode == 2 and "Usage: angel game launch" in res.stderr)

        env, calls, _home = make_env(base / "launch-no-steam", steam=False)
        res = run_game(["launch", "570"], env)
        check("launch without Steam exits 127 with hint",
              res.returncode == 127 and "Steam is not installed" in res.stderr
              and "protondb.com/app/570" in res.stderr, res.stderr)

        env, calls, _home = make_env(base / "launch-fail", steam=True, steam_rc=3)
        res = run_game(["launch", "12345"], env)
        check("launch failure exits non-zero with ProtonDB hint",
              res.returncode == 3 and "protondb.com/app/12345" in res.stderr
              and "Angel game setup" not in res.stderr and "angel game status" in res.stderr,
              res.stderr)

        # ---------------------------------------------- angel-core dispatch
        core = ROOT / "packages/angelos-suite/rootfs/usr/share/angelos/tools/angel-core"
        stub_dir = base / "dispatch-bin"
        write(stub_dir / "angel-game", "#!/bin/sh\nprintf 'angel-game:%s\\n' \"$*\"\n")
        env, _calls, _home = make_env(base / "dispatch")
        env["PATH"] = f"{stub_dir}:{env['PATH']}"
        res = subprocess.run(["/bin/bash", str(core), "game", "status", "--json"], env=env,
                             capture_output=True, text=True, timeout=30)
        check("angel-core dispatches 'angel game' to angel-game",
              res.returncode == 0 and res.stdout.strip() == "angel-game:status --json",
              f"rc={res.returncode} out={res.stdout!r} err={res.stderr!r}")

        # ---------------------------------------------- misc
        res = run_game(["bogus"], make_env(base / "bogus")[0])
        check("unknown action exits 2", res.returncode == 2 and "Unknown game action" in res.stderr)
        res = run_game(["--help"], make_env(base / "help")[0])
        check("help exits 0", res.returncode == 0 and "angel game" in res.stdout)

        # ---------------------------------------------- no credential handling
        source = GAME.read_text(encoding="utf-8")
        check("tool never handles Steam credentials",
              "steamlogin" not in source.lower() and "STEAM_PASSWORD" not in source
              and "--login" not in source)

    print(f"\n{total} checks, {failures} failures")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
