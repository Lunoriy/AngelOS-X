#!/usr/bin/env python3
"""Offline tests for AngelOS! file search (angel-find + file_search module).

Builds a temporary folder tree and checks name matching, case-insensitivity,
exclusions, depth, dirs-only, extension filter, limit, timeout and JSON.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "packages/angelos-suite/rootfs/usr/local/bin/angel-find"
LAUNCHER_DIR = ROOT / "packages/angelos-suite/rootfs/usr/share/angelos/launcher"
if str(LAUNCHER_DIR) not in sys.path:
    sys.path.insert(0, str(LAUNCHER_DIR))

import file_search  # noqa: E402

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


def make_tree(base: Path) -> Path:
    root = base / "tree"
    files = [
        "AlphaReport.txt",
        "beta_report.md",
        "alpha-upper.TXT",
        "notes/ALPHA-notes.txt",
        "notes/deep/level2/level3/alpha-deep.txt",
        "photos/alpha.png",
        "photos/Alpha.PNG",
        "photos/alpha.jpg",
        ".hidden/alpha-hidden.txt",
        ".cache/alpha-cache.txt",
        "node_modules/alpha-node.txt",
        ".git/alpha-git.txt",
        "project/.git/alpha-git-deep.txt",
        ".alpha-secret.txt",
    ]
    for rel in files:
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("x", encoding="utf-8")
    (root / "alpha-folder").mkdir()
    (root / "notes/alpha-notes-dir").mkdir()
    return root


def run_cli(*args: str, env: dict[str, str] | None = None,
            cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    full_env = dict(os.environ)
    full_env["PYTHONDONTWRITEBYTECODE"] = "1"
    if env:
        full_env.update(env)
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        capture_output=True,
        text=True,
        env=full_env,
        cwd=str(cwd) if cwd else None,
    )


def result_paths(proc: subprocess.CompletedProcess[str]) -> list[str]:
    return [line for line in proc.stdout.splitlines() if line.strip()]


def test_tree(tmp: Path) -> None:
    root = make_tree(tmp)

    # Name part, case-insensitive, default depth, exclusions.
    proc = run_cli("report", str(root))
    paths = result_paths(proc)
    names = {Path(p).name for p in paths}
    check("name part: finds both report files", names == {"AlphaReport.txt", "beta_report.md"}, str(names))
    check("name part: ignores case", any(p.endswith("AlphaReport.txt") for p in paths), str(paths))

    proc = run_cli("alpha", str(root))
    paths = result_paths(proc)
    joined = "\n".join(paths)
    check("excludes: hidden, cache, node_modules, .git",
          all(part not in joined for part in
              (".hidden", ".cache", "node_modules", ".git", ".alpha-secret")), joined)
    check("excludes: still finds visible nested hits",
          any(p.endswith("notes/ALPHA-notes.txt") for p in paths), joined)
    check("depth: default stops before too deep hit",
          not any(p.endswith("alpha-deep.txt") for p in paths), joined)
    check("depth: foldable directory can match",
          any(p.endswith("alpha-folder") for p in paths), joined)

    proc = run_cli("alpha", str(root), "--depth", "6")
    deep_paths = result_paths(proc)
    check("depth: larger limit reaches deep hit",
          any(p.endswith("notes/deep/level2/level3/alpha-deep.txt") for p in deep_paths),
          "\n".join(deep_paths))

    proc = run_cli("alpha", str(root), "--dirs-only")
    dirs = result_paths(proc)
    check("dirs-only: returns only directories",
          bool(dirs) and all(Path(p).is_dir() for p in dirs), str(dirs))
    check("dirs-only: contains matching folders",
          any(p.endswith("alpha-folder") for p in dirs)
          and any(p.endswith("alpha-notes-dir") for p in dirs), str(dirs))

    proc = run_cli("alpha", str(root), "--type", "png")
    pngs = result_paths(proc)
    check("type filter: extension without dot",
          {Path(p).name for p in pngs} == {"alpha.png", "Alpha.PNG"}, str(pngs))
    proc = run_cli("alpha", str(root), "--type", ".txt")
    txts = result_paths(proc)
    check("type filter: extension with dot, no folders",
          bool(txts) and all(Path(p).suffix.casefold() == ".txt" for p in txts)
          and all(Path(p).is_file() for p in txts), str(txts))

    proc = run_cli("alpha", str(root), "--limit", "2")
    limited = result_paths(proc)
    check("limit: returns at most N text lines", len(limited) == 2, str(limited))

    # Multiple paths are searched together.
    proc = run_cli("report", str(root / "notes"), str(root / "photos"))
    check("paths: given paths replace home", len(result_paths(proc)) == 0, proc.stdout)

    # Default root is $HOME.
    home = tmp / "home"
    (home / "work").mkdir(parents=True)
    (home / "work" / "home-only-note.md").write_text("x", encoding="utf-8")
    proc = run_cli("home-only", env={"HOME": str(home)})
    check("home: default root uses HOME",
          result_paths(proc) == [str((home / "work" / "home-only-note.md").resolve())],
          proc.stdout + proc.stderr)


def test_json(tmp: Path) -> None:
    root = tmp / "tree"
    proc = run_cli("alpha", str(root), "--json", "--limit", "3")
    check("json: exit 0", proc.returncode == 0, proc.stderr)
    try:
        data = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        check("json: parses", False, str(exc))
        return
    check("json: parses and has query", data.get("query") == "alpha", str(data))
    results = data.get("results")
    check("json: results are objects with path/name/is_dir",
          isinstance(results, list) and len(results) == 3
          and all(set(("path", "name", "is_dir")) <= set(item) for item in results),
          str(results))
    check("json: limit is reported",
          data.get("limit_reached") is True and data.get("truncated") is True, str(data))
    check("json: no timeout message", data.get("timed_out") is False
          and data.get("message") == "", str(data))

    proc = run_cli("report", str(root), "--json", "--dirs-only")
    data = json.loads(proc.stdout)
    check("json: dirs-only results are folders",
          data["results"] == [] and data["timed_out"] is False, str(data))

    proc = run_cli("alpha", str(root), "--json", "--timeout", "0")
    data = json.loads(proc.stdout)
    check("json: timeout is reported with English message",
          data.get("timed_out") is True and data.get("truncated") is True
          and "stopped after" in data.get("message", "").lower(), str(data))


def test_timeout_and_limit_library(tmp: Path) -> None:
    root = tmp / "many"
    root.mkdir()
    for index in range(10):
        (root / f"item-{index:02d}.txt").write_text("x", encoding="utf-8")

    total_outcome = file_search.search_files("item", [root], limit=0)
    check("library: unthrottled search finds all", len(total_outcome.results) == 10,
          str(len(total_outcome.results)))

    class FakeClock:
        def __init__(self) -> None:
            self.now = 0.0
            self.calls = 0

        def __call__(self) -> float:
            self.calls += 1
            if self.calls > 6:
                self.now = 5.0
            return self.now

    outcome = file_search.search_files("item", [root], timeout=1.0, clock=FakeClock())
    check("timeout: reports timed_out and truncated",
          outcome.timed_out is True and outcome.truncated is True, str(outcome))
    check("timeout: keeps partial results",
          0 < len(outcome.results) < 10, str(len(outcome.results)))
    check("timeout: English message names the limit",
          "stopped after" in outcome.message() and "partial results" in outcome.message(),
          outcome.message())
    payload = outcome.as_dict()
    check("timeout: JSON includes timed_out and partial results",
          payload["timed_out"] is True and 0 < len(payload["results"]) < 10, str(payload))

    limited = file_search.search_files("item", [root], limit=3)
    check("limit: library stops early",
          len(limited.results) == 3 and limited.limit_reached is True
          and limited.timed_out is False, str(limited))

    proc = run_cli("item", str(root), "--timeout", "0")
    check("timeout: text mode prints hint on stderr",
          proc.returncode == 0 and "Search stopped" not in proc.stdout
          and "stopped after" in proc.stderr.lower(), proc.stderr)


def main() -> int:
    check("angel-find: script exists", SCRIPT.is_file(), str(SCRIPT))
    check("angel-find: executable", os.access(SCRIPT, os.X_OK), "mode is not 0755")
    check("file_search: uses os.walk", "os.walk" in (LAUNCHER_DIR / "file_search.py").read_text(encoding="utf-8"))
    check("file_search: no subprocess or locate tool",
          "subprocess" not in (LAUNCHER_DIR / "file_search.py").read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory(prefix="angel-find-test-") as tmp:
        base = Path(tmp).resolve()
        test_tree(base)
        test_json(base)
        test_timeout_and_limit_library(base)
    print(f"\n{total - failures}/{total} checks passed")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
