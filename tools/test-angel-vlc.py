#!/usr/bin/env python3
"""Offline checks for AngelOS VLC (angel-vlc) with a fake VLC binary.

Covers missing VLC, config creation without overwriting, source validation,
special characters, startup failures, VLC option fallbacks, an already running
instance and the no-GTK error path. No real VLC, display or audio server is
needed.
"""

from __future__ import annotations

import json
import os
import socket
import stat
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
# The AngelOS! suite lives in the angelos-suite package source tree.
SUITE = ROOT / "packages/angelos-suite/rootfs"
AIROOT = SUITE
SHARE = AIROOT / "usr/share/angelos"
WRAPPER = AIROOT / "usr/local/bin/angel-vlc"
HYPR_RULES = AIROOT / "etc/skel/.config/hypr/conf/rules.lua"
LUA_GLASS = HYPR_RULES.parent / "glass.lua"

sys.path.insert(0, str(SHARE))

from angelvlc.__main__ import (  # noqa: E402
    EXIT_DISPLAY,
    EXIT_RUNTIME,
    EXIT_USAGE,
    EXIT_VLC_MISSING,
    build_parser,
)
from angelvlc.core import (  # noqa: E402
    DEFAULT_AUDIO_LANGUAGE,
    DEFAULT_AUDIO_OUTPUT,
    DEFAULT_SUBTITLE_LANGUAGE,
    VlcError,
    VlcRcClient,
    audio_server_available,
    configure_client_defaults,
    prepare_vlc_config,
    source_problem,
    to_mrl,
    validate_sources,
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


FAKE_VLC = r'''#!/usr/bin/env python3
"""Minimal fake VLC: logs argv and serves the oldrc commands angel-vlc uses."""
import json
import os
import socket
import sys
import time

args = sys.argv[1:]
log_path = os.environ.get("FAKE_VLC_LOG")
if log_path:
    with open(log_path, "a", encoding="utf-8") as handle:
        handle.write(json.dumps(args) + "\n")
mode = os.environ.get("FAKE_VLC_MODE", "normal")
has_optional = any(
    arg.startswith(("--no-qt-", "--aout=", "--sub-language=", "--audio-language=", "--sub-autodetect-file", "--no-video-title-show"))
    for arg in args
)
if mode == "unknown-option" and has_optional:
    sys.stderr.write("vlc: unknown option or missing mandatory argument `--no-qt-privacy-ask'\n")
    sys.exit(1)
if mode == "fail":
    sys.stderr.write("fake vlc: synthetic startup failure\n")
    sys.exit(1)
if mode == "hang":
    time.sleep(30)
    sys.exit(0)

socket_path = None
for arg in args:
    if arg.startswith("--rc-unix="):
        socket_path = arg.split("=", 1)[1]
if not socket_path:
    sys.stderr.write("fake vlc: missing --rc-unix\n")
    sys.exit(2)
try:
    os.unlink(socket_path)
except FileNotFoundError:
    pass

server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
server.bind(socket_path)
server.listen(1)
server.settimeout(0.2)
commands_path = os.environ.get("FAKE_VLC_COMMANDS")
stop = False
while not stop:
    try:
        conn, _ = server.accept()
    except socket.timeout:
        continue
    except OSError:
        break
    conn.settimeout(0.2)
    buffer = ""
    while not stop:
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
            line = line.rstrip("\r")
            if not line:
                continue
            if commands_path:
                with open(commands_path, "a", encoding="utf-8") as handle:
                    handle.write(json.dumps(line) + "\n")
            command, _, argument = line.partition(" ")
            if command == "quit":
                stop = True
                break
            if command == "clear":
                replies = ["clear: returned 0 (no error)"]
            elif command in ("add", "enqueue"):
                replies = [f"Trying to {command} {argument} to playlist.", f"{command}: returned 0 (no error)"]
            elif command == "is_playing":
                replies = ["0"]
            elif command == "get_time":
                replies = ["0"]
            elif command == "get_length":
                replies = ["0"]
            elif command == "get_title":
                replies = [""]
            elif command == "status":
                replies = ["status change: ( audio volume: 205 )", "status: returned 0 (no error)"]
            elif command == "playlist":
                replies = ["+----[ Playlist ]", "+----[ End of playlist ]", "playlist: returned 0 (no error)"]
            elif command in ("volume", "seek", "pause", "stop", "play", "next", "prev", "goto"):
                replies = [f"{command}: returned 0 (no error)"]
            else:
                replies = [f"Unknown command `{command}'. Type `help' for help."]
            try:
                conn.sendall("".join(reply + "\r\n" for reply in replies).encode("utf-8"))
            except OSError:
                break
    try:
        conn.close()
    except OSError:
        pass
try:
    os.unlink(socket_path)
except OSError:
    pass
server.close()
'''


def json_lines(path: Path) -> list:
    try:
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    except OSError:
        return []


class Sandbox:
    """Temporary HOME, config, runtime and fake VLC binary."""

    def __init__(self, *, with_display: bool = False) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="angel-vlc-test-")
        self.root = Path(self._tmp.name)
        self.bin = self.root / "bin"
        self.home = self.root / "home"
        self.xdg_config = self.root / "config"
        self.runtime = self.root / "runtime"
        self.media = self.root / "media"
        for directory in (self.bin, self.home, self.runtime, self.media):
            directory.mkdir(parents=True)
        self.fake_vlc = self.bin / "vlc"
        self.fake_vlc.write_text(FAKE_VLC, encoding="utf-8")
        self.fake_vlc.chmod(0o755)
        self.log = self.root / "vlc-invocations.jsonl"
        self.commands = self.root / "vlc-commands.jsonl"
        self.socket_path = self.runtime / "angel-vlc.sock"
        self.env = os.environ.copy()
        for key in ("DISPLAY", "WAYLAND_DISPLAY", "PULSE_SERVER", "PIPEWIRE_RUNTIME_DIR", "ANGELOS_RUNTIME_DIR", "ANGEL_VLC_SOCKET"):
            self.env.pop(key, None)
        self.env.update(
            {
                "HOME": str(self.home),
                "XDG_CONFIG_HOME": str(self.xdg_config),
                "XDG_RUNTIME_DIR": str(self.runtime),
                "ANGELOS_RUNTIME_DIR": str(self.runtime),
                "ANGEL_VLC_BIN": str(self.fake_vlc),
                "ANGELOS_APP_DIR": str(SHARE),
                "FAKE_VLC_LOG": str(self.log),
                "FAKE_VLC_COMMANDS": str(self.commands),
            }
        )
        if with_display:
            self.env["DISPLAY"] = ":99"

    def __enter__(self) -> "Sandbox":
        return self

    def __exit__(self, *_exc) -> None:
        self._tmp.cleanup()

    def reset_io(self) -> None:
        for path in (self.log, self.commands):
            try:
                path.unlink()
            except FileNotFoundError:
                pass

    def invocations(self) -> list[list[str]]:
        return json_lines(self.log)

    def command_lines(self) -> list[str]:
        return json_lines(self.commands)

    def run(
        self,
        *args: str,
        extra_env: dict[str, str] | None = None,
        cwd: Path | None = None,
        timeout: float = 10,
    ) -> subprocess.CompletedProcess[str]:
        env = dict(self.env)
        if extra_env:
            env.update(extra_env)
        return subprocess.run(
            [str(WRAPPER), *args],
            capture_output=True,
            text=True,
            env=env,
            cwd=str(cwd) if cwd is not None else None,
            timeout=timeout,
        )

    def make_media(self, name: str) -> Path:
        path = self.media / name
        path.write_bytes(b"fake media")
        return path


def wait_until(predicate, timeout: float = 2.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.02)
    return bool(predicate())


def test_help_version_and_arguments() -> None:
    with Sandbox() as sb:
        missing = sb.root / "missing-vlc"
        env = {"ANGEL_VLC_BIN": str(missing)}
        proc = sb.run("--help", extra_env=env)
        check("help: exit 0 without VLC or display", proc.returncode == 0, f"rc={proc.returncode} err={proc.stderr.strip()}")
        check("help: shows usage", "usage: angel-vlc" in proc.stdout, proc.stdout[:120])
        check("help: lists sources and options", all(word in proc.stdout for word in ("SOURCE", "--palette", "--volume", "--selftest")), proc.stdout)
        check("help: starts no VLC", len(sb.invocations()) == 0, str(sb.invocations()))
        check("help: creates no VLC config", not (sb.xdg_config / "vlc").exists(), str(sb.xdg_config))

        proc = sb.run("--version", extra_env=env)
        check("version: exit 0", proc.returncode == 0, str(proc.returncode))
        check("version: expected text", proc.stdout.strip() == "AngelOS! 1.0 (AngelOS VLC)", proc.stdout.strip())

        proc = sb.run("--volume", "101", "clip.mp4", extra_env=env)
        check("volume: above 100 exits with usage code", proc.returncode == EXIT_USAGE, f"rc={proc.returncode}")
        check("volume: above 100 explains the range", "between 0 and 100" in proc.stderr, proc.stderr.strip())
        proc = sb.run("--volume", "loud", extra_env=env)
        check("volume: non-number exits with usage code", proc.returncode == EXIT_USAGE, str(proc.returncode))
        proc = sb.run("--bogus", extra_env=env)
        check("unknown option: exits with usage code", proc.returncode == EXIT_USAGE, str(proc.returncode))

        parser = build_parser()
        parsed = parser.parse_args(["--", "-dash.mkv", "https://example.com/a.mp4"])
        check("arguments: '--' allows a file name that starts with a dash", parsed.sources == ["-dash.mkv", "https://example.com/a.mp4"], str(parsed.sources))
        parsed = parser.parse_args(["--volume", "0", "a.mkv", "b.mkv"])
        check("arguments: multiple files and volume 0 accepted", parsed.sources == ["a.mkv", "b.mkv"] and parsed.volume == 0, str(parsed))


def test_missing_vlc() -> None:
    with Sandbox() as sb:
        missing = sb.root / "bin/missing-vlc"
        clip = sb.make_media("clip.mkv")
        proc = sb.run(str(clip), extra_env={"ANGEL_VLC_BIN": str(missing)})
        check("missing VLC: distinct exit code", proc.returncode == EXIT_VLC_MISSING, f"rc={proc.returncode} err={proc.stderr.strip()}")
        check("missing VLC: clear message", "VLC is not installed or not executable" in proc.stderr, proc.stderr.strip())
        check("missing VLC: names the package group", "pacman -S vlc" in proc.stderr and "vlc-plugin-pulse" in proc.stderr and "vlc-plugins-video-output" in proc.stderr, proc.stderr.strip())
        check("missing VLC: missing VLC is reported before display", "no display found" not in proc.stderr, proc.stderr.strip())
        check("missing VLC: no traceback", "Traceback" not in proc.stderr, proc.stderr.strip())
        check("missing VLC: no config created", not (sb.xdg_config / "vlc").exists(), str(sb.xdg_config))

        empty_path = sb.root / "empty-path"
        empty_path.mkdir()
        env = dict(sb.env)
        env["PATH"] = str(empty_path)
        env.pop("ANGEL_VLC_BIN", None)
        client = VlcRcClient(socket_path=sb.socket_path, env=env, start_timeout=1.0)
        started = time.monotonic()
        try:
            client.start()
            message = ""
        except VlcError as exc:
            message = str(exc)
        elapsed = time.monotonic() - started
        check("missing VLC: core detects an empty PATH", "VLC is not installed" in message and "pacman -S vlc" in message, message)
        check("missing VLC: fails fast", elapsed < 1.0, f"{elapsed:.2f}s")


def test_sources_and_display() -> None:
    with Sandbox() as sb:
        proc = sb.run()
        check("display: no display exits with display code", proc.returncode == EXIT_DISPLAY, f"rc={proc.returncode} err={proc.stderr.strip()}")
        check("display: message points to Hyprland", "no display found" in proc.stderr and "Hyprland" in proc.stderr, proc.stderr.strip())
        check("display: no VLC started without a display", len(sb.invocations()) == 0, str(sb.invocations()))
        sb.env["DISPLAY"] = ":99"

        proc = sb.run("missing file.mkv")
        check("missing file: usage exit", proc.returncode == EXIT_USAGE, f"rc={proc.returncode} err={proc.stderr.strip()}")
        check("missing file: clear message", "file not found" in proc.stderr and "missing file.mkv" in proc.stderr, proc.stderr.strip())
        check("missing file: starts no VLC", len(sb.invocations()) == 0, str(sb.invocations()))

        directory = sb.root / "a-directory"
        directory.mkdir()
        proc = sb.run(str(directory))
        check("directory source: usage exit", proc.returncode == EXIT_USAGE, str(proc.returncode))
        check("directory source: not a regular file", "not a regular file" in proc.stderr, proc.stderr.strip())

        proc = sb.run("http://")
        check("broken URL: usage exit", proc.returncode == EXIT_USAGE, f"rc={proc.returncode} err={proc.stderr.strip()}")
        check("broken URL: clear host message", "URL has no host" in proc.stderr, proc.stderr.strip())
        proc = sb.run("file://")
        check("broken file URL: usage exit", proc.returncode == EXIT_USAGE, str(proc.returncode))

        good = sb.make_media("good.mkv")
        proc = sb.run(str(good), str(sb.media / "other-missing.mkv"))
        check("multiple sources: one bad file rejects the batch", proc.returncode == EXIT_USAGE, f"rc={proc.returncode} err={proc.stderr.strip()}")
        check("multiple sources: names the missing file", "other-missing.mkv" in proc.stderr, proc.stderr.strip())
        check("multiple sources: starts no partial playlist", len(sb.invocations()) == 0, str(sb.invocations()))

        proc = sb.run("https://example.com/a.mp4\nvolume 0")
        check("control characters: rejected", proc.returncode == EXIT_USAGE and "control characters" in proc.stderr, proc.stderr.strip())

        check("source_problem: URL with space accepted", source_problem("https://example.com/a b.mp4") is None)
        check("source_problem: unsupported text accepted as a missing path", source_problem("not-a-file") is not None)
        check("validate_sources: returns errors for every bad item",
              len(validate_sources(["", "http://", str(directory)])) == 3,
              str(validate_sources(["", "http://", str(directory)])))
        check("validate_sources: valid URL passes", validate_sources(["https://example.com/a.mp4"]) == [])


def test_config_creation_and_preservation() -> None:
    with Sandbox() as sb:
        env = {"HOME": str(sb.home), "XDG_CONFIG_HOME": str(sb.xdg_config)}
        result = prepare_vlc_config(env)
        config_dir = sb.xdg_config / "vlc"
        vlcrc = config_dir / "vlcrc"
        check("config: missing directory is created", result.created_dir and config_dir.is_dir(), str(config_dir))
        check("config: vlcrc is created", result.created_file and vlcrc.is_file() and not result.warning, f"warning={result.warning!r}")
        text = vlcrc.read_text(encoding="utf-8") if vlcrc.is_file() else ""
        check("config: audio defaults to Pulse/PipeWire", "aout=pulse" in text, text)
        check("config: subtitle language defaults to German", "sub-language=de" in text and "audio-language=de" in text, text)
        check("config: automatic subtitle lookup enabled", "sub-autodetect-file=1" in text, text)
        check("config: new file is private (0600)", stat.S_IMODE(vlcrc.stat().st_mode) == 0o600 if vlcrc.exists() else False)
        check("config: created defaults are parsed", result.settings.get("aout") == "pulse" and result.settings.get("sub-language") == "de", str(result.settings))

        client = VlcRcClient(vlc_bin=str(sb.fake_vlc), socket_path=sb.socket_path, env=sb.env)
        warning = configure_client_defaults(client, result, True)
        command = client.build_command()
        check("config: defaults from vlcrc are not duplicated on the command line", not warning and client.audio_output is None and "--aout=pulse" not in command and "--sub-language=de" not in command, str(command))

        custom = "# my own VLC settings\naout=alsa\nsub-language=fr\naudio-language=fr\nsub-autodetect-file=0\n"
        vlcrc.write_text(custom, encoding="utf-8")
        vlcrc.chmod(0o400)
        result = prepare_vlc_config(env)
        check("config: existing file is not overwritten", vlcrc.read_text(encoding="utf-8") == custom, vlcrc.read_text(encoding="utf-8"))
        check("config: existing file is not reported as new", not result.created_file and not result.created_dir and not result.warning, str(result))
        custom_client = VlcRcClient(vlc_bin=str(sb.fake_vlc), socket_path=sb.socket_path, env=sb.env)
        warning = configure_client_defaults(custom_client, result, False)
        custom_command = custom_client.build_command()
        check("config: user audio/subtitle settings win over defaults",
              not warning and custom_client.audio_output is None and custom_client.subtitle_language is None
              and custom_client.audio_language is None and custom_client.sub_autodetect is False
              and not any(arg.startswith(("--aout=", "--sub-language=", "--audio-language=", "--sub-autodetect-file")) for arg in custom_command),
              str(custom_command))

        vlcrc.chmod(0o600)
        blocked = sb.root / "blocked-config"
        blocked.write_text("not a directory\n", encoding="utf-8")
        result = prepare_vlc_config({"HOME": str(sb.home), "XDG_CONFIG_HOME": str(blocked)})
        check("config: file blocking the directory returns a warning", "not a directory" in result.warning.lower(), result.warning)
        fallback = VlcRcClient(vlc_bin=str(sb.fake_vlc), socket_path=sb.socket_path, env=sb.env)
        warning = configure_client_defaults(fallback, result, False)
        fallback_command = fallback.build_command()
        check("config: blocked config falls back to command-line defaults",
              "no PipeWire/PulseAudio server found" in warning and "--aout=dummy" in fallback_command
              and "--sub-language=de" in fallback_command and "--audio-language=de" in fallback_command
              and "--sub-autodetect-file" in fallback_command,
              f"{warning} {fallback_command}")
        with_server = VlcRcClient(vlc_bin=str(sb.fake_vlc), socket_path=sb.socket_path, env=sb.env)
        warning = configure_client_defaults(with_server, result, True)
        check("config: blocked config with an audio server uses Pulse on the command line",
              not warning and "--aout=pulse" in with_server.build_command(), str(with_server.build_command()))
        check("config: blocked path does not raise", not (blocked / "vlc/vlcrc").exists(), str(blocked))

        with mock.patch("angelvlc.core.os.open", side_effect=PermissionError(13, "Permission denied")):
            result = prepare_vlc_config({"HOME": str(sb.home), "XDG_CONFIG_HOME": str(sb.root / "readonly-config")})
        check("config: read-only directory returns a warning", "cannot create VLC config" in result.warning and "Permission denied" in result.warning, result.warning)
        check("config: read-only directory still allows defaults", not result.created_file, str(result))

        result = prepare_vlc_config({"HOME": str(sb.home), "XDG_CONFIG_HOME": ""})
        check("config: falls back to ~/.config/vlc", result.config_dir == sb.home / ".config/vlc", str(result.config_dir))


def test_to_mrl_and_special_characters() -> None:
    with Sandbox() as sb:
        spaced = sb.make_media("clip with spaces & #1 100%.mkv")
        unicode_name = sb.make_media("Übung 'quoted' [v2] (final).mkv")
        spaced_mrl = to_mrl(str(spaced))
        unicode_mrl = to_mrl(str(unicode_name))
        check("mrl: spaces become %20", spaced_mrl is not None and " " not in spaced_mrl and "%20" in spaced_mrl, str(spaced_mrl))
        check("mrl: # and % are escaped", spaced_mrl is not None and "%23" in spaced_mrl and "%25" in spaced_mrl, str(spaced_mrl))
        check("mrl: unicode is percent-encoded", unicode_mrl is not None and "%C3%9C" in unicode_mrl, str(unicode_mrl))
        check("mrl: file URI round-trips special characters", spaced_mrl == spaced.resolve().as_uri(), f"{spaced_mrl} != {spaced.resolve().as_uri()}")
        url_mrl = to_mrl("https://example.com/a b.mp4?x=1&y=2")
        check("mrl: URL spaces are encoded for the RC line", url_mrl == "https://example.com/a%20b.mp4?x=1&y=2", str(url_mrl))
        check("mrl: newline is rejected", to_mrl("https://example.com/a.mp4\nvolume 0") is None)
        check("mrl: missing local file is rejected", to_mrl(str(sb.media / "absent.mkv")) is None)
        relative = to_mrl("clip with spaces & #1 100%.mkv", cwd=sb.media)
        check("mrl: relative path resolves against cwd", relative == spaced_mrl, f"{relative} != {spaced_mrl}")


def test_core_start_command_and_playlist() -> None:
    with Sandbox() as sb:
        spaced = sb.make_media("clip with spaces & #1 100%.mkv")
        unicode_name = sb.make_media("Übung 'quoted' [v2] (final).mkv")
        url = "https://example.com/a b.mp4?x=1&y=2"
        expected_mrls = [to_mrl(url), to_mrl(str(spaced)), to_mrl(str(unicode_name))]
        client = VlcRcClient(
            vlc_bin=str(sb.fake_vlc),
            socket_path=sb.socket_path,
            env=sb.env,
            start_timeout=4.0,
            poll_interval=0.05,
        )
        started = time.monotonic()
        try:
            client.start([url, str(spaced), str(unicode_name)], volume=35)
            elapsed = time.monotonic() - started
            invocations = sb.invocations()
            check("start: fake VLC started exactly once", len(invocations) == 1, str(len(invocations)))
            argv = invocations[0] if invocations else []
            expected_args = {
                "--intf=dummy",
                "--extraintf=rc",
                f"--rc-unix={sb.socket_path}",
                "--no-video-title-show",
                "--no-qt-privacy-ask",
                "--no-qt-updates-notif",
                "--no-qt-error-dialogs",
                "--quiet",
                f"--aout={DEFAULT_AUDIO_OUTPUT}",
                f"--sub-language={DEFAULT_SUBTITLE_LANGUAGE}",
                f"--audio-language={DEFAULT_AUDIO_LANGUAGE}",
                "--sub-autodetect-file",
            }
            check("start: VLC arguments include glass, audio and subtitle defaults", expected_args.issubset(set(argv)), str(argv))
            check("start: no source paths are passed as VLC options", not any(arg == str(spaced) for arg in argv), str(argv))
            check("start: RC connection is ready before start returns", client.snapshot().connected and client.snapshot().running, str(client.snapshot()))
            check("start: all sources are sent in order", wait_until(lambda: len([c for c in sb.command_lines() if c.startswith(("clear", "add ", "enqueue "))]) >= 4, 2.0), str(sb.command_lines()))
            playlist_commands = [c for c in sb.command_lines() if c.startswith(("clear", "add ", "enqueue "))]
            expected_commands = ["clear", f"add {expected_mrls[0]}", f"enqueue {expected_mrls[1]}", f"enqueue {expected_mrls[2]}"]
            check("start: RC playlist commands use encoded MRLs", playlist_commands[:4] == expected_commands, f"{playlist_commands} != {expected_commands}")
            check("start: fake VLC arguments preserve special file MRLs", all(any(command.endswith(mrl) for command in expected_commands) for mrl in expected_mrls), str(expected_mrls))
            check("start: returns quickly", elapsed < 4.0, f"{elapsed:.2f}s")
        finally:
            client.close()
        check("start: close stops the owned fake VLC", client.snapshot().connected is False and client.snapshot().running is False)

        # A stale socket left by a crashed VLC must not block the next start.
        sb.reset_io()
        stale = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        stale.bind(str(sb.socket_path))
        stale.close()
        client = VlcRcClient(vlc_bin=str(sb.fake_vlc), socket_path=sb.socket_path, env=sb.env, start_timeout=4.0, poll_interval=0.05)
        try:
            client.start(["https://example.com/after-stale.mp4"])
            check("stale socket: replaced by a fresh VLC process", client.snapshot().connected and len(sb.invocations()) == 1, str(sb.invocations()))
        except VlcError as exc:
            check("stale socket: replaced by a fresh VLC process", False, str(exc))
        finally:
            client.close()


def test_unknown_option_fallback() -> None:
    with Sandbox() as sb:
        env = dict(sb.env)
        env["FAKE_VLC_MODE"] = "unknown-option"
        client = VlcRcClient(vlc_bin=str(sb.fake_vlc), socket_path=sb.socket_path, env=env, start_timeout=4.0, poll_interval=0.05)
        try:
            client.start(["https://example.com/fallback.mp4"])
            error = ""
        except VlcError as exc:
            error = str(exc)
        check("option fallback: start succeeds on an older/newer VLC", not error and client.snapshot().connected, error)
        invocations = sb.invocations()
        check("option fallback: first attempt uses the full command", len(invocations) == 2 and "--no-qt-privacy-ask" in invocations[0], str(invocations))
        second = invocations[1] if len(invocations) > 1 else []
        check("option fallback: retry keeps only core RC options", all(arg in second for arg in ("--intf=dummy", "--extraintf=rc", f"--rc-unix={sb.socket_path}", "--quiet")), str(second))
        check("option fallback: retry drops version-sensitive options", not any(arg.startswith(("--no-qt-", "--aout=", "--sub-language=")) for arg in second), str(second))
        check("option fallback: source still opens after retry", any(line.startswith("add https://example.com/fallback.mp4") for line in sb.command_lines()), str(sb.command_lines()))
        client.close()


def test_startup_failures_do_not_hang() -> None:
    with Sandbox() as sb:
        env = dict(sb.env)
        env["FAKE_VLC_MODE"] = "fail"
        client = VlcRcClient(vlc_bin=str(sb.fake_vlc), socket_path=sb.socket_path, env=env, start_timeout=1.5, poll_interval=0.05)
        started = time.monotonic()
        try:
            client.start()
            message = ""
        except VlcError as exc:
            message = str(exc)
        elapsed = time.monotonic() - started
        check("startup error: exit is reported", "VLC exited during startup" in message and "exit code 1" in message, message)
        check("startup error: VLC log tail is included", "synthetic startup failure" in message, message)
        check("startup error: no hang and no retry loop", elapsed < 2.0 and len(sb.invocations()) == 2, f"{elapsed:.2f}s invocations={len(sb.invocations())}")
        check("startup error: not left marked as connected", not client.snapshot().connected, str(client.snapshot()))

    with Sandbox() as sb:
        env = dict(sb.env)
        env["FAKE_VLC_MODE"] = "hang"
        client = VlcRcClient(vlc_bin=str(sb.fake_vlc), socket_path=sb.socket_path, env=env, start_timeout=0.3, poll_interval=0.05)
        started = time.monotonic()
        try:
            client.start()
            message = ""
        except VlcError as exc:
            message = str(exc)
        elapsed = time.monotonic() - started
        check("startup timeout: socket timeout is reported", "control socket did not appear" in message, message)
        check("startup timeout: bounded by start timeout", elapsed < 1.5, f"{elapsed:.2f}s")
        check("startup timeout: hung process is stopped", client._proc is None and not client.snapshot().connected, str(client.snapshot()))


def test_existing_instance_handoff() -> None:
    with Sandbox(with_display=True) as sb:
        owner = VlcRcClient(
            vlc_bin=str(sb.fake_vlc),
            socket_path=sb.socket_path,
            env=sb.env,
            start_timeout=4.0,
            poll_interval=0.05,
        )
        try:
            owner.start(["https://example.com/first.mp4"])
            check("existing: owner has one VLC process", len(sb.invocations()) == 1, str(len(sb.invocations())))
            playlist_before = [c for c in sb.command_lines() if c.startswith(("clear", "add ", "enqueue ", "volume ", "seek ", "goto ", "next", "prev", "stop", "play "))]
            proc = sb.run("https://example.com/second.mp4", timeout=8)
            check("existing: second call exits 0", proc.returncode == 0, f"rc={proc.returncode} err={proc.stderr.strip()}")
            check("existing: second call reports the running instance", "already running" in proc.stdout and "not opened" in proc.stdout, proc.stdout.strip())
            check("existing: no second VLC process is started", len(sb.invocations()) == 1, str(len(sb.invocations())))
            playlist_after = [c for c in sb.command_lines() if c.startswith(("clear", "add ", "enqueue ", "volume ", "seek ", "goto ", "next", "prev", "stop", "play "))]
            check("existing: running playlist is not modified", playlist_after == playlist_before, f"{playlist_after} != {playlist_before}")
            check("existing: owner VLC stays alive", owner._proc is not None and owner._proc.poll() is None)
            proc = sb.run(timeout=8)
            check("existing: empty second call reports the running player", proc.returncode == 0 and "already running" in proc.stdout, f"rc={proc.returncode} out={proc.stdout!r} err={proc.stderr.strip()}")
            check("existing: still one VLC process", len(sb.invocations()) == 1, str(len(sb.invocations())))
            second = VlcRcClient(vlc_bin=str(sb.fake_vlc), socket_path=sb.socket_path, env=sb.env, start_timeout=1.0)
            try:
                second.start()
                duplicate_error = ""
            except VlcError as exc:
                duplicate_error = str(exc)
            check("existing: direct core start refuses a duplicate", "already running" in duplicate_error and len(sb.invocations()) == 1, f"{duplicate_error} invocations={len(sb.invocations())}")
        finally:
            owner.close()


def test_audio_detection() -> None:
    with Sandbox() as sb:
        runtime = sb.root / "audio-runtime"
        runtime.mkdir()
        env = {"XDG_RUNTIME_DIR": str(runtime), "HOME": str(sb.home)}
        system_runtime = Path(f"/run/user/{os.getuid()}")
        system_has_audio = any((system_runtime / candidate).exists() for candidate in ("pipewire-0", "pulse/native"))
        if not system_has_audio:
            check("audio: no socket is detected", audio_server_available(env) is False)
        (runtime / "pipewire-0").write_text("", encoding="utf-8")
        check("audio: PipeWire socket is detected", audio_server_available(env) is True)
        (runtime / "pipewire-0").unlink()
        (runtime / "pulse").mkdir()
        (runtime / "pulse/native").write_text("", encoding="utf-8")
        check("audio: PulseAudio socket is detected", audio_server_available(env) is True)
        check("audio: PULSE_SERVER is detected", audio_server_available({"PULSE_SERVER": "unix:/tmp/pulse"}) is True)
        client = VlcRcClient(vlc_bin=str(sb.fake_vlc), socket_path=sb.socket_path, env=sb.env, audio_output="dummy")
        check("audio: no-server mode selects the dummy output", "--aout=dummy" in client.build_command(), str(client.build_command()))


def test_no_gtk_error_path() -> None:
    with Sandbox(with_display=True) as sb:
        fake_gi = sb.root / "fake-gi" / "gi"
        fake_gi.mkdir(parents=True)
        (fake_gi / "__init__.py").write_text("raise ImportError('simulated missing PyGObject')\n", encoding="utf-8")
        clip = sb.make_media("clip with spaces & #1.mkv")
        env = {"PYTHONPATH": str(fake_gi.parent)}
        proc = sb.run(str(clip), extra_env=env, timeout=10)
        check("no GTK: exits with runtime code instead of a crash", proc.returncode == EXIT_RUNTIME, f"rc={proc.returncode} out={proc.stdout!r} err={proc.stderr.strip()}")
        check("no GTK: clear message with package names", "GTK 3 and PyGObject are required" in proc.stderr and "python-gobject" in proc.stderr and "gtk3" in proc.stderr, proc.stderr.strip())
        check("no GTK: no traceback", "Traceback" not in proc.stderr, proc.stderr.strip())
        check("no GTK: no VLC process is started without a UI", len(sb.invocations()) == 0, str(sb.invocations()))
        check("no GTK: no VLC config or socket is created", not (sb.xdg_config / "vlc").exists() and not sb.socket_path.exists(), str(sb.xdg_config))


def test_glass_rules_unchanged() -> None:
    rules = HYPR_RULES.read_text(encoding="utf-8")
    glass = LUA_GLASS.read_text(encoding="utf-8")
    check("hyprland: VLC video glass rule still has blur, scale rounding and scale opacity",
          'name  = "angelos-vlc-glass"' in rules and "blur     = true" in rules and "rounding = glass.window_radius" in rules and "opacity  = glass.opacity_shell" in rules
          and "window_radius = 12" in glass and 'opacity_shell = "0.86 override 0.82 override 1.0 override"' in glass,
          "angelos-vlc-glass rule changed")
    check("hyprland: AngelOS VLC controller glass rule still floats, centers and blurs",
          'name  = "angelos-angel-vlc-glass"' in rules and "float    = true" in rules and "center   = true" in rules and "blur     = true" in rules and "opacity  = glass.opacity_shell" in rules,
          "angelos-angel-vlc-glass rule changed")


def main() -> int:
    tests = (
        test_help_version_and_arguments,
        test_missing_vlc,
        test_sources_and_display,
        test_config_creation_and_preservation,
        test_to_mrl_and_special_characters,
        test_core_start_command_and_playlist,
        test_unknown_option_fallback,
        test_startup_failures_do_not_hang,
        test_existing_instance_handoff,
        test_audio_detection,
        test_no_gtk_error_path,
        test_glass_rules_unchanged,
    )
    for test in tests:
        print(f"-- {test.__name__}")
        try:
            test()
        except Exception as exc:  # keep one broken test from hiding the rest
            FAILURES_GLOBAL = globals()["FAILURES"]
            globals()["FAILURES"] = FAILURES_GLOBAL + 1
            print(f"FAIL {test.__name__}: crashed: {exc!r}")
    print(f"\n{TOTAL} checks, {FAILURES} failures")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())
