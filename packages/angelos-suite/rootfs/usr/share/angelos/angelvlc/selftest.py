"""Unit checks for AngelOS VLC (no display, no real VLC needed).

Run with:
    python3 -m angelvlc --selftest

A small fake RC server on a UNIX socket speaks the subset of VLC's oldrc
protocol that angelvlc uses. It reproduces the important quirk that oldrc
rejects playlist, volume and seek commands while playback is paused.
"""

from __future__ import annotations

import os
import socket
import tempfile
import threading
import time
import unittest
from pathlib import Path

from .core import (
    DEFAULT_VOLUME,
    PlayerState,
    VlcRcClient,
    format_time,
    parse_drop,
    parse_playlist,
    percent_to_rc,
    rc_to_percent,
    to_mrl,
)
from .palette import DAWN, MONO, build_css, resolve_palette


class _AliveProc:
    """Stand-in for a running VLC process."""

    returncode = None

    def poll(self):
        return None

    def terminate(self):
        pass

    def wait(self, timeout=None):
        return 0

    def kill(self):
        pass


class FakeRcServer:
    """Tiny oldrc-like server on a UNIX socket for one client."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.commands: list[str] = []
        self.playlist: list[str] = []
        self.current = -1
        self.paused = False
        self.present = False
        self.time = 12
        self.length = 120
        self.volume = 256
        self.fullscreen = False
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._sock: socket.socket | None = None
        self._conn: socket.socket | None = None
        self._ready = threading.Event()

    def start(self) -> None:
        if self.path.exists():
            self.path.unlink()
        self._sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self._sock.bind(str(self.path))
        self._sock.listen(1)
        self._sock.settimeout(0.2)
        self._thread.start()
        self._ready.wait(1.0)

    def stop(self) -> None:
        self._stop.set()
        for sock in (self._conn, self._sock):
            if sock is not None:
                try:
                    sock.close()
                except OSError:
                    pass
        self._thread.join(timeout=1.0)
        try:
            self.path.unlink()
        except OSError:
            pass

    def _serve(self) -> None:
        self._ready.set()
        while not self._stop.is_set():
            try:
                conn, _ = self._sock.accept()
            except (socket.timeout, OSError):
                continue
            self._conn = conn
            conn.settimeout(0.2)
            buffer = ""
            while not self._stop.is_set():
                try:
                    data = conn.recv(4096)
                except socket.timeout:
                    continue
                except OSError:
                    break
                if not data:
                    break
                buffer += data.decode("utf-8", "replace")
                while "\n" in buffer:
                    line, buffer = buffer.split("\n", 1)
                    line = line.strip()
                    if not line:
                        continue
                    self.commands.append(line)
                    reply = self._handle(line)
                    if reply is not None:
                        try:
                            conn.sendall(reply.encode("utf-8"))
                        except OSError:
                            break
                    if line == "quit":
                        return
            if self._conn is not None:
                try:
                    self._conn.close()
                except OSError:
                    pass
                self._conn = None

    def _lines(self, *lines: str) -> str:
        return "".join(line + "\r\n" for line in lines)

    def _handle(self, line: str) -> str | None:
        command, _, arg = line.partition(" ")
        name = command.strip()
        if name == "quit":
            self._stop.set()
            return None
        if name == "f":
            self.fullscreen = arg.strip() == "on"
            return None
        if name == "pause":
            if not self.present:
                return self._lines("pause: returned -2 (No object)")
            self.paused = not self.paused
            state = "( pause state: 4 )" if self.paused else "( play state: 3 )"
            return self._lines(f"status change: {state}", "pause: returned 0 (no error)")
        if name == "is_playing":
            return self._lines("1" if self.present else "0")
        if name == "get_time":
            return self._lines(str(self.time if self.present else 0))
        if name == "get_length":
            return self._lines(str(self.length if self.present else 0))
        if name == "get_title":
            title = self.playlist[self.current] if 0 <= self.current < len(self.playlist) else ""
            return self._lines(title)
        if self.paused and name in ("volume", "seek", "playlist", "status", "clear", "add", "enqueue", "goto", "next", "prev", "stop", "play"):
            return self._lines("Type 'pause' to continue.", f"{name}: returned -1 (Generic error)")
        if name == "status":
            lines = []
            if self.present and 0 <= self.current < len(self.playlist):
                lines.append(f"status change: ( new input: file://{self.playlist[self.current]} )")
            lines.append(f"status change: ( audio volume: {self.volume} )")
            if self.paused:
                lines.append("status change: ( pause state: 4 )")
            elif self.present:
                lines.append("status change: ( play state: 3 )")
            else:
                lines.append("status change: ( stop state: 5 )")
            lines.append("status: returned 0 (no error)")
            return self._lines(*lines)
        if name == "playlist":
            lines = ["+----[ Playlist ]"]
            for item in self.playlist:
                lines.append(f"|- {item} (01:00)")
            lines.extend(["+----[ End of playlist ]", "playlist: returned 0 (no error)"])
            return self._lines(*lines)
        if name == "volume":
            self.volume = int(arg.strip() or "0")
            return self._lines(f"status change: ( audio volume: {self.volume} )", "volume: returned 0 (no error)")
        if name == "seek":
            self.time = int(arg.strip() or "0")
            return self._lines("seek: returned 0 (no error)")
        if name == "clear":
            self.playlist = []
            self.current = -1
            self.present = False
            self.paused = False
            return self._lines("clear: returned 0 (no error)")
        if name in ("add", "enqueue"):
            self.playlist.append(Path(arg.strip()).name or arg.strip())
            if name == "add":
                self.current = len(self.playlist) - 1
                self.present = True
                self.paused = False
            return self._lines(f"Trying to {name} {arg.strip()} to playlist.", f"{name}: returned 0 (no error)")
        if name == "goto":
            index = int(arg.strip() or "1") - 1
            if 0 <= index < len(self.playlist):
                self.current = index
                self.present = True
                self.paused = False
            return self._lines("goto: returned 0 (no error)")
        if name == "next":
            if self.playlist:
                self.current = min(len(self.playlist) - 1, self.current + 1)
            return self._lines("next: returned 0 (no error)")
        if name == "prev":
            if self.playlist:
                self.current = max(0, self.current - 1)
            return self._lines("prev: returned 0 (no error)")
        if name == "stop":
            self.present = False
            self.paused = False
            return self._lines("stop: returned 0 (no error)")
        if name == "play":
            if self.playlist:
                self.present = True
                self.paused = False
            return self._lines("play: returned 0 (no error)")
        return self._lines(f"Unknown command `{name}'. Type `help' for help.")


class CoreParsingTest(unittest.TestCase):
    def test_volume_conversion(self) -> None:
        self.assertEqual(percent_to_rc(100), 256)
        self.assertEqual(percent_to_rc(0), 0)
        self.assertEqual(percent_to_rc(80), 205)
        self.assertEqual(rc_to_percent(256), 100)
        self.assertEqual(rc_to_percent(300), 100)
        self.assertEqual(rc_to_percent(128), 50)
        self.assertEqual(percent_to_rc(200), 256)

    def test_to_mrl(self) -> None:
        self.assertEqual(to_mrl("https://example.com/v.mp4"), "https://example.com/v.mp4")
        self.assertEqual(to_mrl("rtsp://host/stream"), "rtsp://host/stream")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "movie one.mkv"
            path.write_bytes(b"")
            mrl = to_mrl(str(path))
            self.assertIsNotNone(mrl)
            self.assertTrue(mrl.startswith("file://"))
            self.assertIn("movie%20one.mkv", mrl)
            relative = to_mrl("movie one.mkv", cwd=tmp)
            self.assertEqual(relative, mrl)
        self.assertIsNone(to_mrl(""))
        self.assertIsNone(to_mrl("file.mkv\nvolume 0"))

    def test_parse_playlist(self) -> None:
        lines = [
            "+----[ Playlist ]",
            "|- First clip.mkv (01:23)",
            "|  - Nested item (00:10)",
            "|- https://example.com/live",
            "+----[ End of playlist ]",
            "playlist: returned 0 (no error)",
        ]
        items = parse_playlist(lines)
        self.assertEqual([item.title for item in items], ["First clip.mkv", "Nested item", "https://example.com/live"])
        self.assertEqual(items[0].duration, "01:23")
        self.assertEqual(items[2].duration, "")

    def test_parse_drop(self) -> None:
        payload = "file:///tmp/a%20b.mkv\nhttps://example.com/x.mp4\n# comment\n\n"
        self.assertEqual(parse_drop(payload), ["/tmp/a b.mkv", "https://example.com/x.mp4"])

    def test_format_time(self) -> None:
        self.assertEqual(format_time(0), "00:00")
        self.assertEqual(format_time(65), "01:05")
        self.assertEqual(format_time(3725), "1:02:05")
        self.assertEqual(format_time(None), "00:00")

    def test_build_command(self) -> None:
        client = VlcRcClient(vlc_bin="/usr/bin/vlc", socket_path="/run/user/1000/angelos/angel-vlc.sock")
        command = client.build_command()
        self.assertEqual(command[0], "/usr/bin/vlc")
        self.assertIn("--intf=dummy", command)
        self.assertIn("--extraintf=rc", command)
        self.assertIn("--rc-unix=/run/user/1000/angelos/angel-vlc.sock", command)
        self.assertIn("--no-video-title-show", command)
        self.assertIn("--no-qt-privacy-ask", command)

    def test_palette(self) -> None:
        self.assertEqual(resolve_palette().name, "mono")
        self.assertEqual(resolve_palette("mono").name, "mono")
        self.assertEqual(resolve_palette("dawn").name, "dawn")
        self.assertEqual(resolve_palette("auto", env={"ANGELOS_COLOR_MODE": "color"}).name, "dawn")
        self.assertEqual(resolve_palette("auto", env={"ANGELOS_COLOR_MODE": "mono"}).name, "mono")
        self.assertEqual(resolve_palette(None).name, "mono")
        css = build_css(MONO)
        self.assertIn("window.angelvlc", css)
        self.assertIn("rgba(", css)
        self.assertIn("border-radius", css)
        self.assertIn("window.angelvlc", build_css(DAWN))


class RcClientTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.socket_path = self.root / "vlc.sock"
        self.server = FakeRcServer(self.socket_path)
        self.server.start()
        self.addCleanup(self._tmp.cleanup)
        self.addCleanup(self.server.stop)
        self.client = VlcRcClient(vlc_bin="vlc", socket_path=self.socket_path, poll_interval=0.05)
        self.client._proc = _AliveProc()
        self.client._connect_wait(timeout=1.0)
        self.client._pending_volume = DEFAULT_VOLUME
        self.addCleanup(self.client.close)

    def _state(self) -> PlayerState:
        return self.client.snapshot()

    def _wait_for(self, predicate, timeout: float = 1.0) -> bool:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if predicate():
                return True
            time.sleep(0.01)
        return bool(predicate())

    def test_open_play_poll_and_pause(self) -> None:
        self.client.open_sources(["https://example.com/one.mp4", "https://example.com/two.mp4"], replace=True)
        self.assertTrue(self.server.present)
        self.assertEqual(len(self.server.playlist), 2)
        self.client._poll_once()
        state = self._state()
        self.assertEqual(state.state, "playing")
        self.assertEqual(state.title, "one.mp4")
        self.assertEqual(state.length, 120.0)
        self.assertEqual(len(state.playlist), 2)
        self.assertEqual(state.volume, DEFAULT_VOLUME)
        self.assertIn("volume 205", self.server.commands)

        self.client.toggle_pause()
        self.assertEqual(self._state().state, "paused")
        self.assertTrue(self.server.paused)

        # Volume and seek must work while paused (oldrc blocks them otherwise).
        self.client.set_volume(40)
        self.assertEqual(self._state().state, "paused")
        self.assertTrue(self.server.paused)
        self.assertEqual(self.server.volume, percent_to_rc(40))
        self.assertEqual(self._state().volume, 40)

        self.client.seek_to(45)
        self.assertEqual(self.server.time, 45)
        self.assertEqual(self._state().state, "paused")
        self.assertTrue(self.server.paused)

        self.client.toggle_pause()
        self.assertEqual(self._state().state, "playing")
        self.assertFalse(self.server.paused)

    def test_playlist_navigation_and_stop(self) -> None:
        self.client.open_sources(["https://example.com/a.mp4", "https://example.com/b.mp4"], replace=True)
        self.client._poll_once()
        self.client.play_next()
        self.client._poll_once()
        self.assertEqual(self._state().title, "b.mp4")
        self.client.play_previous()
        self.client._poll_once()
        self.assertEqual(self._state().title, "a.mp4")

        self.client.toggle_video_fullscreen()
        self.assertTrue(self._wait_for(lambda: self.server.fullscreen))
        self.assertTrue(self._state().video_fullscreen)
        self.client.toggle_video_fullscreen()
        self.assertTrue(self._wait_for(lambda: not self.server.fullscreen))

        self.client.clear_playlist()
        self.client._poll_once()
        self.assertEqual(self._state().state, "stopped")
        self.assertEqual(self._state().playlist, [])

    def test_stop_and_mute(self) -> None:
        self.client.open_sources(["https://example.com/a.mp4"], replace=True)
        self.client._poll_once()
        self.client.toggle_mute()
        self.assertEqual(self.server.volume, 0)
        self.assertEqual(self._state().volume, 0)
        self.client.toggle_mute()
        self.assertEqual(self.server.volume, percent_to_rc(DEFAULT_VOLUME))
        self.client.stop()
        self.client._poll_once()
        self.assertEqual(self._state().state, "stopped")

    def test_select_index(self) -> None:
        self.client.open_sources(["https://example.com/a.mp4", "https://example.com/b.mp4"], replace=True)
        self.client._poll_once()
        self.client.select_index(1)
        self.client._poll_once()
        self.assertEqual(self._state().title, "b.mp4")


def run_selftests() -> int:
    loader = unittest.TestLoader()
    suite = unittest.TestSuite()
    suite.addTests(loader.loadTestsFromTestCase(CoreParsingTest))
    suite.addTests(loader.loadTestsFromTestCase(RcClientTest))
    result = unittest.TextTestRunner(verbosity=1).run(suite)
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(run_selftests())
