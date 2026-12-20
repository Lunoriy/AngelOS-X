#!/usr/bin/env python3
"""Offline tests for `angel backup` and `angel restore`.

No Arch system, root rights or network are needed. The tests run the real
angel-core subcommands with a temporary HOME, a temporary ANGELOS_ETC and a
fake pacman on PATH. They cover the manifest, checksums, inclusions and
exclusions, tampered archives, path escapes, dry-run, confirmed restore with
the restore backup directory, the optional package part and the low-space
abort.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
AIROOT = ROOT / "packages/angelos-suite/rootfs"
TOOLS = AIROOT / "usr/share/angelos/tools"
CORE = TOOLS / "angel-core"
HELPER = TOOLS / "angel-backup.py"
BASH = shutil.which("bash") or "/bin/bash"
ZSTD = shutil.which("zstd")

FAILURES = 0
TOTAL = 0


def check(name: str, condition: bool, detail: str = "") -> None:
    global FAILURES, TOTAL
    TOTAL += 1
    if condition:
        print(f"ok   {name}")
    else:
        FAILURES += 1
        print(f"FAIL {name}{': ' + detail if detail else ''}")


def write(path: Path, text: str, mode: int = 0o644) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    path.chmod(mode)


def snapshot(root: Path) -> dict[str, tuple]:
    entries: dict[str, tuple] = {}
    if not root.exists():
        return entries
    for path in sorted(root.rglob("*")):
        st = path.lstat()
        rel = str(path.relative_to(root))
        if path.is_symlink():
            entries[rel] = ("link", os.readlink(path))
        elif path.is_dir():
            entries[rel] = ("dir", stat.S_IMODE(st.st_mode))
        else:
            entries[rel] = ("file", stat.S_IMODE(st.st_mode),
                            hashlib.sha256(path.read_bytes()).hexdigest())
    return entries


def read_tar_items(archive: Path) -> list[tuple[tarfile.TarInfo, bytes | None]]:
    proc = subprocess.run([ZSTD, "-dc", "--", str(archive)], capture_output=True, timeout=60)
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.decode("utf-8", "replace"))
    items: list[tuple[tarfile.TarInfo, bytes | None]] = []
    with tarfile.open(fileobj=io.BytesIO(proc.stdout), mode="r:") as tf:
        for member in tf.getmembers():
            data = None
            if member.isreg():
                handle = tf.extractfile(member)
                data = handle.read() if handle else b""
            items.append((member, data))
    return items


def read_manifest(archive: Path) -> dict:
    items = read_tar_items(archive)
    for member, data in items:
        if member.name == "manifest.json":
            return json.loads(data.decode("utf-8"))
    raise AssertionError("no manifest.json in archive")


def tar_names(archive: Path) -> list[str]:
    return [member.name for member, _ in read_tar_items(archive)]


def make_tar_zst(path: Path, items: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "wb") as target:
        proc = subprocess.Popen([ZSTD, "-q", "-c"], stdin=subprocess.PIPE, stdout=target)
        assert proc.stdin is not None
        with tarfile.open(fileobj=proc.stdin, mode="w|", format=tarfile.PAX_FORMAT) as tf:
            for item in items:
                ti = tarfile.TarInfo(item["name"])
                ti.mode = item.get("mode", 0o644)
                kind = item["type"]
                if kind == "dir":
                    ti.type = tarfile.DIRTYPE
                    tf.addfile(ti)
                elif kind == "symlink":
                    ti.type = tarfile.SYMTYPE
                    ti.linkname = item["link"]
                    tf.addfile(ti)
                else:
                    ti.type = tarfile.REGTYPE
                    data = item["data"]
                    ti.size = len(data)
                    tf.addfile(ti, io.BytesIO(data))
        proc.stdin.close()
        rc = proc.wait()
    if rc != 0:
        raise RuntimeError("zstd failed in test helper")


def manifest_member(archive_name: str, data: bytes, mode: str = "0644") -> dict:
    return {
        "path": archive_name,
        "type": "file",
        "mode": mode,
        "size": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
    }


def base_manifest(members: list[dict], packages: list[str] | None = None) -> bytes:
    manifest = {
        "format": "angelos-backup",
        "schema": 1,
        "created_at": "2026-12-20T00:00:00Z",
        "created_epoch": 1797724800,
        "angelos_version": "1.0",
        "hostname": "testhost",
        "user": "testuser",
        "options": {"include_dotfiles": False, "include_packages": True},
        "packages": packages if packages is not None else [],
        "standard_apps": [],
        "excluded": {"note": "test", "skipped_sensitive": [], "skipped_symlinks": []},
        "members": members,
    }
    return (json.dumps(manifest, indent=2) + "\n").encode("utf-8")


class Env:
    def __init__(self, base: Path) -> None:
        self.base = base
        self.home = base / "home"
        self.etc = base / "etc/angelos"
        self.bin_dir = base / "bin"
        self.pacman_calls = base / "pacman-calls.txt"
        self.package_list = base / "package-list.txt"
        self.home.mkdir(parents=True, exist_ok=True)
        self.etc.mkdir(parents=True, exist_ok=True)
        self.bin_dir.mkdir(parents=True, exist_ok=True)
        self.pacman_calls.write_text("", encoding="utf-8")
        write(self.bin_dir / "pacman", """#!/bin/sh
printf '%s\\n' "$*" >> "$PACMAN_CALLS"
if [ "$1" = "-Qqe" ]; then
  cat "$PACMAN_DB"
  exit 0
fi
if [ "$1" = "-S" ]; then
  echo "fake-pacman: installing: $*"
  if [ "${PACMAN_RC:-0}" != "0" ]; then
    echo "fake-pacman: simulated failure" >&2
    exit "${PACMAN_RC}"
  fi
  exit 0
fi
echo "fake pacman: unsupported arguments: $*" >&2
exit 1
""", 0o755)

    def load_fixture(self) -> None:
        home = self.home
        write(home / ".config/hypr/hyprland.lua", "-- hypr\n", 0o640)
        write(home / ".config/kitty/kitty.conf", "font_size 12\n", 0o644)
        write(home / ".config/angelos/settings.conf", "THEME=preset\n")
        write(home / ".config/btop/btop.conf", "theme = angelos\n")
        write(home / ".config/chromium/Default/Preferences", "{}")
        write(home / ".config/google-chrome/Default/Login Data", "secret")
        write(home / ".config/btop/cache/junk.bin", "cache")
        write(home / ".config/wallet/wallet.dat", "wallet-secret")
        write(home / ".config/notes/api.key", "top-secret-key")
        write(home / ".config/kitty/keyrings/ring", "ring-secret")
        write(home / ".local/share/angelos/state/marker.txt", "angelos-state\n")
        write(home / ".cache/pip/http-cache.bin", "cache")
        write(home / ".zshrc", "# user zshrc\n", 0o644)
        write(home / ".zsh_history", ": 1700000000:0;secret-command\n")
        write(home / ".gitconfig", "[user]\n\tname = Test\n")
        write(home / ".ssh/id_ed25519", "PRIVATE KEY")
        write(home / ".gnupg/secring.gpg", "GPG SECRET")
        write(home / "Downloads/arch.iso", "iso")
        write(home / "Steam/steamapps/common/game/data.bin", "game")
        write(home / ".mozilla/firefox/profile/prefs.js", "prefs")
        (home / ".config/escape-link").symlink_to("/etc/passwd")
        (home / ".config/rel-link").symlink_to("hypr")
        write(self.etc / "terminal.conf", "THEME=preset\nCOLOR_MODE=color\n")
        write(self.etc / "boot.conf", "STARTSOUND=off\n")
        write(self.etc / "release", 'ANGELOS_NAME="AngelOS!"\nANGELOS_VERSION="1.0"\n'
                                    'ANGELOS_CODENAME="Auriel"\n')
        write(self.etc / "channels/stable.conf", 'CHANNEL_SERVER="https://example.invalid"\n')
        write(self.package_list, "hyprland\nkitty\nbtop\nextra-app\n")
        db = self.base / "pacman-db.txt"
        db.write_text("hyprland\nkitty\nbtop\nuser-app\n", encoding="utf-8")

    def env(self, **extra: str) -> dict[str, str]:
        merged = os.environ.copy()
        merged.update({
            "HOME": str(self.home),
            "ANGELOS_ETC": str(self.etc),
            "ANGELOS_PACMAN": str(self.bin_dir / "pacman"),
            "ANGELOS_PACKAGE_LIST": str(self.package_list),
            "PACMAN_CALLS": str(self.pacman_calls),
            "PACMAN_DB": str(self.base / "pacman-db.txt"),
            "NO_COLOR": "1",
            "TERM": "dumb",
            "LC_ALL": "C",
        })
        merged.update(extra)
        return merged

    def run(self, args: list[str], stdin: str | None = None, **extra: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run([BASH, str(CORE), *args], input=stdin, env=self.env(**extra),
                              capture_output=True, text=True, timeout=120)

    def pacman_lines(self) -> list[str]:
        return [line for line in self.pacman_calls.read_text(encoding="utf-8").splitlines() if line]


def restore_backups(home: Path) -> list[Path]:
    state = home / ".local/state/angelos"
    if not state.is_dir():
        return []
    return sorted(state.glob("restore-backup-*"))


def test_files_and_syntax() -> None:
    check("angel-backup.py exists", HELPER.is_file(), str(HELPER))
    for path in (HELPER, CORE):
        proc = subprocess.run([BASH, "-n", str(path)], capture_output=True, text=True)
        if path == HELPER:
            proc = subprocess.run([sys.executable, "-m", "py_compile", str(path)],
                                  capture_output=True, text=True)
        check(f"syntax ok: {path.name}", proc.returncode == 0, proc.stderr.strip())


def test_backup_default(base: Path) -> Path:
    env = Env(base / "default")
    env.load_fixture()
    out = base / "out/default.tar.zst"
    proc = env.run(["backup", "--out", str(out)])
    check("backup exits 0", proc.returncode == 0, f"rc={proc.returncode} err={proc.stderr.strip()}")
    check("backup writes archive", out.is_file() and out.stat().st_size > 0)
    check("backup prints archive path", f"Backup created: {out}" in proc.stdout, proc.stdout)

    manifest = read_manifest(out)
    names = set(tar_names(out))
    check("manifest format and schema", manifest.get("format") == "angelos-backup"
          and manifest.get("schema") == 1)
    check("manifest timestamp", manifest.get("created_at", "").endswith("Z")
          and abs(int(manifest.get("created_epoch", 0)) - int(time.time())) < 120)
    check("manifest AngelOS version", manifest.get("angelos_version") == "1.0",
          str(manifest.get("angelos_version")))
    check("manifest hostname", bool(manifest.get("hostname")))
    check("manifest package list", manifest.get("packages") == ["btop", "hyprland", "kitty", "user-app"],
          str(manifest.get("packages")))
    check("manifest standard apps", manifest.get("standard_apps") == ["btop", "hyprland", "kitty"],
          str(manifest.get("standard_apps")))

    # Checksums for every file member against the archive content.
    items = {member.name: data for member, data in read_tar_items(out) if member.isreg()}
    checksum_ok = True
    for entry in manifest.get("members", []):
        if entry["type"] == "file":
            data = items.get(entry["path"])
            if data is None or hashlib.sha256(data).hexdigest() != entry["sha256"]:
                checksum_ok = False
                break
        elif entry["type"] == "symlink":
            if hashlib.sha256(entry["link"].encode()).hexdigest() != entry["sha256"]:
                checksum_ok = False
                break
    check("manifest checksums match archive members", checksum_ok)
    check("manifest reads members", any(e["path"] == "home/.config/hypr/hyprland.lua"
                                        for e in manifest["members"]))
    hypr = next(e for e in manifest["members"] if e["path"] == "home/.config/hypr/hyprland.lua")
    check("manifest stores file mode", hypr["mode"] == "0640", hypr["mode"])
    tar_hypr = next(m for m, _ in read_tar_items(out) if m.name == "home/.config/hypr/hyprland.lua")
    check("tar preserves file mode", stat.S_IMODE(tar_hypr.mode) == 0o640, oct(tar_hypr.mode))

    for expected in (
        "manifest.json", "packages.txt",
        "home/.config/hypr/hyprland.lua", "home/.config/kitty/kitty.conf",
        "home/.config/angelos/settings.conf", "home/.config/btop/btop.conf",
        "home/.local/share/angelos/state/marker.txt", "home/.zshrc",
        "home/.config/rel-link",
        "etc/angelos/terminal.conf", "etc/angelos/boot.conf",
        "etc/angelos/release", "etc/angelos/channels/stable.conf",
    ):
        check(f"archive includes {expected}", expected in names)

    forbidden_parts = (".cache", "chromium", "google-chrome", "Downloads", "Steam",
                       ".ssh", ".gnupg", "keyrings", "api.key", "wallet",
                       ".zsh_history", ".gitconfig", ".mozilla", "escape-link")
    leaked = sorted(name for name in names if any(part in name for part in forbidden_parts))
    check("archive excludes caches, browser profiles, secrets and dotfiles", not leaked, str(leaked))
    sensitive = manifest["excluded"]["skipped_sensitive"]
    check("manifest records skipped sensitive paths",
          any("wallet" in item for item in sensitive)
          and any("api.key" in item for item in sensitive)
          and any("keyrings" in item for item in sensitive), str(sensitive))
    check("manifest records exclusion rules",
          ".ssh" in manifest["excluded"]["sensitive_rules"]
          and "*.key" in manifest["excluded"]["sensitive_rules"]
          and "wallet" in manifest["excluded"]["sensitive_rules"]
          and ".gnupg" in manifest["excluded"]["sensitive_rules"]
          and "keyrings" in manifest["excluded"]["sensitive_rules"])
    skipped_links = manifest["excluded"]["skipped_symlinks"]
    check("manifest records skipped symlink outside archive",
          any(item["path"] == "home/.config/escape-link" for item in skipped_links),
          str(skipped_links))

    state_file = env.home / ".local/state/angelos/backup-state.json"
    check("backup writes state file", state_file.is_file())
    if state_file.is_file():
        state = json.loads(state_file.read_text(encoding="utf-8"))
        check("state file has epoch and archive",
              abs(int(state.get("last_backup_epoch", 0)) - int(time.time())) < 120
              and state.get("archive") == str(out.resolve()), json.dumps(state))

    # Existing output is not overwritten silently.
    again = env.run(["backup", "--out", str(out)])
    check("backup refuses existing output", again.returncode == 1
          and "already exists" in again.stderr, f"rc={again.returncode} err={again.stderr}")

    # --include-dotfiles includes safe top-level dotfiles only.
    dot_out = base / "out/dotfiles.tar.zst"
    proc = env.run(["backup", "--out", str(dot_out), "--include-dotfiles"])
    check("backup --include-dotfiles exits 0", proc.returncode == 0, proc.stderr)
    dot_names = set(tar_names(dot_out))
    dot_manifest = read_manifest(dot_out)
    check("--include-dotfiles includes .gitconfig", "home/.gitconfig" in dot_names)
    check("--include-dotfiles excludes .ssh and .gnupg",
          not any(".ssh" in name or ".gnupg" in name for name in dot_names))
    check("--include-dotfiles excludes .mozilla and .zsh_history",
          not any(".mozilla" in name or ".zsh_history" in name for name in dot_names))
    check("--include-dotfiles option in manifest",
          dot_manifest["options"]["include_dotfiles"] is True)

    # --no-packages leaves packages out.
    nopkg_out = base / "out/nopackages.tar.zst"
    proc = env.run(["backup", "--out", str(nopkg_out), "--no-packages"])
    check("backup --no-packages exits 0", proc.returncode == 0, proc.stderr)
    nopkg_names = set(tar_names(nopkg_out))
    nopkg_manifest = read_manifest(nopkg_out)
    check("--no-packages omits packages.txt", "packages.txt" not in nopkg_names)
    check("--no-packages omits package list in manifest",
          nopkg_manifest["packages"] == []
          and nopkg_manifest["options"]["include_packages"] is False)

    # Default output location when --out is omitted.
    proc = env.run(["backup"])
    default_dir = env.home / ".local/state/angelos/backups"
    check("backup without --out uses state directory",
          proc.returncode == 0 and default_dir.is_dir()
          and len(list(default_dir.glob("angel-backup-*.tar.zst"))) == 1,
          f"rc={proc.returncode} err={proc.stderr.strip()}")

    # Low disk space aborts before writing.
    low_out = base / "out/lowspace.tar.zst"
    proc = env.run(["backup", "--out", str(low_out)], ANGELOS_BACKUP_FREE_OVERRIDE="1")
    check("backup aborts on low disk space", proc.returncode == 4
          and "Not enough free disk space" in proc.stderr,
          f"rc={proc.returncode} err={proc.stderr.strip()}")
    check("low space leaves no archive", not low_out.exists())

    proc = env.run(["backup", "--bogus"])
    check("backup rejects unknown option", proc.returncode == 2 and "unknown option" in proc.stderr)
    proc = env.run(["backup", "--help"])
    check("backup --help exits 0", proc.returncode == 0 and "Usage: angel backup" in proc.stdout)
    proc = env.run(["restore", "--help"])
    check("restore --help exits 0", proc.returncode == 0 and "Usage: angel restore" in proc.stdout)
    return out


def test_tampered_and_unsafe(base: Path, good_archive: Path) -> None:
    env = Env(base / "unsafe")
    env.load_fixture()
    before = snapshot(env.home)

    # 1. Checksum mismatch in a file member.
    items = read_tar_items(good_archive)
    tampered_items = []
    for member, data in items:
        if member.name == "home/.zshrc":
            data = b"# BAD zshrc!\n"
        tampered_items.append({"name": member.name, "type":
                               "dir" if member.isdir() else
                               "symlink" if member.issym() else "file",
                               "mode": member.mode,
                               "link": member.linkname, "data": data})
    tampered = base / "unsafe/tampered.tar.zst"
    make_tar_zst(tampered, tampered_items)
    proc = env.run(["restore", str(tampered), "--dry-run"])
    check("checksum mismatch rejected", proc.returncode == 3
          and "Checksum mismatch" in proc.stderr,
          f"rc={proc.returncode} err={proc.stderr.strip()}")
    check("checksum mismatch changes nothing", snapshot(env.home) == before)

    # 2. Bad manifest JSON.
    broken_items = []
    for member, data in items:
        if member.name == "manifest.json":
            data = b"{not json"
        broken_items.append({"name": member.name, "type":
                             "dir" if member.isdir() else
                             "symlink" if member.issym() else "file",
                             "mode": member.mode, "link": member.linkname, "data": data})
    broken = base / "unsafe/broken-manifest.tar.zst"
    make_tar_zst(broken, broken_items)
    proc = env.run(["restore", str(broken), "--dry-run"])
    check("broken manifest rejected", proc.returncode == 3 and "manifest.json" in proc.stderr,
          f"rc={proc.returncode} err={proc.stderr.strip()}")

    # 3. Member path with '..' in manifest.json.
    evil_data = b"evil\n"
    evil_manifest = base_manifest([manifest_member("../evil.txt", evil_data)])
    evil = base / "unsafe/dotdot.tar.zst"
    make_tar_zst(evil, [
        {"name": "manifest.json", "type": "file", "data": evil_manifest},
        {"name": "../evil.txt", "type": "file", "data": evil_data},
    ])
    proc = env.run(["restore", str(evil), "--dry-run"])
    check("'..' member rejected", proc.returncode == 3 and "Unsafe archive member path" in proc.stderr,
          f"rc={proc.returncode} err={proc.stderr.strip()}")
    check("'..' member writes nothing", not (base / "unsafe/evil.txt").exists()
          and not (env.home.parent / "evil.txt").exists())

    # 4. Symlink member that escapes the archive root.
    link_manifest = base_manifest([{
        "path": "home/escape", "type": "symlink", "mode": "0777",
        "link": "../../outside",
        "sha256": hashlib.sha256(b"../../outside").hexdigest(),
    }])
    link_archive = base / "unsafe/symlink-escape.tar.zst"
    make_tar_zst(link_archive, [
        {"name": "manifest.json", "type": "file", "data": link_manifest},
        {"name": "home/escape", "type": "symlink", "link": "../../outside"},
    ])
    proc = env.run(["restore", str(link_archive), "--dry-run"])
    check("escaping symlink rejected", proc.returncode == 3
          and "escapes the archive root" in proc.stderr,
          f"rc={proc.returncode} err={proc.stderr.strip()}")
    check("escaping symlink writes nothing", not (env.home / "escape").exists()
          and not (env.home / "escape").is_symlink())

    # 5. Unlisted extra member in the archive.
    ok_data = b"hello\n"
    ok_manifest = base_manifest([manifest_member("home/ok.txt", ok_data)])
    extra_archive = base / "unsafe/extra-member.tar.zst"
    make_tar_zst(extra_archive, [
        {"name": "manifest.json", "type": "file", "data": ok_manifest},
        {"name": "home/ok.txt", "type": "file", "data": ok_data},
        {"name": "home/extra.txt", "type": "file", "data": b"extra\n"},
    ])
    proc = env.run(["restore", str(extra_archive), "--yes"])
    check("unlisted member rejected", proc.returncode == 3
          and "not listed in manifest.json" in proc.stderr,
          f"rc={proc.returncode} err={proc.stderr.strip()}")
    check("unlisted member writes nothing", not (env.home / "ok.txt").exists())

    # 6. manifest.json is not the first member.
    order_archive = base / "unsafe/wrong-order.tar.zst"
    make_tar_zst(order_archive, [
        {"name": "home/ok.txt", "type": "file", "data": ok_data},
        {"name": "manifest.json", "type": "file", "data": ok_manifest},
    ])
    proc = env.run(["restore", str(order_archive), "--dry-run"])
    check("manifest must be first", proc.returncode == 3
          and "first archive member" in proc.stderr,
          f"rc={proc.returncode} err={proc.stderr.strip()}")

    # 7. Member missing from the archive but listed in the manifest.
    missing_archive = base / "unsafe/missing-member.tar.zst"
    make_tar_zst(missing_archive, [
        {"name": "manifest.json", "type": "file", "data": ok_manifest},
    ])
    proc = env.run(["restore", str(missing_archive), "--dry-run"])
    check("missing member rejected", proc.returncode == 3
          and "missing" in proc.stderr.lower(),
          f"rc={proc.returncode} err={proc.stderr.strip()}")

    # 8. Not an archive at all.
    garbage = base / "unsafe/garbage.tar.zst"
    garbage.write_bytes(b"this is not zstd")
    proc = env.run(["restore", str(garbage), "--dry-run"])
    check("garbage archive rejected", proc.returncode == 3, f"rc={proc.returncode} err={proc.stderr.strip()}")
    check("unsafe archives never touched home", snapshot(env.home) == before)
    check("no restore backups from rejected archives", restore_backups(env.home) == [])


def test_restore_flow(base: Path, archive: Path) -> None:
    env = Env(base / "restore")
    # Only pre-existing files; no full fixture so the diff is easy to check.
    write(env.home / ".zshrc", "# old zshrc\n", 0o600)
    write(env.home / ".config/kitty/kitty.conf", "# old kitty\n", 0o600)
    write(env.etc / "terminal.conf", "OLD=1\n")
    (env.home / ".config").mkdir(parents=True, exist_ok=True)
    before = snapshot(env.home)
    etc_before = snapshot(env.etc)

    # Dry run changes nothing.
    proc = env.run(["restore", str(archive), "--dry-run"])
    check("restore --dry-run exits 0", proc.returncode == 0, f"rc={proc.returncode} err={proc.stderr}")
    check("dry run lists new and overwrite entries",
          "add" in proc.stdout and "overwrite" in proc.stdout
          and ".config/hypr" in proc.stdout and ".zshrc" in proc.stdout, proc.stdout[:1500])
    check("dry run prints package plan without installing",
          "Would run:" in proc.stdout and "-S --needed" in proc.stdout
          and not any("-S" in line for line in env.pacman_lines()), str(env.pacman_lines()))
    check("dry run does not change home", snapshot(env.home) == before)
    check("dry run does not change /etc/angelos", snapshot(env.etc) == etc_before)
    check("dry run creates no restore backup", restore_backups(env.home) == [])

    # Cancelled confirmation writes nothing.
    proc = env.run(["restore", str(archive)], stdin="n\n")
    check("restore cancel exits 130", proc.returncode == 130, f"rc={proc.returncode}")
    check("restore cancel changes nothing", snapshot(env.home) == before
          and snapshot(env.etc) == etc_before)
    check("restore cancel creates no restore backup", restore_backups(env.home) == [])

    # Confirmed restore with stdin, packages declined.
    proc = env.run(["restore", str(archive)], stdin="y\nn\n")
    check("confirmed restore exits 0", proc.returncode == 0, f"rc={proc.returncode} err={proc.stderr}")
    check("restore writes zshrc", (env.home / ".zshrc").read_text(encoding="utf-8") == "# user zshrc\n")
    check("restore writes new config file",
          (env.home / ".config/hypr/hyprland.lua").read_text(encoding="utf-8") == "-- hypr\n")
    check("restore preserves file mode",
          stat.S_IMODE((env.home / ".config/hypr/hyprland.lua").stat().st_mode) == 0o640,
          oct((env.home / ".config/hypr/hyprland.lua").stat().st_mode))
    check("restore writes AngelOS state file",
          (env.home / ".local/share/angelos/state/marker.txt").is_file())
    check("restore writes /etc/angelos file",
          (env.etc / "terminal.conf").read_text(encoding="utf-8") == "THEME=preset\nCOLOR_MODE=color\n")
    check("restore recreates safe symlink",
          (env.home / ".config/rel-link").is_symlink()
          and os.readlink(env.home / ".config/rel-link") == "hypr")
    check("restore does not recreate escaping symlink",
          not os.path.lexists(str(env.home / ".config/escape-link")))
    check("restore skips excluded content", not (env.home / ".config/wallet").exists()
          and not (env.home / ".ssh").exists())
    check("declined packages are not installed",
          not any(line.startswith("-S") for line in env.pacman_lines()), str(env.pacman_lines()))
    check("declined packages message", "Packages skipped." in proc.stdout, proc.stdout)

    backups = restore_backups(env.home)
    check("restore creates one restore backup directory", len(backups) == 1, str(backups))
    if backups:
        bdir = backups[0]
        check("restore backup contains old zshrc",
              (bdir / "home/.zshrc").is_file()
              and (bdir / "home/.zshrc").read_text(encoding="utf-8") == "# old zshrc\n")
        check("restore backup contains old kitty config",
              (bdir / "home/.config/kitty/kitty.conf").read_text(encoding="utf-8") == "# old kitty\n")
        check("restore backup contains old etc file",
              (bdir / "etc/angelos/terminal.conf").read_text(encoding="utf-8") == "OLD=1\n")
        check("restore backup preserves mode",
              stat.S_IMODE((bdir / "home/.zshrc").stat().st_mode) == 0o600)

    # A second restore with no changes reports nothing to do and keeps files.
    state = snapshot(env.home)
    proc = env.run(["restore", str(archive), "--yes", "--only", "config"])
    check("second restore exits 0", proc.returncode == 0, f"rc={proc.returncode} err={proc.stderr}")
    check("second restore reports unchanged files", "unchanged" in proc.stdout or "up to date" in proc.stdout,
          proc.stdout[:800])
    after = snapshot(env.home)
    # Ignore state files (restore logs) when comparing content.
    def content_only(snap: dict[str, tuple]) -> dict[str, tuple]:
        return {k: v for k, v in snap.items() if not k.startswith(".local/state/angelos/")}
    check("second restore keeps content", content_only(state) == content_only(after))
    check("second restore creates no extra backup dir", len(restore_backups(env.home)) == 1)


def test_packages(base: Path, archive: Path) -> None:
    # --only packages --yes: pacman gets --noconfirm, log written, files untouched.
    env = Env(base / "pkg-yes")
    write(env.home / ".zshrc", "# keep\n")
    proc = env.run(["restore", str(archive), "--only", "packages", "--yes"])
    check("--only packages --yes exits 0", proc.returncode == 0, f"rc={proc.returncode} err={proc.stderr}")
    calls = env.pacman_lines()
    install_calls = [line for line in calls if line.startswith("-S ")]
    check("--only packages runs pacman -S", len(install_calls) == 1, str(calls))
    if install_calls:
        check("--yes passes --noconfirm", "--noconfirm" in install_calls[0], install_calls[0])
        for pkg in ("btop", "hyprland", "kitty", "user-app"):
            check(f"pacman installs {pkg}", pkg in install_calls[0], install_calls[0])
    check("--only packages does not write config",
          (env.home / ".zshrc").read_text(encoding="utf-8") == "# keep\n"
          and not (env.home / ".config/hypr/hyprland.lua").exists()
          and not (env.etc / "boot.conf").exists())
    logs = sorted((env.home / ".local/state/angelos").glob("restore-log-*.log"))
    check("package install writes a log", len(logs) == 1, str(logs))
    if logs:
        log_text = logs[0].read_text(encoding="utf-8")
        check("log contains pacman output",
              "fake-pacman: installing" in log_text and "hyprland" in log_text, log_text[:500])
        check("log contains the pacman command", "-S --needed --noconfirm" in log_text)

    # Without --yes pacman runs without --noconfirm, after the prompts.
    env2 = Env(base / "pkg-prompt")
    proc = env2.run(["restore", str(archive), "--only", "packages"], stdin="y\ny\n")
    check("--only packages with prompt exits 0", proc.returncode == 0,
          f"rc={proc.returncode} err={proc.stderr}")
    calls2 = env2.pacman_lines()
    install2 = [line for line in calls2 if line.startswith("-S ")]
    check("prompt path runs pacman -S", len(install2) == 1, str(calls2))
    if install2:
        check("without --yes pacman gets no --noconfirm", "--noconfirm" not in install2[0], install2[0])

    # --only config: no package install even with --yes.
    env3 = Env(base / "cfg-only")
    proc = env3.run(["restore", str(archive), "--only", "config", "--yes"])
    check("--only config --yes exits 0", proc.returncode == 0, f"rc={proc.returncode} err={proc.stderr}")
    check("--only config writes config", (env3.home / ".zshrc").is_file()
          and (env3.etc / "boot.conf").is_file())
    check("--only config never calls pacman",
          not any(line.startswith("-S") for line in env3.pacman_lines()), str(env3.pacman_lines()))
    check("--only config message", "Packages: skipped" in proc.stdout, proc.stdout)

    # pacman failure is reported and logged.
    env4 = Env(base / "pkg-fail")
    proc = env4.run(["restore", str(archive), "--only", "packages", "--yes"], PACMAN_RC="7")
    check("pacman failure exits 1", proc.returncode == 1, f"rc={proc.returncode}")
    check("pacman failure mentions log", "Package installation failed" in proc.stderr
          and "restore-log-" in proc.stderr, proc.stderr)
    logs4 = sorted((env4.home / ".local/state/angelos").glob("restore-log-*.log"))
    check("pacman failure log has output", len(logs4) == 1
          and "simulated failure" in logs4[0].read_text(encoding="utf-8"))

    # Backups without packages install nothing.
    env5 = Env(base / "pkg-none")
    empty = base / "pkg-none/empty.tar.zst"
    proc = env5.run(["backup", "--out", str(empty), "--no-packages"])
    check("fixture backup without packages", proc.returncode == 0, proc.stderr)
    proc = env5.run(["restore", str(empty), "--only", "packages", "--yes"])
    check("restore of package-less backup exits 0", proc.returncode == 0, proc.stderr)
    check("restore of package-less backup calls no pacman",
          not any(line.startswith("-S") for line in env5.pacman_lines()), str(env5.pacman_lines()))

    proc = env5.run(["restore", str(archive), "--only", "bogus"])
    check("invalid --only rejected", proc.returncode == 2 and "--only" in proc.stderr)
    proc = env5.run(["restore", str(base / "does-not-exist.tar.zst")])
    check("missing archive exits 1", proc.returncode == 1 and "not found" in proc.stderr)
    proc = env5.run(["restore"])
    check("restore without archive exits 2", proc.returncode == 2)


def test_low_space_restore(base: Path, archive: Path) -> None:
    env = Env(base / "restore-low")
    before = snapshot(env.home)
    proc = env.run(["restore", str(archive), "--yes"], ANGELOS_BACKUP_FREE_OVERRIDE="1")
    check("restore aborts on low disk space", proc.returncode == 4
          and "Not enough free disk space" in proc.stderr,
          f"rc={proc.returncode} err={proc.stderr.strip()}")
    check("low space restore writes nothing", snapshot(env.home) == before
          and not (env.etc / "terminal.conf").exists())


def main() -> int:
    if not ZSTD:
        print("FAIL zstd is required for the backup tests")
        return 1
    with tempfile.TemporaryDirectory(prefix="angel-backup-test-") as tmp:
        base = Path(tmp)
        test_files_and_syntax()
        archive = test_backup_default(base)
        test_tampered_and_unsafe(base, archive)
        test_restore_flow(base, archive)
        test_packages(base, archive)
        test_low_space_restore(base, archive)
    print(f"\n{TOTAL} checks, {FAILURES} failures")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())
