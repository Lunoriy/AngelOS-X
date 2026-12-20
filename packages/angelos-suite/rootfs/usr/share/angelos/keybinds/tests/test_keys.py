"""Offline tests for the AngelOS! key bindings overview (no GTK, no display)."""

from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import keys_model as core  # noqa: E402
import keys_theme as theme  # noqa: E402

AIROOTFS = HERE.parents[3]
REPO = AIROOTFS.parents[2]
CONFIG = AIROOTFS / "etc" / "skel" / ".config" / "hypr" / "conf" / "keybinds.lua"
RULES = AIROOTFS / "etc" / "skel" / ".config" / "hypr" / "conf" / "rules.lua"
BIN_DIR = AIROOTFS / "usr" / "local" / "bin"
WRAPPER = BIN_DIR / "angel-keys"
PROFILEDEF = REPO / "profile" / "profiledef.sh"
INSTALL_CORE = AIROOTFS / "usr" / "share" / "angelos" / "tools" / "angelos-install-core"
CLI = HERE / "keys.py"

MINI_CONFIG = """
local mod = "SUPER"
local term = "kitty"
hl.bind(mod .. " + Q", hl.dsp.window.close()) -- @Windows: Close focused window
hl.bind(mod .. " + T", hl.dsp.exec_cmd(term)) -- @Apps: Open terminal
hl.bind(mod .. " + X", hl.dsp.exec_cmd("angelos-missing-command")) -- @System: Run missing tool
hl.bind(mod .. " + F", hl.dsp.exec_cmd(optional_app("angelos-missing-app"))) -- @Apps: Open missing app
"""


def make_executable(path: Path, body: str = "#!/bin/sh\nexit 0\n") -> None:
    path.write_text(body, encoding="utf-8")
    path.chmod(0o755)


class ParserTests(unittest.TestCase):
    def setUp(self) -> None:
        self.model = core.build_model(CONFIG, search_paths=[str(BIN_DIR)])
        self.flat = core.all_bindings(self.model)

    def test_real_config_has_all_groups_in_order(self) -> None:
        titles = [group["title"] for group in self.model["groups"]]
        self.assertEqual(titles, ["Windows", "Workspaces", "Apps", "System", "Media"])
        for group in self.model["groups"]:
            self.assertTrue(group["bindings"], group["title"])
            for binding in group["bindings"]:
                self.assertTrue(binding["label"], binding["keys"])
        self.assertGreater(self.model["totals"]["bindings"], 60)

    def test_workspace_loop_expands_to_ten_workspaces(self) -> None:
        workspaces = next(g for g in self.model["groups"] if g["title"] == "Workspaces")
        disp = {b["display_keys"]: b for b in workspaces["bindings"]}
        for number in list(range(1, 10)) + [0]:
            self.assertIn(f"SUPER + {number}", disp)
            self.assertIn(f"SUPER + SHIFT + {number}", disp)
        self.assertEqual(disp["SUPER + 1"]["label"], "Switch to workspace 1")
        self.assertEqual(disp["SUPER + 0"]["label"], "Switch to workspace 10")
        self.assertIn("workspace = 10", disp["SUPER + 0"]["action"])
        self.assertEqual(disp["SUPER + SHIFT + 0"]["label"], "Move window to workspace 10")
        self.assertEqual(disp["SUPER + Scroll Down"]["keys"], "SUPER + mouse_down")
        self.assertEqual(disp["SUPER + Scroll Up"]["keys"], "SUPER + mouse_up")

    def test_overview_binding_is_super_slash(self) -> None:
        overview = next(b for b in self.flat if b["display_keys"] == "SUPER + /")
        self.assertEqual(overview["keys"], "SUPER + slash")
        self.assertEqual(overview["command"], "angel-keys")
        self.assertEqual(overview["target"], "angel-keys")
        self.assertEqual(overview["group"], "system")
        self.assertTrue(overview["available"])
        self.assertEqual(overview["label"], "Show this key binding overview")

    def test_exec_and_action_kinds(self) -> None:
        terminal = next(b for b in self.flat if b["display_keys"] == "SUPER + Return")
        self.assertEqual(terminal["kind"], "exec")
        self.assertEqual(terminal["command"], "kitty")
        self.assertEqual(terminal["target"], "kitty")
        launcher = next(b for b in self.flat if b["display_keys"] == "SUPER + Space")
        self.assertEqual(launcher["command"], "angel-launcher")
        self.assertTrue(launcher["available"])
        close = next(b for b in self.flat if b["display_keys"] == "SUPER + Q")
        self.assertEqual(close["kind"], "action")
        self.assertIsNone(close["command"])
        self.assertEqual(close["dispatcher"], "window.close")
        self.assertTrue(close["available"])
        fullscreen = next(b for b in self.flat if b["display_keys"] == "SUPER + F")
        self.assertEqual(fullscreen["dispatcher"], "window.fullscreen")
        self.assertIn("toggle", fullscreen["action"])
        mouse = next(b for b in self.flat if b["display_keys"] == "SUPER + Mouse Left")
        self.assertEqual(mouse["options"], {"mouse": True})

    def test_optional_apps_are_marked(self) -> None:
        for key in ("SUPER + ALT + F", "SUPER + ALT + D", "SUPER + ALT + T"):
            binding = next(b for b in self.flat if b["display_keys"] == key)
            self.assertTrue(binding["optional"], key)
            self.assertEqual(binding["kind"], "exec")
            self.assertIn(binding["target"], ("firefox", "discord", "telegram-desktop"))
        firefox = next(b for b in self.flat if b["display_keys"] == "SUPER + ALT + F")
        self.assertEqual(firefox["command"], "firefox")
        self.assertIn("notify-send", CONFIG.read_text(encoding="utf-8"))

    def test_volume_keys_keep_options(self) -> None:
        binding = next(
            b for b in self.flat
            if b["target"] == "angel-bar" and "--osd volume up" in b["command"]
        )
        self.assertEqual(binding["options"], {"locked": True, "repeating": True})
        self.assertEqual(binding["display_keys"], "Volume +")


class AvailabilityTests(unittest.TestCase):
    def test_missing_command_stays_listed_but_unavailable(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            bindir = base / "bin"
            bindir.mkdir()
            make_executable(bindir / "present-tool")
            config = base / "keybinds.lua"
            config.write_text(
                'local mod = "SUPER"\n'
                'hl.bind(mod .. " + A", hl.dsp.exec_cmd("present-tool --flag")) -- @System: Present\n'
                'hl.bind(mod .. " + B", hl.dsp.exec_cmd("absent-tool-xyz")) -- @System: Absent\n'
                'hl.bind(mod .. " + C", hl.dsp.window.close()) -- @Windows: Built-in action\n',
                encoding="utf-8",
            )
            model = core.build_model(config, search_paths=[str(bindir)])
            bindings = {b["display_keys"]: b for b in core.all_bindings(model)}
            self.assertEqual(set(bindings), {"SUPER + A", "SUPER + B", "SUPER + C"})
            self.assertTrue(bindings["SUPER + A"]["available"])
            self.assertEqual(bindings["SUPER + A"]["target"], "present-tool")
            self.assertFalse(bindings["SUPER + B"]["available"])
            self.assertEqual(bindings["SUPER + B"]["target"], "absent-tool-xyz")
            self.assertEqual(bindings["SUPER + B"]["command"], "absent-tool-xyz")
            self.assertEqual(bindings["SUPER + B"]["label"], "Absent")
            self.assertTrue(bindings["SUPER + C"]["available"])
            self.assertIsNone(bindings["SUPER + C"]["target"])
            self.assertEqual(model["totals"]["unavailable"], 1)
            text = core.render_text(model)
            self.assertIn("SUPER + B", text)
            self.assertIn("[not available: absent-tool-xyz]", text)
            self.assertNotIn("[not available: present-tool]", text)

    def test_missing_optional_app_is_unavailable(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            config = Path(tmp) / "keybinds.lua"
            config.write_text(MINI_CONFIG, encoding="utf-8")
            model = core.build_model(config, search_paths=[tmp])
            flat = {b["display_keys"]: b for b in core.all_bindings(model)}
            self.assertTrue(flat["SUPER + Q"]["available"])
            self.assertFalse(flat["SUPER + T"]["available"])
            self.assertFalse(flat["SUPER + X"]["available"])
            self.assertFalse(flat["SUPER + F"]["available"])
            self.assertTrue(flat["SUPER + F"]["optional"])
            self.assertEqual(flat["SUPER + F"]["target"], "angelos-missing-app")
            self.assertEqual(model["totals"]["unavailable"], 3)

    def test_optional_app_becomes_available_with_stub(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            make_executable(base / "angelos-missing-app")
            config = base / "keybinds.lua"
            config.write_text(MINI_CONFIG, encoding="utf-8")
            model = core.build_model(config, search_paths=[str(base)])
            flat = {b["display_keys"]: b for b in core.all_bindings(model)}
            self.assertTrue(flat["SUPER + F"]["available"])

    def test_parser_error_names_line(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            config = Path(tmp) / "keybinds.lua"
            config.write_text(
                'local mod = "SUPER"\nhl.bind(mod .. " + A") -- @System: Broken\n',
                encoding="utf-8",
            )
            with self.assertRaises(ValueError) as caught:
                core.build_model(config, search_paths=[])
            self.assertIn("line 2", str(caught.exception))

    def test_binding_without_metadata_lands_in_other(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            config = Path(tmp) / "keybinds.lua"
            config.write_text(
                'local mod = "SUPER"\nhl.bind(mod .. " + Z", hl.dsp.window.close())\n',
                encoding="utf-8",
            )
            model = core.build_model(config, search_paths=[])
            self.assertEqual([g["title"] for g in model["groups"]], ["Other"])
            binding = model["groups"][0]["bindings"][0]
            self.assertEqual(binding["label"], "window.close")


class FilterTests(unittest.TestCase):
    def setUp(self) -> None:
        self.model = core.build_model(CONFIG, search_paths=[str(BIN_DIR)])

    def test_empty_query_keeps_everything(self) -> None:
        filtered = core.filter_model(self.model, "")
        self.assertEqual(filtered["totals"], self.model["totals"])

    def test_query_matches_label_command_and_keys(self) -> None:
        firefox = core.filter_model(self.model, "firefox")
        self.assertEqual([g["title"] for g in firefox["groups"]], ["Apps"])
        self.assertEqual(len(firefox["groups"][0]["bindings"]), 1)
        self.assertEqual(firefox["groups"][0]["bindings"][0]["display_keys"], "SUPER + ALT + F")

        by_command = core.filter_model(self.model, "angel-bar --osd")
        self.assertEqual([g["title"] for g in by_command["groups"]], ["Media"])
        self.assertEqual(len(by_command["groups"][0]["bindings"]), 5)

        by_key = core.filter_model(self.model, "SUPER + /")
        self.assertEqual([b["command"] for b in core.all_bindings(by_key)], ["angel-keys"])

        by_group = core.filter_model(self.model, "workspaces")
        self.assertEqual([g["title"] for g in by_group["groups"]], ["Workspaces"])
        self.assertEqual(len(by_group["groups"][0]["bindings"]), 22)

    def test_query_is_case_insensitive_and_requires_all_tokens(self) -> None:
        upper = core.filter_model(self.model, "FIREFOX")
        lower = core.filter_model(self.model, "firefox")
        self.assertEqual(upper["totals"], lower["totals"])
        both = core.filter_model(self.model, "launcher workspace")
        self.assertEqual(both["totals"]["bindings"], 0)

    def test_no_match_renders_message(self) -> None:
        filtered = core.filter_model(self.model, "zzzz-nothing")
        self.assertEqual(filtered["groups"], [])
        self.assertEqual(filtered["totals"]["bindings"], 0)
        self.assertIn("No matching key bindings.", core.render_text(filtered))


class JsonAndCliTests(unittest.TestCase):
    def test_json_roundtrip_contains_groups(self) -> None:
        model = core.build_model(CONFIG, search_paths=[str(BIN_DIR)])
        payload = json.loads(core.to_json(model))
        self.assertEqual(payload["source"], str(CONFIG))
        self.assertEqual(payload["totals"], model["totals"])
        self.assertEqual([g["id"] for g in payload["groups"]],
                         ["windows", "workspaces", "apps", "system", "media"])
        overview = next(
            b for g in payload["groups"] for b in g["bindings"] if b["display_keys"] == "SUPER + /"
        )
        for field in ("keys", "display_keys", "label", "kind", "command", "target",
                      "available", "optional", "options", "action", "group"):
            self.assertIn(field, overview)

    def run_cli(self, *args: str, path: str | None = None) -> subprocess.CompletedProcess[str]:
        env = dict(os.environ)
        env["PYTHONIOENCODING"] = "utf-8"
        if path is not None:
            env["PATH"] = path
        return subprocess.run(
            [sys.executable, str(CLI), *args],
            capture_output=True, text=True, env=env, timeout=30,
        )

    def test_cli_json_output(self) -> None:
        proc = self.run_cli("--json", "--config", str(CONFIG), "--filter", "firefox",
                            path=str(BIN_DIR))
        self.assertEqual(0, proc.returncode, proc.stderr)
        payload = json.loads(proc.stdout)
        self.assertEqual(payload["totals"]["bindings"], 1)
        self.assertEqual(payload["groups"][0]["title"], "Apps")
        self.assertEqual(payload["groups"][0]["bindings"][0]["target"], "firefox")

    def test_cli_text_output_groups_bindings(self) -> None:
        proc = self.run_cli("--text", "--filter", "firefox", "--config", str(CONFIG),
                            path=str(BIN_DIR))
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertIn("APPS (1)", proc.stdout)
        self.assertIn("SUPER + ALT + F", proc.stdout)
        self.assertIn("Open Firefox", proc.stdout)
        self.assertNotIn("WINDOWS", proc.stdout)

    def test_cli_marks_missing_command(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            config = Path(tmp) / "keybinds.lua"
            config.write_text(MINI_CONFIG, encoding="utf-8")
            proc = self.run_cli("--text", "--config", str(config), path=tmp)
            self.assertEqual(0, proc.returncode, proc.stderr)
            self.assertIn("SUPER + X", proc.stdout)
            self.assertIn("not available: angelos-missing-command", proc.stdout)
            self.assertIn("SUPER + Q", proc.stdout)

    def test_cli_missing_config_and_bad_option(self) -> None:
        proc = self.run_cli("--json", "--config", "/nonexistent/keybinds.lua")
        self.assertEqual(1, proc.returncode)
        self.assertIn("keybinds.lua not found", proc.stderr)
        proc = self.run_cli("--bogus")
        self.assertEqual(2, proc.returncode)
        self.assertIn("unknown option", proc.stderr)

    def test_cli_version_and_help(self) -> None:
        proc = self.run_cli("--version")
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertEqual("angel-keys 1.0", proc.stdout.strip())
        proc = self.run_cli("--help")
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertIn("--json", proc.stdout)
        self.assertIn("--filter", proc.stdout)


class ThemeAndOverlayModelTests(unittest.TestCase):
    def test_dawn_and_mono_css_use_palette(self) -> None:
        dawn = theme.resolve_theme(mode="color", settings={})
        mono = theme.resolve_theme(mode="mono", settings={})
        css_dawn = theme.gtk_css(dawn)
        css_mono = theme.gtk_css(mono)
        self.assertIn("rgba(16,19,26,0.620)", css_dawn)
        self.assertIn("rgba(0,0,0,0.620)", css_mono)
        self.assertIn("border-radius: 22px", css_dawn)
        self.assertIn("border-radius: 14px", css_dawn)
        self.assertIn(".keys-panel", css_dawn)
        self.assertNotIn("#10131A", css_dawn)
        self.assertNotIn("#10131A", css_mono)
        self.assertEqual(theme.NAMESPACE, "angelos-keys")

    def test_mono_ignores_theme_and_custom_theme_overrides(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            themedir = Path(tmp) / "mytheme"
            themedir.mkdir()
            (themedir / "theme.conf").write_text(
                'ACCENT="#ff0000"\nBG="#010203"\nFG="#ffffff"\n', encoding="utf-8"
            )
            palette = theme.resolve_theme(mode="color", theme_name="mytheme",
                                          themes_dir=tmp, settings={})
            self.assertEqual(palette.accent, "#ff0000")
            mono = theme.resolve_theme(mode="mono", theme_name="mytheme",
                                       themes_dir=tmp, settings={})
            self.assertEqual(mono.accent, theme.MONO["sky"])

    def test_overlay_rows_without_display(self) -> None:
        model = core.build_model(CONFIG, search_paths=[str(BIN_DIR)])
        rows = core.overlay_rows(model)
        self.assertEqual(rows[0], {"type": "group", "title": "Windows", "count": 31})
        binding_rows = [row for row in rows if row["type"] == "binding"]
        self.assertEqual(len(binding_rows), model["totals"]["bindings"])
        overview = next(row for row in binding_rows if row["keys"] == "SUPER + /")
        self.assertTrue(overview["available"])
        self.assertIn("angel-keys", overview["detail"])
        self.assertEqual(overview["group"], "System")

        filtered = core.filter_model(model, "firefox")
        frows = core.overlay_rows(filtered)
        self.assertEqual(frows[0]["type"], "group")
        self.assertEqual(frows[0]["title"], "Apps")
        self.assertEqual(len([r for r in frows if r["type"] == "binding"]), 1)

        with tempfile.TemporaryDirectory() as tmp:
            config = Path(tmp) / "keybinds.lua"
            config.write_text(MINI_CONFIG, encoding="utf-8")
            mini = core.build_model(config, search_paths=[tmp])
            missing = next(r for r in core.overlay_rows(mini)
                           if r["type"] == "binding" and r["keys"] == "SUPER + X")
            self.assertFalse(missing["available"])
            self.assertEqual(missing["target"], "angelos-missing-command")


class IntegrationTests(unittest.TestCase):
    def test_config_binds_super_slash_to_angel_keys(self) -> None:
        text = CONFIG.read_text(encoding="utf-8")
        self.assertRegex(text, r'hl\.bind\(mod \.\. " \+ slash", hl\.dsp\.exec_cmd\("angel-keys"\)\)')
        self.assertIn("-- @System: Show this key binding overview", text)

    def test_rules_blur_keys_overlay(self) -> None:
        rules = RULES.read_text(encoding="utf-8")
        block = rules.split('name  = "angelos-keys-glass"', 1)[1].split("})", 1)[0]
        self.assertIn('match = { namespace = "^angelos-keys$" }', block)
        self.assertRegex(block, r"blur\s*=\s*true")
        self.assertRegex(block, r"ignore_alpha\s*=\s*0\.08")

    def test_profile_installer_and_cli_wiring(self) -> None:
        self.assertIn("angelos-suite", INSTALL_CORE.read_text(encoding="utf-8"))
        profiledef = PROFILEDEF.read_text(encoding="utf-8")
        self.assertNotIn('["/usr/local/bin/angel-keys"]', profiledef)
        core_text = (AIROOTFS / "usr" / "share" / "angelos" / "tools" / "angel-core").read_text(
            encoding="utf-8"
        )
        self.assertRegex(core_text, r"keybinds \| keys\) shift; exec angel-keys \"\$@\"")
        self.assertIn("angel keybinds", core_text)
        self.assertTrue(WRAPPER.is_file())
        self.assertTrue(WRAPPER.stat().st_mode & stat.S_IXUSR)

    def test_wrapper_runs_from_repo_layout(self) -> None:
        proc = subprocess.run(
            [str(WRAPPER), "--version"], capture_output=True, text=True, timeout=30
        )
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertEqual("angel-keys 1.0", proc.stdout.strip())
        proc = subprocess.run(
            [str(WRAPPER), "--json", "--config", str(CONFIG), "--filter", "angel-keys"],
            capture_output=True, text=True, timeout=30,
        )
        self.assertEqual(0, proc.returncode, proc.stderr)
        payload = json.loads(proc.stdout)
        self.assertEqual(payload["totals"]["bindings"], 1)
        self.assertTrue(payload["groups"][0]["bindings"][0]["available"])


if __name__ == "__main__":
    unittest.main()
