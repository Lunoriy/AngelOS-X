#!/usr/bin/env python3
"""Self-tests for tools/run-tests.py using fake tests in temporary roots."""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RUNNER = ROOT / "tools" / "run-tests.py"
FAKE_ONLY = "tools/test-fake-*"


class RunTestsRunnerTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="angelos-run-tests-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / "tools").mkdir()

    def write_fake(self, name: str, body: str, directive: str = "") -> Path:
        path = self.root / "tools" / name
        lines = ["#!/usr/bin/env python3"]
        if directive:
            lines.append(f"# run-tests: {directive}")
        lines.append(body)
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        path.chmod(0o755)
        return path

    def run_runner(
        self,
        *args: str,
        only: str | None = FAKE_ONLY,
        root: Path | None = None,
        env: dict[str, str] | None = None,
    ) -> subprocess.CompletedProcess[str]:
        command = [
            sys.executable,
            str(RUNNER),
            "--root",
            str(root or self.root),
        ]
        if only is not None and "--only" not in args:
            command += ["--only", only]
        command += list(args)
        return subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=30,
            env=env,
        )

    def test_all_ok_json_and_human_summary(self) -> None:
        self.write_fake("test-fake-ok-a.py", "print('alpha output')")
        self.write_fake("test-fake-ok-b.py", "print('beta output')")

        result = self.run_runner("--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertTrue(report["ok"])
        self.assertEqual(
            {key: report["summary"][key] for key in ("total", "passed", "failed", "skipped")},
            {"total": 2, "passed": 2, "failed": 0, "skipped": 0},
        )
        self.assertEqual([test["status"] for test in report["tests"]], ["pass", "pass"])
        self.assertIn("alpha output", report["tests"][0]["output"])

        human = self.run_runner("--quiet")
        self.assertEqual(human.returncode, 0, human.stderr)
        self.assertIn("RESULT", human.stdout)
        self.assertIn("tools/test-fake-ok-a.py", human.stdout)
        self.assertIn("tools/test-fake-ok-b.py", human.stdout)
        self.assertRegex(
            human.stdout,
            r"Summary: 2 passed, 0 failed, 0 skipped \(2 total\) in \d+\.\d+s",
        )

    def test_failure_sets_exit_code_and_is_reported(self) -> None:
        self.write_fake("test-fake-fail.py", "print('boom from fake')\nraise SystemExit(3)")

        result = self.run_runner("--json")
        self.assertEqual(result.returncode, 1)
        report = json.loads(result.stdout)
        self.assertFalse(report["ok"])
        self.assertEqual(report["summary"]["failed"], 1)
        test = report["tests"][0]
        self.assertEqual(test["status"], "fail")
        self.assertEqual(test["returncode"], 3)
        self.assertIn("exit code 3", test["reason"])
        self.assertIn("boom from fake", test["output"])

        human = self.run_runner()
        self.assertEqual(human.returncode, 1)
        self.assertIn("--- output: tools/test-fake-fail.py (exit code 3) ---", human.stdout)
        self.assertIn("boom from fake", human.stdout)
        self.assertIn("Summary: 0 passed, 1 failed, 0 skipped (1 total)", human.stdout)

    def test_timeout_is_failure_and_kills_test(self) -> None:
        self.write_fake("test-fake-timeout.py", "import time\ntime.sleep(30)")

        result = self.run_runner("--json", "--timeout", "0.3")
        self.assertEqual(result.returncode, 1)
        report = json.loads(result.stdout)
        test = report["tests"][0]
        self.assertEqual(test["status"], "fail")
        self.assertTrue(test["timed_out"])
        self.assertIn("timeout after", test["reason"])
        self.assertLess(test["duration_seconds"], 5.0)
        self.assertEqual(report["summary"]["timeouts"], 1)
        self.assertEqual(report["summary"]["failed"], 1)

    def test_missing_zsh_and_luac_are_skips_not_failures(self) -> None:
        marker = self.root / "fake-ran.txt"
        self.write_fake(
            "test-fake-tools.py",
            f"from pathlib import Path\nPath({str(marker)!r}).write_text('ran')\n"
            "raise SystemExit(42)",
            directive="requires=zsh, luac",
        )
        empty_bin = self.root / "empty-bin"
        empty_bin.mkdir()
        env = os.environ.copy()
        env["PATH"] = str(empty_bin)

        result = self.run_runner("--json", env=env)
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        test = report["tests"][0]
        self.assertEqual(test["status"], "skip")
        self.assertIn("missing tool:", test["reason"])
        self.assertIn("zsh", test["reason"])
        self.assertIn("luac", test["reason"])
        self.assertFalse(marker.exists())
        self.assertEqual(report["summary"]["skipped"], 1)
        self.assertEqual(report["summary"]["failed"], 0)

    def test_only_and_list(self) -> None:
        self.write_fake("test-fake-ok.py", "print('ok')")
        self.write_fake("test-fake-fail.py", "raise SystemExit(1)")

        listed = self.run_runner("--list", "--only", "tools/test-fake-ok*")
        self.assertEqual(listed.returncode, 0, listed.stderr)
        self.assertEqual(listed.stdout.splitlines(), ["tools/test-fake-ok.py"])

        substring = self.run_runner("--json", "--only", "test-fake-ok")
        self.assertEqual(substring.returncode, 0, substring.stderr)
        report = json.loads(substring.stdout)
        self.assertEqual([test["name"] for test in report["tests"]], ["tools/test-fake-ok.py"])

        no_match = self.run_runner("--only", "no-such-test-pattern")
        self.assertEqual(no_match.returncode, 2)
        self.assertIn("No tests match", no_match.stderr)

    def test_quiet_suppresses_progress_and_test_output(self) -> None:
        self.write_fake("test-fake-fail.py", "print('secret test output')\nraise SystemExit(1)")

        quiet = self.run_runner("--quiet")
        self.assertEqual(quiet.returncode, 1)
        self.assertNotIn("secret test output", quiet.stdout)
        self.assertNotIn("[1/1]", quiet.stdout)
        self.assertIn("FAIL", quiet.stdout)
        self.assertIn("Summary: 0 passed, 1 failed, 0 skipped (1 total)", quiet.stdout)

        normal = self.run_runner()
        self.assertIn("secret test output", normal.stdout)
        self.assertIn("[1/1]", normal.stdout)

    def test_partial_checkout_lists_missing_targets_as_skips(self) -> None:
        empty_root = self.root / "partial"
        empty_root.mkdir()

        result = self.run_runner("--quiet", only=None, root=empty_root)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("kernel/source/assemble.sh", result.stdout)
        self.assertIn("tools/ci-static-check.py", result.stdout)
        self.assertIn("SKIP", result.stdout)
        self.assertRegex(result.stdout, r"Summary: 0 passed, 0 failed, (\d+) skipped \(\1 total\)")
        skipped = int(re.search(r"Summary: 0 passed, 0 failed, (\d+) skipped", result.stdout).group(1))
        self.assertGreaterEqual(skipped, 20)

        json_result = self.run_runner("--json", only=None, root=empty_root)
        self.assertEqual(json_result.returncode, 0, json_result.stderr)
        report = json.loads(json_result.stdout)
        self.assertTrue(report["ok"])
        self.assertEqual(report["summary"]["failed"], 0)
        self.assertEqual(report["summary"]["skipped"], report["summary"]["total"])
        self.assertTrue(all(test["status"] == "skip" for test in report["tests"]))
        self.assertTrue(all(test["reason"] == "missing file" for test in report["tests"]))

    def test_kernel_targets_skip_when_source_parts_are_missing(self) -> None:
        kernel_source = self.root / "kernel" / "source"
        kernel_source.mkdir(parents=True)
        (self.root / "kernel" / "PKGBUILD").write_text("pkgver=9.9.9\n", encoding="utf-8")
        assemble = kernel_source / "assemble.sh"
        assemble.write_text("#!/usr/bin/env bash\nexit 99\n", encoding="utf-8")
        patches = self.root / "tools" / "check-patches.sh"
        patches.write_text("#!/usr/bin/env bash\nexit 99\n", encoding="utf-8")

        command = [
            sys.executable,
            str(RUNNER),
            "--root",
            str(self.root),
            "--json",
            "--only",
            "kernel/source/assemble.sh",
            "--only",
            "tools/check-patches.sh",
        ]
        result = subprocess.run(command, capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(len(report["tests"]), 2)
        for test in report["tests"]:
            self.assertEqual(test["status"], "skip")
            self.assertIn("kernel source parts for Linux 9.9.9 not present", test["reason"])


if __name__ == "__main__":
    unittest.main()
