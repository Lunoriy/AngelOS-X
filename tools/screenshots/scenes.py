"""Scenes captured from the booted AngelOS! live system in QEMU."""
from __future__ import annotations

import re
import time

from .report import ShotReport
from .session import HyprSession, headless_fallback

BOOT_FRAME_INTERVAL = 5.0
MAX_BOOT_FRAMES = 16

DESKTOP_SCENES = (
    "desktop (top bar)",
    "shell (kitty)",
    "control center (bar dropdown)",
    "app launcher (SUPER+Space)",
    "Angel Player (glass, angelvd)",
    "AngelVD TUI (angelVD)",
    "Yazi file manager",
)

OPTIONAL_SCENES = (
    ("installer / extra packages screen",
     "interactive installer flow is not driven automatically; "
     "boot mode installer shows it on tty1"),
    ("shutdown screen",
     "AngelOS! has no separate shutdown screen; power actions are in the control center"),
)


def _scene_shot(capture, report: ShotReport, scene: str, filename: str,
                detail: str) -> str | None:
    try:
        saved = capture.capture(filename)
    except Exception as exc:  # screenshot errors become scene failures
        report.fail(scene, f"{detail}; capture failed: {exc}")
        return None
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
            files.append(capture.capture(f"boot-{len(files) + 1:02d}.png"))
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

    # ---------------- desktop / top bar --------------------------------------
    session.dispatch("workspace 1")
    time.sleep(1.5)
    _scene_shot(capture, report, "desktop (top bar)", "desktop.png",
                "workspace 1 after login (top bar and background)")

    # ---------------- shell (kitty) ------------------------------------------
    address = session.find_client("class: kitty", "title: kitty")
    if not address:
        session.exec_cmd("kitty")
        address = session.wait_for_client("class: kitty", "title: kitty", timeout=20)
    if address:
        time.sleep(2.0)
        _scene_shot(capture, report, "shell (kitty)", "shell.png",
                    f"kitty window {address} on workspace 1")
    else:
        report.fail("shell (kitty)", "no kitty window appeared in the Hyprland session")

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
    session.exec_cmd("kitty --title AngelOS-Files -e yazi")
    address = session.wait_for_client("AngelOS-Files", timeout=20)
    if address:
        time.sleep(2.5)
        _scene_shot(capture, report, "Yazi file manager", "yazi.png",
                    f"kitty window {address} running yazi")
    else:
        report.fail("Yazi file manager", "no kitty window with title AngelOS-Files appeared")
    session.dispatch("workspace 1")
    time.sleep(0.6)

    _add_optional_skips(report)
