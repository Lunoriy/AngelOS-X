"""Self checks for AngelVD that run without a display and without libVLC.

Run with ``angelvd --selftest`` (or ``python3 -m angelvd --selftest``). The
suite uses a stub backend for the player core and a stub shared library for
the ctypes bindings of ``backend.VlcBackend``.
"""

from __future__ import annotations

import ctypes
import io
import os
import tempfile
import unittest
from pathlib import Path

from .angel_colors import (
    DAWN,
    MONO,
    THEMES,
    build_css,
    hex_to_rgb,
    is_colorful,
    resolve_palette,
    rgba,
)
from .backend import TrackDescription, VlcBackend, VlcError, library_candidates
from .config import load_settings, load_theme_values, parse_kv, with_overrides
from .core import (
    STATE_ENDED,
    STATE_NOTHING,
    STATE_PAUSED,
    STATE_PLAYING,
    STATE_STOPPED,
    Playlist,
    PlayerCore,
    PlayerError,
    Track,
    format_time,
    is_url,
    parse_drop,
    safe_source,
    source_label,
    uri_to_source,
)


class FakeClock:
    def __init__(self, start: float = 100.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class FakeBackend:
    """In-memory stand-in for ``backend.VlcBackend``."""

    def __init__(self) -> None:
        self.opened: str | None = None
        self.subtitle: str | None = None
        self.plays = 0
        self.stops = 0
        self.seeks: list[float] = []
        self.volume_calls: list[int] = []
        self.rate_calls: list[float] = []
        self.volume_ok = True
        self.rate_ok = True
        self.fullscreen = False
        self.window_id: int | None = None
        self.closed = False
        self.fail_open: str | None = None
        self._state = STATE_NOTHING
        self._time = 0.0
        self._length: float | None = 120.0
        self._volume = 80
        self._muted = False
        self._rate = 1.0
        self._tracks = {
            "video": [Track("video", 1, "Main video")],
            "audio": [Track("audio", 2, "Stereo")],
            "subtitle": [Track("subtitle", 3, "English"), Track("subtitle", 4, "German")],
        }
        self._current = {"video": 1, "audio": 2, "subtitle": -1}

    def open(self, source: str, subtitle: str | None = None) -> None:
        if self.fail_open:
            raise RuntimeError(self.fail_open)
        self.opened = source
        self.subtitle = subtitle
        self._state = STATE_PLAYING
        self._time = 0.0

    def play(self) -> None:
        self.plays += 1
        self._state = STATE_PLAYING

    def stop(self) -> None:
        self.stops += 1
        self._state = STATE_STOPPED

    def set_paused(self, paused: bool) -> None:
        self._state = STATE_PAUSED if paused else STATE_PLAYING

    def state(self) -> int:
        return self._state

    def time_s(self) -> float:
        return self._time

    def length_s(self) -> float | None:
        return self._length

    def set_time(self, seconds: float) -> None:
        self._time = max(0.0, float(seconds))
        if self._length is not None:
            self._time = min(self._time, self._length)
        self.seeks.append(self._time)

    def set_volume(self, volume: int) -> bool:
        self._volume = int(volume)
        self.volume_calls.append(int(volume))
        return self.volume_ok

    def set_muted(self, muted: bool) -> None:
        self._muted = bool(muted)

    def set_rate(self, rate: float) -> bool:
        self._rate = float(rate)
        self.rate_calls.append(float(rate))
        return self.rate_ok

    def tracks(self, kind: str) -> list[Track]:
        return list(self._tracks.get(kind, []))

    def current_track(self, kind: str) -> int:
        return self._current.get(kind, -1)

    def select_track(self, kind: str, track_id: int) -> bool:
        self._current[kind] = int(track_id)
        return True

    def set_fullscreen(self, enabled: bool) -> None:
        self.fullscreen = bool(enabled)

    def set_window_id(self, xid: int) -> None:
        self.window_id = int(xid)

    def close(self) -> None:
        self.closed = True


class _Func:
    def __init__(self, impl=None) -> None:
        self._impl = impl

    def __call__(self, *args):
        return self._impl(*args) if self._impl is not None else 0


class FakeVlcLibrary:
    """Stub for the libVLC shared object used by ``VlcBackend``."""

    def __init__(self) -> None:
        self._funcs: dict[str, _Func] = {}
        self._keep: list[object] = []
        self.argv: list[str] = []
        self.state = STATE_NOTHING
        self.time_ms = 0
        self.length_ms = 90000
        self.volume = -1
        self.muted = 0
        self.rate = 1.0
        self.fullscreen = 0
        self.xwindow: int | None = None
        self.opened: tuple[str, str] | None = None
        self.options: list[str] = []
        self.subtitle_file: str | None = None
        self.released: list[str] = []
        self._current = {"video": 1, "audio": 2, "subtitle": -1}
        self._tracks = {
            "video": [(1, "Main video")],
            "audio": [(2, "Stereo")],
            "subtitle": [(3, "English"), (-1, "Disable")],
        }
        self._meta = ctypes.create_string_buffer(b"Demo Title")

    def __getattr__(self, name: str):
        if not name.startswith("libvlc_"):
            raise AttributeError(name)
        function = self._funcs.get(name)
        if function is None:
            function = _Func(self._handler(name))
            self._funcs[name] = function
        return function

    def _track_head(self, kind: str):
        entries = self._tracks.get(kind, [])
        if not entries:
            return None
        nodes = [TrackDescription(index, label.encode("utf-8"), None) for index, label in entries]
        for first, second in zip(nodes, nodes[1:]):
            first.p_next = ctypes.pointer(second)
        self._keep.append(nodes)
        return ctypes.pointer(nodes[0])

    def _handler(self, name: str):
        handlers = {
            "libvlc_new": lambda count, argv: (setattr(self, "argv", [argv[i].decode("utf-8") for i in range(count)]) or 0x100),
            "libvlc_release": lambda instance: self.released.append("instance"),
            "libvlc_errmsg": lambda: None,
            "libvlc_free": lambda pointer: None,
            "libvlc_media_new_path": lambda instance, path: self._new_media("path", path),
            "libvlc_media_new_location": lambda instance, location: self._new_media("location", location),
            "libvlc_media_release": lambda media: self.released.append("media"),
            "libvlc_media_add_option": lambda media, option: self.options.append(option.decode("utf-8")),
            "libvlc_media_get_meta": lambda media, meta: ctypes.addressof(self._meta),
            "libvlc_media_player_new": lambda instance: 0x300,
            "libvlc_media_player_set_media": lambda player, media: None,
            "libvlc_media_player_release": lambda player: self.released.append("player"),
            "libvlc_media_player_play": lambda player: (setattr(self, "state", STATE_PLAYING) or 0),
            "libvlc_media_player_set_pause": lambda player, value: setattr(self, "state", STATE_PAUSED if value else STATE_PLAYING),
            "libvlc_media_player_stop": lambda player: setattr(self, "state", STATE_STOPPED),
            "libvlc_media_player_get_state": lambda player: self.state,
            "libvlc_media_player_is_playing": lambda player: 1 if self.state == STATE_PLAYING else 0,
            "libvlc_media_player_get_time": lambda player: self.time_ms,
            "libvlc_media_player_set_time": lambda player, value: setattr(self, "time_ms", int(value)),
            "libvlc_media_player_get_length": lambda player: self.length_ms,
            "libvlc_media_player_get_position": lambda player: 0.0,
            "libvlc_media_player_set_position": lambda player, value: None,
            "libvlc_media_player_set_xwindow": lambda player, xid: setattr(self, "xwindow", int(getattr(xid, "value", xid))),
            "libvlc_audio_get_volume": lambda player: self.volume,
            "libvlc_audio_set_volume": lambda player, value: (setattr(self, "volume", int(value)) or 0),
            "libvlc_audio_set_mute": lambda player, value: setattr(self, "muted", int(value)),
            "libvlc_media_player_set_rate": lambda player, value: (setattr(self, "rate", float(value)) or 0),
            "libvlc_media_player_get_rate": lambda player: self.rate,
            "libvlc_set_fullscreen": lambda player, value: setattr(self, "fullscreen", int(value)),
            "libvlc_get_fullscreen": lambda player: self.fullscreen,
            "libvlc_toggle_fullscreen": lambda player: setattr(self, "fullscreen", 0 if self.fullscreen else 1),
            "libvlc_video_set_subtitle_file": lambda player, path: (setattr(self, "subtitle_file", path.decode("utf-8")) or 1),
            "libvlc_video_get_spu_count": lambda player: len(self._tracks["subtitle"]),
            "libvlc_video_get_spu_description": lambda player: self._track_head("subtitle"),
            "libvlc_video_set_spu": lambda player, value: (self._current.__setitem__("subtitle", int(value)) or 0),
            "libvlc_video_get_spu": lambda player: self._current["subtitle"],
            "libvlc_audio_get_track_count": lambda player: len(self._tracks["audio"]),
            "libvlc_audio_get_track_description": lambda player: self._track_head("audio"),
            "libvlc_audio_set_track": lambda player, value: (self._current.__setitem__("audio", int(value)) or 0),
            "libvlc_audio_get_track": lambda player: self._current["audio"],
            "libvlc_video_get_track_count": lambda player: len(self._tracks["video"]),
            "libvlc_video_get_track_description": lambda player: self._track_head("video"),
            "libvlc_video_set_track": lambda player, value: (self._current.__setitem__("video", int(value)) or 0),
            "libvlc_video_get_track": lambda player: self._current["video"],
            "libvlc_track_description_list_release": lambda head: None,
        }
        return handlers.get(name)

    def _new_media(self, kind: str, raw) -> int:
        text = raw.decode("utf-8") if isinstance(raw, (bytes, bytearray)) else str(raw)
        self.opened = (kind, text)
        return 0x200


class CoreHelpersTest(unittest.TestCase):
    def test_format_time(self) -> None:
        self.assertEqual(format_time(None), "--:--")
        self.assertEqual(format_time(0), "00:00")
        self.assertEqual(format_time(65), "01:05")
        self.assertEqual(format_time(3661), "1:01:01")
        self.assertEqual(format_time(-5), "00:00")

    def test_url_and_safe_source(self) -> None:
        self.assertTrue(is_url("https://example.com/a.mp4"))
        self.assertTrue(is_url("rtsp://host/stream"))
        self.assertTrue(is_url("file:///tmp/a.mp4"))
        self.assertFalse(is_url("/tmp/a.mp4"))
        self.assertFalse(is_url("~/Videos/a.mp4"))
        self.assertEqual(
            safe_source("https://user:secret@example.com/a.mp4?token=abc"),
            "https://example.com/a.mp4",
        )
        self.assertEqual(safe_source("/home/angel/Videos/a.mp4"), "a.mp4")
        home_clip = Path.home() / "Videos" / "a.mp4"
        self.assertEqual(source_label(str(home_clip)), str(Path("~") / "Videos" / "a.mp4"))

    def test_uri_and_drop(self) -> None:
        self.assertEqual(uri_to_source("file:///tmp/My%20Clip.mp4"), "/tmp/My Clip.mp4")
        self.assertEqual(uri_to_source("file://localhost/tmp/a.mp4"), "/tmp/a.mp4")
        self.assertEqual(uri_to_source("https://example.com/a.mp4"), "https://example.com/a.mp4")
        self.assertEqual(uri_to_source("  ~/clip.mp4  "), "~/clip.mp4")
        text = "# comment\r\nfile:///tmp/a%20b.mp4\r\n\r\n/tmp/c.mp4\nhttps://x.test/d.webm\n"
        self.assertEqual(
            parse_drop(text),
            ["/tmp/a b.mp4", "/tmp/c.mp4", "https://x.test/d.webm"],
        )

    def test_playlist(self) -> None:
        playlist = Playlist()
        self.assertFalse(playlist)
        self.assertIsNone(playlist.current)
        self.assertEqual(playlist.index, -1)
        first = playlist.add("/a.mp4")
        second = playlist.add("/b.mp4")
        self.assertEqual((first, second, playlist.index), (0, 1, 0))
        self.assertEqual(playlist.add("/a.mp4"), 0)  # no duplicates
        self.assertEqual(len(playlist), 2)
        self.assertEqual(playlist.jump(1).source, "/b.mp4")
        self.assertEqual(playlist.next_index(), 0)
        self.assertEqual(playlist.previous_index(), 0)
        self.assertEqual(playlist.current.display_title, "b.mp4")
        self.assertTrue(playlist.remove(1))
        self.assertEqual(playlist.index, 0)
        self.assertFalse(playlist.remove(9))
        playlist.clear()
        self.assertEqual(playlist.index, -1)


class CorePlayerTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="angelvd-test-")
        self.addCleanup(self.tmp.cleanup)
        self.media = Path(self.tmp.name) / "clip.mp4"
        self.media.write_bytes(b"stub")
        self.other = Path(self.tmp.name) / "second.mkv"
        self.other.write_bytes(b"stub")
        self.subtitle = Path(self.tmp.name) / "subs.srt"
        self.subtitle.write_text("1\n00:00:00,000 --> 00:00:01,000\nHi\n", encoding="utf-8")
        self.backend = FakeBackend()
        self.clock = FakeClock()
        self.core = PlayerCore(
            self.backend,
            volume=80,
            rate=1.0,
            seek_step=5,
            volume_step=5,
            overlay_timeout=2.0,
            clock=self.clock,
        )

    def test_clock_tick_without_media(self) -> None:
        status = self.core.tick(100.5)
        self.assertEqual(status.state, STATE_NOTHING)
        self.assertEqual(status.state_name, "Ready")
        self.assertTrue(status.controls_visible)
        self.assertEqual(status.playlist_length, 0)

    def test_play_source_applies_audio_state(self) -> None:
        resolved = self.core.play_source(str(self.media), subtitle=str(self.subtitle))
        self.assertEqual(resolved, str(self.media.resolve()))
        self.assertEqual(self.backend.opened, str(self.media.resolve()))
        self.assertEqual(self.backend.subtitle, str(self.subtitle.resolve()))
        self.assertEqual(self.backend.plays, 1)
        self.assertEqual(self.backend.volume_calls[-1], 80)
        self.assertEqual(self.backend.rate_calls[-1], 1.0)
        self.assertFalse(self.backend._muted)
        status = self.core.status()
        self.assertEqual(status.title, "clip.mp4")
        self.assertEqual(status.state, STATE_PLAYING)
        self.assertEqual(status.length, 120.0)

    def test_missing_and_invalid_sources(self) -> None:
        with self.assertRaises(PlayerError) as context:
            self.core.play_source("")
        self.assertIn("No media source", str(context.exception))
        with self.assertRaises(PlayerError):
            self.core.play_source(str(Path(self.tmp.name) / "missing.mp4"))
        with self.assertRaises(PlayerError):
            self.core.play_source(self.tmp.name)  # directory
        with self.assertRaises(PlayerError):
            self.core.play_source(str(self.media), subtitle=str(Path(self.tmp.name) / "none.srt"))
        self.backend.fail_open = "decoder error"
        with self.assertRaises(PlayerError):
            self.core.play_source(str(self.media))
        self.assertIn("decoder error", self.core.error_message)

    def test_url_and_file_uri_sources(self) -> None:
        self.assertEqual(
            self.core.play_source("https://example.com/stream.m3u8"),
            "https://example.com/stream.m3u8",
        )
        self.assertEqual(self.backend.opened, "https://example.com/stream.m3u8")
        self.assertEqual(self.core.playlist.current.display_title, "https://example.com/stream.m3u8")
        uri = "file://" + str(self.media).replace(" ", "%20")
        self.assertEqual(self.core.play_source(uri), str(self.media.resolve()))
        self.assertEqual(self.core.playlist.current.display_title, "clip.mp4")

    def test_playlist_navigation(self) -> None:
        self.core.play_sources([str(self.media), str(self.other)])
        self.assertEqual(len(self.core.playlist), 2)
        self.assertEqual(self.core.playlist.index, 0)
        self.assertTrue(self.core.next_track())
        self.assertEqual(self.core.playlist.index, 1)
        self.assertEqual(self.backend.opened, str(self.other.resolve()))
        self.assertTrue(self.core.next_track())  # wraps around
        self.assertEqual(self.core.playlist.index, 0)
        self.assertTrue(self.core.previous_track())
        self.assertEqual(self.core.playlist.index, 1)
        self.assertTrue(self.core.play_index(0))
        self.assertFalse(self.core.play_index(7))
        added = self.core.add_sources([str(Path(self.tmp.name) / "nope.mp4"), str(self.media)])
        self.assertEqual(added, [0])  # duplicate is not added again
        self.assertFalse(self.core.next_track() and False)
        single = PlayerCore(FakeBackend())
        single.play_source(str(self.media))
        self.assertFalse(single.next_track())
        self.assertFalse(single.previous_track())

    def test_transport_and_seeking(self) -> None:
        self.core.play_source(str(self.media))
        self.assertTrue(self.core.toggle_pause())
        self.assertEqual(self.backend.state(), STATE_PAUSED)
        self.assertTrue(self.core.toggle_pause())
        self.assertEqual(self.backend.state(), STATE_PLAYING)
        self.backend._time = 30.0
        self.assertEqual(self.core.seek_relative(5), 35.0)
        self.assertEqual(self.core.seek_relative(-100), 0.0)
        self.assertEqual(self.core.seek_relative(500), 119.75)
        self.assertEqual(self.core.seek_fraction(0.5), 60.0)
        self.assertEqual(self.core.seek_to(-3), 0.0)
        self.backend._length = None
        self.assertEqual(self.core.seek_fraction(0.5), 0.0)
        self.backend._state = STATE_ENDED
        self.assertTrue(self.core.toggle_pause())
        self.assertEqual(self.backend.plays, 2)
        self.assertEqual(self.backend.state(), STATE_PLAYING)
        self.backend._state = STATE_NOTHING
        self.assertEqual(self.core.seek_relative(5), 0.0)  # not active while idle

    def test_volume_mute_rate(self) -> None:
        self.core.play_source(str(self.media))
        self.assertEqual(self.core.change_volume(30), 100)
        self.assertEqual(self.core.change_volume(-500), 0)
        self.core.set_volume(42)
        self.assertEqual(self.backend.volume_calls[-1], 42)
        self.assertTrue(self.core.toggle_mute())
        self.assertEqual(self.backend._muted, True)
        self.assertFalse(self.core.toggle_mute())
        self.assertEqual(self.core.set_rate(9.0), 4.0)
        self.assertEqual(self.core.set_rate(0.1), 0.25)
        self.core.set_rate(1.5)
        self.assertEqual(self.backend._rate, 1.5)

    def test_pending_volume_retries_while_playing(self) -> None:
        self.backend.volume_ok = False
        self.core.play_source(str(self.media))
        self.assertTrue(self.core._volume_pending)
        self.backend.volume_ok = True
        status = self.core.tick(100.2)
        self.assertFalse(self.core._volume_pending)
        self.assertEqual(status.volume, 80)
        self.assertEqual(self.backend.volume_calls[-1], 80)

    def test_fullscreen_and_overlay_idle(self) -> None:
        self.core.play_source(str(self.media))
        self.assertTrue(self.core.controls_visible)
        self.clock.advance(1.0)
        self.assertTrue(self.core.tick().controls_visible)
        self.clock.advance(1.5)
        self.assertFalse(self.core.tick().controls_visible)
        self.core.poke_activity()
        self.assertTrue(self.core.controls_visible)
        self.assertTrue(self.core.toggle_fullscreen())
        self.assertTrue(self.backend.fullscreen)
        self.assertFalse(self.core.controls_visible)
        self.clock.advance(10)
        self.assertFalse(self.core.tick().controls_visible)
        self.assertTrue(self.core.handle_key("escape"))
        self.assertFalse(self.core.fullscreen)
        self.assertFalse(self.backend.fullscreen)
        self.assertTrue(self.core.controls_visible)
        self.assertFalse(self.core.quit_requested)
        self.assertTrue(self.core.handle_key("escape"))
        self.assertTrue(self.core.quit_requested)

    def test_keys(self) -> None:
        self.core.play_source(str(self.media))
        self.backend._time = 20.0
        self.assertTrue(self.core.handle_key("space"))
        self.assertEqual(self.backend.state(), STATE_PAUSED)
        self.assertTrue(self.core.handle_key(" "))
        self.assertEqual(self.backend.state(), STATE_PLAYING)
        self.backend._time = 20.0
        self.assertTrue(self.core.handle_key("Right"))
        self.assertEqual(self.backend.time_s(), 25.0)
        self.assertTrue(self.core.handle_key("left"))
        self.assertEqual(self.backend.time_s(), 20.0)
        self.assertTrue(self.core.handle_key("shift+right"))
        self.assertEqual(self.backend.time_s(), 50.0)
        self.assertTrue(self.core.handle_key("shift+left"))
        self.assertEqual(self.backend.time_s(), 20.0)
        self.assertTrue(self.core.handle_key("up"))
        self.assertEqual(self.core.volume, 85)
        self.assertTrue(self.core.handle_key("down"))
        self.assertEqual(self.core.volume, 80)
        self.assertTrue(self.core.handle_key("f"))
        self.assertTrue(self.core.fullscreen)
        self.assertTrue(self.core.handle_key("F"))
        self.assertFalse(self.core.fullscreen)
        self.assertTrue(self.core.handle_key("m"))
        self.assertTrue(self.core.muted)
        self.assertTrue(self.core.handle_key("m"))
        self.assertFalse(self.core.handle_key("o"))
        self.assertFalse(self.core.handle_key("unknown-key"))

    def test_tracks(self) -> None:
        self.core.play_source(str(self.media))
        subtitles = self.core.tracks("subtitle")
        self.assertEqual([item.track_id for item in subtitles], [-1, 3, 4])
        self.assertEqual(subtitles[0].name, "Off")
        self.assertEqual(self.core.current_track("subtitle"), -1)
        self.assertEqual(self.core.cycle_track("subtitle"), 3)
        self.assertEqual(self.core.current_track("subtitle"), 3)
        self.assertEqual(self.core.cycle_track("subtitle"), 4)
        self.assertEqual(self.core.cycle_track("subtitle"), -1)
        self.assertEqual(self.core.cycle_track("subtitle", -1), 4)
        self.assertTrue(self.core.select_track("audio", 2))
        self.assertTrue(self.core.select_track_name("subtitle", "English"))
        self.assertEqual(self.core.current_track("subtitle"), 3)
        self.assertFalse(self.core.select_track_name("subtitle", "Missing"))
        self.assertEqual(len(self.core.tracks("video")), 1)
        with self.assertRaises(ValueError):
            self.core.tracks("karaoke")

    def test_attach_window_and_close(self) -> None:
        self.core.attach_window(0x2A00007)
        self.assertEqual(self.backend.window_id, 0x2A00007)
        self.core.close()
        self.assertTrue(self.backend.closed)
        self.core.close()  # idempotent


class BackendBindingTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="angelvd-vlc-")
        self.addCleanup(self.tmp.cleanup)
        self.media = Path(self.tmp.name) / "clip.mp4"
        self.media.write_bytes(b"stub")
        self.subtitle = Path(self.tmp.name) / "subs.srt"
        self.subtitle.write_text("1\n", encoding="utf-8")
        self.lib = FakeVlcLibrary()

    def test_library_candidates_prefers_override(self) -> None:
        previous = os.environ.get("ANGELOS_LIBVLC")
        os.environ["ANGELOS_LIBVLC"] = "/opt/custom/libvlc.so"
        try:
            self.assertEqual(next(iter(library_candidates())), "/opt/custom/libvlc.so")
        finally:
            if previous is None:
                os.environ.pop("ANGELOS_LIBVLC", None)
            else:
                os.environ["ANGELOS_LIBVLC"] = previous

    def test_bindings_with_stub_library(self) -> None:
        backend = VlcBackend(library=self.lib, volume=70, rate=1.25)
        self.assertIn("--no-video-title-show", self.lib.argv)
        self.assertIn("--no-osd", self.lib.argv)

        backend.open(str(self.media), str(self.subtitle))
        kind, path = self.lib.opened
        self.assertEqual(kind, "path")
        self.assertEqual(path, str(self.media.resolve()))
        self.assertTrue(any(option.startswith(":sub-file=") for option in self.lib.options))
        self.assertEqual(backend.title, "Demo Title")

        backend.play()
        self.assertEqual(backend.state(), STATE_PLAYING)
        self.assertEqual(backend.time_s(), 0.0)
        self.assertEqual(backend.length_s(), 90.0)
        backend.set_time(42.5)
        self.assertEqual(backend.time_s(), 42.5)
        backend.set_paused(True)
        self.assertEqual(backend.state(), STATE_PAUSED)
        backend.set_paused(False)
        self.assertEqual(backend.state(), STATE_PLAYING)

        self.assertTrue(backend.set_volume(55))
        self.assertEqual(self.lib.volume, 55)
        backend.set_muted(True)
        self.assertEqual(self.lib.muted, 1)
        self.assertTrue(backend.set_rate(1.5))
        self.assertAlmostEqual(self.lib.rate, 1.5)

        backend.set_window_id(0x2A00008)
        self.assertEqual(self.lib.xwindow, 0x2A00008)
        backend.set_fullscreen(True)
        self.assertEqual(self.lib.fullscreen, 1)

        subtitles = backend.tracks("subtitle")
        self.assertEqual([item.track_id for item in subtitles], [3, -1])
        self.assertEqual(subtitles[0].name, "English")
        self.assertEqual(backend.current_track("subtitle"), -1)
        self.assertTrue(backend.select_track("subtitle", 3))
        self.assertEqual(backend.current_track("subtitle"), 3)
        self.assertEqual([item.name for item in backend.tracks("audio")], ["Stereo"])
        self.assertEqual([item.name for item in backend.tracks("video")], ["Main video"])

        backend.close()
        backend.close()  # idempotent
        self.assertIn("player", self.lib.released)
        self.assertIn("instance", self.lib.released)

    def test_url_open_uses_location(self) -> None:
        backend = VlcBackend(library=self.lib)
        backend.open("https://example.com/live.m3u8")
        self.assertEqual(self.lib.opened, ("location", "https://example.com/live.m3u8"))
        backend.close()

    def test_missing_library_raises(self) -> None:
        previous = os.environ.get("ANGELOS_LIBVLC")
        os.environ["ANGELOS_LIBVLC"] = "/nonexistent/angelvd-libvlc.so"
        try:
            from .backend import load_libvlc

            with self.assertRaises(VlcError):
                load_libvlc()
        finally:
            if previous is None:
                os.environ.pop("ANGELOS_LIBVLC", None)
            else:
                os.environ["ANGELOS_LIBVLC"] = previous


class PaletteAndConfigTest(unittest.TestCase):
    def test_theme_object(self) -> None:
        self.assertIn("dawn", THEMES)
        self.assertIn("mono", THEMES)
        self.assertEqual(THEMES["mono"], MONO)
        self.assertEqual(THEMES["dawn"], DAWN)
        for channel in (MONO.bg, MONO.surface, MONO.surface_alt, MONO.accent, MONO.fg, MONO.dim):
            red, green, blue = hex_to_rgb(channel)
            self.assertTrue(red == green == blue, channel)
        self.assertTrue(is_colorful(DAWN.accent))
        self.assertFalse(is_colorful(MONO.accent))
        self.assertEqual(rgba("#ff9e7a", 0.5), "rgba(255, 158, 122, 0.500)")

    def test_resolve_palette(self) -> None:
        preset = {"ACCENT": "#f0f0f0", "ACCENT2": "#d0d0d0", "BG": "#000000", "FG": "#f0f0f0", "DIM": "#9e9e9e"}
        self.assertEqual(resolve_palette("auto", preset).name, "mono")
        self.assertEqual(resolve_palette("auto", None).name, "mono")
        self.assertEqual(resolve_palette("dawn").name, "dawn")
        self.assertEqual(resolve_palette("color").name, "dawn")
        self.assertEqual(resolve_palette("mono").name, "mono")
        colorful = {"ACCENT": "#ff8800", "ACCENT2": "#44aaff", "BG": "#101820", "FG": "#f8f8f2", "DIM": "#8899aa"}
        dawn = resolve_palette("auto", colorful, glass_alpha=0.8, radius=12)
        self.assertEqual(dawn.name, "dawn")
        self.assertEqual(dawn.accent, "#ff8800")
        self.assertEqual(dawn.glass_alpha, 0.8)
        self.assertEqual(dawn.radius, 12)
        self.assertEqual(load_theme_values("../etc/passwd"), {})

    def test_css_is_glass_without_window_opacity(self) -> None:
        css = build_css(resolve_palette("mono"))
        self.assertIn("rgba(", css)
        self.assertIn("border-radius:", css)
        self.assertIn("window.angelvd.fullscreen", css)
        self.assertIn("background-color: #000000", css)
        self.assertIn(".glass-panel", css)
        self.assertNotIn("opacity:", css)  # translucent surfaces only, no faded text

    def test_config_parsing_and_loading(self) -> None:
        self.assertEqual(parse_kv('# c\nVOLUME="55"\nPALETTE=dawn\nbad line\n'), {"VOLUME": "55", "PALETTE": "dawn"})
        with tempfile.TemporaryDirectory(prefix="angelvd-cfg-") as tmp:
            root = Path(tmp)
            user = root / "config.conf"
            user.write_text("PALETTE=dawn\nOVERLAY_TIMEOUT=4\nVOLUME=33\nSEEK_STEP=nope\n", encoding="utf-8")
            angelos = root / "settings.conf"
            angelos.write_text('THEME=dark-angel\nANGELVD_VOLUME=66\nANGELVD_SPEED=1.5\n', encoding="utf-8")
            settings = load_settings(
                {"HOME": str(root)},
                config_paths_override=[user, root / "missing.conf"],
                angelos_settings_path=angelos,
            )
            self.assertEqual(settings.palette, "dawn")
            self.assertEqual(settings.overlay_timeout, 4.0)
            self.assertEqual(settings.volume, 66)  # AngelOS settings win over config.conf
            self.assertEqual(settings.speed, 1.5)
            self.assertEqual(settings.seek_step, 5.0)
            self.assertEqual(settings.theme_name, "dark-angel")
            override = with_overrides(settings, volume=12, speed=None)
            self.assertEqual((override.volume, override.speed), (12, 1.5))
            env_settings = load_settings(
                {"HOME": str(root), "ANGELVD_VOLUME": "99", "ANGELVD_PALETTE": "mono"},
                config_paths_override=[],
                angelos_settings_path=angelos,
            )
            self.assertEqual((env_settings.volume, env_settings.palette), (99, "mono"))
            self.assertEqual(env_settings.overlay_timeout, 2.5)


def run_selftests() -> int:
    loader = unittest.TestLoader()
    suite = loader.loadTestsFromModule(__import__(__name__, fromlist=["*"]))
    stream = io.StringIO()
    result = unittest.TextTestRunner(stream=stream, verbosity=2).run(suite)
    if result.wasSuccessful():
        print(f"angelvd selftest: ok ({result.testsRun} tests)")
        return 0
    print(stream.getvalue(), end="")
    print(f"angelvd selftest: FAILED ({len(result.failures)} failures, {len(result.errors)} errors)")
    return 1


if __name__ == "__main__":
    raise SystemExit(run_selftests())
