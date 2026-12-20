#!/usr/bin/env python3
"""AngelOS! power helper for `angel power ...`.

Subcommands:
  status [--json]                 current profile, lid, idle, sleep support, events
  profile <name>                  set performance|balanced|power-saver via power-profiles-daemon
  suspend                         suspend through systemd when available
  hibernate                       hibernate through systemd when available
  lid <ignore|suspend|hibernate>  write the logind drop-in and save LID_MODE
  idle <minutes>|off              set the idle time (lock, then suspend)
  idle-action                     lock with logind/hyprlock, then suspend (hypridle hook)
  idle-daemon                     session daemon: runs hypridle with the saved idle time

The helper is called by angel-core. It reads and writes the user settings file
(~/.config/angelos/settings.conf), the logind drop-in
(/etc/systemd/logind.conf.d/angelos-power.conf) and a small event log
(~/.local/state/angelos/power.log). External commands (powerprofilesctl,
systemctl, loginctl, hypridle, hyprlock) are resolved through PATH so tests can
use fakes. Every path can be overridden with ANGEL_POWER_* environment
variables (see the test tools/test-power.py).
"""

from __future__ import annotations

import glob
import json
import os
import pwd
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

VERSION = "1.0"
PROFILES = ("performance", "balanced", "power-saver")
LID_MODES = ("ignore", "suspend", "hibernate")
IDLE_MAX_MINUTES = 720
DEFAULT_LID_MODE = "suspend"
DEFAULT_IDLE_MINUTES = 15
EVENT_LIMIT = 200

# logind values for each lid mode: (HandleLidSwitch, ExternalPower, Docked)
LID_DROPIN_VALUES = {
    "ignore": ("ignore", "ignore", "ignore"),
    "suspend": ("suspend", "suspend", "ignore"),
    "hibernate": ("hibernate", "hibernate", "ignore"),
}

BASE_ENV = {**os.environ, "LC_ALL": "C", "LANG": "C"}


# --- Paths -----------------------------------------------------------------

def user_home() -> Path:
    override = os.environ.get("ANGEL_POWER_HOME")
    if override:
        return Path(override)
    if os.geteuid() == 0 and os.environ.get("SUDO_USER"):
        try:
            return Path(pwd.getpwnam(os.environ["SUDO_USER"]).pw_dir)
        except KeyError:
            pass
    return Path(os.environ.get("HOME") or str(Path.home()))


def user_conf() -> Path:
    override = os.environ.get("ANGEL_POWER_USER_CONF")
    if override:
        return Path(override)
    config_home = os.environ.get("XDG_CONFIG_HOME")
    base = Path(config_home) if config_home else user_home() / ".config"
    return base / "angelos" / "settings.conf"


def dropin_path() -> Path:
    return Path(os.environ.get("ANGEL_POWER_LOGIND_DROPIN")
                or "/etc/systemd/logind.conf.d/angelos-power.conf")


def events_path() -> Path:
    override = os.environ.get("ANGEL_POWER_EVENTS_LOG")
    if override:
        return Path(override)
    state_home = os.environ.get("XDG_STATE_HOME")
    base = Path(state_home) if state_home else user_home() / ".local" / "state"
    return base / "angelos" / "power.log"


def runtime_dir() -> Path:
    override = os.environ.get("ANGEL_POWER_RUNTIME_DIR")
    if override:
        return Path(override)
    xdg = os.environ.get("XDG_RUNTIME_DIR")
    if xdg:
        return Path(xdg) / "angelos"
    return user_home() / ".cache" / "angelos"


# --- Settings --------------------------------------------------------------

def read_settings() -> dict[str, str]:
    values: dict[str, str] = {}
    try:
        lines = user_conf().read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return values
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip().strip('"')
    return values


def write_setting(key: str, value: str) -> None:
    conf = user_conf()
    conf.parent.mkdir(parents=True, exist_ok=True)
    try:
        lines = conf.read_text(encoding="utf-8").splitlines()
    except OSError:
        lines = ["# AngelOS! - user settings"]
    out: list[str] = []
    replaced = False
    for line in lines:
        if line.startswith(key + "="):
            out.append(f"{key}={value}")
            replaced = True
        else:
            out.append(line)
    if not replaced:
        out.append(f"{key}={value}")
    fd, temp = tempfile.mkstemp(dir=str(conf.parent), prefix=".settings-", text=True)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write("\n".join(out).rstrip() + "\n")
        os.chmod(temp, 0o644)
        os.replace(temp, conf)
    except OSError:
        try:
            os.unlink(temp)
        except OSError:
            pass
        raise
    if os.geteuid() == 0 and os.environ.get("SUDO_USER"):
        try:
            entry = pwd.getpwnam(os.environ["SUDO_USER"])
            os.chown(conf, entry.pw_uid, entry.pw_gid)
        except (KeyError, OSError):
            pass


# --- Commands --------------------------------------------------------------

def have(program: str) -> bool:
    return shutil.which(program) is not None


def run(args: list[str], timeout: float = 10.0) -> tuple[int, str, str]:
    try:
        proc = subprocess.run(args, capture_output=True, text=True, timeout=timeout,
                              env=BASE_ENV, stdin=subprocess.DEVNULL)
        return proc.returncode, proc.stdout or "", proc.stderr or ""
    except FileNotFoundError:
        return 127, "", f"{args[0]}: not installed"
    except subprocess.TimeoutExpired:
        return 124, "", f"{args[0]}: timeout"
    except OSError as exc:
        return 126, "", str(exc)


def first_error(rc: int, out: str, err: str, fallback: str) -> str:
    text = (err or out or "").strip()
    return text or fallback


# --- Event log -------------------------------------------------------------

def log_event(message: str) -> None:
    path = events_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S")
        with path.open("a", encoding="utf-8") as handle:
            handle.write(f"{stamp} {message}\n")
        try:
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
            if len(lines) > EVENT_LIMIT:
                path.write_text("\n".join(lines[-EVENT_LIMIT:]) + "\n", encoding="utf-8")
        except OSError:
            pass
    except OSError:
        pass


def recent_events(limit: int = 5) -> list[str]:
    try:
        lines = [line.rstrip() for line in
                 events_path().read_text(encoding="utf-8", errors="replace").splitlines()
                 if line.strip()]
    except OSError:
        return []
    return lines[-limit:]


# --- Hardware and system probes -------------------------------------------

def read_text(path: str) -> str:
    try:
        return Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def battery_present() -> bool:
    pattern = os.environ.get("ANGEL_POWER_POWER_SUPPLY_GLOB") or "/sys/class/power_supply/BAT*"
    for path in sorted(glob.glob(pattern)):
        kind_file = os.path.join(path, "type")
        kind = read_text(kind_file).strip().lower()
        if kind == "battery":
            return True
        if not kind and not os.path.exists(kind_file):
            # BAT* entries without a readable type file are batteries by name.
            return True
    return False


def battery_percent() -> int | None:
    pattern = os.environ.get("ANGEL_POWER_POWER_SUPPLY_GLOB") or "/sys/class/power_supply/BAT*"
    for path in sorted(glob.glob(pattern)):
        raw = read_text(os.path.join(path, "capacity")).strip()
        if raw.isdigit():
            return max(0, min(100, int(raw)))
    return None


def lid_switch_state() -> str:
    pattern = os.environ.get("ANGEL_POWER_LID_STATE_GLOB") or "/proc/acpi/button/lid/*/state"
    for path in sorted(glob.glob(pattern)):
        text = read_text(path).lower()
        if "closed" in text:
            return "closed"
        if "open" in text:
            return "open"
    return "unknown"


def power_states() -> set[str]:
    path = os.environ.get("ANGEL_POWER_SYS_POWER_STATE") or "/sys/power/state"
    return set(read_text(path).split())


def systemd_running() -> bool:
    if not have("systemctl"):
        return False
    rc, out, _ = run(["systemctl", "show", "-p", "Version", "--value"], timeout=5)
    return rc == 0 and bool(out.strip())


def suspend_available() -> tuple[bool, str]:
    if not have("systemctl"):
        return False, "systemctl is not installed"
    if not systemd_running():
        return False, "systemd is not running"
    if "mem" not in power_states():
        return False, "the kernel does not offer the mem sleep state (/sys/power/state has no 'mem')"
    return True, ""


def swap_active() -> bool:
    path = os.environ.get("ANGEL_POWER_PROC_SWAPS") or "/proc/swaps"
    text = read_text(path)
    if not text.strip():
        return False
    lines = text.splitlines()
    return any(line.split() for line in lines[1:])


def hibernate_available() -> tuple[bool, str]:
    if not have("systemctl"):
        return False, "systemctl is not installed"
    if not systemd_running():
        return False, "systemd is not running"
    if "disk" not in power_states():
        return False, "the kernel does not offer the disk sleep state (/sys/power/state has no 'disk')"
    if not swap_active():
        return False, "no active swap space (hibernation needs swap and a resume= kernel parameter)"
    return True, ""


def power_profiles_daemon_running() -> bool:
    if have("systemctl"):
        rc, out, _ = run(["systemctl", "is-active", "power-profiles-daemon"], timeout=5)
        return rc == 0 and out.strip() == "active"
    if have("powerprofilesctl"):
        rc, _, _ = run(["powerprofilesctl", "list"], timeout=5)
        return rc == 0
    return False


def current_profile() -> str:
    if not have("powerprofilesctl"):
        return ""
    rc, out, _ = run(["powerprofilesctl", "get"], timeout=5)
    value = out.strip()
    if rc == 0 and value in PROFILES:
        return value
    return ""


def lid_mode(battery: bool | None = None) -> str:
    value = read_settings().get("LID_MODE", "").strip().lower()
    if value in LID_MODES:
        return value
    text = read_text(str(dropin_path()))
    match = re.search(r"(?m)^\s*HandleLidSwitch\s*=\s*(\w+)", text)
    if match and match.group(1).lower() in LID_MODES:
        return match.group(1).lower()
    if battery is None:
        battery = battery_present()
    return DEFAULT_LID_MODE if battery else "ignore"


def idle_minutes() -> int:
    raw = read_settings().get("IDLE_TIMEOUT", "").strip().lower()
    if not raw:
        return DEFAULT_IDLE_MINUTES
    if raw in ("off", "no", "never", "false", "0"):
        return 0
    if not raw.isdigit():
        return DEFAULT_IDLE_MINUTES
    value = int(raw)
    if value < 1:
        return 0
    return min(value, IDLE_MAX_MINUTES)


def idle_label(minutes: int) -> str:
    return "off" if minutes <= 0 else f"{minutes} min"


def dropin_text(mode: str) -> str:
    lid, external, docked = LID_DROPIN_VALUES[mode]
    return (
        "# AngelOS! logind lid switch policy - managed by `angel power lid`.\n"
        f"# Lid mode: {mode}\n"
        "[Login]\n"
        f"HandleLidSwitch={lid}\n"
        f"HandleLidSwitchExternalPower={external}\n"
        f"HandleLidSwitchDocked={docked}\n"
    )


def idle_guard_active(battery: bool | None = None) -> bool:
    """True when neither lid nor idle handling may run (desktop + LID_MODE=ignore)."""
    return (not battery_present()) and lid_mode(battery) == "ignore"


# --- status ----------------------------------------------------------------

def collect_status() -> dict:
    daemon = power_profiles_daemon_running()
    profile = current_profile() if daemon else ""
    battery = battery_present()
    mode = lid_mode(battery)
    suspend_ok, suspend_reason = suspend_available()
    hibernate_ok, hibernate_reason = hibernate_available()
    dropin = dropin_path()
    try:
        dropin_ok = dropin.is_file() and os.access(dropin, os.R_OK)
    except OSError:
        dropin_ok = False
    minutes = idle_minutes()
    return {
        "profile": {
            "available": daemon and bool(profile),
            "daemon_running": daemon,
            "active": profile,
            "choices": list(PROFILES),
            "installed": have("powerprofilesctl"),
        },
        "lid": {
            "mode": mode,
            "state": lid_switch_state(),
            "battery": battery,
            "battery_percent": battery_percent(),
            "dropin": str(dropin),
            "dropin_present": dropin_ok,
        },
        "idle": {
            "minutes": minutes,
            "enabled": minutes > 0,
            "daemon_guard": idle_guard_active(battery),
        },
        "suspend": {"available": suspend_ok, "reason": suspend_reason},
        "hibernate": {"available": hibernate_ok, "reason": hibernate_reason},
        "events": recent_events(),
    }


def cmd_status(args: list[str]) -> int:
    as_json = False
    for arg in args:
        if arg == "--json":
            as_json = True
        else:
            print(f"angel power status: unknown argument: {arg}", file=sys.stderr)
            print("Usage: angel power status [--json]", file=sys.stderr)
            return 1
    data = collect_status()
    if as_json:
        print(json.dumps(data, indent=2, sort_keys=True))
        return 0

    profile = data["profile"]
    lid = data["lid"]
    idle = data["idle"]
    if profile["available"] and profile["active"]:
        profile_line = profile["active"]
    elif not profile["installed"]:
        profile_line = "unavailable (powerprofilesctl is not installed)"
    elif not profile["daemon_running"]:
        profile_line = "unavailable (power-profiles-daemon is not running)"
    else:
        profile_line = "unavailable (no valid profile reported)"

    lid_bits = [lid["mode"], f"lid {lid['state']}",
                "battery present" if lid["battery"] else "no battery"]
    if lid["battery"] and lid["battery_percent"] is not None:
        lid_bits.append(f"{lid['battery_percent']}%")
    dropin_bits = f"{lid['dropin']} ({'present' if lid['dropin_present'] else 'missing'})"
    suspend_line = "available" if data["suspend"]["available"] else \
        f"not available ({data['suspend']['reason']})"
    hibernate_line = "available" if data["hibernate"]["available"] else \
        f"not available ({data['hibernate']['reason']})"

    print("Power status")
    print(f"  profile:    {profile_line}")
    print(f"  lid:        {' · '.join(lid_bits)}")
    print(f"  logind:     {dropin_bits}")
    print(f"  idle:       {idle_label(idle['minutes'])}")
    if idle["daemon_guard"]:
        print("  idle daemon: stopped (no battery and LID_MODE=ignore)")
    print(f"  suspend:    {suspend_line}")
    print(f"  hibernate:  {hibernate_line}")
    print("  events:")
    if data["events"]:
        for line in data["events"]:
            print(f"    {line}")
    else:
        print("    none")
    return 0


# --- actions ---------------------------------------------------------------

def cmd_profile(args: list[str]) -> int:
    if not args:
        if not power_profiles_daemon_running():
            print("Power profile: unavailable (power-profiles-daemon is not running).",
                  file=sys.stderr)
            return 1
        active = current_profile()
        if not active:
            print("Power profile: unavailable (no valid profile reported).", file=sys.stderr)
            return 1
        print(f"Power profile: {active}")
        return 0
    if len(args) != 1:
        print("Usage: angel power profile performance|balanced|power-saver", file=sys.stderr)
        return 1
    name = args[0]
    if name not in PROFILES:
        print(f"Invalid power profile: {name}", file=sys.stderr)
        print("Valid profiles: performance, balanced, power-saver", file=sys.stderr)
        return 1
    if not have("powerprofilesctl"):
        print("powerprofilesctl is not installed (package power-profiles-daemon).",
              file=sys.stderr)
        return 1
    if not power_profiles_daemon_running():
        print("power-profiles-daemon is not running. Start it with: "
              "sudo systemctl enable --now power-profiles-daemon", file=sys.stderr)
        return 1
    rc, out, err = run(["powerprofilesctl", "set", name], timeout=10)
    if rc != 0:
        print(f"Could not set power profile: "
              f"{first_error(rc, out, err, 'powerprofilesctl failed')}", file=sys.stderr)
        log_event(f"profile {name} failed")
        return 1
    log_event(f"profile {name}")
    print(f"Power profile: {name}")
    return 0


def cmd_suspend(args: list[str]) -> int:
    if args:
        print("Usage: angel power suspend", file=sys.stderr)
        return 1
    ok, reason = suspend_available()
    if not ok:
        print(f"Suspend is not available on this system: {reason}.", file=sys.stderr)
        log_event("suspend refused (not available)")
        return 1
    rc, out, err = run(["systemctl", "suspend"], timeout=15)
    if rc != 0:
        print(f"Suspend failed: {first_error(rc, out, err, 'systemctl suspend returned an error')}",
              file=sys.stderr)
        log_event("suspend failed")
        return 1
    log_event("suspend requested")
    print("Suspend requested.")
    return 0


def cmd_hibernate(args: list[str]) -> int:
    if args:
        print("Usage: angel power hibernate", file=sys.stderr)
        return 1
    ok, reason = hibernate_available()
    if not ok:
        print(f"Hibernation is not available on this system: {reason}.", file=sys.stderr)
        log_event("hibernate refused (not available)")
        return 1
    rc, out, err = run(["systemctl", "hibernate"], timeout=15)
    if rc != 0:
        print(f"Hibernation failed: "
              f"{first_error(rc, out, err, 'systemctl hibernate returned an error')}",
              file=sys.stderr)
        log_event("hibernate failed")
        return 1
    log_event("hibernate requested")
    print("Hibernate requested.")
    return 0


def cmd_lid(args: list[str]) -> int:
    if len(args) != 1 or args[0] not in LID_MODES:
        if args:
            print(f"Invalid lid mode: {args[0]}", file=sys.stderr)
        print("Usage: angel power lid ignore|suspend|hibernate", file=sys.stderr)
        return 1
    mode = args[0]
    path = dropin_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, temp = tempfile.mkstemp(dir=str(path.parent), prefix=".angelos-power-", text=True)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(dropin_text(mode))
            os.chmod(temp, 0o644)
            os.replace(temp, path)
        except OSError:
            try:
                os.unlink(temp)
            except OSError:
                pass
            raise
    except OSError as exc:
        print(f"Cannot write logind drop-in {path}: {exc.strerror or exc}.", file=sys.stderr)
        print(f"Run with root privileges: sudo angel power lid {mode}", file=sys.stderr)
        return 1
    try:
        write_setting("LID_MODE", mode)
    except OSError as exc:
        print(f"Warning: logind drop-in written, but LID_MODE could not be saved: {exc}",
              file=sys.stderr)
    if have("systemctl"):
        run(["systemctl", "kill", "-s", "HUP", "systemd-logind"], timeout=5)
    log_event(f"lid {mode}")
    print(f"Lid action: {mode}")
    print(f"Logind drop-in written: {path}")
    return 0


def cmd_idle(args: list[str]) -> int:
    if len(args) != 1:
        print("Usage: angel power idle <minutes>|off", file=sys.stderr)
        return 1
    raw = args[0].strip().lower()
    if raw in ("off", "0"):
        value = "off"
        minutes = 0
    elif re.fullmatch(r"[0-9]+", raw):
        minutes = int(raw)
        if minutes < 1 or minutes > IDLE_MAX_MINUTES:
            print(f"Idle time must be between 1 and {IDLE_MAX_MINUTES} minutes, or off.",
                  file=sys.stderr)
            print("Usage: angel power idle <minutes>|off", file=sys.stderr)
            return 1
        value = str(minutes)
    else:
        print(f"Invalid idle time: {args[0]}", file=sys.stderr)
        print("Usage: angel power idle <minutes>|off", file=sys.stderr)
        return 1
    try:
        write_setting("IDLE_TIMEOUT", value)
    except OSError as exc:
        print(f"Cannot save IDLE_TIMEOUT: {exc}", file=sys.stderr)
        return 1
    log_event(f"idle {'off' if minutes == 0 else f'{minutes} min'}")
    print(f"Idle suspend: {idle_label(minutes)}")
    return 0


# --- Idle daemon -----------------------------------------------------------

def hypridle_config_text(minutes: int) -> str:
    text = (
        "# Generated by `angel power idle-daemon` - do not edit.\n"
        "# Changes to IDLE_TIMEOUT restart hypridle automatically.\n\n"
        "general {\n"
        "    lock_cmd = pidof hyprlock >/dev/null || hyprlock\n"
        "    before_sleep_cmd = loginctl lock-session\n"
        "    after_sleep_cmd = hyprctl dispatch dpms on\n"
        "}\n"
    )
    if minutes > 0:
        text += (
            "\n"
            "listener {\n"
            f"    timeout = {minutes * 60}\n"
            "    on-timeout = angel power idle-action\n"
            "}\n"
        )
    return text


def spawn_hyprlock() -> None:
    if not have("hyprlock"):
        log_event("idle lock failed: hyprlock is not installed")
        return
    try:
        subprocess.Popen(["hyprlock"], stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True, env=BASE_ENV)
        log_event("idle lock requested (hyprlock)")
    except OSError as exc:
        log_event(f"idle lock failed: {exc}")


def cmd_idle_action(args: list[str]) -> int:
    if args:
        print("Usage: angel power idle-action", file=sys.stderr)
        return 1
    if idle_guard_active():
        log_event("idle action skipped (no battery and LID_MODE=ignore)")
        print("Idle action skipped: no battery and LID_MODE=ignore.")
        return 0
    if have("loginctl"):
        rc, out, err = run(["loginctl", "lock-session"], timeout=10)
        if rc == 0:
            log_event("idle lock requested (loginctl lock-session)")
        else:
            log_event(f"idle lock failed: {first_error(rc, out, err, 'loginctl failed')}")
            spawn_hyprlock()
    else:
        spawn_hyprlock()
    try:
        delay = float(os.environ.get("ANGEL_POWER_LOCK_DELAY", "2") or "0")
    except ValueError:
        delay = 2.0
    if delay > 0:
        time.sleep(delay)
    ok, reason = suspend_available()
    if not ok:
        log_event(f"idle suspend skipped (not available: {reason})")
        print(f"Idle suspend skipped: suspend is not available ({reason}).", file=sys.stderr)
        return 0
    rc, out, err = run(["systemctl", "suspend"], timeout=15)
    if rc != 0:
        log_event("idle suspend failed")
        print(f"Idle suspend failed: "
              f"{first_error(rc, out, err, 'systemctl suspend returned an error')}",
              file=sys.stderr)
        return 1
    log_event("idle suspend requested")
    print("Idle suspend requested.")
    return 0


def stop_child(child: subprocess.Popen | None) -> None:
    if child is None or child.poll() is not None:
        return
    child.terminate()
    try:
        child.wait(timeout=5)
    except subprocess.TimeoutExpired:
        child.kill()
        try:
            child.wait(timeout=5)
        except subprocess.TimeoutExpired:
            pass


def start_hypridle(config_path: Path) -> subprocess.Popen | None:
    if not have("hypridle"):
        return None
    try:
        return subprocess.Popen(["hypridle", "-c", str(config_path)],
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, env=BASE_ENV)
    except OSError:
        return None


def cmd_idle_daemon(args: list[str]) -> int:
    if args:
        print("Usage: angel power idle-daemon", file=sys.stderr)
        return 1
    if idle_guard_active():
        log_event("idle daemon disabled (no battery and LID_MODE=ignore)")
        print("Idle daemon: disabled (no battery and LID_MODE=ignore).")
        return 0
    if not have("hypridle"):
        log_event("idle daemon stopped: hypridle is not installed")
        print("Idle daemon: hypridle is not installed; idle handling is disabled.",
              file=sys.stderr)
        return 1
    try:
        poll = max(0.05, float(os.environ.get("ANGEL_POWER_IDLE_POLL", "5") or "5"))
    except ValueError:
        poll = 5.0
    runtime = runtime_dir()
    config_path = runtime / "hypridle.conf"
    child: subprocess.Popen | None = None
    current_text = ""
    stop = False

    def handle_signal(_signum, _frame):
        nonlocal stop
        stop = True

    signal.signal(signal.SIGTERM, handle_signal)
    signal.signal(signal.SIGINT, handle_signal)
    log_event("idle daemon started")
    try:
        while not stop:
            if idle_guard_active():
                log_event("idle daemon stopped (no battery and LID_MODE=ignore)")
                break
            text = hypridle_config_text(idle_minutes())
            if text != current_text:
                try:
                    runtime.mkdir(parents=True, exist_ok=True)
                    config_path.write_text(text, encoding="utf-8")
                except OSError as exc:
                    print(f"Idle daemon: cannot write {config_path}: {exc}", file=sys.stderr)
                    log_event(f"idle daemon failed: cannot write {config_path}")
                    return 1
                current_text = text
                stop_child(child)
                child = start_hypridle(config_path)
                if child is not None:
                    log_event("idle daemon started hypridle")
            elif child is not None and child.poll() is not None:
                child = start_hypridle(config_path)
                if child is not None:
                    log_event("idle daemon restarted hypridle")
            waited = 0.0
            while not stop and waited < poll:
                step = min(0.2, poll - waited)
                time.sleep(step)
                waited += step
    finally:
        stop_child(child)
    return 0


# --- Entry -----------------------------------------------------------------

USAGE = """Usage: angel power <command> [arguments]

  status [--json]                 Show profile, lid, idle, sleep support and events
  profile <name>                  Set performance, balanced or power-saver
  suspend                         Suspend now (when available)
  hibernate                       Hibernate now (when available)
  lid <ignore|suspend|hibernate>  Lid close action (writes the logind drop-in)
  idle <minutes>|off              Lock and suspend after this idle time

Profiles use power-profiles-daemon (powerprofilesctl). Lid events are handled
by systemd-logind through /etc/systemd/logind.conf.d/angelos-power.conf. Idle
handling runs in the session through `angel power idle-daemon`.
"""

HANDLERS = {
    "status": cmd_status,
    "profile": cmd_profile,
    "suspend": cmd_suspend,
    "hibernate": cmd_hibernate,
    "lid": cmd_lid,
    "idle": cmd_idle,
    "idle-action": cmd_idle_action,
    "idle-daemon": cmd_idle_daemon,
}


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv:
        print(USAGE, end="")
        return 0
    command = argv[0]
    if command in ("-h", "--help", "help"):
        print(USAGE, end="")
        return 0
    if command in ("-V", "--version", "version"):
        print(f"angel power {VERSION}")
        return 0
    handler = HANDLERS.get(command)
    if handler is None:
        print(f"Unknown power command: {command}", file=sys.stderr)
        print(USAGE, end="", file=sys.stderr)
        return 1
    return handler(argv[1:])


if __name__ == "__main__":
    raise SystemExit(main())
