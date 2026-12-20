# Test runner

`tools/run-tests.py` runs all project tests in one pass. Each test runs in its
own process with a timeout. At the end the runner prints a table and a summary.
`make test` calls the same runner.

## What runs

The runner discovers:

- `tests/*.sh` and `tests/test_*.py`
- `tools/test-*.py`
- `profile/airootfs/usr/share/angelos/bar/tests/` and
  `profile/airootfs/usr/share/angelos/launcher/tests/` (and other
  `profile/airootfs/usr/share/angelos/*/tests/test_*.py` and `test_*.py` tests)
- `tools/ci-static-check.py`
- `kernel/source/assemble.sh` (only when the kernel source parts are present)
- `tools/check-patches.sh`
- `angelvd.py --selftest`

Known tests are kept in a list. If a partial checkout misses one of them, the
runner still shows the test and reports SKIP. A missing tool also gives SKIP.
Tests that need Linux give SKIP on other systems. A test can declare its needs
in the first 20 lines:

```sh
# run-tests: requires=zsh, luac
# run-tests: linux-only
```

The `luac` requirement also accepts `luac5.4` and `luac5.3`.

## Usage

```bash
python3 tools/run-tests.py
python3 tools/run-tests.py --list
python3 tools/run-tests.py --only 'tools/test-*'
python3 tools/run-tests.py --quiet
python3 tools/run-tests.py --json
python3 tools/run-tests.py --timeout 180
make test
```

Options:

- `--list` prints the selected test names and runs nothing.
- `--only PATTERN` keeps tests whose name contains the text or matches it as a
  shell glob. Repeat the option to use more than one pattern.
- `--quiet` hides per-test progress and test output. Only the table and the
  summary remain.
- `--json` prints one JSON report to stdout. It contains `ok`, `summary` and
  one entry per test, including its output.
- `--timeout SECONDS` sets the limit per test (default 120 seconds).
- `--root DIR` runs against another checkout or a partial checkout.

The exit status is 0 when all tests pass or skip, 1 when a test fails or times
out, and 2 for an invalid selection.

## Self-test

`tools/test-run-tests.py` starts the runner against temporary fake tests. It
covers passing tests, a failure, a timeout, skipped tests with missing tools,
the `--list`/`--only`/`--quiet`/`--json` options and partial checkouts:

```bash
python3 tools/test-run-tests.py
```
