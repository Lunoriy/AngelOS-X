#!/usr/bin/env python3
"""AngelOS! backup and restore helper.

usage: angel backup [--out PATH] [--include-dotfiles] [--no-packages]
       angel restore ARCHIVE [--dry-run] [--only config|packages] [--yes]

backup   create a tar.zst archive with a manifest.json (timestamp, AngelOS
         version, hostname, package list and a SHA-256 checksum per member).
         Default content: the user's ~/.config (without caches and browser
         profiles), ~/.local/share/angelos, ~/.zshrc, /etc/angelos/** and the
         installed package list (pacman -Qqe). --include-dotfiles adds
         top-level dotfiles from the home directory.

restore  check the manifest and checksums, show what will be added or
         overwritten, and write only after confirmation (--yes for
         non-interactive runs). Existing files are copied to
         ~/.local/state/angelos/restore-backup-<time> first. Packages are
         installed with pacman only on request and with the pacman output
         in a log file. --noconfirm is only used together with --yes.

Sensitive files (.ssh, .gnupg, keyrings, *.key, wallet), caches, downloads,
Steam libraries and browser profiles are never stored in an archive. Unsafe
member paths and symlinks that leave the archive root are rejected.

Test hooks (same style as the other ANGELOS_* / ANGEL_DOCTOR_* overrides):
  ANGELOS_ETC               system settings directory (default /etc/angelos)
  ANGELOS_PACMAN            pacman binary (default pacman)
  ANGELOS_PACKAGE_LIST      standard package catalog
                            (default /usr/share/angelos/install/packages)
  ANGELOS_BACKUP_FREE_OVERRIDE  free disk space in bytes (for low-space tests)

Exit codes: 0 ok, 1 operation failed, 2 usage error, 3 invalid or unsafe
archive, 4 not enough disk space, 130 cancelled.
"""
from __future__ import annotations

import fnmatch
import hashlib
import io
import json
import os
import posixpath
import shlex
import shutil
import socket
import stat
import subprocess
import sys
import tarfile
import tempfile
import time
from pathlib import Path

FORMAT = "angelos-backup"
SCHEMA = 1
DEFAULT_ETC = "/etc/angelos"
DEFAULT_PACKAGE_LIST = "/usr/share/angelos/install/packages"
MAX_MANIFEST_BYTES = 4 * 1024 * 1024
BACKUP_PREFIX = "angel-backup-"

SENSITIVE_DIRS = {".ssh", ".gnupg", "keyrings", "wallet"}
SENSITIVE_GLOBS = ("*.key", "*.pem", "*.p12", "*.pfx", "id_rsa*", "id_ed25519*",
                   "id_ecdsa*", "id_dsa*")
HISTORY_NAMES = {".zsh_history", ".zsh_history.new"}
CACHE_NAMES = {".cache", "cache", "caches", "cachedata", "gpucache", "code cache",
               "shadercache", "dawncache", "grshadercache", "gpucache", "service worker",
               "crashpad", "blob_storage"}
BROWSER_NAMES = {"google-chrome", "google-chrome-beta", "google-chrome-unstable",
                 "chromium", "bravesoftware", "mozilla", "librewolf", "firefox", "zen",
                 "vivaldi", "opera", "microsoft-edge", "tor-browser", "qutebrowser",
                 "floorp", "waterfox", "palemoon", ".mozilla", ".librewolf", ".waterfox",
                 ".zen", ".firefox"}
HEAVY_NAMES = {"downloads", "steam", "steamapps", "steamlibrary", ".steam", "trash"}
DOTFILE_SKIP = {".config", ".local", ".cache", *HISTORY_NAMES}


class AngelError(Exception):
    def __init__(self, message: str, code: int = 1) -> None:
        super().__init__(message)
        self.code = code


class ArchiveError(AngelError):
    def __init__(self, message: str) -> None:
        super().__init__(message, 3)


def is_within(path: Path, root: Path) -> bool:
    try:
        real_root = os.path.realpath(str(root))
        real_path = os.path.realpath(str(path))
        return real_path == real_root or real_path.startswith(real_root + os.sep)
    except OSError:
        return False


def home_dir() -> Path:
    return Path(os.environ.get("HOME") or str(Path.home()))


def etc_dir() -> Path:
    return Path(os.environ.get("ANGELOS_ETC", DEFAULT_ETC))


def state_dir(home: Path) -> Path:
    return home / ".local/state/angelos"


def free_bytes(path: Path) -> int:
    override = os.environ.get("ANGELOS_BACKUP_FREE_OVERRIDE")
    if override is not None:
        try:
            return int(override)
        except ValueError:
            pass
    probe = path
    while not probe.exists() and probe != probe.parent:
        probe = probe.parent
    st = os.statvfs(str(probe))
    return st.f_bavail * st.f_frsize


def require_free(path: Path, needed: int, what: str) -> None:
    free = free_bytes(path)
    if free < needed:
        raise AngelError(
            f"Not enough free disk space for {what}: need {needed} bytes, "
            f"only {free} bytes available at {path}.",
            4,
        )


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def mode_string(value: int) -> str:
    return f"{stat.S_IMODE(value):04o}"


def parse_mode(text: str) -> int:
    try:
        return int(text, 8) & 0o7777
    except (TypeError, ValueError):
        raise ArchiveError(f"Invalid file mode in manifest: {text!r}") from None


def exclusion_reason(name: str, is_dir: bool) -> str | None:
    low = name.lower()
    if name in SENSITIVE_DIRS or low in SENSITIVE_DIRS:
        return "sensitive"
    for pattern in SENSITIVE_GLOBS:
        if fnmatch.fnmatch(low, pattern):
            return "sensitive"
    if name in HISTORY_NAMES:
        return "history"
    if is_dir:
        if low in CACHE_NAMES:
            return "cache"
        if low in BROWSER_NAMES:
            return "browser"
        if low in HEAVY_NAMES:
            return "heavy"
    return None


def safe_source_symlink(path: Path, target: str, base: Path) -> bool:
    if not target or os.path.isabs(target) or "\\" in target:
        return False
    resolved = os.path.normpath(os.path.join(os.path.dirname(str(path)), target))
    try:
        base_real = os.path.realpath(str(base))
        parent_real = os.path.realpath(os.path.dirname(resolved))
        candidate = os.path.join(parent_real, os.path.basename(resolved))
        return candidate == base_real or candidate.startswith(base_real + os.sep)
    except OSError:
        return False


def safe_archive_link(name: str, link: str) -> bool:
    """A symlink in the archive must stay inside its root (home/ or etc/angelos/)."""
    if not link or link.startswith("/") or "\\" in link or "\x00" in link:
        return False
    root = "home/" if name.startswith("home/") else "etc/angelos/"
    resolved = posixpath.normpath(posixpath.join(posixpath.dirname(name), link))
    if resolved in (".", "..") or resolved.startswith("../") or resolved.startswith("/"):
        return False
    base = root.rstrip("/")
    return resolved == base or resolved.startswith(root)


def package_catalog() -> list[str]:
    path = Path(os.environ.get("ANGELOS_PACKAGE_LIST", DEFAULT_PACKAGE_LIST))
    if not path.is_file():
        return []
    names: list[str] = []
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if line:
            names.append(line.split()[0])
    return names


def installed_packages() -> tuple[list[str] | None, str | None]:
    pacman = os.environ.get("ANGELOS_PACMAN", "pacman")
    if not shutil.which(pacman):
        return None, f"pacman not found: {pacman}"
    try:
        proc = subprocess.run([pacman, "-Qqe"], capture_output=True, text=True, timeout=180)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return None, f"pacman -Qqe failed: {exc}"
    if proc.returncode != 0:
        return None, f"pacman -Qqe exited with code {proc.returncode}"
    packages = sorted({line.strip() for line in proc.stdout.splitlines() if line.strip()})
    return packages, None


def read_release(etc: Path) -> tuple[str, str]:
    version = os.environ.get("ANGELOS_VERSION", "unknown")
    codename = os.environ.get("ANGELOS_CODENAME", "")
    release = etc / "release"
    if release.is_file():
        for raw in release.read_text(encoding="utf-8", errors="replace").splitlines():
            line = raw.strip()
            if line.startswith("ANGELOS_VERSION="):
                version = line.split("=", 1)[1].strip().strip("\"'") or version
            elif line.startswith("ANGELOS_CODENAME="):
                codename = line.split("=", 1)[1].strip().strip("\"'")
    return version, codename


class Collector:
    def __init__(self, home: Path) -> None:
        self.home = home
        self.entries: list[tuple[Path, dict]] = []
        self.skipped: dict[str, list] = {
            "sensitive": [], "cache": [], "browser": [], "heavy": [],
            "history": [], "symlinks": [], "special": [],
        }
        self.total_bytes = 0

    def _add(self, src: Path, arcname: str, info: dict) -> None:
        self.entries.append((src, {"path": arcname, **info}))

    def add_symlink(self, child: Path, arcname: str, st: os.stat_result, base: Path) -> None:
        target = os.readlink(child)
        if not safe_source_symlink(child, target, base):
            self.skipped["symlinks"].append(
                {"path": arcname, "target": target, "reason": "outside archive"}
            )
            return
        self._add(child, arcname, {
            "type": "symlink", "mode": mode_string(st.st_mode), "link": target,
            "sha256": sha256_bytes(target.encode("utf-8", "surrogateescape")),
        })

    def add_file(self, child: Path, arcname: str, st: os.stat_result) -> None:
        try:
            digest = sha256_file(child)
        except OSError as exc:
            self.skipped["special"].append(f"{arcname} ({exc.strerror or exc})")
            return
        self.total_bytes += st.st_size
        self._add(child, arcname, {
            "type": "file", "mode": mode_string(st.st_mode), "size": st.st_size,
            "sha256": digest,
        })

    def add_tree(self, base: Path, arc_root: str) -> None:
        if not base.is_dir():
            return

        def walk(directory: Path, arc_dir: str) -> None:
            try:
                children = sorted(directory.iterdir(), key=lambda item: item.name)
            except OSError:
                return
            for child in children:
                name = child.name
                arcname = f"{arc_dir}/{name}"
                try:
                    st = child.lstat()
                except OSError:
                    continue
                is_link = stat.S_ISLNK(st.st_mode)
                is_dir = stat.S_ISDIR(st.st_mode)
                is_real_dir = is_dir or (is_link and child.is_dir())
                reason = exclusion_reason(name, is_real_dir)
                if reason:
                    if reason == "sensitive":
                        self.skipped["sensitive"].append(arcname)
                    elif reason in self.skipped and len(self.skipped[reason]) < 200:
                        self.skipped[reason].append(arcname)
                    continue
                if is_link:
                    self.add_symlink(child, arcname, st, base)
                elif is_dir:
                    if not is_within(child, base):
                        continue
                    self._add(child, arcname, {
                        "type": "dir", "mode": mode_string(st.st_mode), "size": 0,
                        "sha256": None,
                    })
                    walk(child, arcname)
                elif stat.S_ISREG(st.st_mode):
                    self.add_file(child, arcname, st)
                else:
                    self.skipped["special"].append(arcname)

        walk(base, arc_root)

    def add_single(self, path: Path, arcname: str, base: Path) -> None:
        try:
            st = path.lstat()
        except OSError:
            return
        reason = exclusion_reason(path.name, False)
        if reason:
            if reason == "sensitive":
                self.skipped["sensitive"].append(arcname)
            return
        if stat.S_ISLNK(st.st_mode):
            self.add_symlink(path, arcname, st, base)
        elif stat.S_ISREG(st.st_mode):
            self.add_file(path, arcname, st)

    def add_dotfiles(self) -> None:
        try:
            children = sorted(self.home.iterdir(), key=lambda item: item.name)
        except OSError:
            return
        for child in children:
            name = child.name
            if not name.startswith(".") or name in DOTFILE_SKIP:
                continue
            arcname = f"home/{name}"
            try:
                st = child.lstat()
            except OSError:
                continue
            is_link = stat.S_ISLNK(st.st_mode)
            is_dir = stat.S_ISDIR(st.st_mode) or (is_link and child.is_dir())
            reason = exclusion_reason(name, is_dir)
            if reason:
                if reason == "sensitive":
                    self.skipped["sensitive"].append(arcname)
                elif reason in self.skipped and len(self.skipped[reason]) < 200:
                    self.skipped[reason].append(arcname)
                continue
            if is_link:
                self.add_symlink(child, arcname, st, self.home)
            elif is_dir:
                self._add(child, arcname, {
                    "type": "dir", "mode": mode_string(st.st_mode), "size": 0,
                    "sha256": None,
                })
                self.add_tree(child, arcname)
            elif stat.S_ISREG(st.st_mode):
                self.add_file(child, arcname, st)


def cmd_backup(argv: list[str]) -> int:
    out_arg: str | None = None
    include_dotfiles = False
    include_packages = True
    while argv:
        arg = argv.pop(0)
        if arg == "--out":
            if not argv:
                raise AngelError("angel backup: --out needs a path.", 2)
            out_arg = argv.pop(0)
        elif arg.startswith("--out="):
            out_arg = arg.split("=", 1)[1]
        elif arg == "--include-dotfiles":
            include_dotfiles = True
        elif arg == "--no-packages":
            include_packages = False
        elif arg in ("-h", "--help"):
            print("Usage: angel backup [--out PATH] [--include-dotfiles] [--no-packages]")
            return 0
        else:
            raise AngelError(f"angel backup: unknown option: {arg}", 2)

    home = home_dir()
    etc = etc_dir()
    zstd = shutil.which("zstd")
    if not zstd:
        raise AngelError("zstd is missing (install zstd).", 1)

    collector = Collector(home)
    collector.add_tree(home / ".config", "home/.config")
    collector.add_tree(home / ".local/share/angelos", "home/.local/share/angelos")
    collector.add_single(home / ".zshrc", "home/.zshrc", home)
    if include_dotfiles:
        collector.add_dotfiles()
    collector.add_tree(etc, "etc/angelos")

    packages: list[str] = []
    packages_error: str | None = None
    standard_apps: list[str] = []
    if include_packages:
        found, packages_error = installed_packages()
        if found is not None:
            packages = found
            catalog = set(package_catalog())
            standard_apps = sorted(set(packages) & catalog) if catalog else list(packages)
        else:
            print(f"Warning: package list not saved: {packages_error}", file=sys.stderr)

    version, codename = read_release(etc)
    created_epoch = int(time.time())
    created_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(created_epoch))
    stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(created_epoch))

    if out_arg:
        out = Path(os.path.expanduser(out_arg))
        if out.exists() and out.is_dir():
            out = out / f"{BACKUP_PREFIX}{stamp}.tar.zst"
    else:
        out = state_dir(home) / "backups" / f"{BACKUP_PREFIX}{stamp}.tar.zst"
    if out.exists():
        raise AngelError(f"Output file already exists: {out}", 1)

    manifest_entries = [info for _, info in collector.entries]
    manifest = {
        "format": FORMAT,
        "schema": SCHEMA,
        "created_at": created_at,
        "created_epoch": created_epoch,
        "angelos_version": version,
        "angelos_codename": codename,
        "hostname": socket.gethostname() or "unknown",
        "user": os.environ.get("USER") or os.environ.get("LOGNAME") or "",
        "options": {
            "include_dotfiles": include_dotfiles,
            "include_packages": include_packages,
        },
        "packages": packages,
        "packages_error": packages_error,
        "standard_apps": standard_apps,
        "excluded": {
            "note": "Sensitive files, caches, downloads, Steam libraries and browser "
                    "profiles are never stored in the archive.",
            "sensitive_rules": sorted(SENSITIVE_DIRS) + list(SENSITIVE_GLOBS),
            "cache_rules": sorted(CACHE_NAMES),
            "browser_rules": sorted(BROWSER_NAMES),
            "heavy_rules": sorted(HEAVY_NAMES),
            "history_rules": sorted(HISTORY_NAMES),
            "skipped_sensitive": collector.skipped["sensitive"],
            "skipped_cache": collector.skipped["cache"],
            "skipped_browser": collector.skipped["browser"],
            "skipped_heavy": collector.skipped["heavy"],
            "skipped_symlinks": collector.skipped["symlinks"],
            "skipped_special": collector.skipped["special"],
        },
        "members": manifest_entries,
    }

    out.parent.mkdir(parents=True, exist_ok=True)
    # Estimate: file bytes plus room for manifest, package list and tar headers.
    needed = collector.total_bytes + 2 * 1024 * 1024 + len(manifest_entries) * 2048
    require_free(out.parent, needed, "the backup archive")

    manifest_bytes = (json.dumps(manifest, indent=2, sort_keys=False) + "\n").encode("utf-8")
    packages_bytes = ("\n".join(packages) + "\n").encode("utf-8") if include_packages else b""

    tmp = out.parent / f".{out.name}.tmp-{os.getpid()}"
    try:
        with open(tmp, "wb") as target:
            proc = subprocess.Popen([zstd, "-q", "-T0", "-3", "-c"], stdin=subprocess.PIPE,
                                    stdout=target, stderr=subprocess.PIPE)
            assert proc.stdin is not None
            try:
                with tarfile.open(fileobj=proc.stdin, mode="w|", format=tarfile.PAX_FORMAT) as tf:
                    def add_bytes(name: str, data: bytes) -> None:
                        info = tarfile.TarInfo(name)
                        info.size = len(data)
                        info.mode = 0o644
                        info.mtime = created_epoch
                        tf.addfile(info, io.BytesIO(data))

                    add_bytes("manifest.json", manifest_bytes)
                    if include_packages:
                        add_bytes("packages.txt", packages_bytes)
                    for src, info in collector.entries:
                        ti = tarfile.TarInfo(info["path"])
                        ti.mode = int(info["mode"], 8)
                        ti.mtime = int(src.lstat().st_mtime)
                        ti.uid = ti.gid = 0
                        ti.uname = ti.gname = ""
                        if info["type"] == "dir":
                            ti.type = tarfile.DIRTYPE
                            ti.size = 0
                            tf.addfile(ti)
                        elif info["type"] == "symlink":
                            ti.type = tarfile.SYMTYPE
                            ti.linkname = info["link"]
                            ti.size = 0
                            tf.addfile(ti)
                        else:
                            ti.type = tarfile.REGTYPE
                            ti.size = info["size"]
                            with open(src, "rb") as handle:
                                tf.addfile(ti, handle)
            finally:
                proc.stdin.close()
            stderr = proc.stderr.read().decode("utf-8", "replace") if proc.stderr else ""
            rc = proc.wait()
        if rc != 0:
            raise AngelError(f"zstd failed (exit {rc}): {stderr.strip()}", 1)
        os.replace(tmp, out)
    except BaseException:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise

    sdir = state_dir(home)
    sdir.mkdir(parents=True, exist_ok=True)
    state_file = sdir / "backup-state.json"
    state_tmp = sdir / f".backup-state.json.tmp-{os.getpid()}"
    state = {
        "last_backup": created_at,
        "last_backup_epoch": created_epoch,
        "archive": str(out.resolve()),
        "hostname": manifest["hostname"],
        "angelos_version": version,
        "members": len(manifest_entries),
        "packages": len(packages),
    }
    state_tmp.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
    os.replace(state_tmp, state_file)

    size = out.stat().st_size
    print(f"Backup created: {out}")
    print(f"  Created:  {created_at}")
    print(f"  Host:     {manifest['hostname']}  AngelOS {version}"
          f"{' (' + codename + ')' if codename else ''}")
    print(f"  Members:  {len(manifest_entries)} entries, {size} bytes compressed")
    print(f"  Packages: {len(packages)}" + (" (not included)" if not include_packages else ""))
    skipped_sensitive = len(collector.skipped["sensitive"])
    if skipped_sensitive:
        print(f"  Sensitive files skipped: {skipped_sensitive} (not stored, listed in manifest)")
    if collector.skipped["symlinks"]:
        print(f"  Symlinks outside the archive skipped: {len(collector.skipped['symlinks'])}")
    print(f"  State:    {state_file}")
    return 0


# --- Restore ---------------------------------------------------------------

def parse_package_text(data: bytes) -> list[str]:
    packages: list[str] = []
    for raw in data.decode("utf-8", "replace").splitlines():
        name = raw.strip()
        if not name:
            continue
        if any(ch.isspace() for ch in name) or name.startswith("-") or "/" in name:
            raise ArchiveError(f"Invalid package name in archive: {name!r}")
        packages.append(name)
    return packages


def check_member_name(name: str) -> None:
    if not name or "\x00" in name or "\\" in name or name.startswith("/"):
        raise ArchiveError(f"Unsafe archive member path: {name!r}")
    parts = name.split("/")
    if any(part in ("", ".", "..") for part in parts):
        raise ArchiveError(f"Unsafe archive member path: {name!r}")
    if not (name.startswith("home/") or name.startswith("etc/angelos/")):
        raise ArchiveError(f"Unexpected archive member path: {name!r}")


def target_for(name: str, home: Path, etc: Path) -> tuple[Path, Path]:
    if name.startswith("home/"):
        return home / name[len("home/"):], home
    return etc / name[len("etc/angelos/"):], etc


def ancestor_escapes(target: Path, root: Path) -> bool:
    try:
        real_root = os.path.realpath(str(root))
        real_parent = os.path.realpath(str(target.parent))
    except OSError:
        return True
    return not (real_parent == real_root or real_parent.startswith(real_root + os.sep))


def validate_manifest(manifest: object) -> dict:
    if not isinstance(manifest, dict):
        raise ArchiveError("manifest.json is not a JSON object")
    if manifest.get("format") != FORMAT:
        raise ArchiveError(f"Not an AngelOS backup archive (format: {manifest.get('format')!r})")
    if manifest.get("schema") != SCHEMA:
        raise ArchiveError(f"Unsupported backup manifest schema: {manifest.get('schema')!r}")
    if not isinstance(manifest.get("created_at"), str):
        raise ArchiveError("manifest.json has no created_at timestamp")
    if not isinstance(manifest.get("hostname"), str):
        raise ArchiveError("manifest.json has no hostname")
    if not isinstance(manifest.get("packages"), list) or not all(
        isinstance(item, str) for item in manifest.get("packages", [])
    ):
        raise ArchiveError("manifest.json has no valid package list")
    members = manifest.get("members")
    if not isinstance(members, list):
        raise ArchiveError("manifest.json has no member list")
    for entry in members:
        if not isinstance(entry, dict):
            raise ArchiveError("manifest.json has an invalid member entry")
        path = entry.get("path")
        if not isinstance(path, str):
            raise ArchiveError("manifest.json member has no path")
        check_member_name(path)
        if entry.get("type") not in ("file", "dir", "symlink"):
            raise ArchiveError(f"Unsupported member type for {path}: {entry.get('type')!r}")
        parse_mode(entry.get("mode"))
        if entry["type"] == "file":
            if not isinstance(entry.get("sha256"), str) or not isinstance(entry.get("size"), int):
                raise ArchiveError(f"Member {path} has no checksum or size")
        elif entry["type"] == "symlink":
            link = entry.get("link")
            if not isinstance(link, str) or not safe_archive_link(path, link):
                raise ArchiveError(f"Symlink escapes the archive root: {path} -> {link!r}")
            if not isinstance(entry.get("sha256"), str):
                raise ArchiveError(f"Symlink member {path} has no checksum")
    return manifest


def open_archive_stream(archive: Path):
    zstd = shutil.which("zstd")
    if not zstd:
        raise AngelError("zstd is missing (install zstd).", 1)
    proc = subprocess.Popen([zstd, "-dc", "--", str(archive)], stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE)
    return proc


def close_archive_stream(proc: subprocess.Popen[bytes]) -> None:
    if proc.stdout:
        proc.stdout.close()
    stderr = proc.stderr.read().decode("utf-8", "replace") if proc.stderr else ""
    rc = proc.wait()
    if rc != 0:
        raise ArchiveError(f"Archive is not a valid zstd stream: {stderr.strip() or 'decompress failed'}")


def validate_archive(archive: Path, home: Path, etc: Path) -> tuple[dict, dict[str, dict], list[str]]:
    proc = open_archive_stream(archive)
    assert proc.stdout is not None
    manifest: dict | None = None
    expected: dict[str, dict] = {}
    seen: set[str] = set()
    archive_packages: list[str] = []
    try:
        try:
            with tarfile.open(fileobj=proc.stdout, mode="r|") as tf:
                first = True
                for tm in tf:
                    raw_name = tm.name
                    name = raw_name.rstrip("/") if tm.isdir() else raw_name
                    if first:
                        first = False
                        if name != "manifest.json" or not tm.isreg():
                            raise ArchiveError("manifest.json must be the first archive member")
                        handle = tf.extractfile(tm)
                        if handle is None or tm.size > MAX_MANIFEST_BYTES:
                            raise ArchiveError("manifest.json is too large or unreadable")
                        try:
                            manifest = validate_manifest(json.loads(handle.read().decode("utf-8")))
                        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
                            raise ArchiveError(f"manifest.json is not valid JSON: {exc}") from None
                        expected = {entry["path"]: entry for entry in manifest["members"]}
                        if len(expected) != len(manifest["members"]):
                            raise ArchiveError("manifest.json lists duplicate member paths")
                        continue
                    if manifest is None:
                        raise ArchiveError("manifest.json must be the first archive member")
                    if name in seen:
                        raise ArchiveError(f"Duplicate archive member: {name}")
                    seen.add(name)
                    if name == "packages.txt":
                        if not tm.isreg():
                            raise ArchiveError("packages.txt is not a regular file")
                        handle = tf.extractfile(tm)
                        if handle is None:
                            raise ArchiveError("packages.txt is unreadable")
                        archive_packages = parse_package_text(handle.read())
                        continue
                    check_member_name(name)
                    entry = expected.get(name)
                    if entry is None:
                        raise ArchiveError(f"Archive member is not listed in manifest.json: {name}")
                    kind = entry["type"]
                    if kind == "file":
                        if not tm.isreg():
                            raise ArchiveError(f"Member type mismatch for {name}: expected file")
                        if tm.size != entry["size"]:
                            raise ArchiveError(
                                f"Checksum input size mismatch for {name}: "
                                f"archive has {tm.size}, manifest says {entry['size']}"
                            )
                        handle = tf.extractfile(tm)
                        if handle is None:
                            raise ArchiveError(f"Cannot read archive member: {name}")
                        digest = hashlib.sha256()
                        remaining = tm.size
                        while remaining > 0:
                            chunk = handle.read(min(1024 * 1024, remaining))
                            if not chunk:
                                break
                            digest.update(chunk)
                            remaining -= len(chunk)
                        if remaining != 0 or digest.hexdigest() != entry["sha256"]:
                            raise ArchiveError(f"Checksum mismatch for {name}")
                    elif kind == "dir":
                        if not tm.isdir():
                            raise ArchiveError(f"Member type mismatch for {name}: expected directory")
                    elif kind == "symlink":
                        if not tm.issym():
                            raise ArchiveError(f"Member type mismatch for {name}: expected symlink")
                        if tm.linkname != entry["link"]:
                            raise ArchiveError(f"Symlink target mismatch for {name}")
                        if not safe_archive_link(name, tm.linkname):
                            raise ArchiveError(f"Symlink escapes the archive root: {name} -> {tm.linkname}")
                        link_hash = sha256_bytes(tm.linkname.encode("utf-8", "surrogateescape"))
                        if link_hash != entry["sha256"]:
                            raise ArchiveError(f"Checksum mismatch for symlink {name}")
        except (tarfile.TarError, EOFError, OSError) as exc:
            raise ArchiveError(f"Archive is damaged or unreadable: {exc}") from None
        close_archive_stream(proc)
    except BaseException:
        if proc.stdout:
            try:
                proc.stdout.close()
            except OSError:
                pass
        try:
            proc.kill()
            proc.wait()
        except OSError:
            pass
        raise
    if manifest is None:
        raise ArchiveError("Archive has no manifest.json")
    missing = sorted(set(expected) - seen)
    if missing:
        raise ArchiveError(f"Archive is missing {len(missing)} member(s) listed in manifest.json: "
                           f"{missing[0]}")
    if "packages.txt" not in seen and manifest.get("packages"):
        raise ArchiveError("Archive has no packages.txt for the package list in manifest.json")
    for name in expected:
        against, root = target_for(name, home, etc)
        if ancestor_escapes(against, root):
            raise ArchiveError(f"Restore target escapes its destination: {against}")
    return manifest, expected, archive_packages


def classify(manifest: dict, home: Path, etc: Path) -> tuple[list[str], list[str], list[str], list[str]]:
    new: list[str] = []
    overwrite: list[str] = []
    unchanged: list[str] = []
    errors: list[str] = []
    for entry in manifest["members"]:
        name = entry["path"]
        target, _root = target_for(name, home, etc)
        kind = entry["type"]
        exists = os.path.lexists(str(target))
        if not exists:
            new.append(name)
            continue
        if kind == "dir":
            if target.is_dir() and not target.is_symlink():
                if mode_string(target.lstat().st_mode) == entry["mode"]:
                    unchanged.append(name)
                else:
                    overwrite.append(name)
            else:
                overwrite.append(name)
        elif kind == "symlink":
            if target.is_symlink() and os.readlink(target) == entry["link"]:
                unchanged.append(name)
            else:
                overwrite.append(name)
        else:
            if (target.is_file() and not target.is_symlink()
                    and target.stat().st_size == entry["size"]
                    and sha256_file(target) == entry["sha256"]
                    and mode_string(target.lstat().st_mode) == entry["mode"]):
                unchanged.append(name)
            else:
                overwrite.append(name)
    return new, overwrite, unchanged, errors


def backup_existing(backup_dir: Path, name: str, target: Path) -> None:
    dest = backup_dir / name
    dest.parent.mkdir(parents=True, exist_ok=True)
    if target.is_symlink():
        os.symlink(os.readlink(target), dest)
    elif target.is_dir():
        if dest.exists():
            shutil.rmtree(dest)
        shutil.copytree(target, dest, symlinks=True)
    else:
        shutil.copy2(target, dest)


def remove_existing(target: Path) -> None:
    if target.is_symlink() or target.is_file():
        target.unlink()
    elif target.is_dir():
        shutil.rmtree(target)


def write_restore(archive: Path, manifest: dict, home: Path, etc: Path,
                  backup_dir: Path, changed: set[str]) -> None:
    proc = open_archive_stream(archive)
    assert proc.stdout is not None
    dir_modes: list[tuple[Path, int]] = []
    entries_by_path = {entry["path"]: entry for entry in manifest["members"]}
    try:
        with tarfile.open(fileobj=proc.stdout, mode="r|") as tf:
            for tm in tf:
                name = tm.name.rstrip("/") if tm.isdir() else tm.name
                if name in ("manifest.json", "packages.txt"):
                    continue
                if name not in changed:
                    continue
                entry = entries_by_path[name]
                target, _root = target_for(name, home, etc)
                target.parent.mkdir(parents=True, exist_ok=True)
                mode = parse_mode(entry["mode"])
                if entry["type"] == "dir":
                    if os.path.lexists(str(target)) and not (
                        target.is_dir() and not target.is_symlink()
                    ):
                        remove_existing(target)
                    target.mkdir(parents=True, exist_ok=True)
                    dir_modes.append((target, mode))
                elif entry["type"] == "symlink":
                    if os.path.lexists(str(target)):
                        remove_existing(target)
                    os.symlink(entry["link"], target)
                else:
                    handle = tf.extractfile(tm)
                    if handle is None:
                        raise ArchiveError(f"Cannot read archive member: {name}")
                    if os.path.lexists(str(target)) and (target.is_symlink() or target.is_dir()):
                        remove_existing(target)
                    fd, tmp_name = tempfile.mkstemp(prefix=".angel-restore-", dir=str(target.parent))
                    try:
                        digest = hashlib.sha256()
                        with os.fdopen(fd, "wb") as out_handle:
                            remaining = entry["size"]
                            while remaining > 0:
                                chunk = handle.read(min(1024 * 1024, remaining))
                                if not chunk:
                                    break
                                digest.update(chunk)
                                out_handle.write(chunk)
                                remaining -= len(chunk)
                        if remaining != 0 or digest.hexdigest() != entry["sha256"]:
                            raise ArchiveError(f"Checksum mismatch while restoring {name}")
                        os.chmod(tmp_name, mode)
                        os.replace(tmp_name, target)
                    except BaseException:
                        try:
                            os.unlink(tmp_name)
                        except OSError:
                            pass
                        raise
        close_archive_stream(proc)
    except ArchiveError:
        if proc.stdout:
            try:
                proc.stdout.close()
            except OSError:
                pass
        proc.kill()
        proc.wait()
        raise
    except (tarfile.TarError, EOFError, OSError) as exc:
        if proc.stdout:
            try:
                proc.stdout.close()
            except OSError:
                pass
        proc.kill()
        proc.wait()
        raise ArchiveError(f"Archive is damaged or unreadable: {exc}") from None
    for path, mode in sorted(dir_modes, key=lambda item: len(str(item[0])), reverse=True):
        try:
            os.chmod(path, mode)
        except OSError:
            pass


def run_packages(packages: list[str], yes: bool, log_path: Path, dry_run: bool) -> int:
    pacman = os.environ.get("ANGELOS_PACMAN", "pacman")
    resolved = pacman if os.path.sep in pacman else shutil.which(pacman)
    command: list[str] = [resolved or pacman, "-S", "--needed"]
    if yes:
        command.append("--noconfirm")
    chunks = [packages[i:i + 80] for i in range(0, len(packages), 80)]
    lines: list[str] = [
        f"AngelOS restore package log",
        f"Time: {time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}",
        f"Packages: {len(packages)}",
        "",
    ]
    if dry_run:
        for chunk in chunks:
            print("Would run: " + shlex.join(command + chunk))
        return 0
    if not resolved:
        raise AngelError(f"pacman is missing: {pacman}", 1)
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with open(log_path, "a", encoding="utf-8") as log:
        for chunk in chunks:
            full = command + chunk
            print("Running: " + shlex.join(full))
            log.write("Running: " + shlex.join(full) + "\n")
            log.flush()
            try:
                proc = subprocess.Popen(full, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                        text=True, errors="replace")
            except OSError as exc:
                raise AngelError(f"Could not run {' '.join(full)}: {exc}", 1) from None
            assert proc.stdout is not None
            for line in proc.stdout:
                sys.stdout.write(line)
                log.write(line)
            log.flush()
            rc = proc.wait()
            log.write(f"pacman exit code: {rc}\n\n")
            log.flush()
            if rc != 0:
                raise AngelError(f"Package installation failed (pacman exit code {rc}). "
                                 f"See log: {log_path}", 1)
    print(f"Package log: {log_path}")
    return 0


def cmd_restore(argv: list[str]) -> int:
    archive_arg: str | None = None
    dry_run = False
    only: str | None = None
    yes = False
    while argv:
        arg = argv.pop(0)
        if arg == "--dry-run":
            dry_run = True
        elif arg == "--yes" or arg == "-y":
            yes = True
        elif arg == "--only":
            if not argv:
                raise AngelError("angel restore: --only needs config or packages.", 2)
            only = argv.pop(0)
        elif arg.startswith("--only="):
            only = arg.split("=", 1)[1]
        elif arg in ("-h", "--help"):
            print("Usage: angel restore ARCHIVE [--dry-run] [--only config|packages] [--yes]")
            return 0
        elif arg.startswith("-"):
            raise AngelError(f"angel restore: unknown option: {arg}", 2)
        elif archive_arg is None:
            archive_arg = arg
        else:
            raise AngelError(f"angel restore: unexpected argument: {arg}", 2)
    if archive_arg is None:
        raise AngelError("angel restore: archive path is required.", 2)
    if only is not None and only not in ("config", "packages"):
        raise AngelError(f"angel restore: --only must be config or packages, not: {only}", 2)

    archive = Path(os.path.expanduser(archive_arg))
    if not archive.is_file():
        raise AngelError(f"Backup archive not found: {archive}", 1)

    home = home_dir()
    etc = etc_dir()
    manifest, expected, _archive_packages = validate_archive(archive, home, etc)
    new, overwrite, unchanged, _errors = classify(manifest, home, etc)

    do_config = only in (None, "config")
    do_packages = only in (None, "packages")
    packages = list(manifest.get("packages", [])) if do_packages else []

    print(f"Archive: {archive}")
    print(f"  Created:  {manifest['created_at']}  Host: {manifest['hostname']}  "
          f"AngelOS {manifest.get('angelos_version', 'unknown')}")
    print(f"  Members:  {len(expected)} in manifest, checksums OK")
    if do_config:
        print(f"  Config:   {len(new)} new, {len(overwrite)} overwrite, {len(unchanged)} unchanged")
        for name in new:
            print(f"    add        {target_for(name, home, etc)[0]}")
        for name in overwrite:
            print(f"    overwrite  {target_for(name, home, etc)[0]}")
        if not new and not overwrite:
            print("    Nothing to write; all config files are up to date.")
    else:
        print("  Config:   skipped (--only packages)")
    if do_packages:
        if packages:
            print(f"  Packages: {len(packages)} from the backup (install on request only)")
        else:
            print("  Packages: none in this backup")
    else:
        print("  Packages: skipped" + (" (--only config)" if only == "config" else ""))

    changed = set(new) | set(overwrite)
    backup_dir = state_dir(home) / (
        f"restore-backup-{time.strftime('%Y%m%d-%H%M%S', time.localtime())}"
    )
    log_path = state_dir(home) / (
        f"restore-log-{time.strftime('%Y%m%d-%H%M%S', time.localtime())}.log"
    )

    if dry_run:
        if do_packages and packages:
            run_packages(packages, yes, log_path, dry_run=True)
        print("Dry run: no changes made.")
        return 0

    if not yes:
        answer = input("Restore these changes? [y/N] ")
        if answer.strip().lower() not in ("y", "yes"):
            print("Restore cancelled. No changes were made.")
            return 130

    if do_config and changed:
        needed = sum(
            entry.get("size", 0) + (target_for(entry["path"], home, etc)[0].stat().st_size
                                    if os.path.lexists(str(target_for(entry["path"], home, etc)[0]))
                                    and target_for(entry["path"], home, etc)[0].is_file()
                                    else 0)
            for entry in manifest["members"] if entry["path"] in changed
        )
        require_free(home, needed + 1024 * 1024, "the restore")
        existing = [name for name in overwrite]
        if existing:
            backup_dir.mkdir(parents=True, exist_ok=True)
            for name in existing:
                target, _root = target_for(name, home, etc)
                if os.path.lexists(str(target)):
                    backup_existing(backup_dir, name, target)
            print(f"Existing files backed up to: {backup_dir}")
        write_restore(archive, manifest, home, etc, backup_dir, changed)
        print(f"Config restored: {len(changed)} entries written.")
        if not existing:
            print("No existing files were overwritten; no restore backup was needed.")

    if do_packages and packages:
        if yes:
            install = True
        else:
            answer = input(f"Install {len(packages)} packages with pacman? [y/N] ")
            install = answer.strip().lower() in ("y", "yes")
        if install:
            run_packages(packages, yes, log_path, dry_run=False)
        else:
            print("Packages skipped.")
    return 0


def usage() -> None:
    print("Usage: angel backup [--out PATH] [--include-dotfiles] [--no-packages]")
    print("       angel restore ARCHIVE [--dry-run] [--only config|packages] [--yes]")


def main(argv: list[str]) -> int:
    if not argv:
        usage()
        return 2
    action, *rest = argv
    if action in ("-h", "--help", "help"):
        usage()
        return 0
    if action == "backup":
        return cmd_backup(rest)
    if action == "restore":
        return cmd_restore(rest)
    print(f"Unknown backup action: {action}", file=sys.stderr)
    usage()
    return 2


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except AngelError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(exc.code)
    except KeyboardInterrupt:
        print("Cancelled.", file=sys.stderr)
        sys.exit(130)
