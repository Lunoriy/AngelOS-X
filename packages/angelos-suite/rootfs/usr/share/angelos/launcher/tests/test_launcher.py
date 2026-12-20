"""Unit tests for the AngelOS! launcher core, theme and CLI helpers (no GTK)."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import file_search  # noqa: E402
import launcher_core as core  # noqa: E402
import launcher_theme as theme  # noqa: E402


DESKTOP_FIREFOX = """\
[Desktop Entry]
Type=Application
Name=Firefox
Name[de]=Feuerfuchs
GenericName=Web Browser
Comment=Browse the Web
Exec=firefox %u
Icon=firefox
Terminal=false
Keywords=internet;browser;
"""

DESKTOP_TERMINAL = """\
[Desktop Entry]
Type=Application
Name=Xterm
Exec=env TERM=xterm xterm -e %f
Icon=utilities-terminal
Terminal=true
NoDisplay=false
"""

DESKTOP_HIDDEN = """\
[Desktop Entry]
Type=Application
Name=Hidden App
Exec=hidden
NoDisplay=true
"""

DESKTOP_LINK = """\
[Desktop Entry]
Type=Link
Name=Website
URL=https://example.invalid
"""

DESKTOP_MISSING_EXEC = """\
[Desktop Entry]
Type=Application
Name=No Exec
"""

DESKTOP_BAD_TRYEXEC = """\
[Desktop Entry]
Type=Application
Name=Ghost
Exec=ghost
TryExec=angelos-command-that-does-not-exist
"""

DESKTOP_PERCENT = """\
[Desktop Entry]
Type=Application
Name=Percent
Exec=tool --ratio 50%% --file %F
Icon=unknown-icon
"""


class ParseTests(unittest.TestCase):
    def test_parse_basic(self) -> None:
        entry = core.parse_desktop_text(DESKTOP_FIREFOX, "firefox.desktop")
        assert entry is not None
        self.assertEqual(entry.name, "Firefox")
        self.assertEqual(entry.exec, "firefox")
        self.assertEqual(entry.icon, "firefox")
        self.assertEqual(entry.generic, "Web Browser")
        self.assertEqual(entry.keywords, ("internet", "browser"))
        self.assertFalse(entry.terminal)
        self.assertEqual(entry.kind, "app")

    def test_parse_terminal_and_field_codes(self) -> None:
        entry = core.parse_desktop_text(DESKTOP_TERMINAL, "xterm.desktop")
        assert entry is not None
        self.assertTrue(entry.terminal)
        self.assertEqual(entry.exec, "env TERM=xterm xterm -e")
        self.assertEqual(core.glyph_for_icon(entry.icon, entry.name), ">_")

    def test_parse_percent_escape(self) -> None:
        entry = core.parse_desktop_text(DESKTOP_PERCENT, "percent.desktop")
        assert entry is not None
        self.assertEqual(entry.exec, "tool --ratio 50% --file")

    def test_skip_rules(self) -> None:
        self.assertIsNone(core.parse_desktop_text(DESKTOP_HIDDEN, "hidden.desktop"))
        self.assertIsNone(core.parse_desktop_text(DESKTOP_LINK, "link.desktop"))
        self.assertIsNone(core.parse_desktop_text(DESKTOP_MISSING_EXEC, "no.desktop"))
        self.assertIsNone(core.parse_desktop_text(DESKTOP_BAD_TRYEXEC, "ghost.desktop"))
        self.assertIsNone(core.parse_desktop_text("[Other]\nName=X\n", "x.desktop"))
        self.assertIsNone(core.parse_desktop_text("", "empty.desktop"))

    def test_clean_exec(self) -> None:
        self.assertEqual(core.clean_exec("app %U --x %i %c %k"), "app --x")
        self.assertEqual(core.clean_exec("app %%" ), "app %")

    def test_load_dirs_precedence_and_order(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            user = Path(tmp) / "user"
            system = Path(tmp) / "system"
            user.mkdir()
            system.mkdir()
            (system / "firefox.desktop").write_text(DESKTOP_FIREFOX, encoding="utf-8")
            (user / "firefox.desktop").write_text(
                DESKTOP_FIREFOX.replace("Name=Firefox", "Name=Firefox User"),
                encoding="utf-8",
            )
            (system / "xterm.desktop").write_text(DESKTOP_TERMINAL, encoding="utf-8")
            (system / "hidden.desktop").write_text(DESKTOP_HIDDEN, encoding="utf-8")
            entries = core.load_desktop_entries([user, system])
            ids = [e.id for e in entries]
            self.assertEqual(ids, ["firefox.desktop", "xterm.desktop"])
            self.assertEqual(entries[0].name, "Firefox User")

    def test_default_dirs(self) -> None:
        env = {"HOME": "/home/angel", "XDG_DATA_DIRS": "/usr/local/share:/usr/share"}
        dirs = core.default_application_dirs(env)
        self.assertEqual(dirs[0], Path("/home/angel/.local/share/applications"))
        self.assertEqual(dirs[-1], Path("/usr/share/applications"))


class ScoreAndSearchTests(unittest.TestCase):
    def setUp(self) -> None:
        self.entries = [
            core.Entry("firefox.desktop", "Firefox", "app", "firefox", icon="firefox",
                       comment="Web browser", keywords=("internet",)),
            core.Entry("files.desktop", "Files", "app", "nautilus", icon="system-file-manager"),
            core.Entry("xterm.desktop", "Xterm", "app", "xterm", terminal=True),
            core.Entry("text.desktop", "Text Editor", "app", "gedit"),
        ] + core.fixed_entries()

    def test_exact_beats_prefix_beats_substring(self) -> None:
        exact = core.score_entry(core.Entry("a", "term", "app", "a"), "term")
        prefix = core.score_entry(core.Entry("a", "terminal", "app", "a"), "term")
        substring = core.score_entry(core.Entry("a", "myterm", "app", "a"), "term")
        self.assertGreater(exact, prefix)
        self.assertGreater(prefix, substring)

    def test_word_start_base_vs_substring(self) -> None:
        word = core.score_entry(core.Entry("a", "Text Editor", "app", "a"), "edit")
        self.assertGreater(word, 0)
        self.assertEqual(core.score_entry(core.Entry("a", "Zzz", "app", "a"), "qqq"), 0.0)

    def test_multi_token_requires_all(self) -> None:
        self.assertGreater(core.score_entry(self.entries[0], "web brows"), 0)
        self.assertEqual(core.score_entry(self.entries[0], "web zzz"), 0.0)

    def test_generic_keywords_exec(self) -> None:
        self.assertGreater(core.score_entry(self.entries[0], "internet"), 0)
        self.assertGreater(core.score_entry(self.entries[0], "browser"), 0)
        self.assertGreater(core.score_entry(self.entries[3], "gedit"), 0)

    def test_empty_query_lists_actions_first(self) -> None:
        results = core.search(self.entries, "")
        self.assertEqual(results[0].kind, "action")
        self.assertEqual(len([e for e in results if e.kind == "action"]), 10)
        names = [e.name.casefold() for e in results if e.kind == "app"]
        self.assertEqual(names, sorted(names))

    def test_favorites_first_and_boost(self) -> None:
        results = core.search(self.entries, "", favorites=("xterm.desktop",))
        self.assertEqual(results[0].id, "xterm.desktop")
        pair = [core.Entry("a.desktop", "Alpha", "app", "alpha"),
                core.Entry("b.desktop", "Alpine", "app", "alpine")]
        plain = core.search(pair, "alp")
        boosted = core.search(pair, "alp", favorites=("b.desktop",))
        self.assertEqual(plain[0].id, "a.desktop")
        self.assertEqual(boosted[0].id, "b.desktop")

    def test_fuzzy(self) -> None:
        self.assertGreater(core.score_entry(self.entries[0], "frfx"), 0)

    def test_query_filter(self) -> None:
        results = core.search(self.entries, "fire")
        self.assertEqual(results[0].name, "Firefox")
        self.assertTrue(all("fire" in (e.name + e.exec).casefold() or e.name == "Firefox"
                            for e in results))

    def test_limit(self) -> None:
        self.assertEqual(len(core.search(self.entries, "", limit=3)), 3)

    def test_command_entry(self) -> None:
        self.assertIsNone(core.command_entry("   "))
        cmd = core.command_entry("htop")
        assert cmd is not None
        self.assertEqual(cmd.kind, "command")
        self.assertEqual(cmd.exec, "htop")

    def test_fixed_actions_cover_required_commands(self) -> None:
        actions = {e.name: e.exec for e in core.fixed_entries()}
        expected_names = {"Open Terminal", "Files", "AngelVD TUI", "Settings", "Network",
                          "Bluetooth", "Lock", "Logout", "Reboot", "Shutdown"}
        self.assertEqual(set(actions), expected_names)
        joined = " ".join(actions.values())
        for needle in ("angel vd", "angel settings", "angel net", "angel bt",
                       "hyprlock", "hyprctl dispatch exit", "systemctl reboot",
                       "systemctl poweroff", "kitty"):
            self.assertIn(needle, joined)


class FavoritesTests(unittest.TestCase):
    def test_load_favorites_ignores_comments_and_dupes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "launcher-favorites"
            path.write_text("# favs\nfirefox.desktop\n\nxterm.desktop\nfirefox.desktop\n",
                            encoding="utf-8")
            self.assertEqual(core.load_favorites(path),
                             ("firefox.desktop", "xterm.desktop"))
            self.assertEqual(core.load_favorites(Path(tmp) / "missing"), ())

    def test_favorites_path_env(self) -> None:
        env = {"XDG_CONFIG_HOME": "/tmp/angelcfg", "HOME": "/home/angel"}
        self.assertEqual(core.favorites_path(env),
                         Path("/tmp/angelcfg/angelos/launcher-favorites"))
        self.assertEqual(core.favorites_path({"HOME": "/home/angel"}),
                         Path("/home/angel/.config/angelos/launcher-favorites"))


class LaunchArgvTests(unittest.TestCase):
    def test_plain_app(self) -> None:
        entry = core.Entry("firefox.desktop", "Firefox", "app", "firefox %u")
        self.assertEqual(core.build_launch_argv(entry), ["firefox"])

    def test_terminal_wraps_kitty(self) -> None:
        entry = core.Entry("xterm.desktop", "Xterm", "app", "xterm -e", terminal=True)
        self.assertEqual(core.build_launch_argv(entry), ["kitty", "-e", "xterm", "-e"])

    def test_quoted_exec(self) -> None:
        action = next(e for e in core.fixed_entries() if e.id == "action:files")
        self.assertEqual(
            core.build_launch_argv(action),
            ["kitty", "--title", "AngelOS! Files", "-e", "yazi"],
        )

    def test_shell_meta_uses_sh(self) -> None:
        entry = core.Entry("x", "Pipe", "app", "echo hi | cat")
        self.assertEqual(core.build_launch_argv(entry), ["sh", "-lc", "echo hi | cat"])

    def test_command_uses_sh(self) -> None:
        entry = core.command_entry("angel doctor")
        assert entry is not None
        self.assertEqual(core.build_launch_argv(entry), ["sh", "-lc", "angel doctor"])

    def test_glyphs_and_preview(self) -> None:
        self.assertEqual(core.glyph_for_icon("firefox", "Firefox"), "◍")
        self.assertEqual(core.glyph_for_icon("", "Something Else"), core.DEFAULT_GLYPH)
        firefox = core.Entry("firefox.desktop", "Firefox", "app", "firefox",
                             icon="firefox", comment="Web browser")
        title, command, meta = core.preview_lines(firefox)
        self.assertIn("Firefox", title)
        self.assertEqual(command, "firefox")
        self.assertIn("firefox.desktop", meta)
        self.assertEqual(core.subtitle(firefox), "Web browser")


class FileResultTests(unittest.TestCase):
    def test_file_entry_from_hit_and_dict(self) -> None:
        hit = file_search.FileHit("/home/angel/Photos/trip.png", "trip.png", False)
        entry = core.file_entry(hit)
        self.assertEqual(entry.kind, "file")
        self.assertEqual(entry.name, "trip.png")
        self.assertEqual(entry.path, "/home/angel/Photos/trip.png")
        self.assertEqual(core.row_glyph(entry), "▤")
        folder = core.file_entry({"path": "/home/angel/Photos", "name": "Photos", "is_dir": True})
        self.assertEqual(folder.kind, "folder")
        self.assertEqual(core.row_glyph(folder), "▸")
        self.assertEqual(core.subtitle(folder), "/home/angel/Photos")
        title, command, meta = core.preview_lines(folder)
        self.assertIn("Photos", title)
        self.assertEqual(command, "/home/angel/Photos")
        self.assertIn("Folder", meta)

    def test_should_search_files(self) -> None:
        app = core.Entry("firefox.desktop", "Firefox", "app", "firefox")
        self.assertFalse(core.should_search_files("", []))
        self.assertFalse(core.should_search_files("fire", [app]))
        self.assertTrue(core.should_search_files("trip", []))

    def test_merge_apps_and_files_with_section(self) -> None:
        app = core.Entry("firefox.desktop", "Firefox", "app", "firefox")
        folder = core.file_entry({"path": "/home/a/Photos", "name": "Photos", "is_dir": True})
        file_item = core.file_entry({"path": "/home/a/trip.png", "name": "trip.png", "is_dir": False})
        command = core.command_entry("trip")
        rows = core.merge_results([app], [folder, file_item], command)
        self.assertEqual([r.kind for r in rows], ["app", "section", "folder", "file", "command"])
        self.assertEqual(rows[1].name, "Files")
        self.assertFalse(core.should_search_files("trip", [app]))

        # Without app hits the rows start with the Files section.
        rows = core.merge_results([], [file_item], command)
        self.assertEqual([r.kind for r in rows], ["section", "file", "command"])
        self.assertEqual(rows[0].name, "Files")

    def test_merge_notice_and_limit(self) -> None:
        file_item = core.file_entry({"path": "/home/a/trip.png", "name": "trip.png", "is_dir": False})
        notice = "File search stopped after 2 s; partial results shown."
        rows = core.merge_results([], [file_item], None, notice)
        self.assertEqual([r.kind for r in rows], ["section", "file", "notice"])
        self.assertEqual(rows[2].name, notice)
        self.assertEqual(core.subtitle(rows[2]), notice)
        rows = core.merge_results([], [file_item], None, "", limit=2)
        self.assertEqual(len(rows), 2)

    def test_file_actions(self) -> None:
        folder = core.file_entry({"path": "/home/a/Photos", "name": "Photos", "is_dir": True})
        file_item = core.file_entry({"path": "/home/a/Photos/trip.png", "name": "trip.png", "is_dir": False})
        self.assertEqual(core.build_launch_argv(file_item), ["xdg-open", "/home/a/Photos/trip.png"])
        self.assertEqual(core.build_launch_argv(folder), ["xdg-open", "/home/a/Photos"])
        self.assertEqual(core.open_in_yazi_argv(folder), ["angel-files", "/home/a/Photos"])
        self.assertEqual(core.open_in_yazi_argv(file_item), ["angel-files", "/home/a/Photos"])
        self.assertEqual(core.clipboard_text(file_item), "/home/a/Photos/trip.png")
        app = core.Entry("firefox.desktop", "Firefox", "app", "firefox")
        self.assertEqual(core.open_in_yazi_argv(app), [])
        self.assertEqual(core.clipboard_text(app), "")

    def test_file_search_feeds_model(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "Trip-Photos").mkdir()
            (root / "Trip-Photos" / "trip.png").write_text("x", encoding="utf-8")
            outcome = file_search.search_files("trip", [root], timeout=5.0)
            entries = [core.file_entry(hit) for hit in outcome.results]
            kinds = {entry.kind for entry in entries}
            self.assertEqual(kinds, {"file", "folder"})
            rows = core.merge_results([], entries, core.command_entry("trip"))
            self.assertEqual(rows[0].name, "Files")
            self.assertEqual(rows[0].kind, "section")
            self.assertEqual([r.kind for r in rows[1:-1]], ["folder", "file"])
            self.assertEqual(rows[-1].kind, "command")


class ThemeTests(unittest.TestCase):
    def test_env_override_mono(self) -> None:
        env = {"HOME": "/nonexistent", "ANGELOS_COLOR_MODE": "mono"}
        palette = theme.resolve_theme(env=env, settings={})
        self.assertEqual(palette.mode, "mono")
        self.assertEqual(palette.bg, theme.MONO["bg"])
        self.assertEqual(palette.fg, theme.MONO["fg"])

    def test_default_dawn(self) -> None:
        palette = theme.resolve_theme(settings={}, env={"HOME": "/nonexistent"})
        self.assertEqual(palette.mode, "color")
        self.assertEqual(palette.bg, theme.DAWN["bg"])

    def test_alias_modes(self) -> None:
        for alias in ("mono", "bw", "gray", "grayscale", "black-grayscale-white"):
            self.assertEqual(theme.normalize_mode(alias), "mono")
        self.assertEqual(theme.normalize_mode("color"), "color")
        self.assertEqual(theme.normalize_mode(None), "color")

    def test_custom_theme_override(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            themedir = Path(tmp) / "mytheme"
            themedir.mkdir()
            (themedir / "theme.conf").write_text(
                'ACCENT="#ff0000"\nBG="#010203"\nFG="#ffffff"\n', encoding="utf-8")
            palette = theme.resolve_theme(mode="color", theme_name="mytheme",
                                          themes_dir=tmp, settings={})
            self.assertEqual(palette.accent, "#ff0000")
            self.assertEqual(palette.bg, "#010203")

    def test_mono_ignores_theme(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            themedir = Path(tmp) / "mytheme"
            themedir.mkdir()
            (themedir / "theme.conf").write_text('ACCENT="#ff0000"\n', encoding="utf-8")
            palette = theme.resolve_theme(mode="mono", theme_name="mytheme",
                                          themes_dir=tmp, settings={})
            self.assertEqual(palette.accent, theme.MONO["sky"])

    def test_css_uses_palette_not_hardcoded_colors(self) -> None:
        dawn = theme.resolve_theme(mode="color", settings={})
        mono = theme.resolve_theme(mode="mono", settings={})
        css_dawn = theme.gtk_css(dawn)
        css_mono = theme.gtk_css(mono)
        self.assertIn("rgba(16,19,26,0.600)", css_dawn)
        self.assertIn("rgba(0,0,0,0.600)", css_mono)
        self.assertIn("border-radius: 22px", css_dawn)
        self.assertIn("rgba(16,19,26,0.920)", css_dawn)
        self.assertIn(theme.NAMESPACE, "angelos-launcher")
        self.assertNotIn("#10131A", css_dawn)
        self.assertNotIn("#10131A", css_mono)

    def test_settings_precedence(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "angelos"
            cfg.mkdir()
            (cfg / "settings.conf").write_text("COLOR_MODE=mono\nTHEME=preset\n",
                                               encoding="utf-8")
            env = {"XDG_CONFIG_HOME": tmp, "HOME": "/nonexistent"}
            settings = theme.load_settings(env, etc_dir=Path(tmp) / "etc")
            self.assertEqual(settings["COLOR_MODE"], "mono")
            self.assertEqual(theme.resolve_mode(env, settings), "mono")


if __name__ == "__main__":
    unittest.main()
