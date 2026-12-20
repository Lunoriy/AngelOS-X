#!/usr/bin/env python3
"""AngelOS! update channel client.

usage: angel update <check|apply> [pacman options]

  check  validate the active channel, download the repository database,
         verify its signature and report available package updates.
         No system changes.
  apply  do the same preflight check, then run `pacman -Syu` interactively.
         Extra arguments are passed to pacman unchanged. --noconfirm is
         never added automatically.

Exit codes: 0 ok, 1 signature or apply failure, 2 channel unavailable,
3 invalid configuration.
"""
from __future__ import annotations

import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

VERSION = "1.0"
DEFAULT_ETC = "/etc/angelos"
DEFAULT_REPO_CONF = "/etc/pacman.d/angelos-repo.conf"
DEFAULT_GNUPGHOME = "/etc/pacman.d/gnupg"
DEFAULT_KEYRING_ASC = "/usr/share/pacman/keyrings/angelos-repo.asc"
DEFAULT_STATE = "/var/lib/angelos/update-state.json"
KERNEL_PACKAGES = {"linux-angel", "linux", "linux-lts", "linux-zen", "linux-hardened"}
MAX_DB_BYTES = 64 * 1024 * 1024
MAX_SIG_BYTES = 1024 * 1024
PLACEHOLDER_MARKERS = (
    "angelos.invalid", "example.com", "example.org", "example.net", "placeholder",
)
CHANNEL_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]*$")
REQUIRED_SIGLEVEL = ("Required", "DatabaseRequired")


class AngelError(Exception):
    def __init__(self, message: str, code: int = 1) -> None:
        super().__init__(message)
        self.code = code


def fail(message: str, code: int = 1) -> AngelError:
    return AngelError(message, code)


def is_placeholder(url: str) -> bool:
    low = url.lower()
    if not low or "<" in low or ">" in low:
        return True
    return any(marker in low for marker in PLACEHOLDER_MARKERS)


def read_shell_conf(path: Path) -> dict[str, str]:
    """Read simple KEY="value" files without executing them."""
    values: dict[str, str] = {}
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].strip()
        match = re.match(r"^([A-Za-z_][A-Za-z0-9_]*)=(.*)$", line)
        if not match:
            continue
        key, value = match.groups()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        else:
            value = value.split("#", 1)[0].strip()
        values[key] = value
    return values


def load_channel(etc: Path) -> tuple[str, dict[str, str]]:
    channel_file = etc / "channel"
    name = "stable"
    if channel_file.is_file():
        name = channel_file.read_text(encoding="utf-8", errors="replace").strip() or "stable"
    if not CHANNEL_NAME_RE.match(name):
        raise fail(f"Invalid update channel name: {name!r}", 3)
    conf = etc / "channels" / f"{name}.conf"
    if not conf.is_file():
        raise fail(f"Unknown update channel: {name} ({conf} missing).", 3)
    values = read_shell_conf(conf)
    server = values.get("CHANNEL_SERVER", "")
    siglevel = values.get("CHANNEL_SIGLEVEL", "")
    print(f"Channel: {name}")
    print(f"Repository: {server or '(empty)'}")
    if is_placeholder(server) or siglevel != "Required DatabaseRequired":
        raise fail(
            f"Update channel {name} is not configured for a real signed repository.\n"
            f"Edit {conf} before running angel update.",
            3,
        )
    if not server.startswith(("http://", "https://")):
        raise fail(f"Update channel {name} must use an http:// or https:// server.", 3)
    values["_name"] = name
    values["_conf"] = str(conf)
    return name, values


def parse_repo_conf(path: Path) -> tuple[list[str], list[str]]:
    siglevels: list[str] = []
    servers: list[str] = []
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line or "=" not in line:
            continue
        key, value = (part.strip() for part in line.split("=", 1))
        if key == "SigLevel":
            siglevels.append(value)
        elif key == "Server":
            servers.append(value.rstrip("/"))
    return siglevels, servers


def validate_repo_conf(channel: str, channel_server: str, repo_conf: Path) -> str:
    if not repo_conf.is_file():
        raise fail(
            f"Repository configuration missing: {repo_conf}\n"
            f"Run: sudo angel channel set {channel}",
            3,
        )
    siglevels, servers = parse_repo_conf(repo_conf)
    if not siglevels or not any(
        all(token in level.split() for token in REQUIRED_SIGLEVEL) for level in siglevels
    ):
        raise fail(
            f"Invalid repository configuration: {repo_conf}\n"
            "Contains a placeholder or does not require signatures. "
            f"Run: sudo angel channel set {channel}",
            3,
        )
    if not servers or any(is_placeholder(server) for server in servers):
        raise fail(
            f"Invalid repository configuration: {repo_conf}\n"
            f"Missing or placeholder server. Run: sudo angel channel set {channel}",
            3,
        )
    primary = servers[0].rstrip("/")
    if primary != channel_server.rstrip("/"):
        raise fail(
            f"Invalid repository configuration: {repo_conf}\n"
            f"Server {primary} does not match channel {channel} ({channel_server}). "
            f"Run: sudo angel channel set {channel}",
            3,
        )
    return primary


def http_get(url: str, limit: int) -> bytes:
    timeout = float(os.environ.get("ANGELOS_HTTP_TIMEOUT", "30"))
    request = urllib.request.Request(url, headers={"User-Agent": f"angel-update/{VERSION}"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            data = response.read(limit + 1)
    except urllib.error.HTTPError as exc:
        raise fail(f"Update channel unavailable: not found (HTTP {exc.code}): {url}", 2) from None
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        reason = getattr(exc, "reason", exc)
        raise fail(f"Update channel unavailable: cannot reach {url}: {reason}", 2) from None
    if len(data) > limit:
        raise fail(f"Update channel response is too large: {url}", 2)
    return data


def gpg_fingerprints(asc: Path, gnupghome: Path) -> set[str]:
    proc = subprocess.run(
        ["gpg", "--batch", "--no-tty", "--homedir", str(gnupghome), "--with-colons",
         "--import-options", "show-only", "--import", str(asc)],
        capture_output=True, text=True, timeout=60,
    )
    if proc.returncode != 0:
        return set()
    return {
        fields[9]
        for line in proc.stdout.splitlines()
        if (fields := line.split(":"))[0] == "fpr" and len(fields) > 9 and fields[9]
    }


def verify_signature(data: Path, sig: Path, gnupghome: Path, keyring_asc: Path) -> str:
    if not gnupghome.is_dir():
        raise fail(
            f"Repository database signature rejected: pacman keyring missing: {gnupghome}\n"
            "Initialise it with: sudo pacman-key --init",
        )
    if not shutil.which("gpg"):
        raise fail("gpg is missing (install gnupg).")
    proc = subprocess.run(
        ["gpg", "--batch", "--no-tty", "--homedir", str(gnupghome),
         "--status-fd", "1", "--verify", str(sig), str(data)],
        capture_output=True, text=True, timeout=120,
    )
    status = proc.stdout.splitlines()
    valid = [line.split() for line in status if line.startswith("[GNUPG:] VALIDSIG ")]
    bad = any(line.startswith(("[GNUPG:] BADSIG", "[GNUPG:] ERRSIG")) for line in status)
    no_key = "No public key" in proc.stderr or any(
        line.startswith("[GNUPG:] NO_PUBKEY") for line in status
    )
    if proc.returncode != 0 or not valid or bad:
        if no_key:
            fprs = sorted(gpg_fingerprints(keyring_asc, gnupghome)) if keyring_asc.is_file() else []
            hint = f" {fprs[0]}" if fprs else ""
            raise fail(
                "Repository database signature rejected: the signing key is not in the "
                "pacman keyring.\n"
                f"Import it with: sudo pacman-key --add {keyring_asc} && "
                f"sudo pacman-key --lsign-key{hint or ' <fingerprint>'}",
            )
        raise fail("Repository database signature rejected: invalid signature (BAD signature).")

    tokens = valid[0][2:]
    signing_fpr = tokens[0] if tokens else ""
    if keyring_asc.is_file():
        pinned = gpg_fingerprints(keyring_asc, gnupghome)
        if not pinned:
            raise fail(f"Invalid keyring file: {keyring_asc}")
        if not pinned.intersection(tokens):
            raise fail(
                "Repository database signature rejected: signed with a key that is not "
                f"pinned in {keyring_asc} (signing key {signing_fpr})."
            )
    return signing_fpr


def parse_package_db(raw: bytes) -> list[dict[str, str]]:
    zstd = shutil.which("zstd")
    if not zstd:
        raise fail("zstd is missing (install zstd).")
    proc = subprocess.run(
        [zstd, "-dc", "--"], input=raw, capture_output=True, timeout=120,
    )
    if proc.returncode != 0:
        raise fail("Invalid repository database: zstd decompression failed.")
    packages: list[dict[str, str]] = []
    try:
        with tarfile.open(fileobj=io.BytesIO(proc.stdout), mode="r:") as archive:
            for member in archive.getmembers():
                if not member.isfile() or not member.name.endswith("/desc"):
                    continue
                handle = archive.extractfile(member)
                if handle is None:
                    continue
                fields: dict[str, str] = {}
                key = None
                for line in handle.read().decode("utf-8", "replace").splitlines():
                    match = re.match(r"^%([A-Z0-9]+)%$", line.strip())
                    if match:
                        key = match.group(1)
                        fields.setdefault(key, "")
                        continue
                    if key and line.strip():
                        fields[key] = (fields[key] + "\n" + line).strip()
                    elif not line.strip():
                        key = None
                if fields.get("NAME") and fields.get("VERSION") and fields.get("FILENAME"):
                    packages.append(fields)
    except tarfile.TarError as exc:
        raise fail(f"Invalid repository database: {exc}") from None
    packages.sort(key=lambda entry: entry["NAME"])
    if not packages:
        raise fail("Repository database contains no packages.")
    return packages


def _split_evr(version: str) -> tuple[int, str, str]:
    epoch = 0
    rest = version
    if ":" in version:
        left, right = version.split(":", 1)
        if left.isdigit():
            epoch, rest = int(left), right
    if "-" in rest:
        pkgver, pkgrel = rest.rsplit("-", 1)
    else:
        pkgver, pkgrel = rest, ""
    return epoch, pkgver, pkgrel


def _rpmvercmp(a: str, b: str) -> int:
    if a == b:
        return 0
    i = j = 0
    while i < len(a) and j < len(b):
        while i < len(a) and not a[i].isalnum():
            i += 1
        while j < len(b) and not b[j].isalnum():
            j += 1
        if i >= len(a) or j >= len(b):
            break
        if not a[i].isdigit() and not b[j].isdigit():
            ia, jb = i, j
            while i < len(a) and not a[i].isdigit() and a[i].isalnum():
                i += 1
            while j < len(b) and not b[j].isdigit() and b[j].isalnum():
                j += 1
            sa, sb = a[ia:i], b[jb:j]
            if sa != sb:
                return 1 if sa > sb else -1
        else:
            if not a[i].isdigit():
                return -1
            if not b[j].isdigit():
                return 1
            ia, jb = i, j
            while i < len(a) and a[i].isdigit():
                i += 1
            while j < len(b) and b[j].isdigit():
                j += 1
            sa, sb = a[ia:i].lstrip("0"), b[jb:j].lstrip("0")
            if len(sa) != len(sb):
                return 1 if len(sa) > len(sb) else -1
            if sa != sb:
                return 1 if sa > sb else -1
    if i >= len(a) and j >= len(b):
        return 0
    return 1 if i < len(a) else -1


def vercmp(left: str, right: str) -> int:
    if left == right:
        return 0
    ep_a, ver_a, rel_a = _split_evr(left)
    ep_b, ver_b, rel_b = _split_evr(right)
    if ep_a != ep_b:
        return 1 if ep_a > ep_b else -1
    result = _rpmvercmp(ver_a, ver_b)
    if result:
        return result
    if rel_a == rel_b:
        return 0
    if not rel_a:
        return -1
    if not rel_b:
        return 1
    return _rpmvercmp(rel_a, rel_b)


def installed_packages(pacman: str) -> dict[str, str]:
    if not shutil.which(pacman):
        return {}
    try:
        proc = subprocess.run(
            [pacman, "-Q"], capture_output=True, text=True, timeout=120,
        )
    except (OSError, subprocess.TimeoutExpired):
        return {}
    installed: dict[str, str] = {}
    for line in proc.stdout.splitlines():
        parts = line.split()
        if len(parts) >= 2:
            installed[parts[0]] = parts[1]
    return installed


def fetch_and_verify(server: str, workdir: Path, gnupghome: Path, keyring_asc: Path) -> list[dict[str, str]]:
    base = server.rstrip("/")
    db_names = ("angelos.db", "angelos.db.tar.zst")
    chosen = None
    last_error: AngelError | None = None
    for name in db_names:
        try:
            raw = http_get(f"{base}/{name}", MAX_DB_BYTES)
            chosen = name
            break
        except AngelError as exc:
            last_error = exc
            if exc.code != 2 or "HTTP 404" not in str(exc):
                raise
    if chosen is None:
        assert last_error is not None
        raise last_error

    try:
        sig = http_get(f"{base}/{chosen}.sig", MAX_SIG_BYTES)
    except AngelError as exc:
        if exc.code == 2 and "HTTP 404" in str(exc):
            raise fail(
                f"Repository database signature missing: {base}/{chosen}.sig",
                1,
            ) from None
        raise

    db_path = workdir / chosen
    sig_path = workdir / f"{chosen}.sig"
    db_path.write_bytes(raw)
    sig_path.write_bytes(sig)
    signing_fpr = verify_signature(db_path, sig_path, gnupghome, keyring_asc)
    print(f"Database signature: OK ({signing_fpr})")
    return parse_package_db(raw)


def package_size(entry: dict[str, str]) -> int | None:
    raw = entry.get("CSIZE", "").strip()
    return int(raw) if raw.isdigit() else None


def is_kernel_package(name: str) -> bool:
    return name in KERNEL_PACKAGES or name.startswith("linux-angel")


def report_updates(packages: list[dict[str, str]], installed: dict[str, str],
                   details: list[dict[str, object]] | None = None) -> int:
    print(f"Packages in channel: {len(packages)}")
    updates = 0
    for entry in packages:
        name = entry["NAME"]
        available = entry["VERSION"]
        current = installed.get(name)
        if current is None:
            print(f"  {name} {available} (new)")
            updates += 1
            if details is not None:
                details.append({"name": name, "current": "", "available": available,
                                "size": package_size(entry), "is_new": True})
        else:
            result = vercmp(available, current)
            if result > 0:
                print(f"  {name} {current} -> {available} (update)")
                updates += 1
                if details is not None:
                    details.append({"name": name, "current": current, "available": available,
                                    "size": package_size(entry), "is_new": False})
            elif result < 0:
                print(f"  {name} {current} (installed is newer than channel {available})")
            else:
                print(f"  {name} {current} (up to date)")
    if updates:
        print(f"Updates available: {updates}")
    else:
        print("System is up to date.")
    return updates


def state_path() -> Path:
    return Path(os.environ.get("ANGELOS_UPDATE_STATE", DEFAULT_STATE))


def make_state(status: str, channel: str = "", updates: list[dict[str, object]] | None = None,
               error: str = "", needs_reboot: bool = False) -> dict[str, object]:
    entries = list(updates or [])
    return {
        "version": 1,
        "status": status,
        "channel": channel,
        "checked_at": time.time(),
        "error": error,
        "updates": entries,
        "count": len(entries),
        "needs_reboot": bool(needs_reboot),
    }


def write_state(state: dict[str, object]) -> None:
    """Write the check result for the bar and control center. Best effort."""
    path = state_path()
    tmp: str | None = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=".update-state-", dir=str(path.parent))
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(state, handle, indent=2, sort_keys=True)
            handle.write("\n")
        os.chmod(tmp, 0o644)
        os.replace(tmp, path)
        tmp = None
    except OSError:
        if tmp is not None:
            try:
                os.unlink(tmp)
            except OSError:
                pass


def current_channel_name() -> str:
    etc = Path(os.environ.get("ANGELOS_ETC", DEFAULT_ETC))
    try:
        name = (etc / "channel").read_text(encoding="utf-8", errors="replace").strip() or "stable"
    except OSError:
        return "stable"
    return name if CHANNEL_NAME_RE.match(name) else ""


def preflight() -> tuple[str, dict[str, str], str, Path, Path, Path]:
    etc = Path(os.environ.get("ANGELOS_ETC", DEFAULT_ETC))
    repo_conf = Path(os.environ.get("ANGELOS_REPO_CONF", DEFAULT_REPO_CONF))
    gnupghome = Path(os.environ.get("ANGELOS_GNUPGHOME", DEFAULT_GNUPGHOME))
    keyring_asc = Path(os.environ.get("ANGELOS_KEYRING_ASC", DEFAULT_KEYRING_ASC))
    channel, values = load_channel(etc)
    server = validate_repo_conf(channel, values["CHANNEL_SERVER"], repo_conf)
    return channel, values, server, repo_conf, gnupghome, keyring_asc


def cmd_check() -> int:
    channel = current_channel_name()
    try:
        channel, _, server, _, gnupghome, keyring_asc = preflight()
        pacman = os.environ.get("ANGELOS_PACMAN", "pacman")
        installed = installed_packages(pacman)
        with tempfile.TemporaryDirectory(prefix="angel-update-") as tmp:
            packages = fetch_and_verify(server, Path(tmp), gnupghome, keyring_asc)
        details: list[dict[str, object]] = []
        report_updates(packages, installed, details)
    except AngelError as exc:
        write_state(make_state("error", channel, error=str(exc)))
        raise
    needs_reboot = any(is_kernel_package(str(entry["name"])) for entry in details)
    write_state(make_state("ok", channel, details, needs_reboot=needs_reboot))
    return 0


def cmd_apply(extra: list[str]) -> int:
    channel, _, server, _, gnupghome, keyring_asc = preflight()
    pacman = os.environ.get("ANGELOS_PACMAN", "pacman")
    if not shutil.which(pacman):
        raise fail(f"pacman is missing: {pacman}")
    installed = installed_packages(pacman)
    with tempfile.TemporaryDirectory(prefix="angel-update-") as tmp:
        packages = fetch_and_verify(server, Path(tmp), gnupghome, keyring_asc)
    details: list[dict[str, object]] = []
    report_updates(packages, installed, details)
    needs_reboot = any(is_kernel_package(str(entry["name"])) for entry in details)
    command = [pacman, "-Syu", *extra]
    if os.geteuid() != 0:
        sudo = shutil.which("sudo")
        if not sudo:
            raise fail(
                f"Root rights required (sudo angel update apply). "
                f"Also tried to run: {' '.join(command)}"
            )
        command = [sudo, *command]
    print(f"Running: {' '.join(command)}")
    sys.stdout.flush()
    try:
        proc = subprocess.run(command)
    except OSError as exc:
        raise fail(f"Could not run {' '.join(command)}: {exc}") from None
    if proc.returncode != 0:
        code = proc.returncode if 0 < proc.returncode < 126 else 1
        raise fail(
            f"Update failed (pacman exit code {proc.returncode}). "
            "No changes were rolled back automatically.",
            code,
        )
    write_state(make_state("ok", channel, [], needs_reboot=needs_reboot))
    print("Update complete.")
    return 0


def usage() -> None:
    print("Usage: angel update <check|apply> [pacman options]")


def main(argv: list[str]) -> int:
    if not argv:
        usage()
        return 3
    action, *extra = argv
    if action in ("-h", "--help", "help"):
        usage()
        return 0
    if action == "check":
        if extra:
            print("angel update check takes no extra arguments.", file=sys.stderr)
            return 3
        return cmd_check()
    if action == "apply":
        return cmd_apply(extra)
    print(f"Unknown update action: {action}", file=sys.stderr)
    usage()
    return 3


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except AngelError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(exc.code)
    except KeyboardInterrupt:
        print("Update cancelled.", file=sys.stderr)
        sys.exit(130)
