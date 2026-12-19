"""libVLC 3 backend for AngelVD through ctypes.

VLC stays the Arch package (``libvlc`` plus the plugin packages); this module
only binds the small part of the libVLC API that the player needs. No VLC
binary is started and no Qt window is used: video is rendered into the
X11 window id given by the GTK layer (``set_window_id``).
"""

from __future__ import annotations

import ctypes
import ctypes.util
import os
from .core import (
    DEFAULT_RATE,
    DEFAULT_VOLUME,
    MAX_VOLUME,
    MIN_VOLUME,
    STATE_NOTHING,
    Track,
    clamp_int,
    clamp_rate,
    expand_local,
    is_url,
    source_label,
)


class VlcError(RuntimeError):
    """libVLC could not be loaded or a libVLC call failed."""


class TrackDescription(ctypes.Structure):
    pass


TrackDescription._fields_ = [
    ("i_id", ctypes.c_int),
    ("psz_name", ctypes.c_char_p),
    ("p_next", ctypes.POINTER(TrackDescription)),
]


def library_candidates():
    """Yield library names in the order they are tried."""
    override = os.environ.get("ANGELOS_LIBVLC", "").strip()
    if override:
        yield override
    found = ctypes.util.find_library("vlc")
    if found:
        yield found
    for name in ("libvlc.so.5", "libvlc.so"):
        yield name


def load_libvlc():
    """Load libvlc; the Arch package installs ``libvlc.so.5``."""
    errors: list[str] = []
    seen: set[str] = set()
    for candidate in library_candidates():
        if candidate in seen:
            continue
        seen.add(candidate)
        try:
            return ctypes.CDLL(candidate)
        except OSError as exc:
            errors.append(f"{candidate}: {exc}")
    detail = "; ".join(errors[-3:]) if errors else "no library found"
    raise VlcError(
        "libVLC could not be loaded. Install libvlc, vlc-plugins-base, "
        "vlc-plugins-extra, vlc-plugins-video-output and vlc-plugin-pulse. "
        f"Details: {detail}"
    )


def _bind(lib, name: str, restype, argtypes, optional: bool = False):
    try:
        function = getattr(lib, name)
    except AttributeError:
        if optional:
            return None
        raise VlcError(f"libVLC symbol is missing: {name}")
    function.restype = restype
    function.argtypes = argtypes
    return function


class VlcBackend:
    """Minimal libVLC 3 binding used by ``core.PlayerCore``."""

    def __init__(
        self,
        *,
        audio_only: bool = False,
        volume: int = DEFAULT_VOLUME,
        rate: float = DEFAULT_RATE,
        library=None,
    ) -> None:
        self.lib = library if library is not None else load_libvlc()
        self._bind_functions()
        self.audio_only = bool(audio_only)
        self.volume = clamp_int(volume, MIN_VOLUME, MAX_VOLUME)
        self.rate = clamp_rate(rate)
        self.muted = False
        self.fullscreen = False
        self.source = ""
        self.source_is_url = False
        self.subtitle: str | None = None
        self.window_id: int | None = None
        self._closed = False
        self._media = None
        self._title = ""

        args = [
            "angelvd",
            "--no-video-title-show",
            "--no-osd",
            "--aout=pulse",
            "--sub-language=de",
            "--audio-language=de",
            "--sub-autodetect-file",
            "--quiet",
            "--network-caching=1500",
        ]
        if self.audio_only:
            args.extend(("--no-video", "--vout=dummy"))
        self._argv = (ctypes.c_char_p * len(args))(*[arg.encode("utf-8") for arg in args])
        self.instance = self.lib.libvlc_new(len(args), self._argv)
        if not self.instance:
            raise VlcError(f"libVLC could not be initialised: {self.error()}")
        self.player = self.lib.libvlc_media_player_new(self.instance)
        if not self.player:
            self.lib.libvlc_release(self.instance)
            self.instance = None
            raise VlcError(f"libVLC media player could not be created: {self.error()}")

    def _bind_functions(self) -> None:
        lib = self.lib
        void = None
        c_int = ctypes.c_int
        c_void_p = ctypes.c_void_p
        c_char_p = ctypes.c_char_p
        c_int64 = ctypes.c_int64

        _bind(lib, "libvlc_new", c_void_p, [c_int, ctypes.POINTER(c_char_p)])
        _bind(lib, "libvlc_release", void, [c_void_p])
        _bind(lib, "libvlc_errmsg", c_char_p, [])
        _bind(lib, "libvlc_free", void, [c_void_p])
        _bind(lib, "libvlc_media_new_path", c_void_p, [c_void_p, c_char_p])
        _bind(lib, "libvlc_media_new_location", c_void_p, [c_void_p, c_char_p])
        _bind(lib, "libvlc_media_release", void, [c_void_p])
        _bind(lib, "libvlc_media_add_option", void, [c_void_p, c_char_p])
        _bind(lib, "libvlc_media_get_meta", c_void_p, [c_void_p, c_int])
        _bind(lib, "libvlc_media_player_new", c_void_p, [c_void_p])
        _bind(lib, "libvlc_media_player_set_media", void, [c_void_p, c_void_p])
        _bind(lib, "libvlc_media_player_release", void, [c_void_p])
        _bind(lib, "libvlc_media_player_play", c_int, [c_void_p])
        _bind(lib, "libvlc_media_player_set_pause", void, [c_void_p, c_int])
        _bind(lib, "libvlc_media_player_stop", void, [c_void_p])
        _bind(lib, "libvlc_media_player_get_state", c_int, [c_void_p])
        _bind(lib, "libvlc_media_player_is_playing", c_int, [c_void_p])
        _bind(lib, "libvlc_media_player_get_time", c_int64, [c_void_p])
        _bind(lib, "libvlc_media_player_set_time", void, [c_void_p, c_int64])
        _bind(lib, "libvlc_media_player_get_length", c_int64, [c_void_p])
        _bind(lib, "libvlc_media_player_get_position", ctypes.c_float, [c_void_p])
        _bind(lib, "libvlc_media_player_set_position", void, [c_void_p, ctypes.c_float])
        _bind(lib, "libvlc_media_player_set_xwindow", void, [c_void_p, ctypes.c_uint32], optional=True)
        _bind(lib, "libvlc_audio_get_volume", c_int, [c_void_p])
        _bind(lib, "libvlc_audio_set_volume", c_int, [c_void_p, c_int])
        _bind(lib, "libvlc_audio_set_mute", void, [c_void_p, c_int])
        _bind(lib, "libvlc_media_player_set_rate", c_int, [c_void_p, ctypes.c_float])
        _bind(lib, "libvlc_media_player_get_rate", ctypes.c_float, [c_void_p])
        _bind(lib, "libvlc_set_fullscreen", void, [c_void_p, c_int])
        _bind(lib, "libvlc_get_fullscreen", c_int, [c_void_p])
        _bind(lib, "libvlc_toggle_fullscreen", void, [c_void_p])
        _bind(lib, "libvlc_video_set_subtitle_file", c_int, [c_void_p, c_char_p], optional=True)
        _bind(lib, "libvlc_video_get_spu_count", c_int, [c_void_p])
        _bind(lib, "libvlc_video_get_spu_description", ctypes.POINTER(TrackDescription), [c_void_p])
        _bind(lib, "libvlc_video_set_spu", c_int, [c_void_p, c_int])
        _bind(lib, "libvlc_video_get_spu", c_int, [c_void_p])
        _bind(lib, "libvlc_audio_get_track_count", c_int, [c_void_p])
        _bind(lib, "libvlc_audio_get_track_description", ctypes.POINTER(TrackDescription), [c_void_p])
        _bind(lib, "libvlc_audio_set_track", c_int, [c_void_p, c_int])
        _bind(lib, "libvlc_audio_get_track", c_int, [c_void_p])
        _bind(lib, "libvlc_video_get_track_count", c_int, [c_void_p])
        _bind(lib, "libvlc_video_get_track_description", ctypes.POINTER(TrackDescription), [c_void_p])
        _bind(lib, "libvlc_video_set_track", c_int, [c_void_p, c_int])
        _bind(lib, "libvlc_video_get_track", c_int, [c_void_p])
        _bind(
            lib,
            "libvlc_track_description_list_release",
            void,
            [ctypes.POINTER(TrackDescription)],
        )

    # -- errors and state -------------------------------------------------
    def error(self) -> str:
        try:
            message = self.lib.libvlc_errmsg()
        except Exception:
            message = None
        if not message:
            return "unknown libVLC error"
        return message.decode("utf-8", "replace")

    def state(self) -> int:
        if not self.player:
            return STATE_NOTHING
        return int(self.lib.libvlc_media_player_get_state(self.player))

    def time_s(self) -> float:
        milliseconds = int(self.lib.libvlc_media_player_get_time(self.player))
        return max(0.0, milliseconds / 1000.0) if milliseconds >= 0 else 0.0

    def length_s(self) -> float | None:
        milliseconds = int(self.lib.libvlc_media_player_get_length(self.player))
        return milliseconds / 1000.0 if milliseconds > 0 else None

    @property
    def title(self) -> str:
        return self._title or source_label(self.source)

    # -- media ------------------------------------------------------------
    def open(self, source: str, subtitle: str | None = None) -> None:
        if self._closed:
            raise VlcError("The libVLC engine is already closed.")
        source = (source or "").strip()
        if not source:
            raise VlcError("No media source given.")
        self.source = source
        self.source_is_url = is_url(source)
        self.subtitle = None

        if self.source_is_url:
            media = self.lib.libvlc_media_new_location(self.instance, source.encode("utf-8"))
        else:
            path = expand_local(source)
            try:
                path = path.resolve()
            except (OSError, RuntimeError):
                pass
            if not path.exists():
                raise VlcError(f"File not found: {path}")
            if not path.is_file():
                raise VlcError(f"Not a media file: {path}")
            self.source = str(path)
            media = self.lib.libvlc_media_new_path(self.instance, str(path).encode("utf-8"))
        if not media:
            raise VlcError(f"Media source could not be opened: {self.error()}")

        if subtitle:
            subtitle_path = expand_local(subtitle)
            try:
                subtitle_path = subtitle_path.resolve()
            except (OSError, RuntimeError):
                pass
            if not subtitle_path.is_file():
                self.lib.libvlc_media_release(media)
                raise VlcError(f"Subtitle file not found: {subtitle_path}")
            self.subtitle = str(subtitle_path)
            self.lib.libvlc_media_add_option(media, f":sub-file={self.subtitle}".encode("utf-8"))

        if self._media:
            self.lib.libvlc_media_release(self._media)
        self._media = media
        self.lib.libvlc_media_player_set_media(self.player, media)
        self._title = self._read_title()

    def _read_title(self) -> str:
        if not self._media:
            return ""
        pointer = self.lib.libvlc_media_get_meta(self._media, 0)
        if not pointer:
            return ""
        try:
            value = ctypes.string_at(pointer).decode("utf-8", "replace").strip()
        finally:
            self.lib.libvlc_free(pointer)
        return value

    def play(self) -> None:
        result = int(self.lib.libvlc_media_player_play(self.player))
        if result != 0:
            raise VlcError(f"Playback could not be started: {self.error()}")

    def stop(self) -> None:
        self.lib.libvlc_media_player_stop(self.player)

    def set_paused(self, paused: bool) -> None:
        self.lib.libvlc_media_player_set_pause(self.player, 1 if paused else 0)

    def set_time(self, seconds: float) -> None:
        self.lib.libvlc_media_player_set_time(self.player, int(max(0.0, seconds) * 1000))

    # -- audio ------------------------------------------------------------
    def set_volume(self, volume: int) -> bool:
        self.volume = clamp_int(volume, MIN_VOLUME, MAX_VOLUME)
        return int(self.lib.libvlc_audio_set_volume(self.player, self.volume)) == 0

    def set_muted(self, muted: bool) -> None:
        self.muted = bool(muted)
        self.lib.libvlc_audio_set_mute(self.player, 1 if self.muted else 0)

    def set_rate(self, rate: float) -> bool:
        self.rate = clamp_rate(rate)
        return int(self.lib.libvlc_media_player_set_rate(self.player, self.rate)) == 0

    # -- fullscreen and video window --------------------------------------
    def set_fullscreen(self, enabled: bool) -> None:
        if self.audio_only:
            return
        self.lib.libvlc_set_fullscreen(self.player, 1 if enabled else 0)
        self.fullscreen = bool(enabled)

    def set_window_id(self, xid: int) -> None:
        """Render video into an X11 window (XWayland under Hyprland)."""
        if self.audio_only:
            return
        function = getattr(self.lib, "libvlc_media_player_set_xwindow", None)
        if function is None:
            raise VlcError("This libVLC build has no libvlc_media_player_set_xwindow.")
        function(self.player, int(xid))
        self.window_id = int(xid)

    # -- tracks -----------------------------------------------------------
    def _track_function(self, kind: str):
        if kind == "audio":
            return self.lib.libvlc_audio_get_track_description
        if kind == "video":
            return self.lib.libvlc_video_get_track_description
        if kind == "subtitle":
            return self.lib.libvlc_video_get_spu_description
        raise ValueError(kind)

    def _track_count_function(self, kind: str):
        if kind == "audio":
            return self.lib.libvlc_audio_get_track_count
        if kind == "video":
            return self.lib.libvlc_video_get_track_count
        if kind == "subtitle":
            return self.lib.libvlc_video_get_spu_count
        raise ValueError(kind)

    def tracks(self, kind: str) -> list[Track]:
        count = int(self._track_count_function(kind)(self.player))
        if count <= 0:
            return []
        head = self._track_function(kind)(self.player)
        if not head:
            return []
        result: list[Track] = []
        try:
            node = head
            while node:
                item = node.contents
                track_id = int(item.i_id)
                name = item.psz_name.decode("utf-8", "replace") if item.psz_name else ""
                result.append(Track(kind, track_id, name or f"Track {track_id}"))
                node = item.p_next
        finally:
            self.lib.libvlc_track_description_list_release(head)
        return result

    def current_track(self, kind: str) -> int:
        if kind == "audio":
            return int(self.lib.libvlc_audio_get_track(self.player))
        if kind == "video":
            return int(self.lib.libvlc_video_get_track(self.player))
        if kind == "subtitle":
            return int(self.lib.libvlc_video_get_spu(self.player))
        raise ValueError(kind)

    def select_track(self, kind: str, track_id: int) -> bool:
        if kind == "audio":
            result = self.lib.libvlc_audio_set_track(self.player, int(track_id))
        elif kind == "video":
            result = self.lib.libvlc_video_set_track(self.player, int(track_id))
        elif kind == "subtitle":
            result = self.lib.libvlc_video_set_spu(self.player, int(track_id))
        else:
            raise ValueError(kind)
        return int(result) == 0

    # -- cleanup ----------------------------------------------------------
    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            if self.player:
                self.lib.libvlc_media_player_stop(self.player)
        except Exception:
            pass
        try:
            if self.player:
                self.lib.libvlc_media_player_release(self.player)
        except Exception:
            pass
        self.player = None
        try:
            if self._media:
                self.lib.libvlc_media_release(self._media)
        except Exception:
            pass
        self._media = None
        try:
            if self.instance:
                self.lib.libvlc_release(self.instance)
        except Exception:
            pass
        self.instance = None
