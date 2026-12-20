#!/usr/bin/env python3
"""Extra CI checks that run without Arch or a display.

Checks:
  * YAML syntax for tracked ``.yml`` and ``.yaml`` files (needs PyYAML)
  * profile/profiledef.sh settings and file_permissions syntax
  * repo paths named in .github/workflows/*.yml that do not exist
  * German UI text anywhere under profile/airootfs and
    packages/angelos-suite/rootfs (error)

Exit status is 1 when an error is found. Warnings do not fail the run.
The result is printed and, when GITHUB_STEP_SUMMARY is set, appended to it.
"""
from __future__ import annotations

import os
import posixpath
import re
import subprocess
import sys
from pathlib import Path

try:
    import yaml  # type: ignore
except ImportError:  # pragma: no cover - optional dependency
    yaml = None

GENERATED_PREFIXES = (
    "profile/pacman.conf",
    "profile/repo/",
    "profile/airootfs/usr/share/angelos/repo",
    "profile/airootfs/usr/local/bin/angelbootd",
    "profile/airootfs/usr/share/angelos/splash/",
    "build/",
    "out/",
    "work/",
)

PROFILEDEF_REQUIRED = (
    "iso_name",
    "iso_label",
    "iso_publisher",
    "iso_application",
    "iso_version",
    "install_dir",
    "buildmodes",
    "bootmodes",
    "arch",
    "pacman_conf",
    "airootfs_image_type",
)

REPO_PATH_RE = re.compile(
    r"(?<![\w./-])((?:tools|tests|profile|kernel|keyring|branding|src)/[A-Za-z0-9_./*-]+)"
)

GERMAN_UI = re.compile(
    r"\b(?:Fehler|FEHLER|Ungültig|ungültig|bitte|Bitte|ausführen|Ausführen|"
    r"Datei|Dateien|Benutzer|Benutzername|Schlüssel|Schließen|schließen|"
    r"Zurück|Speichern|Abbrechen|Löschen|löschen|Bestätigen|Einstellungen|"
    r"Netzwerk|Netzwerkverbindung|Gerät|Geräte|Wiedergabe|Lautstärke|"
    r"Tastenkürzel|verbunden|getrennt|Suche|suchen|gefunden|geladen|startet|"
    r"läuft|beendet|erstellt|öffnet|schließt|Eingabe|Auswahl|Übersicht|"
    r"verfügbar|vorhanden|Hinzufügen|Entfernen|Aktualisieren|Fertig)\b"
)

BINARY_SUFFIXES = (
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".mp4", ".oga", ".ogg",
    ".mp3", ".zip", ".zst", ".xz", ".gz", ".rgba", ".ko", ".pkg",
)


class Report:
    def __init__(self) -> None:
        self.errors: list[str] = []
        self.warnings: list[str] = []
        self.notes: list[str] = []

    def error(self, message: str) -> None:
        self.errors.append(message)

    def warn(self, message: str) -> None:
        self.warnings.append(message)

    def note(self, message: str) -> None:
        self.notes.append(message)


def tracked_files(root: Path) -> list[str]:
    proc = subprocess.run(
        ["git", "-C", str(root), "ls-files", "-z"],
        capture_output=True,
        timeout=120,
    )
    if proc.returncode == 0 and proc.stdout:
        return sorted(
            item.decode("utf-8", "replace")
            for item in proc.stdout.split(b"\0")
            if item
        )
    files: list[str] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [name for name in dirnames if name not in (".git", "__pycache__")]
        for name in filenames:
            files.append(Path(dirpath, name).relative_to(root).as_posix())
    return sorted(files)


class Repository:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.files = tracked_files(root)
        self.file_set = set(self.files)
        self.dirs: set[str] = set()
        for path in self.files:
            parts = path.split("/")[:-1]
            for index in range(1, len(parts) + 1):
                self.dirs.add("/".join(parts[:index]))

    def is_file(self, path: str) -> bool:
        return path in self.file_set

    def exists(self, path: str) -> bool:
        path = path.strip("/")
        return path in self.file_set or path in self.dirs

    def read_text(self, path: str) -> str:
        return (self.root / path).read_text(encoding="utf-8", errors="replace")


def is_generated(path: str) -> bool:
    return any(
        path == prefix.rstrip("/") or path.startswith(prefix)
        for prefix in GENERATED_PREFIXES
    )


def check_yaml(repo: Repository, report: Report) -> None:
    paths = [
        path for path in repo.files
        if path.lower().endswith((".yml", ".yaml"))
        and not path.lower().endswith(BINARY_SUFFIXES)
    ]
    if yaml is None:
        if paths:
            report.warn(f"yaml syntax check skipped for {len(paths)} file(s): PyYAML not installed")
        return
    for path in paths:
        try:
            yaml.safe_load(repo.read_text(path))
        except Exception as exc:  # yaml.YAMLError
            report.error(f"yaml parse failed: {path}: {exc}")
    report.note(f"YAML syntax: {len(paths)} files checked")


def check_profiledef(repo: Repository, report: Report) -> None:
    profiledef = "profile/profiledef.sh"
    if not repo.is_file(profiledef):
        report.error(f"{profiledef} is missing")
        return
    text = repo.read_text(profiledef)
    values: dict[str, str] = {}
    for line in text.splitlines():
        match = re.match(r"^\s*([A-Za-z_][A-Za-z0-9_]*)=(.*)$", line)
        if match:
            values[match.group(1)] = match.group(2).strip()
    for key in PROFILEDEF_REQUIRED:
        if not values.get(key):
            report.error(f"{profiledef}: required setting '{key}' is missing or empty")
    for key in ("buildmodes", "bootmodes"):
        value = values.get(key, "")
        if value and not re.fullmatch(r"\([^)]*\)", value):
            report.error(f"{profiledef}: '{key}' must be a Bash array, got: {value}")
        elif value and not re.findall(r"['\"]([^'\"]+)['\"]", value):
            report.error(f"{profiledef}: '{key}' must contain at least one quoted item")
    for key in ("iso_name", "install_dir", "arch", "airootfs_image_type"):
        value = values.get(key, "").strip("'\"")
        if value and (any(ch.isspace() for ch in value) or "/" in value):
            report.error(f"{profiledef}: '{key}' must be a plain value, got: {value}")
    pacman_conf = values.get("pacman_conf", "").strip("'\"")
    if pacman_conf:
        conf_path = (
            pacman_conf.lstrip("/")
            if pacman_conf.startswith("/")
            else posixpath.normpath(posixpath.join("profile", pacman_conf))
        )
        if not is_generated(conf_path) and not repo.exists(conf_path):
            report.error(
                f"{profiledef}: pacman_conf '{pacman_conf}' not found at {conf_path} "
                "and is not a generated file"
            )

    block = re.search(r"file_permissions=\((.*?)\n\)", text, re.S)
    if not block:
        report.error(f"{profiledef}: file_permissions array is missing or malformed")
        return
    entries = 0
    seen: set[str] = set()
    for raw_line in block.group(1).splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        match = re.fullmatch(r'\["([^"]+)"\]="([^"]+)"', line)
        if not match:
            report.error(f"{profiledef}: malformed file_permissions entry: {line}")
            continue
        path, value = match.groups()
        entries += 1
        if path in seen:
            report.error(f"{profiledef}: duplicate file_permissions entry: {path}")
        seen.add(path)
        if not path.startswith("/") or ".." in path.split("/"):
            report.error(f"{profiledef}: file_permissions path must be absolute and clean: {path}")
        parts = value.split(":")
        if len(parts) not in (2, 3):
            report.error(f"{profiledef}: file_permissions value for {path} must be owner:group:mode")
            continue
        if not all(part.isdigit() for part in parts[:-1]):
            report.error(f"{profiledef}: file_permissions owner/group for {path} must be numeric")
        if not re.fullmatch(r"[0-7]{3,4}", parts[-1]):
            report.error(f"{profiledef}: file_permissions mode for {path} is not octal: {parts[-1]}")
    if entries == 0:
        report.error(f"{profiledef}: file_permissions contains no entries")
    report.note(
        f"Profiledef: {len([key for key in PROFILEDEF_REQUIRED if values.get(key)])} "
        f"required settings, {entries} file_permissions entries checked"
    )


def check_workflow_references(repo: Repository, report: Report) -> None:
    paths = [
        path for path in repo.files
        if path.startswith(".github/workflows/")
        and path.lower().endswith((".yml", ".yaml"))
    ]
    checked = 0
    for path in paths:
        for match in REPO_PATH_RE.finditer(repo.read_text(path)):
            token = match.group(1).rstrip(".,:;)\"'")
            if any(char in token for char in "*$("):
                continue
            if is_generated(token):
                continue
            checked += 1
            if not repo.exists(token):
                report.error(f"{path}: workflow refers to missing path '{token}'")
    report.note(f"Workflow references: {len(paths)} files, {checked} paths checked")


def detect_kind(repo: Repository, path: str) -> str | None:
    low = path.lower()
    if low.endswith(".py"):
        return "python"
    if low.endswith(".sh") or low.endswith(".install"):
        return "bash"
    if low.endswith(".zsh"):
        return "zsh"
    if low.endswith(".lua"):
        return "lua"
    if low.endswith(".conf"):
        return "conf"
    if path in (
        "profile/airootfs/etc/zsh/zprofile",
        "profile/airootfs/etc/zsh/zshenv",
        "profile/airootfs/etc/zsh/zshrc",
        "packages/angelos-suite/rootfs/etc/zsh/zprofile",
        "packages/angelos-suite/rootfs/etc/zsh/zshenv",
        "packages/angelos-suite/rootfs/etc/zsh/zshrc",
    ):
        return "zsh"
    if not repo.is_file(path):
        return None
    try:
        head = repo.read_text(path).splitlines()[0] if repo.read_text(path) else ""
    except (OSError, IndexError):
        return None
    if not head.startswith("#!"):
        return None
    if re.search(r"\bpython(?:3)?\b", head):
        return "python"
    if re.search(r"\bzsh\b", head):
        return "zsh"
    if re.search(r"\b(?:bash|sh|dash)\b", head):
        return "bash"
    if re.search(r"\blua\b", head):
        return "lua"
    return None


def check_german_ui(repo: Repository, report: Report) -> None:
    hits = 0
    for path in repo.files:
        if not path.startswith(("profile/airootfs/", "packages/angelos-suite/rootfs/")):
            continue
        if path.lower().endswith(BINARY_SUFFIXES):
            continue
        kind = detect_kind(repo, path)
        if kind not in ("python", "bash", "zsh", "lua", "conf"):
            continue
        try:
            lines = repo.read_text(path).splitlines()
        except OSError:
            continue
        for number, line in enumerate(lines, 1):
            stripped = line.strip()
            if not stripped or stripped[0] in "#/-*" or stripped.startswith(('"""', "'''")):
                continue
            if GERMAN_UI.search(stripped):
                hits += 1
                report.error(f"German UI text in {path}:{number}: {stripped[:120]}")
    report.note(f"German UI text: {hits} error(s) under profile/airootfs and packages/angelos-suite/rootfs")


def main() -> int:
    root = Path(__file__).resolve().parent.parent
    repo = Repository(root)
    report = Report()
    report.note(f"Tracked files: {len(repo.files)}")
    check_yaml(repo, report)
    check_profiledef(repo, report)
    check_workflow_references(repo, report)
    check_german_ui(repo, report)

    summary = ["## CI hardening checks", ""]
    summary.append(
        f"- Result: **{'FAIL' if report.errors else 'OK'}** "
        f"({len(report.errors)} error(s), {len(report.warnings)} warning(s))"
    )
    summary += [f"- {line}" for line in report.notes]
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
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_path:
        with open(summary_path, "a", encoding="utf-8") as handle:
            handle.write("\n".join(summary) + "\n")
    for item in report.errors[:50]:
        print(f"::error::{item}")
    for item in report.warnings[:50]:
        print(f"::warning::{item}")
    return 1 if report.errors else 0


if __name__ == "__main__":
    sys.exit(main())
