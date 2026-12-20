#!/usr/bin/env python3
"""Offline tests for the AngelOS! file manager (angel-files + Yazi config)."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

try:
    import tomllib
except ImportError:  # pragma: no cover - Python < 3.11
    tomllib = None

ROOT = Path(__file__).resolve().parent.parent
# The AngelOS! suite lives in the angelos-suite package source tree.
SUITE = ROOT / "packages/angelos-suite/rootfs"
AIROOT = SUITE
SKEL_CONFIG = AIROOT / "etc/skel/.config"
YAZI_DIR = SKEL_CONFIG / "yazi"
HYPR_CONF = SKEL_CONFIG / "hypr/conf"
WRAPPER = AIROOT / "usr/local/bin/angel-files"
PROFILEDEF = ROOT / "profile/profiledef.sh"
INSTALLER = AIROOT / "usr/share/angelos/tools/angelos-install-core"
ANGEL_CORE = AIROOT / "usr/share/angelos/tools/angel-core"
ALIASES = AIROOT / "usr/share/angelos/shell/aliases.zsh"
PACKAGE_LISTS = (
    ROOT / "profile/packages.x86_64",
    AIROOT / "usr/share/angelos/install/packages",
)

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


def load_toml(path: Path) -> dict:
    if tomllib is None:
        raise RuntimeError("tomllib is not available (Python 3.11+ required)")
    return tomllib.loads(path.read_text(encoding="utf-8"))


def key_tuple(on) -> tuple[str, ...]:
    return tuple(on) if isinstance(on, list) else (on,)


def run_texts(value, key: str = ""):
    """Yield (key, text) for every string in a nested TOML value."""
    if isinstance(value, dict):
        for name, item in value.items():
            yield from run_texts(item, name)
    elif isinstance(value, list):
        for item in value:
            yield from run_texts(item, key)
    elif isinstance(value, str):
        yield key, value


HEX_COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")
MONO_NAMED = {"reset", "black", "white", "gray", "darkgray"}


def is_monochrome_color(value: str) -> bool:
    if value in MONO_NAMED:
        return True
    if not HEX_COLOR.match(value):
        return False
    r, g, b = int(value[1:3], 16), int(value[3:5], 16), int(value[5:7], 16)
    return r == g == b


def test_config_files() -> None:
    for name in ("yazi.toml", "keymap.toml", "theme.toml"):
        path = YAZI_DIR / name
        check(f"config exists: {name}", path.is_file(), str(path))

    check("wrapper exists", WRAPPER.is_file(), str(WRAPPER))
    check("wrapper is executable", os.access(WRAPPER, os.X_OK), "mode is not 0755")
    if WRAPPER.is_file():
        first = WRAPPER.read_text(encoding="utf-8").splitlines()[0]
        check("wrapper uses bash", first == "#!/usr/bin/env bash", first)
        proc = subprocess.run(["bash", "-n", str(WRAPPER)], capture_output=True, text=True)
        check("wrapper passes bash -n", proc.returncode == 0, proc.stderr.strip())


def test_yazi_toml() -> None:
    data = load_toml(YAZI_DIR / "yazi.toml")
    mgr = data.get("mgr", {})
    ratio = mgr.get("ratio", [])
    check("yazi.toml: mgr.ratio has three numbers",
          isinstance(ratio, list) and len(ratio) == 3 and all(isinstance(x, int) for x in ratio)
          and sum(1 for x in ratio if x > 0) >= 2, str(ratio))
    check("yazi.toml: directories first", mgr.get("sort_dir_first") is True)
    check("yazi.toml: symlink targets shown", mgr.get("show_symlink") is True)
    check("yazi.toml: hidden files toggleable", isinstance(mgr.get("show_hidden"), bool))
    check("yazi.toml: linemode set", isinstance(mgr.get("linemode"), str) and bool(mgr.get("linemode")))

    preview = data.get("preview", {})
    check("yazi.toml: preview max_width", isinstance(preview.get("max_width"), int) and preview["max_width"] > 0)
    check("yazi.toml: preview max_height", isinstance(preview.get("max_height"), int) and preview["max_height"] > 0)
    check("yazi.toml: preview image_filter",
          preview.get("image_filter") in ("nearest", "triangle", "catmull-rom", "lanczos3"),
          str(preview.get("image_filter")))
    check("yazi.toml: preview image_quality in 50..90",
          isinstance(preview.get("image_quality"), int) and 50 <= preview["image_quality"] <= 90,
          str(preview.get("image_quality")))

    opener = data.get("opener", {})
    edit = opener.get("edit", [{}])[0]
    check("yazi.toml: edit opener uses $EDITOR and blocks",
          "EDITOR" in edit.get("run", "") and edit.get("block") is True, str(edit))
    open_entry = opener.get("open", [{}])[0]
    check("yazi.toml: open opener uses xdg-open",
          "xdg-open" in open_entry.get("run", ""), str(open_entry))
    play = opener.get("play", [{}])[0]
    check("yazi.toml: play opener uses vlc", "vlc" in play.get("run", ""), str(play))


def test_keymap_toml() -> None:
    data = load_toml(YAZI_DIR / "keymap.toml")
    entries = data.get("mgr", {}).get("prepend_keymap", [])
    check("keymap.toml: mgr.prepend_keymap is a list", isinstance(entries, list) and len(entries) >= 12,
          f"{len(entries)} entries")

    by_key: dict[tuple[str, ...], dict] = {}
    counts: Counter = Counter()
    for entry in entries:
        on = entry.get("on")
        run = entry.get("run", "")
        if isinstance(run, list):
            run = " ".join(str(x) for x in run)
        key = key_tuple(on)
        counts[key] += 1
        by_key[key] = {**entry, "run": run}

    dupes = [k for k, n in counts.items() if n > 1]
    check("keymap.toml: no duplicate key chords", not dupes, str(dupes))

    def run_of(*keys: str) -> str:
        return str(by_key.get(tuple(keys), {}).get("run", ""))

    check("keymap: Enter opens", run_of("<Enter>") == "open", run_of("<Enter>"))
    check("keymap: e opens in editor",
          "shell" in run_of("e") and "EDITOR" in run_of("e") and "--block" in run_of("e"), run_of("e"))
    check("keymap: o opens with xdg-open",
          "shell" in run_of("o") and "xdg-open" in run_of("o"), run_of("o"))
    check("keymap: g g goes to top", run_of("g", "g") == "arrow top", run_of("g", "g"))
    check("keymap: G goes to bottom", run_of("G") == "arrow bot", run_of("G"))
    check("keymap: / finds", run_of("/").startswith("find"), run_of("/"))
    check("keymap: y yanks", run_of("y") == "yank", run_of("y"))
    check("keymap: p pastes", run_of("p") == "paste", run_of("p"))
    check("keymap: d removes", run_of("d").startswith("remove"), run_of("d"))
    check("keymap: a creates", run_of("a") == "create", run_of("a"))
    check("keymap: r renames", run_of("r").startswith("rename"), run_of("r"))
    check("keymap: q quits", run_of("q") == "quit", run_of("q"))
    check("keymap: Tab shows file info", run_of("<Tab>") == "spot", run_of("<Tab>"))
    check("keymap: g h goes home", run_of("g", "h") == "cd ~", run_of("g", "h"))
    check("keymap: g d goes to Downloads", run_of("g", "d") == "cd ~/Downloads", run_of("g", "d"))
    check("keymap: g c goes to config", run_of("g", "c") == "cd ~/.config", run_of("g", "c"))


def test_theme_toml() -> None:
    data = load_toml(YAZI_DIR / "theme.toml")
    bad = [(key, text) for key, text in run_texts(data)
           if key in ("fg", "bg", "border", "cand", "rest", "desc") and not is_monochrome_color(text)]
    # border/cand/rest/desc hold Style tables, not plain strings; only check colors.
    bad = [(key, text) for key, text in bad if key in ("fg", "bg")]
    check("theme.toml: monochrome colors only (no hue)", not bad, str(bad[:5]))

    check("theme.toml: no flavor overrides", data.get("flavor", {}).get("dark", "") == "")
    app_overall = data.get("app", {}).get("overall", {})
    check("theme.toml: app overall keeps terminal background", "bg" not in app_overall, str(app_overall))
    tabs = data.get("tabs", {})
    check("theme.toml: inactive tab background stays transparent", tabs.get("inactive", {}).get("bg") == "reset",
          str(tabs.get("inactive")))
    check("theme.toml: status bar has no opaque background",
          "bg" not in data.get("status", {}).get("overall", {}), str(data.get("status", {}).get("overall")))

    border = data.get("mgr", {}).get("border_symbol", "")
    check("theme.toml: pane border symbol set", border in ("│", "┃", "|"), repr(border))
    padding = data.get("indicator", {}).get("padding", {})
    check("theme.toml: rounded indicator corners",
          bool(padding.get("open")) and bool(padding.get("close")), str(padding))
    seps = tabs.get("sep_inner", {})
    check("theme.toml: rounded tab separators",
          bool(seps.get("open")) and bool(seps.get("close")), str(seps))
    rules = data.get("filetype", {}).get("rules", [])
    check("theme.toml: filetype rules present", isinstance(rules, list) and len(rules) > 0)


def test_package_lists() -> None:
    for path in PACKAGE_LISTS:
        rel = path.relative_to(ROOT).as_posix()
        if not path.is_file():
            check(f"package list exists: {rel}", False, str(path))
            continue
        lines = path.read_text(encoding="utf-8").splitlines()
        names = [line.strip() for line in lines if line.strip() and not line.lstrip().startswith("#")]
        check(f"{rel}: contains yazi", names.count("yazi") == 1, str(names.count("yazi")))
        index = next((i for i, line in enumerate(lines) if line.strip() == "yazi"), None)
        comment = ""
        if index is not None:
            j = index - 1
            while j >= 0 and lines[j].lstrip().startswith("#"):
                comment = lines[j].lower() + "\n" + comment
                j -= 1
        check(f"{rel}: yazi is marked optional", "optional" in comment, comment.strip())
        for helper in ("ffmpeg", "poppler", "7zip"):
            check(f"{rel}: preview helper {helper}", helper in names)


def parse_keybinds(text: str) -> list[tuple[str, str]]:
    binds: list[tuple[str, str]] = []
    for line in text.splitlines():
        if "hl.bind(" not in line:
            continue
        match = re.search(r'hl\.bind\(\s*(?:mod\s*\.\.\s*)?"([^"]+)"', line)
        if not match:
            continue
        combo = match.group(1)
        if combo.strip() == "+":
            continue  # generated in the workspace loop
        if "mod .." in line[:match.start(1)]:
            combo = "SUPER " + combo
        combo = re.sub(r"\s+", " ", combo).strip()
        binds.append((combo, line.strip()))
    return binds


def test_hyprland() -> None:
    keybinds = (HYPR_CONF / "keybinds.lua").read_text(encoding="utf-8")
    binds = parse_keybinds(keybinds)
    check("hyprland: keybindings parsed", len(binds) > 20, f"{len(binds)} binds")

    combos = [combo for combo, _ in binds]
    dupes = [combo for combo, count in Counter(combos).items() if count > 1]
    check("hyprland: no duplicate key bindings", not dupes, str(dupes))

    # The workspace loop binds SUPER+1..0 and SUPER+SHIFT+1..0; no literal bind may use them.
    loop_conflicts = [c for c in combos if re.fullmatch(r"SUPER (?:SHIFT )?[0-9]", c)]
    check("hyprland: workspace loop keys are not bound twice", not loop_conflicts, str(loop_conflicts))

    e_binds = [line for combo, line in binds if combo == "SUPER + E"]
    check("hyprland: SUPER+E is bound exactly once", len(e_binds) == 1, str(len(e_binds)))
    check("hyprland: SUPER+E starts angel-files", bool(e_binds) and "angel-files" in e_binds[0],
          e_binds[0] if e_binds else "missing")
    check("hyprland: no direct 'kitty -e yazi' bind left", "-e yazi" not in keybinds)

    rules = (HYPR_CONF / "rules.lua").read_text(encoding="utf-8")
    blocks = re.findall(r"hl\.window_rule\(\{(.*?)\n\}\)", rules, re.S)
    matching = []
    for block in blocks:
        cls = re.search(r'class\s*=\s*"([^"]+)"', block)
        if cls and re.search(r"angel-files", cls.group(1)):
            matching.append((cls.group(1), block))
    check("hyprland: window rule for class angel-files", len(matching) == 1, str(len(matching)))
    if matching:
        pattern, block = matching[0]
        check("hyprland: rule class matches only angel-files",
              re.fullmatch(pattern, "angel-files") is not None
              and re.fullmatch(pattern, "kitty") is None, pattern)
        check("hyprland: angel-files rule enables blur",
              re.search(r"\bblur\s*=\s*true\b", block) is not None, block.strip())
        glass_lua = (HYPR_CONF / "glass.lua").read_text(encoding="utf-8")
        check("hyprland: angel-files rule uses the scale window radius",
              re.search(r"\brounding\s*=\s*glass\.window_radius\b", block) is not None
              and re.search(r"window_radius\s*=\s*12\b", glass_lua) is not None, block.strip())
        check("hyprland: angel-files rule sets float or tile",
              re.search(r"\bfloat\s*=\s*(?:true|false)\b", block) is not None, block.strip())


def test_installation() -> None:
    # The suite is a package: file modes come from the PKGBUILD, not from
    # profile/profiledef.sh, and the installer installs the package instead of
    # copying suite files.
    profiledef = PROFILEDEF.read_text(encoding="utf-8")
    check("profiledef: no loose suite file_permissions entry",
          '"/usr/local/bin/angel-files"' not in profiledef)
    check("package: rootfs carries executable angel-files",
          os.access(WRAPPER, os.X_OK))
    pkgbuild = (ROOT / "packages/angelos-suite/PKGBUILD").read_text(encoding="utf-8")
    check("PKGBUILD: marks /usr/local/bin executable",
          '"$pkgdir/usr/local/bin/"*' in pkgbuild)

    installer = INSTALLER.read_text(encoding="utf-8")
    steps = (INSTALLER.parent / "angelos-install-steps.sh").read_text(encoding="utf-8")
    match = re.search(r"copy_live_assets\(\) \{(.*?)\n\}", installer, re.S)
    body = match.group(1) if match else ""
    check("installer: installs the angelos-suite package",
          'readonly SUITE_PACKAGE="angelos-suite"' in installer
          and 'packages+=("$SUITE_PACKAGE")' in steps)
    check("installer: does not copy suite files loose",
          "/usr/local/bin/angel-files" not in body and "/etc/skel" not in body)
    check("package: carries Yazi config for /etc/skel",
          (AIROOT / "etc/skel/.config/yazi/yazi.toml").is_file())

    core = ANGEL_CORE.read_text(encoding="utf-8")
    check("angel-core: 'angel files' uses angel-files",
          re.search(r"files\s*\|\s*yazi\)\s*shift;\s*exec angel-files \"\$@\"", core) is not None)
    aliases = ALIASES.read_text(encoding="utf-8")
    check("aliases: files and y use angel-files",
          "alias files='angel-files'" in aliases and "alias y='angel-files'" in aliases)


FAKE_KITTY = """#!/usr/bin/env bash
printf '%s\\n' "$@" > "$FAKE_KITTY_LOG"
while [ "$#" -gt 0 ]; do
  if [ "$1" = "-e" ]; then shift; break; fi
  shift
done
exec "$@"
"""

FAKE_YAZI = """#!/usr/bin/env bash
printf 'yazi-args:%s\\n' "$*"
printf 'yazi-cwd:%s\\n' "$PWD"
printf 'yazi-term:%s %s %s\\n' "$TERM" "$COLORTERM" "$TERM_PROGRAM"
"""


def test_wrapper() -> None:
    if not WRAPPER.is_file():
        check("wrapper behaviour", False, "wrapper missing")
        return
    with tempfile.TemporaryDirectory(prefix="angel-files-test-") as tmp:
        base = Path(tmp)
        home = base / "home"
        downloads = home / "Downloads"
        spaced = home / "My Files"
        for path in (downloads, spaced):
            path.mkdir(parents=True)
        (home / "marker-file.txt").write_text("hello\n", encoding="utf-8")

        fake_kitty = base / "kitty"
        fake_yazi = base / "yazi"
        fake_kitty.write_text(FAKE_KITTY, encoding="utf-8")
        fake_yazi.write_text(FAKE_YAZI, encoding="utf-8")
        fake_kitty.chmod(0o755)
        fake_yazi.chmod(0o755)
        kitty_log = base / "kitty.log"

        def run(*args: str, kitty=fake_kitty, yazi=fake_yazi, extra: dict | None = None):
            if kitty_log.exists():
                kitty_log.unlink()
            env = {
                "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
                "HOME": str(home),
                "ANGEL_FILES_KITTY": str(kitty),
                "ANGEL_FILES_YAZI": str(yazi),
                "FAKE_KITTY_LOG": str(kitty_log),
            }
            if extra:
                env.update(extra)
            return subprocess.run([str(WRAPPER), *args], capture_output=True, text=True,
                                  env=env, timeout=15)

        def kitty_args() -> list[str]:
            if not kitty_log.exists():
                return []
            return kitty_log.read_text(encoding="utf-8").splitlines()

        # Default: start in $HOME with the glass window class.
        proc = run()
        args = kitty_args()
        check("wrapper: default start exits 0", proc.returncode == 0, proc.stderr.strip())
        check("wrapper: kitty gets --class angel-files",
              "--class" in args and args[args.index("--class") + 1] == "angel-files", str(args))
        check("wrapper: kitty gets the window title",
              "--title" in args and args[args.index("--title") + 1] == "AngelOS! Files", str(args))
        check("wrapper: kitty starts yazi with the target directory",
              "-e" in args and args[args.index("-e") + 1] == str(fake_yazi)
              and args[-1] == str(home.resolve()), str(args))
        check("wrapper: yazi starts in $HOME",
              f"yazi-args:{home.resolve()}" in proc.stdout, proc.stdout.strip())
        check("wrapper: yazi cwd is $HOME", f"yazi-cwd:{home.resolve()}" in proc.stdout,
              proc.stdout.strip())
        check("wrapper: terminal features set",
              "yazi-term:xterm-kitty truecolor kitty" in proc.stdout, proc.stdout.strip())

        # Optional start path with tilde expansion.
        proc = run("~/Downloads")
        check("wrapper: ~/Downloads starts yazi there",
              proc.returncode == 0 and f"yazi-args:{downloads.resolve()}" in proc.stdout,
              f"rc={proc.returncode} out={proc.stdout!r} err={proc.stderr!r}")

        # A path with a space stays one argument.
        proc = run(str(spaced))
        check("wrapper: path with space stays one argument",
              proc.returncode == 0 and f"yazi-args:{spaced.resolve()}" in proc.stdout,
              proc.stdout.strip())

        # Relative path is resolved to an absolute path.
        proc = subprocess.run([str(WRAPPER), "."], capture_output=True, text=True, timeout=15, env={
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "HOME": str(home),
            "ANGEL_FILES_KITTY": str(fake_kitty),
            "ANGEL_FILES_YAZI": str(fake_yazi),
            "FAKE_KITTY_LOG": str(kitty_log),
        }, cwd=str(downloads))
        check("wrapper: relative path resolves to absolute",
              proc.returncode == 0 and f"yazi-args:{downloads.resolve()}" in proc.stdout,
              f"rc={proc.returncode} out={proc.stdout!r} err={proc.stderr!r}")

        # Missing directory: clear error, no kitty window.
        proc = run(str(base / "no-such-dir"))
        check("wrapper: missing directory exits 2", proc.returncode == 2, str(proc.returncode))
        check("wrapper: missing directory message", "not a directory" in proc.stderr, proc.stderr.strip())
        check("wrapper: missing directory launches nothing", not kitty_args(), str(kitty_args()))

        # Help and argument validation.
        proc = run("--help")
        check("wrapper: --help exits 0", proc.returncode == 0, proc.stderr.strip())
        check("wrapper: --help shows usage", "Usage: angel-files" in proc.stdout, proc.stdout.strip())
        check("wrapper: --help launches nothing", not kitty_args(), str(kitty_args()))
        proc = run("a", "b")
        check("wrapper: too many arguments rejected",
              proc.returncode == 2 and "too many arguments" in proc.stderr,
              f"rc={proc.returncode} err={proc.stderr.strip()}")

        # Fallback when yazi is missing: kitty window with bash + ls and a clear message.
        missing_yazi = base / "missing-yazi"
        proc = run(yazi=missing_yazi)
        args = kitty_args()
        check("wrapper: fallback exits 0", proc.returncode == 0, proc.stderr.strip())
        check("wrapper: fallback opens kitty with class angel-files",
              "--class" in args and args[args.index("--class") + 1] == "angel-files", str(args))
        check("wrapper: fallback runs bash", "-e" in args and args[args.index("-e") + 1] == "bash",
              str(args))
        check("wrapper: fallback prints a clear message",
              "yazi is not installed" in proc.stderr and "pacman -S yazi" in proc.stderr,
              proc.stderr.strip())
        check("wrapper: fallback lists the directory",
              "marker-file.txt" in proc.stdout and "Downloads" in proc.stdout, proc.stdout.strip())

        # Fallback when both yazi and kitty are missing: runs in the current terminal.
        proc = run(kitty=base / "missing-kitty", yazi=missing_yazi)
        check("wrapper: fallback without kitty exits 0", proc.returncode == 0, proc.stderr.strip())
        check("wrapper: fallback without kitty prints message",
              "yazi is not installed" in proc.stderr, proc.stderr.strip())
        check("wrapper: fallback without kitty lists directory",
              "marker-file.txt" in proc.stdout, proc.stdout.strip())

        # Yazi without kitty: start yazi in the current terminal.
        proc = run(kitty=base / "missing-kitty")
        check("wrapper: yazi without kitty starts yazi directly",
              proc.returncode == 0 and "kitty is not installed" in proc.stderr
              and f"yazi-args:{home.resolve()}" in proc.stdout,
              f"rc={proc.returncode} out={proc.stdout!r} err={proc.stderr!r}")


def main() -> int:
    if not YAZI_DIR.is_dir():
        check("config directory exists", False, str(YAZI_DIR))
        print(f"\n{total} checks, {failures} failures")
        return 1
    test_config_files()
    test_yazi_toml()
    test_keymap_toml()
    test_theme_toml()
    test_package_lists()
    test_hyprland()
    test_installation()
    test_wrapper()
    print(f"\n{total} checks, {failures} failures")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
