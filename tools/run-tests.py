#!/usr/bin/env python3
"""Run every AngelOS! project test in its own process.

The runner discovers tests from the repository, starts each one with a
timeout, classifies the result as PASS, FAIL or SKIP, and prints a table and a
summary. Missing files (partial checkout), missing tools and Linux-only tests
on other systems are SKIP, not FAIL.
"""
from __future__ import annotations

import argparse
import dataclasses
import fnmatch
import json
import os
import platform
import re
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

DEFAULT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_TIMEOUT = 120.0

KNOWN_TEST_FILES = (
    "tests/test-angel-history.sh",
    "tests/test_cli_dispatch.sh",
    "tests/test_hypr_session.py",
    "tests/test_installer_hardening.sh",
    "tests/test_shell_tools.sh",
    "tools/ci-static-check.py",
    "tools/check-patches.sh",
    "tools/test-angel-core.py",
    "tools/test-angel-doctor.py",
    "tools/test-angel-files.py",
    "tools/test-angel-user.py",
    "tools/test-angel-vlc.py",
    "tools/test-boot-selection.py",
    "tools/test-boot-verify.py",
    "tools/test-color-mode.py",
    "tools/test-firefox-glass.py",
    "tools/test-mai.py",
    "tools/test-network-bluetooth.py",
    "tools/test-power.py",
    "tools/test-qemu-install-hardening.py",
    "tools/test-qemu-install.py",
    "tools/test-run-tests.py",
    "tools/test-screenshots.py",
    "tools/test-session-rescue.py",
    "tools/test-update-e2e.py",
    "kernel/source/assemble.sh",
    "packages/angelos-suite/rootfs/usr/share/angelos/bar/tests/test_bar.py",
    "packages/angelos-suite/rootfs/usr/share/angelos/launcher/tests/test_launcher.py",
    "packages/angelos-suite/rootfs/usr/share/angelos/shell/tests/test_shell.py",
    "packages/angelos-suite/rootfs/usr/share/angelos/tools/tests/test_desktop_tools.py",
)

DISCOVERY_PATTERNS = (
    "tests/*.sh",
    "tests/test_*.py",
    "tools/test-*.py",
    "tools/test_*.py",
    "bar/tests/test_*.py",
    "launcher/tests/test_*.py",
    "packages/angelos-suite/rootfs/usr/share/angelos/*/tests/test_*.py",
    "packages/angelos-suite/rootfs/usr/share/angelos/*/test_*.py",
)

TUI_SELFTEST_FILE = "packages/angelos-suite/rootfs/usr/share/angelos/tui/angelvd.py"
TUI_SELFTEST_NAME = f"{TUI_SELFTEST_FILE} --selftest"

EXTRA_REQUIREMENTS = {
    "tools/test-update-e2e.py": ("gpg", "zstd", "tar"),
    "kernel/source/assemble.sh": ("bash", "sed", "sha256sum", "cat"),
    "tools/check-patches.sh": ("bash", "tar", "xz", "patch"),
}

LINUX_ONLY_FILES = {
    "kernel/source/assemble.sh",
    "tools/check-patches.sh",
}

TOOL_ALTERNATIVES = {
    "luac": ("luac5.4", "luac", "luac5.3"),
}

DIRECTIVE_RE = re.compile(r"^\s*#\s*run-tests:\s*(.+?)\s*$")


@dataclasses.dataclass(frozen=True)
class TestCase:
    name: str
    path: Path
    command: tuple[str, ...]
    cwd: Path
    requires: tuple[str, ...] = ()
    linux_only: bool = False
    precheck: str = ""


@dataclasses.dataclass
class TestResult:
    name: str
    status: str
    duration: float
    returncode: int | None = None
    timed_out: bool = False
    reason: str = ""
    output: str = ""


def read_directives(path: Path) -> tuple[list[str], bool]:
    """Read optional '# run-tests: requires=...' / 'linux-only' markers."""
    requires: list[str] = []
    linux_only = False
    try:
        with path.open(encoding="utf-8", errors="replace") as handle:
            for _ in range(20):
                line = handle.readline()
                if not line:
                    break
                match = DIRECTIVE_RE.match(line)
                if not match:
                    continue
                value = match.group(1).strip()
                if value.startswith("requires="):
                    for tool in re.split(r"[,\s]+", value[len("requires="):]):
                        if tool and tool not in requires:
                            requires.append(tool)
                elif value == "linux-only":
                    linux_only = True
    except OSError:
        pass
    return requires, linux_only


def default_requires(rel: str) -> list[str]:
    if rel in EXTRA_REQUIREMENTS:
        return list(EXTRA_REQUIREMENTS[rel])
    if rel.endswith(".sh"):
        return ["bash"]
    return []


def read_shebang(path: Path) -> str:
    try:
        with path.open("rb") as handle:
            line = handle.readline(256)
    except OSError:
        return ""
    if not line.startswith(b"#!"):
        return ""
    return line[2:].decode("utf-8", "replace").strip()


def make_script_case(root: Path, rel: str) -> TestCase:
    path = root / rel
    exists = path.is_file()
    marker_requires, marker_linux = read_directives(path) if exists else ([], False)
    requires = default_requires(rel)
    for tool in marker_requires:
        if tool not in requires:
            requires.append(tool)
    linux_only = (
        rel in LINUX_ONLY_FILES
        or (rel.startswith("tests/") and rel.endswith(".sh"))
        or marker_linux
    )
    if rel.endswith(".sh"):
        shebang = read_shebang(path) if exists else ""
        if re.search(r"\bzsh\b", shebang):
            command = ("zsh", rel)
            requires = ["zsh"] + [tool for tool in requires if tool != "bash"]
        else:
            command = ("bash", rel)
        precheck = ""
    else:
        command = (sys.executable, rel)
        precheck = ""
    if rel == "kernel/source/assemble.sh":
        precheck = "kernel-assemble"
    elif rel == "tools/check-patches.sh":
        precheck = "kernel-patches"
    return TestCase(
        name=rel,
        path=path,
        command=command,
        cwd=root,
        requires=tuple(requires),
        linux_only=linux_only,
        precheck=precheck,
    )


def make_tui_case(root: Path) -> TestCase:
    path = root / TUI_SELFTEST_FILE
    return TestCase(
        name=TUI_SELFTEST_NAME,
        path=path,
        command=(sys.executable, "angelvd.py", "--selftest"),
        cwd=path.parent,
        precheck="tui",
    )


def discover(root: Path) -> list[TestCase]:
    cases: dict[str, TestCase] = {}
    for rel in KNOWN_TEST_FILES:
        cases[rel] = make_script_case(root, rel)
    for pattern in DISCOVERY_PATTERNS:
        try:
            matches = sorted(root.glob(pattern))
        except OSError:
            matches = []
        for path in matches:
            try:
                if not path.is_file():
                    continue
                rel = path.relative_to(root).as_posix()
            except (OSError, ValueError):
                continue
            if rel not in cases:
                cases[rel] = make_script_case(root, rel)
    cases[TUI_SELFTEST_NAME] = make_tui_case(root)
    return sorted(cases.values(), key=lambda case: case.name)


def matches_pattern(name: str, pattern: str) -> bool:
    if any(char in pattern for char in "*?["):
        return fnmatch.fnmatchcase(name, pattern)
    return pattern.lower() in name.lower()


def select_cases(cases: list[TestCase], patterns: list[str]) -> list[TestCase]:
    if not patterns:
        return cases
    return [
        case for case in cases
        if any(matches_pattern(case.name, pattern) for pattern in patterns)
    ]


def kernel_version(root: Path) -> tuple[str | None, str | None]:
    pkgbuild = root / "kernel" / "PKGBUILD"
    if not pkgbuild.is_file():
        return None, "kernel/PKGBUILD missing"
    try:
        text = pkgbuild.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        return None, f"cannot read kernel/PKGBUILD: {exc}"
    for line in text.splitlines():
        match = re.match(r"^\s*pkgver=['\"]?([^'\"\s]+)['\"]?\s*$", line)
        if match:
            return match.group(1), None
    return None, "cannot read pkgver from kernel/PKGBUILD"


def kernel_parts(root: Path, version: str) -> list[Path]:
    try:
        return [
            path for path in (root / "kernel" / "source").glob(
                f"linux-{version}.tar.xz.part-*"
            )
            if path.is_file()
        ]
    except OSError:
        return []


def resolve_tool(tool: str) -> str | None:
    for name in TOOL_ALTERNATIVES.get(tool, (tool,)):
        found = shutil.which(name)
        if found:
            return found
    return None


def missing_tools(requires: tuple[str, ...]) -> list[str]:
    return [tool for tool in requires if resolve_tool(tool) is None]


def precheck_case(case: TestCase, root: Path) -> str | None:
    try:
        exists = case.path.is_file()
    except OSError:
        exists = False
    if not exists:
        return "missing file"
    if case.linux_only and platform.system() != "Linux":
        return "requires Linux"

    if case.precheck in ("kernel-assemble", "kernel-patches"):
        version, error = kernel_version(root)
        if error or version is None:
            return error or "cannot read kernel version"
        if case.precheck == "kernel-assemble":
            if not kernel_parts(root, version):
                return f"kernel source parts for Linux {version} not present"
        else:
            tarball = root / "kernel" / f"linux-{version}.tar.xz"
            if not tarball.is_file() and not kernel_parts(root, version):
                return f"kernel source parts for Linux {version} not present"
    elif case.precheck == "tui":
        try:
            text = case.path.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            return f"cannot read angelvd.py: {exc}"
        if "--selftest" not in text:
            return "angelvd.py has no --selftest"

    missing = missing_tools(case.requires)
    if missing:
        return "missing tool: " + ", ".join(missing)
    return None


def terminate_process(proc: subprocess.Popen[bytes], force: bool = False) -> None:
    try:
        if os.name == "posix":
            sig = signal.SIGKILL if force else signal.SIGTERM
            os.killpg(proc.pid, sig)
        elif force:
            proc.kill()
        else:
            proc.terminate()
    except (OSError, ProcessLookupError):
        try:
            proc.kill()
        except OSError:
            pass


def run_case(case: TestCase, root: Path, timeout: float) -> TestResult:
    reason = precheck_case(case, root)
    if reason is not None:
        return TestResult(name=case.name, status="skip", duration=0.0, reason=reason)

    started = time.monotonic()
    env = os.environ.copy()
    env.setdefault("PYTHONIOENCODING", "utf-8")
    env.setdefault("PYTHONDONTWRITEBYTECODE", "1")
    popen_kwargs: dict[str, object] = {}
    if os.name == "posix":
        popen_kwargs["start_new_session"] = True

    try:
        proc = subprocess.Popen(
            list(case.command),
            cwd=str(case.cwd),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            env=env,
            **popen_kwargs,
        )
    except FileNotFoundError:
        return TestResult(
            name=case.name,
            status="skip",
            duration=time.monotonic() - started,
            reason=f"missing executable: {case.command[0]}",
        )
    except OSError as exc:
        return TestResult(
            name=case.name,
            status="fail",
            duration=time.monotonic() - started,
            reason=f"could not start: {exc}",
        )

    timed_out = False
    output = b""
    try:
        output, _ = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        timed_out = True
        terminate_process(proc, force=False)
        try:
            output, _ = proc.communicate(timeout=2)
        except subprocess.TimeoutExpired:
            terminate_process(proc, force=True)
            output, _ = proc.communicate()

    duration = time.monotonic() - started
    text = (output or b"").decode("utf-8", "replace")
    if timed_out:
        return TestResult(
            name=case.name,
            status="fail",
            duration=duration,
            returncode=proc.returncode,
            timed_out=True,
            reason=f"timeout after {format_duration(timeout)}",
            output=text,
        )
    if proc.returncode != 0:
        return TestResult(
            name=case.name,
            status="fail",
            duration=duration,
            returncode=proc.returncode,
            reason=f"exit code {proc.returncode}",
            output=text,
        )
    return TestResult(
        name=case.name,
        status="pass",
        duration=duration,
        returncode=0,
        output=text,
    )


def format_duration(seconds: float) -> str:
    if seconds < 10:
        return f"{seconds:.2f}s"
    return f"{seconds:.1f}s"


def summarize(results: list[TestResult], elapsed: float) -> dict[str, object]:
    return {
        "total": len(results),
        "passed": sum(result.status == "pass" for result in results),
        "failed": sum(result.status == "fail" for result in results),
        "skipped": sum(result.status == "skip" for result in results),
        "timeouts": sum(result.timed_out for result in results),
        "duration_seconds": round(elapsed, 3),
    }


def summary_line(summary: dict[str, object]) -> str:
    failed = int(summary["failed"])
    timeouts = int(summary["timeouts"])
    line = f"Summary: {summary['passed']} passed, {failed} failed"
    if timeouts:
        line += f" ({timeouts} timeout{'s' if timeouts != 1 else ''})"
    line += (
        f", {summary['skipped']} skipped ({summary['total']} total) "
        f"in {float(summary['duration_seconds']):.1f}s"
    )
    return line


def print_table(results: list[TestResult]) -> None:
    headers = ("RESULT", "TIME", "TEST", "DETAIL")
    rows = [
        (result.status.upper(), format_duration(result.duration), result.name, result.reason)
        for result in results
    ]
    widths = [
        max(len(headers[index]), *(len(row[index]) for row in rows))
        for index in range(3)
    ]
    pattern = f"{{:<{widths[0]}}}  {{:>{widths[1]}}}  {{:<{widths[2]}}}  {{}}".rstrip()
    print(pattern.format(*headers))
    print(pattern.format(*(("-" * width) for width in widths), "").rstrip())
    for row in rows:
        print(pattern.format(*row).rstrip())


def result_to_json(result: TestResult) -> dict[str, object]:
    return {
        "name": result.name,
        "status": result.status,
        "returncode": result.returncode,
        "timed_out": result.timed_out,
        "duration_seconds": round(result.duration, 3),
        "reason": result.reason,
        "output": result.output,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Run all AngelOS! project tests with a per-test timeout.",
    )
    parser.add_argument(
        "--root",
        default=str(DEFAULT_ROOT),
        help="repository root (default: the checkout containing this script)",
    )
    parser.add_argument(
        "--list",
        action="store_true",
        help="list selected tests and exit without running them",
    )
    parser.add_argument(
        "--only",
        action="append",
        default=[],
        metavar="PATTERN",
        help="run tests whose name contains PATTERN or matches it as a shell glob (repeatable)",
    )
    parser.add_argument(
        "--quiet",
        action="store_true",
        help="suppress per-test progress and failure output; print only table and summary",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="print the report as JSON instead of the human-readable output",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=DEFAULT_TIMEOUT,
        metavar="SECONDS",
        help=f"timeout per test in seconds (default: {DEFAULT_TIMEOUT:g})",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.timeout <= 0:
        parser.error("--timeout must be greater than zero")

    root = Path(args.root).resolve()
    cases = select_cases(discover(root), args.only)
    if not cases:
        pattern_text = ", ".join(args.only) if args.only else "(none)"
        print(f"No tests match: {pattern_text}", file=sys.stderr)
        return 2

    if args.list:
        for case in cases:
            print(case.name)
        return 0

    started = time.monotonic()
    results: list[TestResult] = []
    counter_width = len(str(len(cases)))
    for index, case in enumerate(cases, 1):
        result = run_case(case, root, args.timeout)
        results.append(result)
        if not args.quiet and not args.json:
            detail = f" - {result.reason}" if result.reason else ""
            print(
                f"[{index:>{counter_width}}/{len(cases)}] "
                f"{result.status.upper():<4} {case.name} "
                f"({format_duration(result.duration)}){detail}",
                flush=True,
            )

    elapsed = time.monotonic() - started
    summary = summarize(results, elapsed)

    if args.json:
        report = {
            "root": str(root),
            "ok": summary["failed"] == 0,
            "summary": summary,
            "tests": [result_to_json(result) for result in results],
        }
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        if not args.quiet:
            for result in results:
                if result.status == "fail" and result.output.strip():
                    print(f"\n--- output: {result.name} ({result.reason}) ---")
                    print(result.output.rstrip())
                    print("--- end output ---")
            print()
        print_table(results)
        print()
        print(summary_line(summary))

    return 1 if summary["failed"] else 0


if __name__ == "__main__":
    sys.exit(main())
