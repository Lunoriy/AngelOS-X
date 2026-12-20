"""Scenes captured from the booted AngelOS! live system in QEMU."""
from __future__ import annotations

import base64
import gzip
import re
import shlex
import time
from pathlib import Path

from qemu_smoke.vm import Guest

from .report import ShotReport
from .session import HyprSession, headless_fallback

BOOT_FRAME_INTERVAL = 5.0
MAX_BOOT_FRAMES = 16

DESKTOP_SCENES = (
    "shell (kitty)",
    "desktop (top bar)",
    "terminal (glass, kitty + blur)",
    "tiling (multiple windows)",
    "control center (bar dropdown)",
    "app launcher (SUPER+Space)",
    "Firefox",
    "Yazi file manager",
    "image viewer (mpv)",
    "settings (angel settings)",
    "Angel Player (glass, angelvd)",
    "AngelOS VLC (glass controller)",
    "AngelVD TUI (angelVD)",
)

INSTALLER_SCENES = (
    "boot splash (static AngelBoot, angelos.boot=installer)",
    "installer screen (angelos.boot=installer, tty1)",
)

OPTIONAL_SCENES = (
    ("installer extra packages screen",
     "the extra package picker needs keyboard input in the installer; "
     "the first installer screen is captured"),
    ("shutdown screen",
     "AngelOS! has no separate shutdown screen; power actions are in the control center"),
)

# Finder for a real playback clip in the live profile (test clip first, then
# the bundled video assets). Empty output means an empty playlist is shown.
TEST_CLIP_CMD = (
    "find /usr/share/angelos /home/angel/Videos /home/angel/Music "
    "-maxdepth 3 -type f \\( -iname '*.mp4' -o -iname '*.webm' -o -iname '*.mkv' "
    "-o -iname '*.avi' -o -iname '*.mov' -o -iname '*.ogg' -o -iname '*.oga' "
    "-o -iname '*.mp3' \\) 2>/dev/null | sort | head -n1"
)

GLASS_TERMINAL_SCRIPT = """#!/bin/sh
exec kitty --title GlassTerminal -e sh -c "angel status 2>&1; printf '\\n\\nLiquid glass terminal: kitty opacity + Hyprland blur over the wallpaper.\\n'; sleep 90"
"""
GLASS_TERMINAL_PATH = "/tmp/angelos-glass-terminal.sh"
VLC_LAUNCH_PATH = "/tmp/angelos-vlc-launch.sh"
BOOT_SPLASH_MARKERS = (
    r"angelbootd|AngelBoot|angelos-bootmode|systemd-udev-trigger|Reached target"
)


def _write_guest_file(guest, path: str, content: str) -> None:
    """Write an executable file in the guest in small serial-safe chunks."""
    encoded = base64.b64encode(gzip.compress(content.encode("utf-8"))).decode("ascii")
    b64_path = "/tmp/.angelos-upload.b64"
    gz_path = "/tmp/.angelos-upload.gz"
    quoted_path = shlex.quote(path)
    guest.run(f"rm -f {b64_path} {gz_path}", 20)
    for offset in range(0, len(encoded), 1200):
        chunk = shlex.quote(encoded[offset:offset + 1200])
        status, output = guest.run(f"printf '%s' {chunk} >> {b64_path}", 30)
        if status != 0:
            raise RuntimeError(f"could not upload {path} in guest: {output[:240]}")
    status, output = guest.run(
        f"base64 -d {b64_path} > {gz_path} && gzip -dc {gz_path} > {quoted_path} && "
        f"chmod 755 {quoted_path} && rm -f {b64_path} {gz_path}", 30)
    if status != 0:
        raise RuntimeError(f"could not write {path} in guest: {output[:240]}")


def _find_test_clip(guest) -> str:
    """Return a playable clip path from the live profile, or an empty string."""
    try:
        _status, output = guest.run(TEST_CLIP_CMD, 30)
    except Exception:
        return ""
    for line in output.splitlines():
        candidate = line.strip()
        if candidate.startswith("/"):
            return candidate
    return ""


def _record_image(report: ShotReport, capture, scene: str, saved: str) -> None:
    """Add a captured file and its checked PNG metadata to the manifest."""
    report.add_image(scene, saved, getattr(capture, "last_info", None))


def _scene_shot(capture, report: ShotReport, scene: str, filename: str,
                detail: str) -> str | None:
    try:
        saved = capture.capture(filename)
    except Exception as exc:  # screenshot errors become scene failures
        report.fail(scene, f"{detail}; capture failed: {exc}")
        return None
    _record_image(report, capture, scene, saved)
    report.add("PASS", scene, detail, files=[saved])
    return saved


def capture_boot_display(vm, capture, report: ShotReport, timeout: float) -> bool:
    """Wait for the kernel and capture frames while the system boots."""
    if not vm.wait_for(r"Linux version \d", min(timeout, 420)):
        report.fail("boot/kernel", "no 'Linux version' line on the serial console", fatal=True)
        return False
    match = re.search(r"Linux version \d[^\r\n]*", vm.text())
    report.add("PASS", "boot/kernel", match.group(0) if match else "Linux kernel started")

    files: list[str] = []
    capture_failed = False

    def take_frame() -> None:
        nonlocal capture_failed
        if capture_failed:
            return
        try:
            saved = capture.capture(f"boot-{len(files) + 1:02d}.png")
            files.append(saved)
            _record_image(report, capture, "boot display (splash/video frames)", saved)
        except Exception as exc:
            capture_failed = True
            report.fail("boot display frame", str(exc))

    take_frame()
    deadline = time.time() + min(timeout, 900)
    next_shot = time.time() + BOOT_FRAME_INTERVAL
    login_seen = False
    while time.time() < deadline:
        if re.search(r"login: ", vm.text()):
            login_seen = True
            break
        proc = getattr(vm, "proc", None)
        if proc is not None and proc.poll() is not None:
            break
        if time.time() >= next_shot and len(files) < MAX_BOOT_FRAMES:
            take_frame()
            next_shot = time.time() + BOOT_FRAME_INTERVAL
        time.sleep(0.4)
    if files and not login_seen:
        take_frame()

    if files:
        report.add(
            "PASS", "boot display (splash/video frames)",
            f"{len(files)} frame(s) captured before the login prompt; "
            "inspect them to choose the boot-splash/video frame",
            files=files,
        )
    else:
        report.add("FAIL", "boot display (splash/video frames)",
                   "no boot frame could be captured")
    if login_seen:
        report.add("PASS", "boot/login prompt", "login prompt seen on ttyS0")
    else:
        report.add("WARN", "boot/login prompt",
                   "login prompt not seen before the timeout (trying login anyway)")
    return True


def _add_optional_skips(report: ShotReport) -> None:
    for name, detail in OPTIONAL_SCENES:
        report.add("SKIP", name, detail)


def _skip_desktop_scenes(report: ShotReport, reason: str) -> None:
    for scene in DESKTOP_SCENES:
        report.add("SKIP", scene, reason)


def run_desktop_scenes(guest, vm, capture, report: ShotReport) -> None:
    """Check the Hyprland session and capture the desktop scenes."""
    _status, hypr_proc = guest.run("pgrep -a Hyprland 2>/dev/null || true", 30)
    if not hypr_proc.strip():
        report.add("WARN", "hyprland/session", "Hyprland not running after tty1 autologin")
        try:
            saved = capture.capture("tty1-no-hyprland.png")
            _record_image(report, capture, "tty1 fallback display", saved)
            report.add("PASS", "tty1 fallback display",
                       "captured the QEMU display without a Hyprland session",
                       files=[saved])
        except Exception as exc:
            report.fail("tty1 fallback display", str(exc))
        ok, detail = headless_fallback(guest)
        report.add("PASS" if ok else "FAIL", "hyprland/headless fallback", detail)
        _skip_desktop_scenes(
            report,
            "no visible Hyprland session on the QEMU display; "
            "the headless fallback has no screendump output",
        )
        _add_optional_skips(report)
        return

    session = HyprSession(guest, vm)
    if not session.connect(90):
        report.fail("hyprland/socket",
                    "Hyprland runs but hyprctl monitors/socket did not answer within 90 s")
        try:
            saved = capture.capture("desktop-no-socket.png")
            _record_image(report, capture, "hyprland/display", saved)
            report.add("PASS", "hyprland/display",
                       "captured the QEMU display while the session was not reachable",
                       files=[saved])
        except Exception as exc:
            report.fail("hyprland/display", str(exc))
        _skip_desktop_scenes(report, "hyprctl socket did not answer")
        _add_optional_skips(report)
        return

    report.add("PASS", "hyprland/session",
               f"signature {session.signature}, display {session.width}x{session.height}")

    # ---------------- shell (kitty) ------------------------------------------
    session.dispatch("workspace 1")
    time.sleep(1.5)
    address = session.find_client("class: kitty", "title: kitty")
    if not address:
        session.exec_cmd("kitty")
        address = session.wait_for_client("class: kitty", "title: kitty", timeout=20)
    if address:
        time.sleep(2.0)
        _scene_shot(capture, report, "shell (kitty)", "shell.png",
                    f"kitty window {address} on workspace 1")
        # Move the autostarted terminal away so the desktop scene is clean.
        session.dispatch(f"movetoworkspacesilent 10,address:{address}")
        time.sleep(0.8)
    else:
        report.fail("shell (kitty)", "no kitty window appeared in the Hyprland session")

    # ---------------- desktop / top bar --------------------------------------
    session.dispatch("workspace 1")
    time.sleep(1.0)
    _scene_shot(capture, report, "desktop (top bar)", "desktop.png",
                "workspace 1 without windows (top bar with centred clock and wallpaper)")

    # ---------------- terminal (glass, kitty + blur) -------------------------
    session.dispatch("workspace 5")
    time.sleep(0.8)
    glass_error = ""
    address = None
    try:
        _write_guest_file(guest, GLASS_TERMINAL_PATH, GLASS_TERMINAL_SCRIPT)
        session.exec_cmd(GLASS_TERMINAL_PATH)
        address = session.wait_for_client("glassterminal", timeout=25)
    except Exception as exc:
        glass_error = str(exc)
    if address:
        _status, glass_cfg = guest.run(
            "grep -hE '^[[:space:]]*(background_opacity|dynamic_background_opacity)' "
            "/home/angel/.config/kitty/kitty.conf "
            "/home/angel/.config/kitty/angel-opacity.conf 2>/dev/null | tr '\\n' ' '",
            20)
        time.sleep(2.0)
        _scene_shot(
            capture, report, "terminal (glass, kitty + blur)", "terminal-glass.png",
            f"kitty window {address} on workspace 5 (glass config: "
            f"{glass_cfg.strip()[:120] or 'opacity from kitty config'})")
    else:
        report.fail("terminal (glass, kitty + blur)",
                    "glass kitty window did not appear"
                    + (f": {glass_error}" if glass_error else ""))
    session.dispatch("workspace 1")
    time.sleep(0.6)

    # ---------------- tiling (multiple windows) ------------------------------
    session.dispatch("workspace 7")
    time.sleep(0.8)
    tile_windows = (
        ("Tiling-shell", "kitty --class angel-tile --title Tiling-shell -e zsh -i"),
        ("Tiling-monitor", "kitty --class angel-tile --title Tiling-monitor -e btop"),
        ("Tiling-files",
         "kitty --class angel-tile --title Tiling-files -e yazi /usr/share/angelos"),
    )
    tiled: list[tuple[str, str]] = []
    for title, command in tile_windows:
        try:
            session.exec_cmd(command)
            address = session.wait_for_client(f"title: {title.lower()}", timeout=25)
        except Exception:
            address = None
        if address:
            tiled.append((title, address))
    if len(tiled) >= 2:
        time.sleep(2.5)
        _scene_shot(
            capture, report, "tiling (multiple windows)", "tiling.png",
            f"{len(tiled)} tiled windows on workspace 7: "
            + ", ".join(title for title, _addr in tiled))
    else:
        report.fail(
            "tiling (multiple windows)",
            f"only {len(tiled)} of {len(tile_windows)} tiled windows appeared "
            "on workspace 7")
    session.dispatch("workspace 1")
    time.sleep(0.6)

    # ---------------- control center (bar dropdown) --------------------------
    opened_at: tuple[int, int] | None = None
    for offset in (30, 60, 90, 130, 180, 240):
        x = max(10, session.width - offset)
        y = 20
        session.click(x, y)
        if session.wait_for_layer("angelos-control", 4):
            opened_at = (x, y)
            break
        session.sendkey("esc")
        time.sleep(0.3)
    if opened_at:
        time.sleep(1.0)
        _scene_shot(capture, report, "control center (bar dropdown)",
                    "control-center.png",
                    f"opened by clicking the top bar at ({opened_at[0]}, {opened_at[1]})")
        session.sendkey("esc")
        time.sleep(0.6)
    else:
        report.fail("control center (bar dropdown)",
                    "clicking the top bar did not open the angelos-control layer")

    # ---------------- app launcher (SUPER+Space) -----------------------------
    session.sendkey("meta_l-spc")
    opened = session.wait_for_layer("angelos-launcher", 4)
    via = "SUPER+Space key event"
    if not opened:
        session.exec_cmd("angel-launcher")
        opened = session.wait_for_layer("angelos-launcher", 8)
        via = "hyprctl dispatch exec angel-launcher (key event was not delivered)"
    if opened:
        time.sleep(1.0)
        _scene_shot(capture, report, "app launcher (SUPER+Space)",
                    "app-launcher.png", f"opened via {via}")
        session.sendkey("esc")
        time.sleep(0.6)
    else:
        report.fail("app launcher (SUPER+Space)",
                    "angelos-launcher layer did not open")

    # ---------------- Firefox ------------------------------------------------
    session.dispatch("workspace 8")
    time.sleep(0.8)
    firefox_error = ""
    address = None
    try:
        theme_script = Path(__file__).resolve().parents[2] / (
            "packages/angelos-suite/rootfs/usr/local/bin/angel-firefox-theme")
        _write_guest_file(guest, "/tmp/angel-firefox-theme",
                          theme_script.read_text(encoding="utf-8"))
        setup = (
            "export XDG_CONFIG_HOME=\"$HOME/.config\"; "
            "pkill -f '[a]ngel-launcher' 2>/dev/null || true; "
            "pkill -f 'launcher_ui.py' 2>/dev/null || true; "
            "rm -rf \"$HOME/.config/mozilla/firefox\" \"$HOME/.mozilla/firefox\"; "
            "/tmp/angel-firefox-theme on; "
            "printf 'FIREFOX_BIN='; command -v firefox || true; "
            "printf 'FIREFOX_REAL='; readlink -f \"$(command -v firefox)\" || true; "
            "printf 'FIREFOX_VERSION='; firefox --version 2>&1 | head -n1 || true; "
            "printf 'PROFILES_INI\\n'; cat \"$HOME/.config/mozilla/firefox/profiles.ini\" 2>/dev/null || true; "
            "printf 'STATUS='; /tmp/angel-firefox-theme status 2>&1 | head -n1 || true"
        )
        _status, setup_out = guest.run(setup, 90)
        report.findings["Firefox theme setup"] = setup_out.splitlines()[-30:]
        report.add("WARN" if "STATUS=AngelOS Glass: on" not in setup_out else "PASS",
                   "firefox/theme setup",
                   " | ".join(line.strip() for line in setup_out.splitlines()[-12:] if line.strip())[:600])
        # Make sure the wallpaper is visible behind the glass chrome even when
        # the earlier desktop autostart timed out.
        session.exec_cmd("angelbg start")
        time.sleep(5.0)
        session.exec_cmd(
            "env MOZ_ENABLE_WAYLAND=1 LIBGL_ALWAYS_SOFTWARE=1 firefox about:blank")
        address = session.wait_for_client("class: firefox", "firefox", timeout=240)
    except Exception as exc:
        firefox_error = str(exc)
    if address:
        time.sleep(5.0)
        _status, profile_out = guest.run(
            "printf 'HOME=%s\\n' \"$HOME\"; "
            "printf 'INI=\\n'; cat \"$HOME/.config/mozilla/firefox/profiles.ini\" 2>/dev/null || true; "
            "printf 'DIRS=\\n'; find \"$HOME/.config/mozilla/firefox\" -maxdepth 1 -mindepth 1 -printf '%f\\n' 2>/dev/null | sort; "
            "printf 'GLASS_LOCK='; "
            "if [ -e \"$HOME/.config/mozilla/firefox/angelos-glass/lock\" ] || "
            "[ -e \"$HOME/.config/mozilla/firefox/angelos-glass/.parentlock\" ]; "
            "then echo yes; else echo no; fi; "
            "printf 'DEFAULT_RELEASE='; "
            "if [ -d \"$HOME/.config/mozilla/firefox/*.default-release\" ]; then echo yes; else echo no; fi; "
            "printf 'PROCS=\\n'; pgrep -af '[f]irefox' | head -n 4 || true",
            30)
        report.findings["Firefox live profile check"] = profile_out.splitlines()[-40:]
        ini_ok = (
            "[Install" in profile_out
            and "Default=angelos-glass" in profile_out
            and "Locked=1" in profile_out
            and "DEFAULT_RELEASE=no" in profile_out
            and "GLASS_LOCK=yes" in profile_out
        )
        if ini_ok:
            report.add("PASS", "firefox/profile",
                       "live Firefox used the angelos-glass profile from profiles.ini "
                       "(Install section active, Locked=1, no default-release profile)")
        else:
            report.add("WARN", "firefox/profile",
                       "live Firefox profile check needs review; see Firefox live profile check")
        _scene_shot(capture, report, "Firefox", "firefox.png",
                    f"Firefox window {address} on workspace 8 (about:blank, angelos-glass profile)")
        session.dispatch(f"movetoworkspacesilent 10,address:{address}")
    else:
        _status, procs = guest.run(
            "pgrep -af firefox 2>/dev/null | head -n 3 || true; "
            "printf '\\nINI\\n'; cat \"$HOME/.config/mozilla/firefox/profiles.ini\" 2>/dev/null || true; "
            "printf '\\nFILES\\n'; find \"$HOME/.config/mozilla/firefox\" -maxdepth 2 -printf '%p\\n' 2>/dev/null | head -n 30; "
            "printf '\\nLOG\\n'; tail -n 20 /tmp/firefox.log 2>/dev/null || true", 30)
        report.fail("Firefox",
                    "no visible Firefox window (process: "
                    f"{procs.strip()[:900] or 'none'}"
                    + (f"; {firefox_error}" if firefox_error else "") + ")")
    session.dispatch("workspace 1")
    time.sleep(0.6)

    # ---------------- Angel Player (glass, angelvd) -------------------------
    session.dispatch("workspace 2")
    time.sleep(0.8)
    session.sendkey("meta_l-alt_l-v")
    address = session.wait_for_client("angelvd", "angel player", timeout=8)
    via = "SUPER+Alt+V key event"
    if not address:
        session.exec_cmd("angelvd")
        address = session.wait_for_client("angelvd", "angel player", timeout=15)
        via = "hyprctl dispatch exec angelvd (key event was not delivered)"
    if address:
        time.sleep(2.5)
        _scene_shot(capture, report, "Angel Player (glass, angelvd)",
                    "angelplayer.png", f"window {address} via {via}")
    else:
        _status, procs = guest.run("pgrep -af 'angelvd|angel glass' 2>/dev/null || true", 20)
        report.fail("Angel Player (glass, angelvd)",
                    "no visible angelvd window (process: "
                    f"{procs.strip()[:160] or 'none'})")
    session.dispatch("workspace 1")
    time.sleep(0.6)

    # ---------------- AngelOS VLC (glass controller) -------------------------
    session.dispatch("workspace 6")
    time.sleep(0.8)
    clip = _find_test_clip(guest)
    vlc_launch = "exec angel vlc" + (f" {shlex.quote(clip)}" if clip else "")
    vlc_error = ""
    address = None
    try:
        _write_guest_file(guest, VLC_LAUNCH_PATH,
                          "#!/bin/sh\n" + vlc_launch + "\n")
        session.exec_cmd(VLC_LAUNCH_PATH)
        address = session.wait_for_client("angel-vlc", "title: AngelOS VLC", timeout=30)
    except Exception as exc:
        vlc_error = str(exc)
    if address:
        time.sleep(3.5 if clip else 1.5)
        session.dispatch("focuswindow class:angel-vlc")
        time.sleep(0.4)
        session.sendkey("l")  # L toggles the playlist panel in the controller
        time.sleep(1.0)
        source = f"test clip {clip}" if clip else (
            "empty playlist (no test clip found in profile assets)")
        _scene_shot(capture, report, "AngelOS VLC (glass controller)", "angel-vlc.png",
                    f"controller window {address} on workspace 6; {source}")
    else:
        _status, procs = guest.run(
            "pgrep -af 'angel[-]vlc|angelos/angelvlc|[v]lc' 2>/dev/null | head -n 3", 20)
        report.fail("AngelOS VLC (glass controller)",
                    "no visible angel-vlc controller window (process: "
                    f"{procs.strip()[:160] or 'none'}"
                    + (f"; {vlc_error}" if vlc_error else "") + ")")
    session.dispatch("workspace 1")
    time.sleep(0.6)

    # ---------------- AngelVD TUI ------------------------------------------
    session.dispatch("workspace 3")
    time.sleep(0.8)
    session.exec_cmd("kitty --title AngelVD-TUI -e angelVD")
    address = session.wait_for_client("AngelVD-TUI", timeout=20)
    if address:
        time.sleep(2.5)
        _scene_shot(capture, report, "AngelVD TUI (angelVD)", "angelvd.png",
                    f"kitty window {address} running angelVD")
    else:
        report.fail("AngelVD TUI (angelVD)", "no kitty window with title AngelVD-TUI appeared")
    session.dispatch("workspace 1")
    time.sleep(0.6)

    # ---------------- Yazi file manager -------------------------------------
    session.dispatch("workspace 4")
    time.sleep(0.8)
    yazi_error = ""
    address = None
    try:
        session.exec_cmd("angel-files /usr/share/angelos")
        address = session.wait_for_client(
            "class: angel-files", "angelos! files", timeout=30)
    except Exception as exc:
        yazi_error = str(exc)
    if address:
        time.sleep(2.5)
        _scene_shot(capture, report, "Yazi file manager", "yazi.png",
                    f"angel-files (Yazi) window {address} on workspace 4 "
                    "showing /usr/share/angelos")
    else:
        _status, procs = guest.run(
            "pgrep -af '[y]azi' 2>/dev/null | head -n 3 || true", 20)
        report.fail("Yazi file manager",
                    "no visible angel-files (Yazi) window (process: "
                    f"{procs.strip()[:160] or 'none'}"
                    + (f"; {yazi_error}" if yazi_error else "") + ")")
    session.dispatch("workspace 1")
    time.sleep(0.6)

    # ---------------- image viewer (mpv) -------------------------------------
    session.dispatch("workspace 8")
    time.sleep(0.8)
    image_path = "/usr/share/angelos/backgrounds/angelos-auriel.jpg"
    image_error = ""
    address = None
    try:
        session.exec_cmd(
            "mpv --no-terminal --force-window=yes --keep-open=yes "
            "--image-display-duration=inf --title=AngelOS-Image-Viewer "
            f"-- {image_path}")
        address = session.wait_for_client(
            "class: mpv", "angelos-image-viewer", timeout=30)
    except Exception as exc:
        image_error = str(exc)
    if address:
        time.sleep(2.5)
        _scene_shot(
            capture, report, "image viewer (mpv)", "image-viewer.png",
            f"mpv image window {address} on workspace 8 showing {image_path}; "
            "the live ISO has no separate image viewer app")
        session.dispatch(f"movetoworkspacesilent 10,address:{address}")
    else:
        _status, procs = guest.run(
            "pgrep -af mpv 2>/dev/null | head -n 3 || true", 20)
        report.fail("image viewer (mpv)",
                    "no visible mpv image window (process: "
                    f"{procs.strip()[:160] or 'none'}"
                    + (f"; {image_error}" if image_error else "") + ")")
    session.dispatch("workspace 1")
    time.sleep(0.6)

    # ---------------- settings (angel settings) ------------------------------
    session.dispatch("workspace 9")
    time.sleep(0.8)
    settings_error = ""
    address = None
    try:
        session.exec_cmd("kitty --title AngelOS-Settings -e angel settings")
        address = session.wait_for_client(
            "title: angelos-settings", "angelos! settings", timeout=30)
    except Exception as exc:
        settings_error = str(exc)
    if address:
        time.sleep(2.5)
        _scene_shot(capture, report, "settings (angel settings)", "settings.png",
                    f"kitty window {address} running angel settings on workspace 9")
    else:
        _status, procs = guest.run(
            "pgrep -af 'angel[-]settings|settings_ui' 2>/dev/null | head -n 3 || true", 20)
        report.fail("settings (angel settings)",
                    "no visible angel settings window (process: "
                    f"{procs.strip()[:160] or 'none'}"
                    + (f"; {settings_error}" if settings_error else "") + ")")
    session.dispatch("workspace 1")
    time.sleep(0.6)

    _add_optional_skips(report)


def capture_installer_display(vm, capture, report: ShotReport, timeout: float) -> None:
    """Boot check helper for the installer mode: splash frame and tty1 screen.

    The caller boots a second VM with angelos.boot=installer. That mode keeps
    the static AngelBoot DRM splash (boot video is skipped for installer and
    recovery), then starts the offline installer on tty1. The serial console
    is used only to verify the boot mode and to wait until the splash overlay
    is gone before the installer screen is captured.
    """
    splash_scene, installer_scene = INSTALLER_SCENES
    if not vm.wait_for(r"Linux version \d", min(timeout, 420)):
        report.fail(splash_scene, "no 'Linux version' line on the serial console")
        report.fail(installer_scene, "installer boot did not reach the kernel")
        return

    marker = vm.wait_for(BOOT_SPLASH_MARKERS, min(timeout, 240))
    if marker:
        time.sleep(2.0)
        _scene_shot(
            capture, report, splash_scene, "boot-splash.png",
            "static AngelBoot DRM splash with angelos.boot=installer "
            "(boot video is skipped in installer/recovery mode)")
    else:
        try:
            saved = capture.capture("boot-splash.png")
            _record_image(report, capture, splash_scene, saved)
            report.fail(splash_scene,
                        "no boot splash/userspace marker seen on the serial console",
                        files=[saved])
        except Exception as exc:
            report.fail(splash_scene, f"no splash marker and capture failed: {exc}")

    if not vm.wait_for(r"login: ", min(timeout, 600)):
        report.fail("installer serial login",
                    "no serial login prompt during the installer boot")
        _scene_shot(capture, report, installer_scene, "installer.png",
                    "captured without serial verification")
        return

    guest = Guest(vm, report)
    if not guest.login():
        report.fail("installer serial login",
                    "could not log in as angel on ttyS0 during the installer boot")
        _scene_shot(capture, report, installer_scene, "installer.png",
                    "captured without installer process verification")
        return
    report.add("PASS", "installer serial login", "logged in as angel on ttyS0")

    _status, info = guest.run(
        "printf 'MODE='; cat /run/angelos/mode 2>/dev/null || echo unknown; "
        "printf 'SPLASH_PATH='; angel-boot-video --mode 2>/dev/null || echo unknown; "
        "printf 'INSTALLER='; pgrep -af '[a]ngelos-install' | head -n 1 || true", 30)
    values = {}
    for line in info.splitlines():
        for key in ("MODE=", "SPLASH_PATH=", "INSTALLER="):
            if line.startswith(key):
                values[key[:-1]] = line[len(key):].strip()
    if values.get("MODE") == "installer":
        report.add("PASS", "installer boot mode",
                   "angelos.boot=installer active (/run/angelos/mode=installer)")
    else:
        report.fail("installer boot mode",
                    f"/run/angelos/mode is {values.get('MODE', 'unknown')!r}; "
                    "expected 'installer'")
    if values.get("SPLASH_PATH") == "splash":
        report.add("PASS", "boot splash path",
                   "angel-boot-video --mode reports 'splash' for installer mode")
    else:
        report.fail("boot splash path",
                    f"angel-boot-video --mode is {values.get('SPLASH_PATH', 'unknown')!r}; "
                    "expected 'splash'")

    # The static splash overlay exits on its own timeout (or when the boot is
    # complete). Wait until the daemon is gone so it does not cover tty1.
    deadline = time.time() + 65
    while time.time() < deadline:
        _st, running = guest.run("pgrep -x angelbootd || true", 15)
        if not running.strip():
            break
        time.sleep(3.0)
    else:
        report.add("WARN", "boot splash overlay",
                   "angelbootd is still running after 65 s; installer capture may be covered")
    time.sleep(2.0)

    installer_proc = values.get("INSTALLER", "")
    if not installer_proc:
        _st, procs = guest.run("pgrep -af '[a]ngelos-install' | head -n 2 || true", 15)
        installer_proc = procs.strip().splitlines()[0] if procs.strip() else ""
    if installer_proc:
        _scene_shot(
            capture, report, installer_scene, "installer.png",
            "tty1 installer screen after the static splash cleared "
            f"({installer_proc[:120]})")
    else:
        saved = None
        try:
            saved = capture.capture("installer.png")
            _record_image(report, capture, installer_scene, saved)
        except Exception as exc:
            report.fail(installer_scene,
                        f"installer process not found and capture failed: {exc}")
            return
        report.fail(installer_scene,
                    "installer process not found in the guest; display captured anyway",
                    files=[saved])
