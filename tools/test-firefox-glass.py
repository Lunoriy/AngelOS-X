#!/usr/bin/env python3
"""Offline checks for the AngelOS Glass Firefox profile (no Firefox, no Arch).

Covers the shipped CSS/user.js/policies, the Hyprland rules, and the
`angel-firefox-theme` / `angel firefox glass` command with fake home folders.
Exit status is 1 when a check fails.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
AIROOT = ROOT / "packages" / "angelos-suite" / "rootfs"
THEME = AIROOT / "usr" / "share" / "angelos" / "firefox" / "theme"
CSS = THEME / "chrome" / "userChrome.css"
USER_JS = THEME / "user.js"
SCRIPT = AIROOT / "usr" / "local" / "bin" / "angel-firefox-theme"
CORE = AIROOT / "usr" / "share" / "angelos" / "tools" / "angel-core"
RULES = AIROOT / "etc" / "skel" / ".config" / "hypr" / "conf" / "rules.lua"
POLICIES = [
    THEME / "policies.json",
    AIROOT / "usr" / "lib" / "firefox" / "distribution" / "policies.json",
]
EXPECTED_OPACITY = "1.0 override 1.0 override 1.0 override"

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


def strip_css_comments(text: str) -> str:
    return re.sub(r"/\*.*?\*/", "", text, flags=re.S)


def lua_rule_block(text: str, name: str) -> str:
    start = text.find(f'name  = "{name}"')
    if start < 0:
        start = text.find(f'name = "{name}"')
    if start < 0:
        return ""
    open_at = text.rfind("hl.window_rule({", 0, start)
    depth = 0
    for index in range(open_at, len(text)):
        if text[index] == "{":
            depth += 1
        elif text[index] == "}":
            depth -= 1
            if depth == 0:
                return text[open_at:index + 1]
    return ""


def run_theme(home: Path, *args: str, env_extra: dict[str, str] | None = None,
              script: Path | None = None) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env.update({
        "HOME": str(home),
        "ANGEL_FIREFOX_THEME_SRC": str(THEME),
        "ANGEL_FIREFOX_INSTALL_DIR": "/usr/lib/firefox",
        "XDG_CONFIG_HOME": str(home / ".config"),
        "PATH": f"{SCRIPT.parent}:{env.get('PATH', '/usr/bin:/bin')}",
    })
    if env_extra:
        env.update(env_extra)
    return subprocess.run(
        ["bash", str(script or SCRIPT), *args],
        env=env, capture_output=True, text=True, timeout=30,
    )


def test_static() -> None:
    check("chrome/userChrome.css exists", CSS.is_file())
    mono = CSS.parent / "userChrome-mono.css"
    check("no duplicate chrome/userChrome-mono.css", not mono.exists())
    check("chrome/userContent.css is not shipped", not (CSS.parent / "userContent.css").exists())
    check("user.js exists", USER_JS.is_file())
    check("theme command exists", SCRIPT.is_file())

    core = CORE.read_text(encoding="utf-8")
    check("angel-core has no second Firefox theme writer",
          "write_firefox_theme" not in core and "userChrome-mono" not in core)
    check("angel-core routes `angel firefox glass`",
          "firefox-theme | firefox)" in core)
    packages = (ROOT / "profile" / "packages.x86_64").read_text(encoding="utf-8")
    check("packages.x86_64 installs stock firefox",
          re.search(r"^firefox$", packages, re.M) is not None)
    installer_core = (CORE.parent / "angelos-install-core").read_text(encoding="utf-8")
    installer_steps = (CORE.parent / "angelos-install-steps.sh").read_text(encoding="utf-8")
    check("installer installs the angelos-suite package",
          'readonly SUITE_PACKAGE="angelos-suite"' in installer_core
          and 'packages+=("$SUITE_PACKAGE")' in installer_steps)
    check("package ships angel-firefox-theme and the Firefox policy",
          SCRIPT.is_file() and all(path.is_file() for path in POLICIES))
    check("installer enables the glass profile for the new user",
          "angel-firefox-theme on --user" in installer_steps)

    css = CSS.read_text(encoding="utf-8")
    clean = strip_css_comments(css)
    check("CSS braces are balanced", clean.count("{") == clean.count("}") and clean.count("{") > 0)
    check("CSS declares the XHTML namespace", '@namespace html url("http://www.w3.org/1999/xhtml");' in css)
    for needle in [
        "html|body", "#navigator-toolbox", "#TabsToolbar", "#nav-bar",
        "#tabbrowser-tabs", "#tabbrowser-tabpanels", ".tabbrowser-tab",
        "#urlbar-background", "#sidebar-box", "sidebar-main",
        "inFullscreen", "inDOMFullscreen", "appearance: none",
    ]:
        check(f"CSS has selector/rule {needle}", needle in css)

    colors = re.findall(r"#([0-9a-fA-F]{6})\b", clean)
    check("CSS uses neutral hex colors only",
          bool(colors) and all(c[0:2].lower() == c[2:4].lower() == c[4:6].lower() for c in colors),
          f"non-neutral hex colors: {colors}")
    rgba = re.findall(r"rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)", clean)
    check("CSS uses neutral rgb/rgba colors only",
          all(r == g == b for r, g, b in rgba), f"non-neutral rgb: {rgba}")

    check("CSS has an opaque page backstop",
          "--angelos-content: #0c0c0c" in clean and
          re.search(r"#tabbrowser-tabpanels[^{]*\{[^}]*background-color:\s*var\(--angelos-content\)", clean, re.S) is not None)
    content_block = css.split("/* Web content backstop", 1)[-1].split("/* Fullscreen", 1)[0]
    check("CSS keeps #browser clear (sidebar can show wallpaper)",
          "#tabbrowser-tabpanels" in content_block and
          not re.search(r"(?m)^\s*#browser\s*[,{]", content_block), content_block[:300])
    check("CSS keeps fullscreen video black/opaque",
          "#000000" in clean and "inDOMFullscreen" in clean)
    check("CSS does not import userContent.css", "userContent" not in clean)


def test_user_js() -> None:
    text = USER_JS.read_text(encoding="utf-8")
    check("user.js is marked as managed", "AngelOS Glass" in text.splitlines()[0])
    for pref, value in [
        ("toolkit.legacyUserProfileCustomizations.stylesheets", "true"),
        ("browser.tabs.allow_transparent_browser", "true"),
        ("widget.transparent-windows", "true"),
        ("browser.tabs.inTitlebar", "0"),
    ]:
        pattern = rf'user_pref\("{re.escape(pref)}",\s*{re.escape(value)}\);'
        check(f"user.js sets {pref}={value}", re.search(pattern, text) is not None)
    check("user.js does not force a website color scheme",
          "content-override" not in text and "content-theme" not in text and "ui.systemUsesDarkTheme" not in text)


def test_policies() -> None:
    for path in POLICIES:
        check(f"{path.relative_to(ROOT)} exists", path.is_file())
        if not path.is_file():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            check(f"{path.relative_to(ROOT)} parses as JSON", False, str(exc))
            continue
        check(f"{path.relative_to(ROOT)} parses as JSON", True)
        policies = data.get("policies", {})
        prefs = policies.get("Preferences", {})
        styles = prefs.get("toolkit.legacyUserProfileCustomizations.stylesheets", {})
        check(f"{path.name}: enables legacy stylesheets as default",
              styles.get("Value") is True and styles.get("Status") == "default", str(styles))
        check(f"{path.name}: keeps titlebar tabs", prefs.get("browser.tabs.inTitlebar", {}).get("Value") == 0)
        check(f"{path.name}: does not force transparency globally",
              "browser.tabs.allow_transparent_browser" not in prefs)
        messaging = policies.get("UserMessaging", {})
        check(f"{path.name}: quiet onboarding and Mozilla promos",
              messaging.get("SkipOnboarding") is True and messaging.get("MoreFromMozilla") is False and
              messaging.get("WhatsNew") is False, str(messaging))
    check("both policies.json copies are identical",
          POLICIES[0].read_bytes() == POLICIES[1].read_bytes())


def test_hyprland() -> None:
    rules = RULES.read_text(encoding="utf-8")
    glass = lua_rule_block(rules, "angelos-firefox-glass")
    fullscreen = lua_rule_block(rules, "angelos-firefox-fullscreen")
    check("Hyprland rule angelos-firefox-glass exists once",
          rules.count('"angelos-firefox-glass"') == 1 and bool(glass))
    check("Hyprland rule angelos-firefox-fullscreen exists once",
          rules.count('"angelos-firefox-fullscreen"') == 1 and bool(fullscreen))
    check("Firefox glass rule matches Firefox classes",
          all(cls in glass for cls in ["firefox", "firefox-esr", "firefox-developer-edition", "org\\\\.mozilla\\\\.firefox"]), glass)
    glass_lua = (RULES.parent / "glass.lua").read_text(encoding="utf-8")
    check("Firefox glass rule enables blur and the scale window radius",
          re.search(r"\bblur\s*=\s*true", glass) is not None and
          re.search(r"\brounding\s*=\s*glass\.window_radius\b", glass) is not None and
          re.search(r"window_radius\s*=\s*12\b", glass_lua) is not None, glass)
    check("Firefox glass rule has three fully opaque opacity slots",
          re.search(rf'opacity\s*=\s*"{re.escape(EXPECTED_OPACITY)}"', glass) is not None, glass)
    check("Firefox fullscreen rule matches fullscreen",
          re.search(r"\bfullscreen\s*=\s*true\b", fullscreen) is not None, fullscreen)
    check("Firefox fullscreen rule disables blur and rounding",
          re.search(r"\bblur\s*=\s*false\b", fullscreen) is not None and
          re.search(r"\brounding\s*=\s*0\b", fullscreen) is not None, fullscreen)
    check("Firefox fullscreen rule is fully opaque",
          re.search(rf'opacity\s*=\s*"{re.escape(EXPECTED_OPACITY)}"', fullscreen) is not None, fullscreen)
    for other in ["angelos-terminals", "angelos-dashboard", "angelos-vlc-glass", "angelos-bar-glass"]:
        check(f"existing Hyprland rule {other} is kept", f'"{other}"' in rules)
    check("Firefox glass rule does not make the whole window translucent",
          not re.search(r"\bopacity\s*=\s*\"0\.\d", glass), glass)


def install_blocks(ini: str) -> list[str]:
    return [b for b in re.split(r"(?m)^(?=\[)", ini) if b.startswith("[Install")]


def profile_blocks(ini: str) -> list[str]:
    return [b for b in re.split(r"(?m)^(?=\[)", ini) if b.startswith("[Profile")]


def test_command_lifecycle() -> None:
    with tempfile.TemporaryDirectory(prefix="angel-firefox-test-") as tmp:
        home = Path(tmp) / "home"
        home.mkdir()
        ff = home / ".config" / "mozilla" / "firefox"
        profile = ff / "angelos-glass"

        result = run_theme(home, "status")
        check("status on fresh home exits 0", result.returncode == 0, result.stderr)
        check("status on fresh home reports off", "off" in result.stdout, result.stdout)
        check("status names the new XDG profile path",
              str(profile) in result.stdout, result.stdout)

        result = run_theme(home, "on")
        check("on exits 0", result.returncode == 0, result.stderr)
        check("on reports active profile", "on" in result.stdout and str(profile) in result.stdout, result.stdout)
        check("fresh on uses the XDG config path", ff.is_dir(), str(ff))
        check("fresh on does not create the legacy path", not (home / ".mozilla" / "firefox").exists())
        check("on writes user.js from source", (profile / "user.js").read_bytes() == USER_JS.read_bytes())
        check("on writes userChrome.css from source",
              (profile / "chrome" / "userChrome.css").read_bytes() == CSS.read_bytes())
        ini = (ff / "profiles.ini").read_text(encoding="utf-8")
        check("on registers profile as default",
              "Path=angelos-glass" in ini and "Default=1" in ini and "StartWithLastProfile=1" in ini, ini)
        installs = install_blocks(ini)
        check("on writes exactly one Install section", len(installs) == 1, ini)
        install = installs[0] if installs else ""
        check("Install section is named from the Firefox install path",
              install.startswith("[Install4F96D1932A9F858E]"), install)
        check("Install section defaults to the glass profile",
              "Default=angelos-glass" in install, install)
        check("Install section is locked", "Locked=1" in install, install)

        result = run_theme(home, "status")
        check("status after on exits 0", result.returncode == 0)
        check("status after on reports on", "on" in result.stdout and "off" not in result.stdout, result.stdout)

        result = run_theme(home, "on")
        check("second on is idempotent", result.returncode == 0, result.stderr)
        ini = (ff / "profiles.ini").read_text(encoding="utf-8")
        check("second on does not duplicate the profile block",
              ini.count("Path=angelos-glass") == 1 and ini.count("Default=1") == 1, ini)
        check("second on does not duplicate the Install section",
              len(install_blocks(ini)) == 1 and ini.count("Default=angelos-glass") == 1, ini)
        check("second on keeps the Install lock",
              "Locked=1" in install_blocks(ini)[0], ini)

        result = run_theme(home, "glass", "status")
        check("glass status subcommand works", result.returncode == 0 and "on" in result.stdout, result.stdout)

        if CORE.is_file():
            env = os.environ.copy()
            env.update({
                "HOME": str(home),
                "ANGEL_FIREFOX_THEME_SRC": str(THEME),
                "ANGEL_FIREFOX_INSTALL_DIR": "/usr/lib/firefox",
                "ANGELOS_ETC": str(Path(tmp) / "no-etc"),
                "XDG_CONFIG_HOME": str(home / ".config"),
                "PATH": f"{SCRIPT.parent}:{env.get('PATH', '/usr/bin:/bin')}",
            })
            routed = subprocess.run(
                ["bash", str(CORE), "firefox", "glass", "status"],
                env=env, capture_output=True, text=True, timeout=30,
            )
            check("`angel firefox glass status` routes through angel-core",
                  routed.returncode == 0 and "on" in routed.stdout, routed.stderr or routed.stdout)

        result = run_theme(home, "off")
        check("off exits 0", result.returncode == 0, result.stderr)
        check("off reports off", "off" in result.stdout, result.stdout)
        check("off removes managed CSS", not (profile / "chrome" / "userChrome.css").exists())
        check("off removes managed user.js", not (profile / "user.js").exists())
        check("off removes profiles.ini created by on", not (ff / "profiles.ini").exists())
        check("off removes its state file", not (ff / ".angelos-glass.state").exists())
        result = run_theme(home, "status")
        check("status after off reports off", result.returncode == 0 and "off" in result.stdout, result.stdout)
        result = run_theme(home, "off")
        check("off is idempotent", result.returncode == 0, result.stderr)


def test_xdg_and_legacy_paths() -> None:
    with tempfile.TemporaryDirectory(prefix="angel-firefox-paths-") as tmp:
        home = Path(tmp) / "home"
        home.mkdir()
        legacy = home / ".mozilla" / "firefox"
        xdg = home / ".config" / "mozilla" / "firefox"
        legacy.mkdir(parents=True)
        (legacy / "profiles.ini").write_text(
            "[General]\nStartWithLastProfile=1\nVersion=2\n\n"
            "[Profile0]\nName=default-release\nIsRelative=1\nPath=old.default-release\nDefault=1\n",
            encoding="utf-8",
        )
        old = legacy / "old.default-release"
        old.mkdir()
        (old / "prefs.js").write_text("// legacy keep\n", encoding="utf-8")

        result = run_theme(home, "on")
        check("legacy on exits 0", result.returncode == 0, result.stderr)
        check("legacy on keeps the legacy profile path",
              (legacy / "angelos-glass" / "user.js").is_file(), result.stdout)
        check("legacy on does not write into the XDG path", not xdg.exists(), str(xdg))
        ini = (legacy / "profiles.ini").read_text(encoding="utf-8")
        installs = install_blocks(ini)
        check("legacy on writes the Install section",
              len(installs) == 1 and "Default=angelos-glass" in installs[0] and "Locked=1" in installs[0], ini)
        result = run_theme(home, "status")
        check("legacy status reports on", result.returncode == 0 and "on" in result.stdout and "off" not in result.stdout, result.stdout)

        result = run_theme(home, "off")
        check("legacy off exits 0", result.returncode == 0, result.stderr)
        ini = (legacy / "profiles.ini").read_text(encoding="utf-8")
        check("legacy off removes the Install section", not install_blocks(ini), ini)
        check("legacy off restores the old profile default",
              "Path=old.default-release" in ini and "Default=1" in ini, ini)
        check("legacy off keeps old profile data", (old / "prefs.js").read_text(encoding="utf-8") == "// legacy keep\n")
        check("legacy off keeps the legacy ini", legacy.is_dir())


def test_status_reports_real_state() -> None:
    with tempfile.TemporaryDirectory(prefix="angel-firefox-status-") as tmp:
        home = Path(tmp) / "home"
        home.mkdir()
        ff = home / ".config" / "mozilla" / "firefox"
        result = run_theme(home, "on")
        check("status test on exits 0", result.returncode == 0, result.stderr)

        ini_path = ff / "profiles.ini"
        original = ini_path.read_text(encoding="utf-8")
        ini_path.write_text(original.replace("Locked=1", "Locked=0"), encoding="utf-8")
        result = run_theme(home, "status")
        check("status reports off when the Install section is not locked",
              result.returncode == 0 and result.stdout.startswith("AngelOS Glass: off"), result.stdout)

        ini_path.write_text(original.replace("Default=angelos-glass", "Default=other"), encoding="utf-8")
        result = run_theme(home, "status")
        check("status reports off when the Install section points elsewhere",
              result.returncode == 0 and result.stdout.startswith("AngelOS Glass: off"), result.stdout)

        ini_path.write_text(original, encoding="utf-8")
        result = run_theme(home, "status")
        check("status reports on again with the real registration",
              result.returncode == 0 and "on" in result.stdout and "off" not in result.stdout, result.stdout)

        result = run_theme(home, "off")
        check("status test off exits 0", result.returncode == 0, result.stderr)


def test_existing_profiles_and_data() -> None:
    with tempfile.TemporaryDirectory(prefix="angel-firefox-existing-") as tmp:
        home = Path(tmp) / "home"
        home.mkdir()
        ff = home / ".mozilla" / "firefox"
        other = ff / "abcd.default-release"
        other.mkdir(parents=True)
        (other / "prefs.js").write_text("// keep me\n", encoding="utf-8")
        (ff / "profiles.ini").write_text(
            "[General]\nStartWithLastProfile=1\nVersion=2\n\n"
            "[Install4F96D1932A9F858E]\nDefault=abcd.default-release\nLocked=1\n\n"
            "[Profile0]\nName=default-release\nIsRelative=1\nPath=abcd.default-release\nDefault=1\n",
            encoding="utf-8",
        )
        profile = ff / "angelos-glass"
        profile.mkdir()
        (profile / "cookies.sqlite").write_bytes(b"keep-profile-data")

        result = run_theme(home, "on")
        check("on with existing profile exits 0", result.returncode == 0, result.stderr)
        ini = (ff / "profiles.ini").read_text(encoding="utf-8")
        check("existing profile block is kept", "Path=abcd.default-release" in ini and "Name=default-release" in ini, ini)
        blocks = re.split(r"(?m)^(?=\[)", ini)
        other_block = next((b for b in blocks if "Path=abcd.default-release" in b), "")
        glass_block = next((b for b in blocks if "Path=angelos-glass" in b), "")
        install_block = next((b for b in blocks if b.startswith("[Install")), "")
        check("existing profile no longer has Default=1", "Default=1" not in other_block, other_block)
        check("glass profile has Default=1", "Default=1" in glass_block, glass_block)
        check("Glass block is not duplicated", ini.count("Path=angelos-glass") == 1, ini)
        check("Install section points to glass profile", "Default=angelos-glass" in install_block, install_block)
        check("Install section is locked", "Locked=1" in install_block, install_block)

        result = run_theme(home, "off")
        check("off with existing profile exits 0", result.returncode == 0, result.stderr)
        ini = (ff / "profiles.ini").read_text(encoding="utf-8")
        check("off keeps existing profile block", "Path=abcd.default-release" in ini, ini)
        check("off removes glass profile block", "Path=angelos-glass" not in ini, ini)
        other_block = next((b for b in re.split(r"(?m)^(?=\[)", ini) if "Path=abcd.default-release" in b), "")
        install_block = next((b for b in re.split(r"(?m)^(?=\[)", ini) if b.startswith("[Install")), "")
        check("off restores existing profile as default", "Default=1" in other_block and other_block.count("Default=1") == 1, other_block)
        check("off restores Install default", "Default=abcd.default-release" in install_block, install_block)
        check("off keeps the restored Install lock", "Locked=1" in install_block, install_block)
        check("off keeps existing profile data", (other / "prefs.js").read_text(encoding="utf-8") == "// keep me\n")
        check("off keeps glass profile data", (profile / "cookies.sqlite").read_bytes() == b"keep-profile-data")
        check("off does not delete unmanaged files in glass profile", profile.is_dir())


def test_existing_user_files_are_not_overwritten() -> None:
    with tempfile.TemporaryDirectory(prefix="angel-firefox-collision-") as tmp:
        home = Path(tmp) / "home"
        home.mkdir()
        ff = home / ".mozilla" / "firefox"
        profile = ff / "angelos-glass"
        chrome = profile / "chrome"
        chrome.mkdir(parents=True)
        custom_css = chrome / "userChrome.css"
        custom_css.write_text("/* my own theme */\n", encoding="utf-8")

        result = run_theme(home, "on")
        check("on refuses to overwrite custom userChrome.css (exit 1)", result.returncode == 1, result.stderr)
        check("custom userChrome.css is unchanged", custom_css.read_text(encoding="utf-8") == "/* my own theme */\n")
        check("refused on writes no user.js", not (profile / "user.js").exists())
        check("refused on writes no profiles.ini", not (ff / "profiles.ini").exists())

        custom_css.unlink()
        custom_js = profile / "user.js"
        custom_js.write_text('user_pref("my.custom.pref", true);\n', encoding="utf-8")
        result = run_theme(home, "on")
        check("on refuses to overwrite custom user.js (exit 1)", result.returncode == 1, result.stderr)
        check("custom user.js is unchanged",
              custom_js.read_text(encoding="utf-8") == 'user_pref("my.custom.pref", true);\n')
        check("refused on writes no userChrome.css", not custom_css.exists())

        result = run_theme(home, "off")
        check("off leaves custom files in place and exits 0", result.returncode == 0, result.stderr)
        check("custom user.js survives off", custom_js.exists())
        check("off keeps the custom user.js content", 'my.custom.pref' in custom_js.read_text(encoding="utf-8"))


def test_exit_codes() -> None:
    with tempfile.TemporaryDirectory(prefix="angel-firefox-errors-") as tmp:
        home = Path(tmp) / "home"
        home.mkdir()
        result = run_theme(home, "on", "--bogus")
        check("unknown option exits 2", result.returncode == 2, result.stderr)
        check("unknown option prints usage", "Usage" in result.stderr or "angel firefox glass" in result.stderr, result.stderr)
        result = run_theme(home, "on", "off")
        check("two actions exit 2", result.returncode == 2, result.stderr)
        result = run_theme(home, "--user")
        check("missing --user value exits 2", result.returncode == 2, result.stderr)
        result = run_theme(home, "--help")
        check("--help exits 0 and documents glass", result.returncode == 0 and "angel firefox glass" in result.stdout)
        result = run_theme(home, "on", env_extra={"ANGEL_FIREFOX_THEME_SRC": str(Path(tmp) / "missing")})
        check("missing theme source exits 1", result.returncode == 1, result.stderr)
        result = run_theme(home, "on", "--user", "no-such-angelos-user-xyz")
        check("unknown user exits 1", result.returncode == 1, result.stderr)
        result = run_theme(home, "install")
        check("install alias exits 0", result.returncode == 0, result.stderr)
        result = run_theme(home, "remove")
        check("remove alias exits 0", result.returncode == 0, result.stderr)
        result = run_theme(home, "glass", "on")
        check("glass on form exits 0", result.returncode == 0, result.stderr)
        result = run_theme(home, "glass", "off")
        check("glass off form exits 0", result.returncode == 0, result.stderr)


def main() -> int:
    test_static()
    test_user_js()
    test_policies()
    test_hyprland()
    test_command_lifecycle()
    test_xdg_and_legacy_paths()
    test_status_reports_real_state()
    test_existing_profiles_and_data()
    test_existing_user_files_are_not_overwritten()
    test_exit_codes()
    print(f"\n{passed} passed, {failed} failed")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
