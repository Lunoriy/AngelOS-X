#!/usr/bin/env python3
"""Offline tests for the AngelOS! session rescue fallback (angel-session).

Covers kernel parameter evaluation, failure diagnosis, the retry counter and
complete runs with a fake Hyprland binary. No display, GPU or Arch build needed.
"""

from __future__ import annotations

import os
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "packages/angelos-suite/rootfs/usr/local/bin/angel-session"

failures = 0
total = 0


def check(name: str, condition: bool, detail: str = "") -> None:
    global failures, total
    total += 1
    if condition:
        print(f"ok   {name}")
    else:
        failures += 1
        print(f"FAIL {name}{': ' + detail if detail else ''}")


FAKE_HYPRLAND = """#!/usr/bin/env bash
printf 'run|software=%s|gpu=%s\\n' "${LIBGL_ALWAYS_SOFTWARE:-0}" "${GALLIUM_DRIVER:-none}" >> "$FAKE_HYPR_LOG"
run=$(wc -l < "$FAKE_HYPR_LOG")
if (( run <= ${FAKE_HYPR_FAIL_RUNS:-0} )); then
  printf 'fake hyprland: failed to open DRM device\\n' >&2
  exit "${FAKE_HYPR_FAIL_STATUS:-1}"
fi
if [[ ${FAKE_HYPR_SOCKET:-1} == 1 ]]; then
  python3 -c 'import socket,sys; s=socket.socket(socket.AF_UNIX); s.bind(sys.argv[1]); s.close()' \\
    "$FAKE_HYPR_RUNTIME/wayland-1" 2>/dev/null || true
fi
exit 0
"""


class Fixture:
    def __init__(self, base: Path) -> None:
        self.base = base
        self.home = base / "home"
        self.home.mkdir()
        self.runtime = base / "run"
        self.runtime.mkdir()
        self.log_dir = base / "logs"
        self.log_dir.mkdir()
        self.state_dir = base / "state"
        self.dri = base / "dri"
        self.dri.mkdir()
        (self.dri / "card0").write_text("", encoding="utf-8")
        self.cmdline = base / "cmdline"
        self.cmdline.write_text("root=UUID=test rw quiet\n", encoding="utf-8")
        self.mode = base / "mode"
        self.mode.write_text("normal\n", encoding="utf-8")
        self.session_log = self.log_dir / "session.log"
        self.hypr_log = self.log_dir / "hyprland.log"
        self.fake_log = base / "fake-hyprland.log"
        self.fake = base / "fake-hyprland"
        self.fake.write_text(FAKE_HYPRLAND, encoding="utf-8")
        self.fake.chmod(0o755)

    def env(self, **overrides: str) -> dict[str, str]:
        env = dict(os.environ)
        env.update(
            {
                "HOME": str(self.home),
                "XDG_RUNTIME_DIR": str(self.runtime),
                "ANGEL_SESSION_LOG": str(self.session_log),
                "ANGEL_SESSION_HYPR_LOG": str(self.hypr_log),
                "ANGEL_SESSION_STATE_DIR": str(self.state_dir),
                "ANGEL_SESSION_CMDLINE": str(self.cmdline),
                "ANGEL_SESSION_DRM_DIR": str(self.dri),
                "ANGEL_SESSION_MODE_FILE": str(self.mode),
                "ANGEL_SESSION_HYPRLAND": str(self.fake),
                "ANGEL_SESSION_SHELL": "/bin/true",
                "ANGEL_SESSION_RETRY_DELAY": "0",
                "ANGEL_SESSION_START_TIMEOUT": "5",
                "FAKE_HYPR_LOG": str(self.fake_log),
                "FAKE_HYPR_RUNTIME": str(self.runtime),
                "FAKE_HYPR_FAIL_RUNS": "0",
                "FAKE_HYPR_FAIL_STATUS": "1",
                "FAKE_HYPR_SOCKET": "1",
                "ANGELOS_COLOR_MODE": "mono",
            }
        )
        env.update(overrides)
        return env

    def fake_runs(self) -> list[str]:
        if not self.fake_log.exists():
            return []
        return self.fake_log.read_text(encoding="utf-8").splitlines()

    def reset_fake(self) -> None:
        self.fake_log.unlink(missing_ok=True)

    def retry_count(self) -> str:
        path = self.state_dir / "retries"
        return path.read_text(encoding="utf-8").strip() if path.exists() else "0"

    def run_session(self, stdin: str = "", **overrides: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["bash", str(SCRIPT)],
            env=self.env(**overrides),
            input=stdin,
            capture_output=True,
            text=True,
            timeout=30,
        )

    def call(self, code: str, **overrides: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["bash", "-c", 'source "$1"; shift; eval "$1"', "_", str(SCRIPT), code],
            env=self.env(**overrides),
            capture_output=True,
            text=True,
            timeout=30,
        )


def policy_of(out: subprocess.CompletedProcess) -> tuple[str, str, str]:
    parts = out.stdout.strip().split("\t")
    while len(parts) < 3:
        parts.append("")
    return parts[0], parts[1], parts[2]


def test_policy(fx: Fixture) -> None:
    cases = [
        ("", ("graphical", "hardware")),
        ("root=UUID=test rw quiet", ("graphical", "hardware")),
        ("root=UUID=test nomodeset", ("console", "software")),
        ("nomodeset quiet", ("console", "software")),
        ("angelos.safe=1", ("console", "software")),
        ("angelos.safe=true", ("console", "software")),
        ("angelos.gpu=software", ("graphical", "software")),
        ("angelos.gpu=llvmpipe", ("graphical", "software")),
        ("angelos.gpu=off", ("console", "software")),
        ("angelos.gpu=console", ("console", "software")),
        ("angelos.boot=debug angelos.gpu=software", ("graphical", "software")),
        # Safe mode wins over a software renderer request.
        ("angelos.safe=1 angelos.gpu=software", ("console", "software")),
    ]
    for text, expected in cases:
        out = fx.call(f"session_policy '{text}'")
        action, renderer, _reason = policy_of(out)
        check(
            f"session_policy '{text or '(empty)'}' -> {expected[0]}/{expected[1]}",
            out.returncode == 0 and (action, renderer) == expected,
            f"got {action}/{renderer} ({out.stdout!r}) {out.stderr!r}",
        )

    out = fx.call("session_policy 'root=UUID=test rw'")
    _, _, reason = policy_of(out)
    check("session_policy default reason", "default graphics path" in reason, reason)

    out = fx.call("session_policy 'nomodeset'")
    _, _, reason = policy_of(out)
    check("session_policy nomodeset reason", "nomodeset" in reason, reason)

    out = fx.call("session_policy 'angelos.safe=1'")
    _, _, reason = policy_of(out)
    check("session_policy safe reason", "safe mode" in reason, reason)

    out = fx.call("session_policy 'angelos.boot=normal angelos.safe=0'")
    action, renderer, _ = policy_of(out)
    check(
        "angelos.safe=0 stays graphical",
        (action, renderer) == ("graphical", "hardware"),
        out.stdout,
    )


def test_retry_logic(fx: Fixture) -> None:
    cases = [
        ("classify_outcome 0 0", "success"),
        ("classify_outcome 0 1", "success"),
        ("classify_outcome 1 0", "retry"),
        ("classify_outcome 139 0", "retry"),
        ("classify_outcome 1 1", "console"),
        ("classify_outcome 139 1", "console"),
        ("classify_outcome 1 2", "console"),
    ]
    for code, expected in cases:
        out = fx.call(code)
        check(f"{code} -> {expected}", out.stdout.strip() == expected, out.stdout + out.stderr)

    out = fx.call("classify_outcome 1 0", ANGEL_SESSION_MAX_RETRIES="0")
    check("max retries 0 -> console on first failure", out.stdout.strip() == "console", out.stdout)

    out = fx.call("classify_outcome 1 1", ANGEL_SESSION_MAX_RETRIES="2")
    check("max retries 2 -> second automatic retry allowed", out.stdout.strip() == "retry", out.stdout)

    out = fx.call("next_renderer hardware")
    check("next_renderer hardware -> software", out.stdout.strip() == "software", out.stdout)
    out = fx.call("next_renderer software")
    check("next_renderer software stays software", out.stdout.strip() == "software", out.stdout)

    retry_file = fx.state_dir / "retries"
    retry_file.unlink(missing_ok=True)
    out = fx.call("read_retry_count")
    check("retry counter defaults to 0", out.stdout.strip() == "0", out.stdout)
    fx.call("write_retry_count 1")
    out = fx.call("read_retry_count")
    check("retry counter write/read 1", out.stdout.strip() == "1", out.stdout)
    retry_file.write_text("broken\n", encoding="utf-8")
    out = fx.call("read_retry_count")
    check("corrupt retry counter reads as 0", out.stdout.strip() == "0", out.stdout)
    retry_file.unlink(missing_ok=True)


def test_diagnose(fx: Fixture) -> None:
    log = fx.base / "hypr.log"

    out = fx.call(f"diagnose_failure 1 0 0 '{log}'", ANGEL_SESSION_DRM_DIR=str(fx.base / "nodri"))
    check("diagnose: missing DRM", out.stdout.startswith("no DRM device"), out.stdout)

    log.write_text("[ERR] Failed to open DRM device /dev/dri/card0\n", encoding="utf-8")
    out = fx.call(f"diagnose_failure 1 1 0 '{log}'")
    check("diagnose: DRM backend failure", "DRM/GPU backend" in out.stdout, out.stdout)

    log.write_text("Hyprland: invalid config value at line 4\n", encoding="utf-8")
    out = fx.call(f"diagnose_failure 1 1 0 '{log}'")
    check("diagnose: config error", "configuration error" in out.stdout, out.stdout)

    log.write_text("some unrelated message\n", encoding="utf-8")
    out = fx.call(f"diagnose_failure 1 1 0 '{log}'")
    check("diagnose: no Wayland socket", "no Wayland socket" in out.stdout, out.stdout)

    out = fx.call(f"diagnose_failure 139 1 1 '{log}'")
    check("diagnose: exit status fallback", "status 139" in out.stdout, out.stdout)

    out = fx.call(f"diagnose_failure 1 1 0 '{fx.base / 'missing.log'}'")
    check("diagnose: missing log file", "no Wayland socket" in out.stdout, out.stdout)


def test_full_run(fx: Fixture) -> None:
    # 1. Success on the first attempt: one run, normal end, no retry.
    fx.reset_fake()
    (fx.state_dir / "retries").unlink(missing_ok=True)
    out = fx.run_session()
    runs = fx.fake_runs()
    check("success: exits 0", out.returncode == 0, out.stderr)
    check("success: Hyprland runs once", len(runs) == 1, str(runs))
    check("success: first attempt uses hardware renderer", runs and "software=0" in runs[0], str(runs))
    check("success: session log records normal end",
          "ended normally" in fx.session_log.read_text(encoding="utf-8"))
    check("success: retry counter is 0", fx.retry_count() == "0", fx.retry_count())

    # 2. Failure then success: exactly one automatic retry with the software renderer.
    fx.reset_fake()
    (fx.state_dir / "retries").unlink(missing_ok=True)
    out = fx.run_session(FAKE_HYPR_FAIL_RUNS="1")
    runs = fx.fake_runs()
    check("retry: exits 0 after recovery", out.returncode == 0, out.stderr)
    check("retry: exactly two runs", len(runs) == 2, str(runs))
    check("retry: second run forces software renderer",
          len(runs) == 2 and "software=1" in runs[1] and "gpu=llvmpipe" in runs[1], str(runs))
    check("retry: console announces automatic retry",
          "Automatic retry 1/1" in out.stdout and "software renderer" in out.stdout, out.stdout)
    check("retry: successful retry resets counter", fx.retry_count() == "0", fx.retry_count())

    # 3. Failure twice: one automatic retry, then the console menu; no boot loop.
    fx.reset_fake()
    (fx.state_dir / "retries").unlink(missing_ok=True)
    out = fx.run_session(FAKE_HYPR_FAIL_RUNS="9")
    runs = fx.fake_runs()
    check("twice failed: exits 0 through plain terminal", out.returncode == 0, out.stderr)
    check("twice failed: exactly two runs (one automatic retry)", len(runs) == 2, str(runs))
    check("twice failed: menu shows clear message",
          "graphical session could not start" in out.stdout, out.stdout)
    check("twice failed: menu shows reason", "Reason:" in out.stdout and "Wayland socket" in out.stdout
          or "DRM/GPU backend" in out.stdout, out.stdout)
    check("twice failed: plain text terminal is offered", "Plain text terminal" in out.stdout, out.stdout)
    check("twice failed: retry counter is 1", fx.retry_count() == "1", fx.retry_count())
    log = fx.session_log.read_text(encoding="utf-8")
    check("twice failed: log has failure reason and no-retry message",
          "graphical session failed" in log and "no automatic retry left" in log, log)
    check("twice failed: log names the plain text terminal",
          "user chose the plain text terminal" in log, log)

    # 4. Retry counter from the runtime dir is respected (no second automatic retry).
    fx.reset_fake()
    (fx.state_dir / "retries").parent.mkdir(parents=True, exist_ok=True)
    (fx.state_dir / "retries").write_text("1\n", encoding="utf-8")
    out = fx.run_session(FAKE_HYPR_FAIL_RUNS="9")
    runs = fx.fake_runs()
    check("counter=1: no further automatic retry", out.returncode == 0 and len(runs) == 1, str(runs))
    check("counter=1: console menu shown directly", "Plain text terminal" in out.stdout, out.stdout)

    # 5. nomodeset: no Hyprland attempt at all, console menu directly.
    fx.reset_fake()
    (fx.state_dir / "retries").unlink(missing_ok=True)
    fx.cmdline.write_text("root=UUID=test rw nomodeset\n", encoding="utf-8")
    out = fx.run_session()
    runs = fx.fake_runs()
    check("nomodeset: Hyprland never runs", len(runs) == 0, str(runs))
    check("nomodeset: clear reason on console", "nomodeset" in out.stdout, out.stdout)
    check("nomodeset: plain terminal offered", "Plain text terminal" in out.stdout, out.stdout)
    check("nomodeset: graphical retry not offered", "Retry the graphical session" not in out.stdout,
          out.stdout)

    # 6. angelos.safe=1: same console path, no retry counter change.
    fx.reset_fake()
    fx.cmdline.write_text("root=UUID=test rw angelos.safe=1\n", encoding="utf-8")
    out = fx.run_session()
    runs = fx.fake_runs()
    check("safe=1: Hyprland never runs", len(runs) == 0, str(runs))
    check("safe=1: clear reason on console", "safe mode requested" in out.stdout, out.stdout)
    check("safe=1: plain terminal offered", "Plain text terminal" in out.stdout, out.stdout)

    # 7. angelos.gpu=software: software renderer from the first attempt.
    fx.reset_fake()
    (fx.state_dir / "retries").unlink(missing_ok=True)
    fx.cmdline.write_text("root=UUID=test rw angelos.gpu=software\n", encoding="utf-8")
    out = fx.run_session()
    runs = fx.fake_runs()
    check("gpu=software: exits 0", out.returncode == 0, out.stderr)
    check("gpu=software: starts with software renderer",
          len(runs) == 1 and "software=1" in runs[0] and "gpu=llvmpipe" in runs[0], str(runs))

    # 8. angelos.gpu=software with persistent failure: one automatic retry, then console.
    fx.reset_fake()
    (fx.state_dir / "retries").unlink(missing_ok=True)
    out = fx.run_session(FAKE_HYPR_FAIL_RUNS="9")
    runs = fx.fake_runs()
    check("gpu=software failure: two runs then console", len(runs) == 2, str(runs))
    check("gpu=software failure: both runs software",
          all("software=1" in run for run in runs), str(runs))
    check("gpu=software failure: plain terminal offered", "Plain text terminal" in out.stdout, out.stdout)

    # 9. Missing DRM node: console immediately, no Hyprland attempt.
    fx.reset_fake()
    (fx.state_dir / "retries").unlink(missing_ok=True)
    fx.cmdline.write_text("root=UUID=test rw\n", encoding="utf-8")
    for card in fx.dri.glob("card*"):
        card.unlink()
    out = fx.run_session()
    check("no DRM: Hyprland never runs", len(fx.fake_runs()) == 0, str(fx.fake_runs()))
    check("no DRM: reason on console", "no DRM device" in out.stdout, out.stdout)
    check("no DRM: plain terminal offered", "Plain text terminal" in out.stdout, out.stdout)
    (fx.dri / "card0").write_text("", encoding="utf-8")

    # 10. Missing Hyprland binary: message and shell, no retry.
    fx.reset_fake()
    out = fx.run_session(ANGEL_SESSION_HYPRLAND=str(fx.base / "no-hyprland"))
    check("no Hyprland: exits through shell", out.returncode == 0, out.stderr)
    check("no Hyprland: clear message", "not installed" in out.stderr, out.stderr)

    # 11. Debug boot mode still uses the rescue path.
    fx.reset_fake()
    (fx.state_dir / "retries").unlink(missing_ok=True)
    fx.mode.write_text("debug\n", encoding="utf-8")
    out = fx.run_session(FAKE_HYPR_FAIL_RUNS="9")
    runs = fx.fake_runs()
    check("debug mode: debug banner shown", "debug mode" in out.stdout, out.stdout)
    check("debug mode: bounded retries then console", len(runs) == 2 and "Plain text terminal" in out.stdout,
          f"runs={runs} out={out.stdout!r}")
    fx.mode.write_text("normal\n", encoding="utf-8")

    # 12. Installer mode still reaches the installer path (no Hyprland).
    fx.reset_fake()
    fx.mode.write_text("installer\n", encoding="utf-8")
    out = fx.run_session()
    check("installer mode: installer banner shown", "AngelOS! Installer" in out.stdout, out.stdout)
    check("installer mode: Hyprland never runs", len(fx.fake_runs()) == 0, str(fx.fake_runs()))
    fx.mode.write_text("normal\n", encoding="utf-8")


def main() -> int:
    if not SCRIPT.is_file():
        check("angel-session exists", False, str(SCRIPT))
        print(f"\n{total} checks, {failures} failures")
        return 1
    with tempfile.TemporaryDirectory(prefix="angel-session-test-") as tmp:
        fx = Fixture(Path(tmp))
        test_policy(fx)
        test_retry_logic(fx)
        test_diagnose(fx)
        test_full_run(fx)
    print(f"\n{total} checks, {failures} failures")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
