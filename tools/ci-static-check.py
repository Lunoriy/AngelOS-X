#!/usr/bin/env python3
"""Static checks for the AngelOS! repository (no Arch build or display needed).

Checks:
  * shell syntax (bash -n, zsh -n if zsh is installed)
  * Python syntax (py_compile)
  * Lua syntax (luac if a luac binary is installed)
  * JSON, JSONC and TOML parsing
  * exec bits in the Git tree against profile/profiledef.sh file_permissions
  * boot video asset size, SHA-256 and duplicate upload
  * stale references in the Makefile and Markdown docs
  * angel-core and the angel/angelos-install wrappers: dispatcher, help text
    and helper targets
  * accidental secrets and private keys in tracked files
  * German UI text in changed files under profile/airootfs and the
    angelos-suite package tree (warning only)

Exit status is 1 when an error is found. Warnings never fail the run.
The result is written to stdout and, when GITHUB_STEP_SUMMARY is set, appended
to the GitHub job summary.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import posixpath
import py_compile
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import unquote

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ci_angel_cli_check import check_angel_cli  # noqa: E402

try:
    import tomllib  # Python 3.11+
except ImportError:  # pragma: no cover - older Python
    try:
        import tomli as tomllib  # type: ignore
    except ImportError:
        tomllib = None

GIT_TIMEOUT = 120
BINARY_SUFFIXES = (
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".mp4", ".oga", ".ogg",
    ".mp3", ".zip", ".zst", ".xz", ".gz", ".rgba", ".ko", ".pkg",
)
MAX_TEXT_BYTES = 1_500_000

BASH_SHEBANG = re.compile(r"^#!.*\b(?:bash|sh|dash)\b")
ZSH_SHEBANG = re.compile(r"^#!.*\bzsh\b")
PY_SHEBANG = re.compile(r"^#!.*\bpython(?:3)?\b")
LUA_SHEBANG = re.compile(r"^#!.*\blua\b")
SHEBANG_ANY = re.compile(r"^#!")

GERMAN_UI = re.compile(
    r"\b(?:Fehler|FEHLER|Ungültig|ungültig|bitte|Bitte|ausführen|Ausführen|"
    r"Datei|Dateien|Benutzer|Benutzername|Schlüssel|Schließen|schließen|"
    r"Zurück|Speichern|Abbrechen|Löschen|löschen|Bestätigen|Einstellungen|"
    r"Netzwerk|Netzwerkverbindung|Gerät|Geräte|Wiedergabe|Lautstärke|"
    r"Tastenkürzel|verbunden|getrennt|Suche|suchen|gefunden|geladen|startet|"
    r"läuft|beendet|erstellt|öffnet|schließt|Eingabe|Auswahl|Übersicht|"
    r"verfügbar|vorhanden|Hinzufügen|Entfernen|Aktualisieren|Fertig)\b"
)

SECRET_PATTERNS = (
    ("private key block", re.compile(r"-----BEGIN (?:[A-Z0-9 ]+ )?PRIVATE KEY(?: BLOCK)?-----")),
    ("age secret key", re.compile(r"\bAGE-SECRET-KEY-1[0-9A-Z]{10,}\b")),
    ("GitHub token", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{20,})\b")),
    ("AWS access key id", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("Slack token", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b")),
)

LEGACY_REFS = (
    ("tools/check.sh", re.compile(r"(?<![\w-])check\.sh\b")),
    ("run-iso", re.compile(r"(?<![\w-])run-iso\b")),
    ("concept.md", re.compile(r"(?<![\w-])concept\.md\b")),
)

# Paths that are generated during an Arch build and are not tracked in Git.
GENERATED_PREFIXES = (
    "build/", "out/", "work/", "keys/", "profile/repo/",
    "profile/pacman.conf", "profile/airootfs/usr/share/angelos/repo",
    "profile/airootfs/usr/local/bin/angelbootd",
    "profile/airootfs/usr/share/angelos/splash/",
    "__pycache__/", "tools/__pycache__/", "branding/__pycache__/",
    "kernel/src/", "kernel/pkg/", "kernel/linux-", "kernel/*.pkg.tar.zst",
    "packages/angelos-suite/src/", "packages/angelos-suite/pkg/",
)

MAKE_ENGLISH = {
    "sure", "sense", "it", "a", "an", "the", "them", "this", "that", "both",
    "all", "each", "one", "two", "more", "most", "visible", "the", "up",
    "from", "with", "for", "and", "or", "to", "of", "in", "on", "by",
    # Kernel build targets mentioned in kernel/README.md, not repo targets.
    "olddefconfig", "menuconfig", "nconfig", "xconfig", "modules",
    "modules_install", "bzImage", "clean", "mrproper",
}


class Report:
    def __init__(self) -> None:
        self.errors: list[str] = []
        self.warnings: list[str] = []
        self.info: list[str] = []

    def error(self, message: str) -> None:
        self.errors.append(message)

    def warn(self, message: str) -> None:
        self.warnings.append(message)

    def note(self, message: str) -> None:
        self.info.append(message)


def run_git(root: Path, args: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(root)] + args,
        capture_output=True, text=True, timeout=GIT_TIMEOUT,
    )


def load_tree(root: Path) -> dict[str, dict[str, str]]:
    """Return tracked paths with mode, type ('blob' or 'commit'/symlink) info."""
    proc = run_git(root, ["ls-tree", "-r", "-z", "HEAD"])
    entries: dict[str, dict[str, str]] = {}
    if proc.returncode == 0 and proc.stdout:
        for item in proc.stdout.split("\0"):
            if not item:
                continue
            meta, path = item.split("\t", 1)
            mode, kind, _sha = meta.split()
            entries[path] = {"mode": mode, "kind": kind}
        return entries
    # Fallback for a plain directory without a Git repository.
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in (".git", "__pycache__")]
        for name in filenames:
            full = Path(dirpath, name)
            rel = full.relative_to(root).as_posix()
            mode = "100755" if os.access(full, os.X_OK) else "100644"
            entries[rel] = {"mode": mode, "kind": "blob"}
    return entries


class Repo:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.tree = load_tree(root)
        self.dirs: set[str] = set()
        for path in self.tree:
            parts = path.split("/")[:-1]
            for i in range(1, len(parts) + 1):
                self.dirs.add("/".join(parts[:i]))

    def exists(self, path: str) -> bool:
        path = path.strip("/")
        return path in self.tree or path in self.dirs

    def is_file(self, path: str) -> bool:
        return path in self.tree

    def mode(self, path: str) -> str:
        return self.tree.get(path, {}).get("mode", "")

    def read_bytes(self, path: str, limit: int | None = None) -> bytes:
        full = self.root / path
        if full.is_symlink():
            return os.readlink(full).encode("utf-8", "replace")
        with open(full, "rb") as handle:
            return handle.read(limit) if limit is not None else handle.read()

    def read_text(self, path: str, limit: int | None = None) -> str:
        return self.read_bytes(path, limit).decode("utf-8", "replace")


def is_binary_path(path: str) -> bool:
    low = path.lower()
    return low.endswith(BINARY_SUFFIXES) or "/linux-" in low and ".tar.xz.part-" in low


def first_line(text: str) -> str:
    return text.splitlines()[0] if text else ""


def detect_kind(repo: Repo, path: str) -> str | None:
    low = path.lower()
    if low.endswith(".py"):
        return "python"
    if low.endswith(".sh"):
        return "bash"
    if low.endswith(".zsh"):
        return "zsh"
    if low.endswith(".lua"):
        return "lua"
    if low.endswith(".json"):
        return "json"
    if low.endswith(".jsonc"):
        return "jsonc"
    if low.endswith(".toml"):
        return "toml"
    if low.endswith(".install"):
        return "bash"
    if path in (
        "packages/angelos-suite/rootfs/etc/zsh/zprofile",
        "packages/angelos-suite/rootfs/etc/zsh/zshenv",
        "packages/angelos-suite/rootfs/etc/zsh/zshrc",
    ):
        return "zsh"
    if not repo.is_file(path):
        return None
    head = first_line(repo.read_text(path, 512))
    if not SHEBANG_ANY.match(head):
        return None
    if PY_SHEBANG.match(head):
        return "python"
    if ZSH_SHEBANG.match(head):
        return "zsh"
    if BASH_SHEBANG.match(head):
        return "bash"
    if LUA_SHEBANG.match(head):
        return "lua"
    return None


def strip_jsonc(text: str) -> str:
    out: list[str] = []
    i, n = 0, len(text)
    in_str = False
    while i < n:
        ch = text[i]
        if in_str:
            out.append(ch)
            if ch == "\\" and i + 1 < n:
                out.append(text[i + 1])
                i += 2
                continue
            if ch == '"':
                in_str = False
            i += 1
            continue
        if ch == '"':
            in_str = True
            out.append(ch)
            i += 1
            continue
        if ch == "/" and i + 1 < n and text[i + 1] == "/":
            while i < n and text[i] not in "\r\n":
                i += 1
            continue
        if ch == "/" and i + 1 < n and text[i + 1] == "*":
            i += 2
            while i + 1 < n and not (text[i] == "*" and text[i + 1] == "/"):
                i += 1
            i += 2
            continue
        out.append(ch)
        i += 1
    cleaned = "".join(out)
    return re.sub(r",(\s*[}\]])", r"\1", cleaned)


def check_syntax(repo: Repo, report: Report) -> None:
    counts = {"bash": 0, "python": 0, "zsh": 0, "lua": 0, "json": 0, "jsonc": 0, "toml": 0}
    skipped: dict[str, int] = {}
    zsh = shutil.which("zsh")
    luac = next((shutil.which(name) for name in ("luac5.4", "luac", "luac5.3") if shutil.which(name)), None)
    tmpdir = tempfile.mkdtemp(prefix="angelos-ci-")
    try:
        for path in sorted(repo.tree):
            info = repo.tree[path]
            if info["kind"] != "blob" or info["mode"].startswith("120000"):
                continue
            if is_binary_path(path):
                continue
            kind = detect_kind(repo, path)
            if kind is None:
                continue
            counts[kind] = counts.get(kind, 0) + 1
            full = repo.root / path
            if kind == "bash":
                proc = subprocess.run(["bash", "-n", str(full)], capture_output=True, text=True)
                if proc.returncode != 0:
                    detail = (proc.stderr or proc.stdout).strip().splitlines()
                    report.error(f"bash -n failed: {path}: {detail[-1] if detail else 'syntax error'}")
            elif kind == "python":
                target = Path(tmpdir) / (re.sub(r"[^A-Za-z0-9_.-]", "_", path) + "c")
                try:
                    py_compile.compile(str(full), cfile=str(target), doraise=True)
                except py_compile.PyCompileError as exc:
                    msg = str(exc).strip().splitlines()
                    report.error(f"py_compile failed: {path}: {msg[-1] if msg else 'syntax error'}")
            elif kind == "zsh":
                if not zsh:
                    skipped["zsh"] = skipped.get("zsh", 0) + 1
                    continue
                proc = subprocess.run([zsh, "-n", str(full)], capture_output=True, text=True)
                if proc.returncode != 0:
                    detail = (proc.stderr or proc.stdout).strip().splitlines()
                    report.error(f"zsh -n failed: {path}: {detail[-1] if detail else 'syntax error'}")
            elif kind == "lua":
                if not luac:
                    skipped["lua"] = skipped.get("lua", 0) + 1
                    continue
                proc = subprocess.run([luac, "-p", str(full)], capture_output=True, text=True)
                if proc.returncode != 0:
                    detail = (proc.stderr or proc.stdout).strip().splitlines()
                    report.error(f"lua syntax check failed: {path}: {detail[-1] if detail else 'syntax error'}")
            elif kind in ("json", "jsonc"):
                text = repo.read_text(path)
                try:
                    json.loads(text if kind == "json" else strip_jsonc(text))
                except json.JSONDecodeError as exc:
                    report.error(f"{kind} parse failed: {path}:{exc.lineno}: {exc.msg}")
            elif kind == "toml":
                if tomllib is None:
                    skipped["toml"] = skipped.get("toml", 0) + 1
                    continue
                try:
                    tomllib.loads(repo.read_text(path))
                except Exception as exc:  # tomllib.TOMLDecodeError
                    report.error(f"toml parse failed: {path}: {exc}")
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)
    report.note(
        "Syntax: {bash} bash, {python} python, {zsh} zsh, {lua} lua, {json} json, "
        "{jsonc} jsonc, {toml} toml".format(**counts)
    )
    for tool, number in sorted(skipped.items()):
        report.warn(f"{tool} syntax check skipped for {number} file(s): tool not installed")


def mode_has_exec(mode: str) -> bool:
    digits = mode[-3:]
    if len(digits) != 3 or any(d not in "01234567" for d in digits):
        return False
    return any(int(d, 8) & 1 for d in digits)


def parse_file_permissions(text: str) -> dict[str, str]:
    match = re.search(r"file_permissions=\((.*?)\n\)", text, re.S)
    if not match:
        return {}
    entries: dict[str, str] = {}
    for item in re.finditer(r'\["([^"]+)"\]="([^"]+)"', match.group(1)):
        raw_path, value = item.groups()
        parts = value.split(":")
        if len(parts) == 3:
            entries[raw_path] = parts[2]
        elif len(parts) == 2:
            entries[raw_path] = parts[1]
    return entries


def check_permissions(repo: Repo, report: Report) -> None:
    profiledef = "profile/profiledef.sh"
    if not repo.is_file(profiledef):
        report.warn(f"{profiledef} is missing; exec-bit check skipped")
        return
    permissions = parse_file_permissions(repo.read_text(profiledef))
    if not permissions:
        report.warn(f"no file_permissions entries found in {profiledef}")
        return
    airootfs = "profile/airootfs"
    checked = 0
    for raw_path, mode in sorted(permissions.items()):
        repo_path = airootfs + "/" + raw_path.lstrip("/")
        want_exec = mode_has_exec(mode)
        if not repo.exists(repo_path):
            report.warn(
                f"file_permissions entry {raw_path} ({mode}) is not tracked in Git; "
                "it is created at build time or optional"
            )
            continue
        if repo.mode(repo_path).startswith("120000"):
            continue
        tracked_mode = repo.mode(repo_path)
        checked += 1
        if want_exec and tracked_mode != "100755":
            report.warn(
                f"{repo_path}: Git mode {tracked_mode} is not executable; "
                f"file_permissions sets {mode} (mkarchiso applies it)"
            )
        if not want_exec and tracked_mode == "100755":
            report.error(
                f"{repo_path}: Git mode 100755 contradicts non-executable "
                f"file_permissions mode {mode}"
            )

    entry_dir = airootfs + "/usr/local/bin/"
    for path, info in sorted(repo.tree.items()):
        if not path.startswith(entry_dir) or path.endswith("/.gitkeep"):
            continue
        if info["kind"] != "blob" or info["mode"] == "100755":
            continue
        rel = path[len(airootfs):]
        declared = permissions.get(rel, "")
        if declared and mode_has_exec(declared):
            continue
        report.error(
            f"{path}: entry point is not executable (Git mode {info['mode']}) and has "
            "no executable file_permissions entry in profiledef.sh"
        )
    report.note(f"Exec bits: {checked} file_permissions entries checked against the Git tree")


def makefile_targets(makefile: str) -> set[str]:
    targets: set[str] = set()
    for line in makefile.splitlines():
        if not line or line[0] in " \t#":
            continue
        match = re.match(r"^([A-Za-z0-9_.-]+)\s*:(?!=)", line)
        if match and match.group(1) not in (".PHONY", ".DEFAULT_GOAL"):
            targets.add(match.group(1))
    return targets


def token_is_generated(token: str) -> bool:
    token = token.lstrip("./")
    if token.startswith(("build/", "out/", "work/", "keys/")):
        return True
    return any(token == prefix.rstrip("/") or token.startswith(prefix) for prefix in GENERATED_PREFIXES)


def check_references(repo: Repo, report: Report) -> None:
    makefile_path = "Makefile"
    if not repo.is_file(makefile_path):
        report.error("Makefile is missing")
        return
    makefile = repo.read_text(makefile_path)
    defined = makefile_targets(makefile)
    targets_checked = 0

    for line in makefile.splitlines():
        stripped = line.strip()
        for match in re.finditer(r"\bmake\s+([a-z][a-z0-9-]*)\b", line):
            target = match.group(1)
            targets_checked += 1
            if target not in defined:
                report.error(f"Makefile refers to undefined target 'make {target}' in: {stripped}")

    for line in makefile.splitlines():
        if not line.startswith("\t"):
            continue
        for match in re.finditer(
            r"(?<![\w$@])((?:\./)?(?:tools|kernel|src|profile|keyring|branding|packages)/[A-Za-z0-9_./*-]+|build\.sh)",
            line,
        ):
            token = match.group(1)
            if any(ch in token for ch in "*$("):
                continue
            if token_is_generated(token):
                continue
            clean = token[2:] if token.startswith("./") else token
            if not repo.exists(clean):
                report.error(f"Makefile recipe refers to missing path '{token}'")

    md_files = [path for path in sorted(repo.tree) if path.lower().endswith(".md")]
    link_count = 0
    for path in md_files:
        text = repo.read_text(path)
        base = posixpath.dirname(path)
        for match in re.finditer(r"\]\(([^)]+)\)", text):
            raw = match.group(1).strip()
            if raw.startswith("<") and ">" in raw:
                target = raw[1:raw.index(">")]
            else:
                target = raw.split()[0] if raw.split() else ""
            if not target or target.startswith("#"):
                continue
            if re.match(r"^[A-Za-z][A-Za-z0-9+.-]*:", target) or target.startswith("//"):
                continue
            clean = unquote(target.split("#", 1)[0].split("?", 1)[0])
            if not clean:
                continue
            link_count += 1
            if clean.startswith("/"):
                resolved = clean.lstrip("/")
            else:
                resolved = posixpath.normpath(posixpath.join(base, clean))
            if resolved.startswith("../") or resolved == "..":
                report.error(f"{path}: link target escapes the repository: {target}")
            elif not repo.exists(resolved):
                report.error(f"{path}: dead link target '{target}' (resolved to {resolved})")
        for match in re.finditer(r"\bmake\s+([a-z][a-z0-9-]*)\b", text):
            target = match.group(1)
            if target in MAKE_ENGLISH or target.startswith(("sure", "sense")):
                continue
            targets_checked += 1
            if target not in defined:
                report.error(f"{path}: refers to undefined target 'make {target}'")

    for path in [makefile_path] + md_files:
        text = makefile if path == makefile_path else repo.read_text(path)
        for name, pattern in LEGACY_REFS:
            if pattern.search(text):
                report.error(f"{path}: stale reference to removed '{name}'")

    report.note(
        f"References: {len(defined)} make targets, {targets_checked} make references, "
        f"{link_count} Markdown links checked"
    )


BOOT_VIDEO_PATH = "packages/angelos-suite/rootfs/usr/share/angelos/boot/angelos-orbital-loop.mp4"
SUITE_TREE = "packages/angelos-suite/rootfs/"
PROFILE_TREE = "profile/airootfs/"
BOOT_VIDEO_SIZE = 227479
BOOT_VIDEO_SHA256 = "46791b26913455009aab7c09aaf152b6f01f5de496c00c5f195a27473fd02de0"


def check_boot_video(repo: Repo, report: Report) -> None:
    if not repo.is_file(BOOT_VIDEO_PATH):
        report.error(f"{BOOT_VIDEO_PATH}: boot video asset is missing")
    else:
        data = repo.read_bytes(BOOT_VIDEO_PATH)
        if len(data) != BOOT_VIDEO_SIZE:
            report.error(
                f"{BOOT_VIDEO_PATH}: size {len(data)} != expected {BOOT_VIDEO_SIZE}"
            )
        digest = hashlib.sha256(data).hexdigest()
        if digest != BOOT_VIDEO_SHA256:
            report.error(
                f"{BOOT_VIDEO_PATH}: SHA-256 {digest} != expected {BOOT_VIDEO_SHA256}"
            )
    for path in sorted(repo.tree):
        if path.endswith("Wings/Orbital/") or "/Wings/Orbital/" in path:
            if path.lower().endswith(".mp4"):
                report.error(f"{path}: duplicate boot video upload still exists")
    report.note(
        f"Boot video: {BOOT_VIDEO_PATH} ({BOOT_VIDEO_SIZE} bytes, SHA-256 checked)"
    )


def check_secrets(repo: Repo, report: Report) -> None:
    scanned = 0
    for path in sorted(repo.tree):
        info = repo.tree[path]
        if info["kind"] != "blob" or is_binary_path(path):
            continue
        try:
            size = (repo.root / path).stat().st_size
        except OSError:
            continue
        if size == 0 or size > MAX_TEXT_BYTES:
            continue
        data = repo.read_bytes(path, 8192)
        if b"\0" in data:
            continue
        text = repo.read_text(path)
        scanned += 1
        for label, pattern in SECRET_PATTERNS:
            match = pattern.search(text)
            if match:
                line = text.count("\n", 0, match.start()) + 1
                report.error(f"possible {label} in {path}:{line}")
    report.note(f"Secrets: {scanned} tracked text files scanned")


def load_changed_files(root: Path, args: argparse.Namespace) -> list[str]:
    if args.changed_files:
        path = Path(args.changed_files)
        if not path.is_absolute():
            path = Path.cwd() / path
        if not path.is_file():
            return []
        return [line.strip() for line in path.read_text(encoding="utf-8", errors="replace").splitlines() if line.strip()]
    return []


def check_german_ui(repo: Repo, changed: list[str], report: Report) -> None:
    if not changed:
        report.note("German UI text: no changed-file list given; check skipped")
        return
    hits = 0
    for path in sorted(set(changed)):
        if not path.startswith((PROFILE_TREE, SUITE_TREE)) or not repo.is_file(path):
            continue
        kind = detect_kind(repo, path)
        if kind not in ("python", "bash", "zsh", "lua") and not path.endswith(".conf"):
            continue
        if is_binary_path(path):
            continue
        try:
            lines = repo.read_text(path).splitlines()
        except OSError:
            continue
        for number, line in enumerate(lines, 1):
            stripped = line.strip()
            if not stripped or stripped[0] in "#/-*" or stripped.startswith('"""') or stripped.startswith("'''"):
                continue
            if GERMAN_UI.search(stripped):
                hits += 1
                report.warn(f"possible German UI text in changed file {path}:{number}: {stripped[:120]}")
    report.note(f"German UI text: {hits} warning(s) in changed files (warning only)")


def write_summary(report: Report, summary_lines: list[str]) -> None:
    summary = Path(os.environ["GITHUB_STEP_SUMMARY"])
    with open(summary, "a", encoding="utf-8") as handle:
        handle.write("\n".join(summary_lines) + "\n")


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="AngelOS! static checks (no Arch build)")
    parser.add_argument("--root", default=".", help="repository root (default: current directory)")
    parser.add_argument("--changed-files", default="", help="file with one changed path per line")
    args = parser.parse_args(argv)

    root = Path(args.root).resolve()
    repo = Repo(root)
    report = Report()
    report.note(f"Tracked files: {len(repo.tree)}")

    check_syntax(repo, report)
    check_permissions(repo, report)
    check_references(repo, report)
    check_angel_cli(repo, report)
    check_boot_video(repo, report)
    check_secrets(repo, report)
    changed = load_changed_files(root, args)
    check_german_ui(repo, changed, report)
    if args.changed_files and not changed:
        report.warn(f"changed-file list '{args.changed_files}' is missing or empty")

    summary = ["## Static checks", ""]
    summary.append(f"- Result: **{'FAIL' if report.errors else 'OK'}** "
                   f"({len(report.errors)} error(s), {len(report.warnings)} warning(s))")
    for line in report.info:
        summary.append(f"- {line}")
    if report.errors:
        summary += ["", "### Errors", ""]
        summary += [f"- {item}" for item in report.errors[:100]]
        if len(report.errors) > 100:
            summary.append(f"- ... and {len(report.errors) - 100} more")
    if report.warnings:
        summary += ["", "### Warnings", ""]
        summary += [f"- {item}" for item in report.warnings[:100]]
        if len(report.warnings) > 100:
            summary.append(f"- ... and {len(report.warnings) - 100} more")

    print("\n".join(summary))
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        write_summary(report, summary)
    for item in report.errors[:50]:
        print(f"::error::{item}")
    for item in report.warnings[:50]:
        print(f"::warning::{item}")
    return 1 if report.errors else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
