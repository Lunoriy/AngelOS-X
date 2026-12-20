#!/usr/bin/env python3
"""Offline tests for the Mai terminal CLI (packages/angelos-suite/rootfs/Wings/Mai/mai)."""
from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
MAI = ROOT / "packages" / "angelos-suite" / "rootfs" / "Wings" / "Mai" / "mai"
WINGS = ROOT / "packages" / "angelos-suite" / "rootfs" / "Wings" / "Mai"

passed = 0
failed = 0


def check(name: str, condition: bool, detail: str = "") -> None:
    global passed, failed
    if condition:
        passed += 1
        print(f"ok   {name}")
    else:
        failed += 1
        print(f"FAIL {name}: {detail}", file=sys.stderr)


def run(args: list[str], home: str | None, wings: Path = WINGS,
        etc: Path | None = None) -> subprocess.CompletedProcess[str]:
    env = {k: v for k, v in os.environ.items()
           if k not in ("HOME", "XDG_CONFIG_HOME", "MAI_USER_CONF")}
    if home is not None:
        env["HOME"] = home
    env["MAI_WINGS"] = str(wings)
    if etc is not None:
        env["MAI_ETC"] = str(etc)
    else:
        env["MAI_ETC"] = str(Path(home) / "missing-mai.conf") if home else "/nonexistent/mai.conf"
    return subprocess.run(["bash", str(MAI), *args], text=True, capture_output=True, env=env)


def conf_text(home: str) -> str:
    path = Path(home) / ".config" / "angelos" / "mai.conf"
    return path.read_text(encoding="utf-8") if path.is_file() else ""


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        home = str(Path(tmp) / "home")
        Path(home).mkdir()

        result = run(["--help"], None)
        check("--help works without HOME", result.returncode == 0, result.stderr)
        for word in ("mai on", "mai off", "mai status", "mai hide", "Exit codes"):
            check(f"--help mentions {word}", word in result.stdout, result.stdout)

        result = run([], home)
        check("default exit 0", result.returncode == 0, result.stderr)
        check("default status hidden", "[mai] hidden" in result.stdout, result.stdout)
        result = run(["status"], home)
        check("status hidden", result.returncode == 0 and "[mai] hidden" in result.stdout,
              result.stdout + result.stderr)
        check("default creates no state file", conf_text(home) == "")

        result = run(["on"], home)
        check("on exit 0", result.returncode == 0, result.stderr)
        check("on prints visible", "[mai] visible" in result.stdout, result.stdout)
        check("on prints mono sprite", "+" in result.stdout or "#" in result.stdout, result.stdout)
        conf = conf_text(home)
        check("on writes state to ~/.config/angelos/mai.conf",
              "MAI_VISIBLE=on" in conf, conf)
        result = run([], home)
        check("on persists", "[mai] visible" in result.stdout, result.stdout)
        result = run(["status"], home)
        check("status visible", "[mai] visible" in result.stdout, result.stdout)

        result = run(["off"], home)
        check("off exit 0", result.returncode == 0, result.stderr)
        check("off prints hidden", "[mai] hidden" in result.stdout, result.stdout)
        check("off writes state", "MAI_VISIBLE=off" in conf_text(home), conf_text(home))
        result = run([], home)
        check("off persists", "[mai] hidden" in result.stdout, result.stdout)

        result = run(["on"], home)
        result = run(["hide"], home)
        check("hide exit 0", result.returncode == 0, result.stderr)
        check("hide prints hidden", "[mai] hidden" in result.stdout, result.stdout)
        check("hide writes off", "MAI_VISIBLE=off" in conf_text(home), conf_text(home))

        result = run(["bogus"], home)
        check("unknown command exit 1", result.returncode == 1, str(result.returncode))
        check("unknown command prints usage", "Usage: mai" in result.stderr, result.stderr)

        home_missing = str(Path(tmp) / "home-missing")
        Path(home_missing).mkdir()
        missing_wings = Path(tmp) / "missing-wings"
        result = run(["on"], home_missing, wings=missing_wings)
        check("missing asset exit 3", result.returncode == 3, str(result.returncode))
        check("missing asset names the problem", "sprite atlas missing" in result.stderr,
              result.stderr)
        result = run([], home_missing)
        check("failed on stays hidden", "[mai] hidden" in result.stdout, result.stdout)

        etc = Path(tmp) / "mai.conf"
        etc.write_text(f"MAI_VISIBLE=off\nMAI_MONO={tmp}/no-such.mono\n", encoding="utf-8")
        result = run(["on"], home_missing, etc=etc)
        check("missing mono sprite exit 3", result.returncode == 3, str(result.returncode))
        check("missing mono names the problem", "mono sprite missing" in result.stderr,
              result.stderr)

        result = run(["status"], None)
        check("missing HOME exit 2", result.returncode == 2, str(result.returncode))
        check("missing HOME names HOME", "HOME" in result.stderr, result.stderr)
        result = run(["on"], None)
        check("missing HOME on exit 2", result.returncode == 2, str(result.returncode))

        # Concurrent on/off calls must not corrupt the state file or leave temp files.
        env = {k: v for k, v in os.environ.items()
               if k not in ("HOME", "XDG_CONFIG_HOME", "MAI_USER_CONF")}
        env.update({
            "HOME": home,
            "MAI_WINGS": str(WINGS),
            "MAI_ETC": str(Path(home) / "missing-mai.conf"),
        })
        procs = []
        for index in range(12):
            procs.append(subprocess.Popen(
                ["bash", str(MAI), "on" if index % 2 == 0 else "off"],
                text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env,
            ))
        codes = [proc.wait() for proc in procs]
        for proc in procs:
            proc.stdout.close()
            proc.stderr.close()
        check("parallel calls all exit 0", all(code == 0 for code in codes), str(codes))
        conf = conf_text(home)
        state_lines = [line for line in conf.splitlines() if line.startswith("MAI_VISIBLE=")]
        check("parallel state has one valid line",
              len(state_lines) == 1 and state_lines[0] in ("MAI_VISIBLE=on", "MAI_VISIBLE=off"),
              conf)
        conf_dir = Path(home) / ".config" / "angelos"
        leftovers = [p.name for p in conf_dir.iterdir() if p.name.startswith(".mai.conf.")]
        check("parallel leaves no temp files", not leftovers, str(leftovers))
        result = run(["status"], home)
        expected = ("[mai] visible" if state_lines and state_lines[0] == "MAI_VISIBLE=on"
                    else "[mai] hidden")
        check("parallel final state readable", expected in result.stdout, result.stdout)

    print(f"{passed} passed, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
