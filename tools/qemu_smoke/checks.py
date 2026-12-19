"""Live-system checks executed inside the booted AngelOS! guest via serial."""
from __future__ import annotations

import re

from .result import Result, extract_key_lines
from .vm import Guest, QemuVm


def run_checks(guest: Guest, vm: QemuVm, result: Result, mode: str) -> None:
    """Run all shell checks, dmesg/journal scan and the Hyprland check."""
    _status, sysinfo = guest.run("hostname; id; uname -r; cat /proc/cmdline", 60)
    result.findings["Guest identity"] = sysinfo.splitlines()
    if re.search(r"^angelos$", sysinfo, re.M):
        result.add("PASS", "guest/hostname", "angelos")
    else:
        result.fail("guest/hostname", "expected 'angelos' in: " + sysinfo[:200])
    if re.search(r"uid=\d+\(angel\)", sysinfo):
        result.add("PASS", "guest/user", "angel")
    else:
        result.fail("guest/user", "not user angel: " + sysinfo[:200])
    m = re.search(r"angelos\.boot=([A-Za-z0-9_-]+)", sysinfo)
    if m and m.group(1) == mode:
        result.add("PASS", "guest/cmdline", f"angelos.boot={m.group(1)}")
    else:
        result.fail("guest/cmdline",
                    f"expected angelos.boot={mode}, got {m.group(1) if m else 'none'}")

    _s, mode_out = guest.run("cat /run/angelos/mode 2>/dev/null || true", 30)
    if mode_out.strip() == mode:
        result.add("PASS", "angelboot/mode", f"/run/angelos/mode={mode_out.strip()}")
    else:
        result.add("WARN", "angelboot/mode",
                   f"/run/angelos/mode is '{mode_out.strip()}' (expected {mode})")

    _s, timeline = guest.run(
        "cat /run/angelos/boot.timeline 2>/dev/null | tail -n 20; "
        "test -e /run/angelos/boot-complete && echo 'boot-complete present' || true", 30)
    if timeline.strip():
        result.findings["AngelBoot timeline"] = timeline.splitlines()[-25:]

    _s, tools = guest.run(
        "for c in angel kitty Hyprland zsh angelboot angel-session angelbootd; do "
        "printf '%s=%s\\n' \"$c\" \"$(command -v $c || echo MISSING)\"; done; "
        "ls -la /Wings/Mai 2>&1", 60)
    result.findings["Tools and /Wings/Mai"] = tools.splitlines()
    for tool in ("angel", "kitty", "Hyprland", "zsh"):
        if re.search(rf"^{tool}=/", tools, re.M):
            result.add("PASS", f"tool/{tool}", "present")
        else:
            result.fail(f"tool/{tool}", "missing in live system")
    if "README.md" in tools or re.search(r"\bmai\b", tools):
        result.add("PASS", "files/Wings/Mai", "directory present and readable")
    else:
        result.fail("files/Wings/Mai", "directory empty or missing")

    _s, help_out = guest.run("angel --help 2>&1 | head -n 12", 60)
    result.findings["angel --help"] = help_out.splitlines()
    if re.search(r"\b(status|doctor|help)\b", help_out):
        result.add("PASS", "angel --help", help_out.splitlines()[0] if help_out else "ok")
    else:
        result.fail("angel --help", "unexpected output: " + help_out[:200])

    _s, status_out = guest.run("timeout 30 angel status --brief 2>&1 | head -n 30", 60)
    result.findings["angel status --brief"] = status_out.splitlines()
    if status_out.strip() and "<timeout" not in status_out:
        result.add("PASS", "angel status", status_out.splitlines()[0][:120])
    else:
        result.add("WARN", "angel status", "no output or timeout")

    doc_status, doctor_out = guest.run("timeout 60 angel doctor 2>&1 | head -n 90", 90)
    result.findings["angel doctor"] = doctor_out.splitlines()
    bad = [ln for ln in doctor_out.splitlines() if "\u2717" in ln or "check(s) failed" in ln]
    if "All checks passed." in doctor_out:
        result.add("PASS", "angel doctor", "all checks passed")
    elif bad:
        result.add("WARN", "angel doctor", f"{len(bad)} finding(s): " + "; ".join(
            " ".join(b.split()) for b in bad[:4]))
    else:
        result.fail("angel doctor", f"no usable output (status {doc_status})")

    _s, systemd_state = guest.run(
        "systemctl is-system-running 2>&1; echo '---FAILED---'; "
        "systemctl --failed --no-legend --no-pager 2>&1 | head -n 20", 60)
    state_part, _, failed_part = systemd_state.partition("---FAILED---")
    state_part = state_part.strip()
    failed_units = [ln.strip() for ln in failed_part.splitlines() if ln.strip()]
    if state_part in ("running", "degraded"):
        result.add("PASS" if state_part == "running" else "WARN", "systemd state", state_part)
    else:
        result.add("WARN", "systemd state", state_part[:200])
    if failed_units:
        result.findings["Failed systemd units"] = failed_units
        result.add("FAIL", "systemd failed units", f"{len(failed_units)} unit(s): "
                   + ", ".join(u.split()[0] for u in failed_units[:6]))
    else:
        result.add("PASS", "systemd failed units", "none")

    # dmesg: collect warnings/errors and flag real kernel crashes.
    _s, dmesg_out = guest.run("dmesg --level=err,warn --no-pager 2>&1 | tail -n 80", 60)
    result.findings["dmesg (err/warn)"] = dmesg_out.splitlines()[-80:]
    crash = extract_key_lines(dmesg_out, r"Kernel panic|Call Trace|Oops|BUG:|general protection", 20)
    if crash:
        result.findings["Kernel errors"] = crash
        result.fail("dmesg kernel crash", crash[0][:200])
    else:
        result.add("PASS", "dmesg crash scan", "no panic/oops/BUG in dmesg output")

    _s, dmesg_angel = guest.run(
        "dmesg --no-pager 2>&1 | grep -Ei 'angelboot|angelos|firmware.*(fail|error)|failed to load' "
        "| tail -n 40", 60)
    if dmesg_angel.strip():
        result.findings["dmesg AngelBoot / firmware"] = dmesg_angel.splitlines()[-40:]

    # `angel` has NOPASSWD sudo on the live system, so journalctl works as well.
    _s, journal_err = guest.run("sudo -n journalctl -p err -b --no-pager 2>&1 | tail -n 60", 90)
    noise = ("-- ", "Hint:", "No journal files were found", "not seeing messages")
    journal_lines = [ln for ln in journal_err.splitlines()
                     if ln.strip() and not ln.startswith(noise)]
    if journal_lines:
        result.findings["journal errors (current boot)"] = journal_lines[-60:]
        result.add("WARN", "journal errors", f"{len(journal_lines)} error line(s), see excerpt")
    else:
        result.add("PASS", "journal errors", "none")

    _run_session_check(guest, vm, result, mode)


def _run_session_check(guest: Guest, vm: QemuVm, result: Result, mode: str) -> None:
    """Check whether Hyprland/angel-session started on tty1."""
    _s, hypr_proc = guest.run("pgrep -a Hyprland 2>/dev/null || true", 30)
    _s, session_log = guest.run(
        "tail -n 40 ~/.local/share/angelos/hyprland.log 2>/dev/null || true", 30)
    if session_log.strip():
        result.findings["~/.local/share/angelos/hyprland.log"] = session_log.splitlines()[-40:]
    vm.screenshot("tty1-at-login", result)

    session_ok = False
    headless_ok = False
    if mode != "normal":
        result.add("SKIP", "graphical session", f"boot mode {mode} does not start Hyprland")
    elif hypr_proc.strip():
        result.add("PASS", "Hyprland process", hypr_proc.splitlines()[0][:150])
        _s, hyprctl = guest.run(
            "for i in 1 2 3 4 5 6; do "
            "sock=$(find /run/user/$(id -u)/hypr -name .socket.sock 2>/dev/null | head -n1); "
            "[ -n \"$sock\" ] && break; sleep 2; done; "
            "sig=$(basename \"$(dirname \"$sock\")\" 2>/dev/null); echo \"SIG=${sig:-none}\"; "
            "if [ -n \"$sig\" ]; then "
            "HYPRLAND_INSTANCE_SIGNATURE=$sig hyprctl version 2>&1 | head -n 4; "
            "echo '---MONITORS---'; "
            "HYPRLAND_INSTANCE_SIGNATURE=$sig hyprctl monitors 2>&1 | head -n 20; fi", 90)
        result.findings["hyprctl"] = hyprctl.splitlines()
        if re.search(r"^SIG=(?!none)", hyprctl, re.M) and "Monitor" in hyprctl:
            result.add("PASS", "Hyprland hyprctl", "version and monitors answered")
            session_ok = True
        elif re.search(r"^SIG=(?!none)", hyprctl, re.M):
            result.add("PASS", "Hyprland hyprctl", "socket answered")
            session_ok = True
        else:
            result.add("WARN", "Hyprland hyprctl", "Hyprland runs but hyprctl socket not reachable")
        _s, kitty_proc = guest.run("pgrep -a kitty 2>/dev/null | head -n 3 || true", 30)
        if kitty_proc.strip():
            result.add("PASS", "kitty window", kitty_proc.splitlines()[0][:150])
        else:
            result.add("WARN", "kitty window", "no kitty process found")
    else:
        result.add("WARN", "Hyprland process", "not running after tty1 autologin")
        # Headless fallback: start Hyprland with headless/pixman render in /tmp only.
        _s, headless = guest.run(
            "export XDG_RUNTIME_DIR=${XDG_RUNTIME_DIR:-/run/user/$(id -u)}; "
            "( WLR_BACKENDS=headless WLR_RENDERER=pixman timeout 25 Hyprland "
            ">/tmp/qemu-headless-hypr.log 2>&1 & echo $! >/tmp/qemu-headless-hypr.pid ); "
            "sleep 12; "
            "if kill -0 \"$(cat /tmp/qemu-headless-hypr.pid)\" 2>/dev/null; then "
            "echo HEADLESS_RUNNING; else echo HEADLESS_EXITED; fi; "
            "tail -n 25 /tmp/qemu-headless-hypr.log", 90)
        result.findings["Headless Hyprland attempt (WLR_BACKENDS=headless)"] = \
            headless.splitlines()[-30:]
        if "HEADLESS_RUNNING" in headless:
            result.add("PASS", "Hyprland headless fallback", "WLR_BACKENDS=headless keeps running")
            headless_ok = True
            _s, headless_ctl = guest.run(
                "sock=$(find /run/user/$(id -u)/hypr -name .socket.sock 2>/dev/null | head -n1); "
                "sig=$(basename \"$(dirname \"$sock\")\" 2>/dev/null); echo \"SIG=${sig:-none}\"; "
                "if [ -n \"$sig\" ]; then "
                "HYPRLAND_INSTANCE_SIGNATURE=$sig hyprctl version 2>&1 | head -n 3; fi", 45)
            result.findings["hyprctl (headless)"] = headless_ctl.splitlines()
        else:
            result.add("FAIL", "Hyprland headless fallback", "Hyprland exited (see excerpt)")
        if session_log.strip():
            result.add("FAIL", "Hyprland session (tty1)", "session log: "
                       + " | ".join(session_log.splitlines()[-2:])[:250])
        else:
            result.add("FAIL", "Hyprland session (tty1)", "no session log written")

    vm.screenshot("session", result)

    if mode == "normal":
        if session_ok:
            result.add("PASS", "graphical session", "Hyprland session running")
        elif headless_ok:
            result.add("PASS", "graphical session", "Hyprland starts in headless fallback")
        else:
            result.add("FAIL", "graphical session", "Hyprland did not start in QEMU")
