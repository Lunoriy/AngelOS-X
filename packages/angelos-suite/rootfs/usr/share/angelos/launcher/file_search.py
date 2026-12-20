"""Pure Python file and folder search for AngelOS!.

No external tools and no index: os.walk with a small depth limit, skipped
hidden and cache folders, a result limit and a time limit. Used by both
`angel-find` and the launcher (in a background thread).
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable

DEFAULT_DEPTH = 4
DEFAULT_LIMIT = 50
DEFAULT_TIMEOUT = 2.0

# Directories that are never entered. Hidden names (.".git", ".cache", ...)
# are skipped as well.
EXCLUDED_DIRS = frozenset({".cache", "node_modules", ".git"})


@dataclass(frozen=True)
class FileHit:
    """One matching file or folder."""

    path: str
    name: str
    is_dir: bool

    def as_dict(self) -> dict[str, object]:
        return {"path": self.path, "name": self.name, "is_dir": self.is_dir}


@dataclass
class SearchOutcome:
    """Result of one search, including truncation details."""

    query: str
    results: list[FileHit] = field(default_factory=list)
    timed_out: bool = False
    limit_reached: bool = False
    cancelled: bool = False
    elapsed: float = 0.0
    time_limit: float = DEFAULT_TIMEOUT

    @property
    def truncated(self) -> bool:
        return self.timed_out or self.limit_reached or self.cancelled

    def message(self) -> str:
        if self.timed_out:
            return (
                f"File search stopped after {self.time_limit:g} s; "
                "partial results shown."
            )
        return ""

    def as_dict(self) -> dict[str, object]:
        return {
            "query": self.query,
            "results": [hit.as_dict() for hit in self.results],
            "truncated": self.truncated,
            "timed_out": self.timed_out,
            "limit_reached": self.limit_reached,
            "cancelled": self.cancelled,
            "elapsed": round(self.elapsed, 3),
            "time_limit": self.time_limit,
            "message": self.message(),
        }


def _normalize_ext(ext: str) -> str:
    value = (ext or "").strip().casefold()
    if value and not value.startswith("."):
        value = "." + value
    return value


def search_files(
    query: str,
    roots: Iterable[str | os.PathLike[str]] | None = None,
    *,
    limit: int = DEFAULT_LIMIT,
    max_depth: int = DEFAULT_DEPTH,
    dirs_only: bool = False,
    ext: str = "",
    timeout: float | None = DEFAULT_TIMEOUT,
    cancel=None,
    clock: Callable[[], float] = time.monotonic,
) -> SearchOutcome:
    """Search for a name part (case-insensitive) below the given roots.

    roots defaults to the home folder. Each root is searched up to max_depth
    path components. Hidden files/folders and .cache, node_modules, .git are
    skipped. The walk stops early on limit, timeout or cancel.
    """
    needle = (query or "").strip().casefold()
    start = clock()
    outcome = SearchOutcome(
        query=query or "",
        time_limit=float(timeout) if timeout is not None else 0.0,
    )
    if not needle:
        outcome.elapsed = clock() - start
        return outcome
    if timeout is not None and timeout <= 0:
        outcome.timed_out = True
        outcome.elapsed = clock() - start
        return outcome

    ext_filter = _normalize_ext(ext)
    max_hits = limit if limit > 0 else None
    if roots is None:
        roots = [Path.home()]

    def expired() -> bool:
        if cancel is not None and cancel.is_set():
            outcome.cancelled = True
            return True
        if timeout is not None and (clock() - start) >= timeout:
            outcome.timed_out = True
            return True
        return False

    def add(path: str, name: str, is_dir: bool) -> bool:
        """Add one hit. Return True when the search must stop (limit)."""
        outcome.results.append(FileHit(path=path, name=name, is_dir=is_dir))
        if max_hits is not None and len(outcome.results) >= max_hits:
            outcome.limit_reached = True
            return True
        return False

    seen_roots: set[str] = set()
    for raw_root in roots:
        root = os.path.abspath(os.path.expanduser(os.fspath(raw_root)))
        if root in seen_roots or not os.path.isdir(root):
            continue
        seen_roots.add(root)
        for dirpath, dirnames, filenames in os.walk(
            root, topdown=True, followlinks=False, onerror=lambda _err: None
        ):
            if expired():
                outcome.elapsed = clock() - start
                return outcome
            rel = os.path.relpath(dirpath, root)
            top_depth = 0 if rel == "." else rel.count(os.sep) + 1
            entry_depth = top_depth + 1

            kept_dirs: list[str] = []
            for name in sorted(dirnames):
                if name.startswith(".") or name in EXCLUDED_DIRS:
                    continue
                if top_depth + 1 < max_depth:
                    kept_dirs.append(name)
                if entry_depth > max_depth:
                    continue
                if expired():
                    outcome.elapsed = clock() - start
                    return outcome
                if not ext_filter and needle in name.casefold():
                    if add(os.path.join(dirpath, name), name, True):
                        outcome.elapsed = clock() - start
                        return outcome
            dirnames[:] = kept_dirs

            if dirs_only or entry_depth > max_depth:
                continue
            for name in sorted(filenames):
                if name.startswith("."):
                    continue
                if ext_filter and os.path.splitext(name)[1].casefold() != ext_filter:
                    continue
                if expired():
                    outcome.elapsed = clock() - start
                    return outcome
                if needle not in name.casefold():
                    continue
                if add(os.path.join(dirpath, name), name, False):
                    outcome.elapsed = clock() - start
                    return outcome

    outcome.elapsed = clock() - start
    return outcome
