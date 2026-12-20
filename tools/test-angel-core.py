#!/usr/bin/env python3
"""Offline tests for angel-core, the angel front end and angelos-install.

No Arch build, root rights, Hyprland or desktop session are needed. External
helpers (angel-bar, angel-vlc, ...) are replaced with small stub scripts.
"""

from __future__ import annotations

import os
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# The AngelOS! suite lives in the angelos-suite package source tree.
SUITE = ROOT / "packages/angelos-suite/rootfs"
AIROOT = SUITE
BIN = AIROOT / "usr/local/bin"
TOOLS = AIROOT / "usr/share/angelos/tools"
CORE = TOOLS / "angel-core"
ANGEL = BIN / "angel"
INSTALL = BIN / "angelos-install"
BASH = shutil.which("bash") or "/bin/bash"

HELP_COMMANDS = (
    "center", "bar", "glass", "vd", "vencord", "firefox-theme", "media",
    "vlc", "files", "bt", "net", "audio", "settings", "launcher", "keybinds",
    "screenshot", "record", "clip", "preset", "status", "monitor",
    "dashboard", "boot", "channel", "update", "backup", "restore", "user", "install",
    "config", "theme", "color", "transparency", "profile", "history", "doctor",
    "logs", "version", "help",
)

DISPATCH = (
    ("bar", "angel-bar", "arg1"),
    ("launcher", "angel-launcher", "arg1"),
    ("keybinds", "angel-keys", "arg1"),
    ("center", "angel-center", "arg1"),
    ("glass", "angelvd", "arg1"),
    ("vd", "angelVD", "arg1"),
    ("vencord", "angel-vencord", "arg1"),
    ("firefox-theme", "angel-firefox-theme", "arg1"),
    ("media", "angel-media", "arg1"),
    ("vlc", "angel-vlc", "arg1"),
    ("files", "angel-files", "arg1"),
    ("bt", "angel-bt", "arg1"),
    ("net", "angel-net", "arg1"),
    ("audio", "angel-audio", "arg1"),
    ("settings", "angel-settings", "arg1"),
    ("screenshot", "angel-shot", "arg1"),
    ("record", "angel-record", "arg1"),
    ("clip", "angel-clip", "arg1"),
    ("logs", "angellog", "hello"),
    ("boot", "angelboot", "timeline"),
    ("install", "angelos-install", "arg1"),
)

ALIASES = (
    ("topbar", "angel-bar"),
    ("apps", "angel-center"),
    ("keys", "angel-keys"),
    ("video", "angelVD"),
    ("player", "angel-media"),
    ("yazi", "angel-files"),
    ("bluetooth", "angel-bt"),
    ("network", "angel-net"),
    ("sound", "angel-audio"),
    ("shot", "angel-shot"),
    ("rec", "angel-record"),
    ("clipboard", "angel-clip"),
    ("log", "angellog"),
)

FAILURES = 0
TOTAL = 0


def check(name: str, condition: bool, detail: str = "") -> None:
    global FAILURES, TOTAL
    TOTAL += 1
    if condition:
        print(f"ok   {name}")
    else:
        FAILURES += 1
        print(f"FAIL {name}{': ' + detail if detail else ''}")


def run(args: list[str], env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    merged = os.environ.copy()
    if env:
        merged.update(env)
    return subprocess.run(args, capture_output=True, text=True, env=merged, timeout=30)


def make_stub(stub_dir: Path, name: str) -> None:
    path = stub_dir / name
    path.write_text(
        "#!/usr/bin/env bash\n"
        "printf '%s:%s\\n' \"${0##*/}\" \"$*\"\n",
        encoding="utf-8",
    )
    path.chmod(0o755)


def test_files() -> None:
    for path in (CORE, ANGEL, INSTALL):
        check(f"exists: {path.relative_to(ROOT)}", path.is_file(), str(path))
        if path.is_file():
            mode = path.stat().st_mode
            check(f"executable: {path.relative_to(ROOT)}", bool(mode & stat.S_IXUSR))
            proc = run([BASH, "-n", str(path)])
            check(f"bash -n: {path.relative_to(ROOT)}", proc.returncode == 0, proc.stderr.strip())


def test_help() -> None:
    proc = run([BASH, str(CORE), "help"])
    check("help exits 0", proc.returncode == 0, proc.stderr.strip())
    for command in HELP_COMMANDS:
        check(f"help lists {command}", f"  angel {command}" in proc.stdout)
    check(
        "help describes the glass VLC front end",
        "  angel vlc [file|URL]      VLC with the AngelOS glass interface" in proc.stdout,
    )
    for sub in ("angel theme [list|current|set]", "angel channel [list|show|set]",
                "angel preset [status|install|path]"):
        check(f"help documents {sub}", sub in proc.stdout)


def test_exit_codes() -> None:
    proc = run([BASH, str(CORE), "bogus"])
    check("unknown command exits 1", proc.returncode == 1, str(proc.returncode))
    check("unknown command message", "Unknown command: bogus" in proc.stderr, proc.stderr.strip())

    proc = run([BASH, str(CORE), "version"])
    check("version exits 0", proc.returncode == 0, proc.stderr.strip())
    check("version mentions CLI", "angel CLI 1.0" in proc.stdout, proc.stdout.strip())

    with tempfile.TemporaryDirectory(prefix="angel-core-test-") as tmp:
        home = Path(tmp) / "home"
        env = {"HOME": str(home), "XDG_CONFIG_HOME": str(home / ".config")}

        cases = (
            ("theme bogus", 1),
            ("profile bogus", 1),
            ("transparency 2", 1),
            ("channel bogus", 1),
            ("boot bogus", 1),
            ("update bogus", 3),
            ("config set", 1),
            ("config get", 1),
        )
        for args, expected in cases:
            proc = run([BASH, str(CORE)] + args.split(), env)
            check(f"exit code for '{args}'", proc.returncode == expected,
                  f"expected {expected}, got {proc.returncode}: {proc.stderr.strip()}")

        bad_mode = run([BASH, str(CORE), "config", "set", "COLOR_MODE", "bogus"], env)
        check("config set COLOR_MODE bogus exits 1", bad_mode.returncode == 1, bad_mode.stdout)
        settings = home / ".config/angelos/settings.conf"
        check("config set COLOR_MODE does not store invalid values",
              not settings.exists() or "COLOR_MODE=bogus" not in settings.read_text(encoding="utf-8"))

        good_mode = run([BASH, str(CORE), "config", "set", "COLOR_MODE", "mono"], env)
        check("config set COLOR_MODE mono exits 0", good_mode.returncode == 0, good_mode.stderr)
        check("config set COLOR_MODE mono writes the setting",
              settings.exists() and "COLOR_MODE=mono" in settings.read_text(encoding="utf-8"))

        bad_theme = run([BASH, str(CORE), "config", "set", "THEME", "../../etc"], env)
        check("config set THEME rejects path traversal", bad_theme.returncode == 1, bad_theme.stdout)
        bad_alpha = run([BASH, str(CORE), "config", "set", "TRANSPARENCY", "1.5"], env)
        check("config set TRANSPARENCY rejects out-of-range", bad_alpha.returncode == 1, bad_alpha.stdout)
        good_alpha = run([BASH, str(CORE), "config", "set", "TRANSPARENCY", "0.5"], env)
        check("config set TRANSPARENCY 0.5 exits 0", good_alpha.returncode == 0, good_alpha.stderr)

        proc = run([BASH, str(CORE), "config", "get", "TRANSPARENCY"], env)
        check("config get returns the stored value", proc.returncode == 0 and proc.stdout.strip() == "0.5",
              f"rc={proc.returncode} out={proc.stdout!r}")


def test_dispatch() -> None:
    with tempfile.TemporaryDirectory(prefix="angel-core-dispatch-") as tmp:
        stub_dir = Path(tmp) / "stubs"
        stub_dir.mkdir()
        for _, helper, _ in DISPATCH:
            make_stub(stub_dir, helper)
        env = {"PATH": f"{stub_dir}:{os.environ.get('PATH', '/usr/bin:/bin')}"}

        for command, helper, argument in DISPATCH:
            proc = run([BASH, str(CORE), command, argument], env)
            check(f"angel {command} dispatches to {helper}",
                  proc.returncode == 0 and proc.stdout.strip() == f"{helper}:{argument}",
                  f"rc={proc.returncode} out={proc.stdout.strip()!r} err={proc.stderr.strip()!r}")

        for alias, helper in ALIASES:
            proc = run([BASH, str(CORE), alias, "x"], env)
            check(f"alias {alias} dispatches to {helper}",
                  proc.returncode == 0 and proc.stdout.strip() == f"{helper}:x",
                  f"rc={proc.returncode} out={proc.stdout.strip()!r}")

        fake_update = stub_dir / "fake-update.py"
        fake_update.write_text(
            "import sys\n"
            "print('update:' + ' '.join(sys.argv[1:]))\n",
            encoding="utf-8",
        )
        for command in ("update", "upgrade"):
            proc = run([BASH, str(CORE), command, "check", "--foo"], {
                **env,
                "ANGELOS_UPDATE_TOOL": str(fake_update),
            })
            check(f"{command} reaches the update tool",
                  proc.returncode == 0 and proc.stdout.strip() == "update:check --foo",
                  f"rc={proc.returncode} out={proc.stdout.strip()!r} err={proc.stderr.strip()!r}")

        fake_backup = stub_dir / "fake-backup.py"
        fake_backup.write_text(
            "import sys\n"
            "print('backup:' + ' '.join(sys.argv[1:]))\n",
            encoding="utf-8",
        )
        for command in ("backup", "restore"):
            proc = run([BASH, str(CORE), command, "--foo", "bar"], {
                **env,
                "ANGELOS_BACKUP_TOOL": str(fake_backup),
            })
            check(f"{command} reaches the backup tool",
                  proc.returncode == 0 and proc.stdout.strip() == f"backup:{command} --foo bar",
                  f"rc={proc.returncode} out={proc.stdout.strip()!r} err={proc.stderr.strip()!r}")

        fake_user = stub_dir / "fake-user.py"
        fake_user.write_text(
            "import sys\n"
            "print('user:' + ' '.join(sys.argv[1:]))\n",
            encoding="utf-8",
        )
        for command in ("user", "users"):
            proc = run([BASH, str(CORE), command, "list", "--json"], {
                **env,
                "ANGELOS_USER_TOOL": str(fake_user),
            })
            check(f"{command} reaches the user tool",
                  proc.returncode == 0 and proc.stdout.strip() == "user:list --json",
                  f"rc={proc.returncode} out={proc.stdout.strip()!r} err={proc.stderr.strip()!r}")


def test_missing_tools() -> None:
    with tempfile.TemporaryDirectory(prefix="angel-core-missing-") as tmp:
        base = Path(tmp)
        empty = base / "empty"
        empty.mkdir()
        histfile = base / "history"
        histfile.write_text(": 1700000000:0;ls\n", encoding="utf-8")
        env = {"PATH": str(empty), "HISTFILE": str(histfile)}

        proc = run([BASH, str(CORE), "history"], env)
        check("history without fzf exits 127", proc.returncode == 127, str(proc.returncode))
        check("history without fzf reports the missing tool",
              "requires fzf" in proc.stderr, proc.stderr.strip())

        proc = run([BASH, str(CORE), "monitor"], env)
        check("monitor without btop/watch exits 127", proc.returncode == 127, str(proc.returncode))
        check("monitor without btop/watch reports the missing tools",
              "requires btop or watch" in proc.stderr, proc.stderr.strip())


def test_frontend() -> None:
    with tempfile.TemporaryDirectory(prefix="angel-frontend-") as tmp:
        base = Path(tmp)
        stub_dir = base / "stubs"
        stub_dir.mkdir()
        for helper in ("angel-shot", "angel-record", "angel-clip", "angel-vlc"):
            make_stub(stub_dir, helper)
        env = {"PATH": f"{stub_dir}:{os.environ.get('PATH', '/usr/bin:/bin')}"}

        proc = run([str(ANGEL), "version"], {"ANGELOS_CLI_CORE": str(base / "missing")})
        check("angel missing core exits 1", proc.returncode == 1, str(proc.returncode))
        check("angel missing core message", "missing CLI core" in proc.stderr, proc.stderr.strip())

        proc = run([str(ANGEL), "help"], {"ANGELOS_CLI_CORE": str(CORE)})
        check("angel help exits 0", proc.returncode == 0, proc.stderr.strip())
        check("angel help shows the glass vlc line",
              "  angel vlc [file|URL]      VLC with the AngelOS glass interface" in proc.stdout)

        fake_core = base / "fake-core"
        fake_core.write_text(
            "#!/usr/bin/env bash\n"
            "printf 'core:%s\\n' \"$*\"\n"
            "exit 7\n",
            encoding="utf-8",
        )
        fake_core.chmod(0o755)
        proc = run([str(ANGEL), "status", "--brief"], {"ANGELOS_CLI_CORE": str(fake_core)})
        check("angel forwards the core exit code", proc.returncode == 7, str(proc.returncode))
        check("angel forwards core arguments", proc.stdout.strip() == "core:status --brief", proc.stdout.strip())

        for command, helper in (
            ("shot", "angel-shot"),
            ("screenshot", "angel-shot"),
            ("record", "angel-record"),
            ("clip", "angel-clip"),
            ("vlc", "angel-vlc"),
        ):
            proc = run([str(ANGEL), command, "--flag"], {**env, "ANGELOS_CLI_CORE": str(base / "missing")})
            check(f"angel {command} dispatches to {helper}",
                  proc.returncode == 0 and proc.stdout.strip() == f"{helper}:--flag",
                  f"rc={proc.returncode} out={proc.stdout.strip()!r} err={proc.stderr.strip()!r}")

        lone = base / "alone"
        lone.mkdir()
        copied = lone / "angel"
        copied.write_text(ANGEL.read_text(encoding="utf-8"), encoding="utf-8")
        copied.chmod(0o755)
        tools_dir = lone / "bin"
        tools_dir.mkdir()
        for tool in ("bash", "dirname", "readlink"):
            found = None
            for folder in os.environ.get("PATH", "/usr/bin:/bin").split(os.pathsep):
                candidate = Path(folder) / tool
                if candidate.is_file():
                    found = candidate
                    break
            if found is not None:
                (tools_dir / tool).symlink_to(found)
        proc = run([str(copied), "shot"], {
            "PATH": str(tools_dir),
            "ANGELOS_CLI_CORE": str(fake_core),
        })
        check("angel reports a missing helper", proc.returncode == 127, str(proc.returncode))
        check("angel missing helper message", "required helper not found: angel-shot" in proc.stderr,
              proc.stderr.strip())


def test_installer_wrapper() -> None:
    with tempfile.TemporaryDirectory(prefix="angel-install-") as tmp:
        base = Path(tmp)
        proc = run([str(INSTALL), "--help"], {"ANGELOS_INSTALL_CORE": str(base / "missing")})
        check("angelos-install missing core exits 1", proc.returncode == 1, str(proc.returncode))
        check("angelos-install missing core message",
              "missing installer core" in proc.stderr, proc.stderr.strip())

        fake_core = base / "fake-install"
        fake_core.write_text(
            "#!/usr/bin/env bash\n"
            "printf 'install:%s\\n' \"$*\"\n"
            "exit 4\n",
            encoding="utf-8",
        )
        fake_core.chmod(0o755)
        proc = run([str(INSTALL), "--dry-run", "--disk", "/dev/sda"], {"ANGELOS_INSTALL_CORE": str(fake_core)})
        check("angelos-install forwards the core exit code", proc.returncode == 4, str(proc.returncode))
        check("angelos-install forwards arguments",
              proc.stdout.strip() == "install:--dry-run --disk /dev/sda", proc.stdout.strip())

    proc = run([str(INSTALL), "--help"])
    check("angelos-install repo layout falls back to the core",
          proc.returncode == 0 and "angelos-install" in proc.stdout,
          f"rc={proc.returncode} err={proc.stderr.strip()}")


def main() -> int:
    test_files()
    test_help()
    test_exit_codes()
    test_dispatch()
    test_missing_tools()
    test_frontend()
    test_installer_wrapper()
    print(f"\n{TOTAL} checks, {FAILURES} failures")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())
