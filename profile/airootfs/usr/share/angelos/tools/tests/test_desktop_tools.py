"""Unit tests for the AngelOS! desktop tools.

Run with:
    python3 -m unittest discover -s profile/airootfs/usr/share/angelos/tools/tests -v

The tests use small executable stubs on PATH, so no Hyprland/Wayland session
is needed. Real capture behaviour has to be checked on a Wayland desktop.
"""

from __future__ import annotations

import os
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

TOOLS_DIR = Path(__file__).resolve().parents[1]

DISPATCH = (
    "import sys\n"
    f"sys.path.insert(0, {str(TOOLS_DIR)!r})\n"
    "import desktop_tools as d\n"
    "func = {'shot': d.main_shot, 'record': d.main_record, 'clip': d.main_clip}[sys.argv[1]]\n"
    "sys.argv = [sys.argv[1]] + sys.argv[2:]\n"
    "raise SystemExit(func())\n"
)


class DesktopToolsTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.stubs = self.root / "stubs"
        self.stubs.mkdir()
        self.log = self.root / "log"
        self.log.mkdir()
        self.home = self.root / "home"
        self.home.mkdir()
        self.runtime = self.root / "run"
        self.runtime.mkdir()
        self.addCleanup(self._tmp.cleanup)

    # -- helpers ----------------------------------------------------------

    def stub(self, name: str, body: str) -> Path:
        path = self.stubs / name
        path.write_text("#!/bin/bash\n" + body, encoding="utf-8")
        path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        return path

    def env(self, path: Path | None = None) -> dict[str, str]:
        env = dict(os.environ)
        env.update(
            {
                "PATH": str(path or self.stubs),
                "HOME": str(self.home),
                "XDG_RUNTIME_DIR": str(self.runtime),
                "XDG_CONFIG_HOME": str(self.home / ".config"),
                "STUB_LOG": str(self.log),
            }
        )
        return env

    def run_tool(self, kind: str, *args: str, env: dict[str, str] | None = None):
        return subprocess.run(
            [sys.executable, "-c", DISPATCH, kind, *args],
            env=env or self.env(),
            text=True,
            capture_output=True,
            timeout=20,
        )

    def read_log(self, name: str) -> str:
        path = self.log / name
        if not path.exists():
            return ""
        return path.read_text(encoding="utf-8")

    def install_capture_stubs(self) -> None:
        self.stub(
            "grim",
            'printf "%s\\n" "$@" > "$STUB_LOG/grim.args"\n'
            'out="${@: -1}"\n'
            'printf "PNGDATA" > "$out"\n',
        )
        self.stub(
            "slurp",
            'printf "%s\\n" "$@" > "$STUB_LOG/slurp.args"\n'
            'if [[ ${STUB_SLURP_CANCEL:-0} == 1 ]]; then exit 1; fi\n'
            'printf "%s\\n" "${STUB_REGION:-10,20 300x200}"\n',
        )
        self.stub(
            "wl-copy",
            'printf "%s\\n" "$@" > "$STUB_LOG/wl-copy.args"\n'
            '/bin/cat > "$STUB_LOG/wl-copy.stdin"\n',
        )
        self.stub("notify-send", 'printf "%s\\n" "$@" > "$STUB_LOG/notify.args"\n')
        self.stub(
            "hyprctl",
            'printf "%s\\n" "$@" > "$STUB_LOG/hyprctl.args"\n'
            'if [[ -n ${STUB_ACTIVE_WINDOW:-} ]]; then\n'
            '  printf "%s\\n" "$STUB_ACTIVE_WINDOW"\n'
            'else\n'
            "  printf '%s\\n' '{\"at\":[100,200],\"size\":[640,480]}'\n"
            "fi\n",
        )

    # -- screenshot -------------------------------------------------------

    def test_screenshot_region_args_name_copy_and_notify(self) -> None:
        self.install_capture_stubs()
        out = self.root / "shots"
        result = self.run_tool("shot", "region", "--dir", str(out))
        self.assertEqual(result.returncode, 0, result.stderr)
        files = list(out.glob("AngelOS-Screenshot-*.png"))
        self.assertEqual(len(files), 1)
        self.assertRegex(files[0].name, r"^AngelOS-Screenshot-\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2}\.png$")
        self.assertEqual(files[0].read_text(), "PNGDATA")
        self.assertEqual(result.stdout.strip(), str(files[0]))
        self.assertEqual(self.read_log("grim.args").splitlines(), ["-g", "10,20 300x200", str(files[0])])
        self.assertTrue((self.log / "slurp.args").exists())
        self.assertEqual(self.read_log("wl-copy.stdin"), "PNGDATA")
        self.assertIn("--type\nimage/png", self.read_log("wl-copy.args"))
        self.assertIn(str(files[0]), self.read_log("notify.args"))

    def test_screenshot_screen_mode_needs_no_slurp(self) -> None:
        self.install_capture_stubs()
        (self.stubs / "slurp").unlink()
        out = self.root / "shots"
        result = self.run_tool("shot", "screen", "--dir", str(out))
        self.assertEqual(result.returncode, 0, result.stderr)
        files = list(out.glob("*.png"))
        self.assertEqual(len(files), 1)
        args = self.read_log("grim.args").splitlines()
        self.assertEqual(args, [str(files[0])])

    def test_screenshot_window_mode_uses_hyprctl_geometry(self) -> None:
        self.install_capture_stubs()
        out = self.root / "shots"
        result = self.run_tool("shot", "window", "--dir", str(out))
        self.assertEqual(result.returncode, 0, result.stderr)
        files = list(out.glob("*.png"))
        self.assertEqual(len(files), 1)
        self.assertEqual(self.read_log("hyprctl.args").splitlines(), ["activewindow", "-j"])
        self.assertEqual(
            self.read_log("grim.args").splitlines(),
            ["-g", "100,200 640x480", str(files[0])],
        )

    def test_screenshot_window_without_active_window_fails(self) -> None:
        self.install_capture_stubs()
        env = self.env()
        env["STUB_ACTIVE_WINDOW"] = "{}"
        result = self.run_tool("shot", "window", "--dir", str(self.root / "shots"), env=env)
        self.assertEqual(result.returncode, 1)
        self.assertIn("no active window", result.stderr)

    def test_screenshot_no_copy_skips_wl_copy(self) -> None:
        self.install_capture_stubs()
        out = self.root / "shots"
        result = self.run_tool("shot", "region", "--no-copy", "--dir", str(out))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(list(out.glob("*.png"))[0].read_text(), "PNGDATA")
        self.assertFalse((self.log / "wl-copy.args").exists())

    def test_screenshot_uses_xdg_pictures_dir(self) -> None:
        self.install_capture_stubs()
        pictures = self.root / "my-pictures"
        user_dirs = self.home / ".config" / "user-dirs.dirs"
        user_dirs.parent.mkdir(parents=True)
        user_dirs.write_text(f'XDG_PICTURES_DIR="{pictures}"\n', encoding="utf-8")
        result = self.run_tool("shot", "screen")
        self.assertEqual(result.returncode, 0, result.stderr)
        files = list((pictures / "Screenshots").glob("*.png"))
        self.assertEqual(len(files), 1)
        self.assertEqual(result.stdout.strip(), str(files[0]))

    def test_screenshot_cancel_region(self) -> None:
        self.install_capture_stubs()
        env = self.env()
        env["STUB_SLURP_CANCEL"] = "1"
        out = self.root / "shots"
        result = self.run_tool("shot", "region", "--dir", str(out), env=env)
        self.assertEqual(result.returncode, 1)
        self.assertIn("no region selected", result.stderr)
        self.assertFalse((self.log / "grim.args").exists())
        self.assertFalse(out.exists())

    def test_screenshot_missing_grim(self) -> None:
        result = self.run_tool("shot", "screen", "--dir", str(self.root / "shots"))
        self.assertEqual(result.returncode, 1)
        self.assertIn("missing tool 'grim'", result.stderr)
        self.assertIn("pacman -S grim", result.stderr)

    def test_screenshot_missing_slurp(self) -> None:
        self.stub("grim", 'printf "x" > "${@: -1}"\n')
        result = self.run_tool("shot", "region", "--dir", str(self.root / "shots"))
        self.assertEqual(result.returncode, 1)
        self.assertIn("missing tool 'slurp'", result.stderr)
        self.assertIn("pacman -S slurp", result.stderr)

    def test_screenshot_missing_hyprctl(self) -> None:
        self.stub("grim", 'printf "x" > "${@: -1}"\n')
        result = self.run_tool("shot", "window", "--dir", str(self.root / "shots"))
        self.assertEqual(result.returncode, 1)
        self.assertIn("missing tool 'hyprctl'", result.stderr)
        self.assertIn("pacman -S hyprland", result.stderr)

    def test_screenshot_missing_wl_copy_warns_but_saves(self) -> None:
        self.install_capture_stubs()
        (self.stubs / "wl-copy").unlink()
        out = self.root / "shots"
        result = self.run_tool("shot", "screen", "--dir", str(out))
        self.assertEqual(result.returncode, 0)
        self.assertEqual(len(list(out.glob("*.png"))), 1)
        self.assertIn("wl-copy is not installed", result.stderr)
        self.assertIn("wl-clipboard", result.stderr)

    # -- recording --------------------------------------------------------

    def install_record_stubs(self) -> None:
        self.stub(
            "slurp",
            'printf "%s\\n" "$@" > "$STUB_LOG/slurp.args"\n'
            'printf "%s\\n" "${STUB_REGION:-5,5 200x100}"\n',
        )
        self.stub(
            "wf-recorder",
            'printf "%s\\n" "$@" > "$STUB_LOG/wf.args"\n'
            'out=""\n'
            'args=("$@")\n'
            'for ((i=0; i<${#args[@]}; i++)); do\n'
            '  if [[ ${args[i]} == "-f" ]]; then out=${args[i+1]}; fi\n'
            "done\n"
            "trap 'printf \"RECORDED\" >> \"$out\"; exit 0' INT TERM\n"
            'printf "HEAD" > "$out"\n'
            "while true; do /bin/sleep 0.05; done\n",
        )

    def test_record_start_status_stop(self) -> None:
        self.install_record_stubs()
        start = self.run_tool("record", "start")
        self.assertEqual(start.returncode, 0, start.stderr)
        state_file = self.runtime / "angelos" / "record.json"
        self.assertTrue(state_file.exists())
        state = __import__("json").loads(state_file.read_text())
        video = Path(state["file"])
        self.assertEqual(video.parent, self.home / "Videos" / "Captures")
        self.assertRegex(video.name, r"^AngelOS-\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2}\.mp4$")
        self.assertEqual(
            self.read_log("wf.args").splitlines(),
            ["-f", str(video), "-g", "5,5 200x100"],
        )

        status = self.run_tool("record", "status")
        self.assertEqual(status.returncode, 0)
        self.assertIn("Recording (PID", status.stdout)
        self.assertIn(str(video), status.stdout)

        again = self.run_tool("record", "start")
        self.assertEqual(again.returncode, 1)
        self.assertIn("already running", again.stderr)

        stop = self.run_tool("record", "stop")
        self.assertEqual(stop.returncode, 0, stop.stderr)
        self.assertIn(f"Recording saved: {video}", stop.stdout)
        self.assertEqual(video.read_text(), "HEADRECORDED")
        self.assertFalse(state_file.exists())

        none = self.run_tool("record", "stop")
        self.assertEqual(none.returncode, 1)
        self.assertIn("no recording is running", none.stderr)

        idle = self.run_tool("record", "status")
        self.assertEqual(idle.returncode, 0)
        self.assertEqual(idle.stdout.strip(), "Not recording.")

    def test_record_screen_mode_needs_no_slurp(self) -> None:
        self.install_record_stubs()
        start = self.run_tool("record", "start", "screen")
        self.assertEqual(start.returncode, 0, start.stderr)
        args = self.read_log("wf.args").splitlines()
        self.assertEqual(len(args), 2)
        self.assertEqual(args[0], "-f")
        self.assertFalse((self.log / "slurp.args").exists())
        stop = self.run_tool("record", "stop")
        self.assertEqual(stop.returncode, 0, stop.stderr)

    def test_record_toggle_starts_and_stops(self) -> None:
        self.install_record_stubs()
        start = self.run_tool("record", "toggle")
        self.assertEqual(start.returncode, 0, start.stderr)
        self.assertIn("Recording started", start.stdout)
        stop = self.run_tool("record", "toggle")
        self.assertEqual(stop.returncode, 0, stop.stderr)
        self.assertIn("Recording saved:", stop.stdout)

    def test_record_missing_wf_recorder(self) -> None:
        self.install_record_stubs()
        (self.stubs / "wf-recorder").unlink()
        result = self.run_tool("record", "start", "screen")
        self.assertEqual(result.returncode, 1)
        self.assertIn("missing tool 'wf-recorder'", result.stderr)
        self.assertIn("pacman -S wf-recorder", result.stderr)
        self.assertFalse((self.runtime / "angelos" / "record.json").exists())

    # -- clipboard --------------------------------------------------------

    def install_clip_stubs(self) -> None:
        self.stub(
            "cliphist",
            'case $1 in\n'
            '  list) printf "12\\tfirst copy\\n7\\tsecond copy\\n" ;;\n'
            '  decode) printf "DECODED-%s" "$2" ;;\n'
            '  wipe) printf "wiped" > "$STUB_LOG/cliphist.wipe" ;;\n'
            "  *) exit 1 ;;\n"
            "esac\n",
        )
        self.stub(
            "fzf",
            'printf "%s\\n" "$@" > "$STUB_LOG/fzf.args"\n'
            "/bin/cat > /dev/null\n"
            'printf "12\\tfirst copy\\n"\n',
        )
        self.stub(
            "wl-copy",
            'printf "%s\\n" "$@" > "$STUB_LOG/wl-copy.args"\n'
            "/bin/cat > \"$STUB_LOG/wl-copy.stdin\"\n",
        )
        self.stub(
            "wl-paste",
            'printf "%s\\n" "$@" > "$STUB_LOG/wl-paste.args"\n'
            "trap 'exit 0' TERM INT\n"
            "while true; do /bin/sleep 0.05; done\n",
        )

    def test_clip_list_pipes_through_fzf_and_copies(self) -> None:
        self.install_clip_stubs()
        result = self.run_tool("clip")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.read_log("wl-copy.stdin"), "DECODED-12")
        fzf_args = self.read_log("fzf.args").splitlines()
        self.assertIn("--no-sort", fzf_args)
        self.assertIn("Clipboard:", self.read_log("fzf.args"))

    def test_clip_query_is_passed_to_fzf(self) -> None:
        self.install_clip_stubs()
        result = self.run_tool("clip", "list", "first")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("--query\nfirst", self.read_log("fzf.args"))

    def test_clip_clear_uses_cliphist_wipe(self) -> None:
        self.install_clip_stubs()
        result = self.run_tool("clip", "clear")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Clipboard history cleared", result.stdout)
        self.assertTrue((self.log / "cliphist.wipe").exists())

    def test_clip_missing_cliphist(self) -> None:
        result = self.run_tool("clip")
        self.assertEqual(result.returncode, 1)
        self.assertIn("missing tool 'cliphist'", result.stderr)
        self.assertIn("pacman -S cliphist", result.stderr)

    def test_clip_watch_starts_wl_paste_and_blocks_second_instance(self) -> None:
        self.install_clip_stubs()
        watcher = subprocess.Popen(
            [sys.executable, "-c", DISPATCH, "clip", "watch"],
            env=self.env(),
            text=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline and not (self.log / "wl-paste.args").exists():
                time.sleep(0.05)
            self.assertTrue((self.log / "wl-paste.args").exists(), "watcher did not start wl-paste")
            args = self.read_log("wl-paste.args").splitlines()
            self.assertEqual(args, ["--watch", str(self.stubs / "cliphist"), "store"])

            second = self.run_tool("clip", "watch")
            self.assertEqual(second.returncode, 0, second.stderr)
            self.assertIn("already running", second.stdout)
        finally:
            watcher.terminate()
            try:
                watcher.wait(timeout=5)
            except subprocess.TimeoutExpired:
                watcher.kill()
                watcher.wait()

    def test_clip_watch_missing_wl_paste(self) -> None:
        self.install_clip_stubs()
        (self.stubs / "wl-paste").unlink()
        result = self.run_tool("clip", "watch")
        self.assertEqual(result.returncode, 1)
        self.assertIn("missing tool 'wl-paste'", result.stderr)


if __name__ == "__main__":
    unittest.main()
