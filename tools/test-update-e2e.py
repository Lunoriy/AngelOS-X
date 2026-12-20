#!/usr/bin/env python3
"""Offline end-to-end test for the AngelOS! update channel.

usage: tools/test-update-e2e.py [--dry-run]

The test builds a small package from this repository, creates a throw-away
signing key, signs a local pacman repository and serves it over a loopback
HTTP server. The real `angel update check` and `angel update apply` code then
runs against this channel. pacman and sudo are local fakes: the pacman fake
checks GPG signatures itself, rejects --noconfirm and only installs a package
when its signature verifies.

--dry-run builds and verifies all offline fixtures (key, package, repository
database, signatures, config rejection) without starting a network server.
"""
from __future__ import annotations

import functools
import hashlib
import http.server
import io
import os
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import unittest
from contextlib import contextmanager
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
ROOT = TOOLS.parent
AIROOTFS = ROOT / "packages" / "angelos-suite" / "rootfs"
ANGEL = AIROOTFS / "usr" / "local" / "bin" / "angel"
CORE = AIROOTFS / "usr" / "share" / "angelos" / "tools" / "angel-core"
HELPER = AIROOTFS / "usr" / "share" / "angelos" / "tools" / "angel-update.py"
INSTALL_CORE = AIROOTFS / "usr" / "share" / "angelos" / "tools" / "angelos-install-core"
SERVICE = AIROOTFS / "etc" / "systemd" / "system" / "angelos-update-check.service"
TIMER = AIROOTFS / "etc" / "systemd" / "system" / "angelos-update-check.timer"
CHANNELS = AIROOTFS / "etc" / "angelos" / "channels"
STUBS = Path(__file__).resolve().parent

PACKAGE = "angelos-update-probe"
BASE_VERSION = "1.0.0-1"
REPO_VERSION = "1.0.1-1"
NEWER_VERSION = "9.9.9-1"
TEST_UID = "AngelOS! Update Test Signing Key <update-test@angelos.invalid>"

FAKE_PACMAN = r'''#!/usr/bin/env python3
import io
import os
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
from pathlib import Path


def log(*parts):
    with open(os.environ["FAKE_EVENT_LOG"], "a", encoding="utf-8") as handle:
        handle.write(" ".join(parts) + "\n")


def err(message):
    print(message, file=sys.stderr)


args = sys.argv[1:]
log("pacman", *args)

if args == ["-Q"]:
    state = Path(os.environ["FAKE_STATE"])
    if state.is_file():
        sys.stdout.write(state.read_text(encoding="utf-8"))
    sys.exit(0)

if "--noconfirm" in args:
    err("error: fake pacman refuses --noconfirm")
    sys.exit(66)

if "-Syu" not in args:
    err(f"error: unsupported fake pacman arguments: {args}")
    sys.exit(64)

repo_conf = Path(os.environ["FAKE_REPO_CONF"])
server = ""
for raw in repo_conf.read_text(encoding="utf-8").splitlines():
    line = raw.split("#", 1)[0].strip()
    if line.startswith("Server") and "=" in line:
        server = line.split("=", 1)[1].strip().rstrip("/")
if not server.startswith("http"):
    err("error: fake pacman needs an http Server")
    sys.exit(64)
gnupg = os.environ["FAKE_GNUPGHOME"]


def fetch(name):
    try:
        with urllib.request.urlopen(f"{server}/{name}", timeout=15) as response:
            return response.read()
    except Exception as exc:  # noqa: BLE001 - fake pacman reports any download error
        err(f"error: failed retrieving file {name}: {exc}")
        sys.exit(1)


def verify(path):
    sig = Path(str(path) + ".sig")
    proc = subprocess.run(
        ["gpg", "--batch", "--no-tty", "--homedir", gnupg, "--verify", str(sig), str(path)],
        capture_output=True, text=True,
    )
    return proc.returncode == 0


def parse_desc(text):
    fields = {}
    key = None
    for line in text.splitlines():
        match = __import__("re").match(r"^%([A-Z0-9]+)%$", line.strip())
        if match:
            key = match.group(1)
            fields[key] = ""
        elif key and line.strip():
            fields[key] = (fields[key] + "\n" + line).strip()
        elif not line.strip():
            key = None
    return fields


with tempfile.TemporaryDirectory(prefix="fake-pacman-") as tmp_name:
    tmp = Path(tmp_name)
    db = tmp / "angelos.db"
    db.write_bytes(fetch("angelos.db"))
    (tmp / "angelos.db.sig").write_bytes(fetch("angelos.db.sig"))
    if not verify(db):
        err("error: database signature invalid (PGP signature)")
        sys.exit(1)
    archive_raw = subprocess.run(["zstd", "-dc", "--", str(db)], capture_output=True).stdout
    packages = {}
    with tarfile.open(fileobj=io.BytesIO(archive_raw), mode="r:") as archive:
        for member in archive.getmembers():
            if not member.isfile() or not member.name.endswith("/desc"):
                continue
            handle = archive.extractfile(member)
            fields = parse_desc(handle.read().decode("utf-8", "replace"))
            if fields.get("NAME"):
                packages[fields["NAME"]] = fields

    state_path = Path(os.environ["FAKE_STATE"])
    installed = {}
    if state_path.is_file():
        for line in state_path.read_text(encoding="utf-8").splitlines():
            parts = line.split()
            if len(parts) >= 2:
                installed[parts[0]] = parts[1]
    root = Path(os.environ["FAKE_ROOT"])
    changed = 0
    for name, fields in sorted(packages.items()):
        version = fields["VERSION"]
        if installed.get(name) == version:
            continue
        filename = fields["FILENAME"]
        if "/" in filename or not filename.endswith(".pkg.tar.zst"):
            err(f"error: unsafe package filename in database: {filename}")
            sys.exit(1)
        package = tmp / filename
        package.write_bytes(fetch(filename))
        (tmp / (filename + ".sig")).write_bytes(fetch(filename + ".sig"))
        if not verify(package):
            err(f"error: {name}: invalid or corrupted package (PGP signature)")
            sys.exit(1)
        payload_raw = subprocess.run(
            ["zstd", "-dc", "--", str(package)], capture_output=True
        ).stdout
        with tarfile.open(fileobj=io.BytesIO(payload_raw), mode="r:") as archive:
            for member in archive.getmembers():
                if not member.isfile():
                    continue
                relative = member.name.lstrip("./")
                if not relative or ".." in Path(relative).parts:
                    continue
                dest = root / relative
                dest.parent.mkdir(parents=True, exist_ok=True)
                handle = archive.extractfile(member)
                dest.write_bytes(handle.read())
        installed[name] = version
        changed += 1
        print(f"upgrading {name} ({version})")

    state_path.write_text(
        "".join(f"{name} {version}\n" for name, version in sorted(installed.items())),
        encoding="utf-8",
    )
    log("installed", *[f"{name}={version}" for name, version in sorted(installed.items())])
    if changed == 0:
        print(" there is nothing to do")
    else:
        print(f"fake pacman installed {changed} package(s)")
sys.exit(0)
'''

FAKE_SUDO = r'''#!/usr/bin/env bash
printf 'sudo:%s\n' "$*" >> "$FAKE_EVENT_LOG"
exec "$@"
'''


def run(cmd: list[str], *, env: dict[str, str] | None = None, check: bool = True,
        timeout: int = 120) -> subprocess.CompletedProcess[str]:
    proc = subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=timeout)
    if check and proc.returncode != 0:
        raise RuntimeError(
            f"command failed ({proc.returncode}): {' '.join(cmd)}\n"
            f"stdout:\n{proc.stdout}\nstderr:\n{proc.stderr}"
        )
    return proc


def gpg(home: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    home.mkdir(parents=True, exist_ok=True)
    home.chmod(0o700)
    env = os.environ.copy()
    env["GNUPGHOME"] = str(home)
    cmd = ["gpg", "--batch", "--no-tty", "--homedir", str(home), *args]
    return run(cmd, env=env, check=check)


def make_signing_key(home: Path) -> tuple[str, Path]:
    gpg(home, "--pinentry-mode", "loopback", "--passphrase", "",
        "--quick-generate-key", TEST_UID, "ed25519", "sign", "0")
    listing = gpg(home, "--with-colons", "--list-keys", TEST_UID).stdout
    fingerprints = [
        parts[9] for line in listing.splitlines()
        if (parts := line.split(":"))[0] == "fpr" and len(parts) > 9 and parts[9]
    ]
    if not fingerprints:
        raise RuntimeError("test signing key generation produced no fingerprint")
    public = home.parent / "test-public.asc"
    public.write_text(gpg(home, "--armor", "--export", fingerprints[0]).stdout,
                      encoding="utf-8")
    return fingerprints[0], public


def sign_file(home: Path, fpr: str, path: Path) -> Path:
    sig = path.with_name(path.name + ".sig")
    gpg(home, "--yes", "--pinentry-mode", "loopback", "--passphrase", "",
        "--local-user", fpr, "--detach-sign", "--armor", "--output", str(sig), str(path))
    return sig


def build_package(workdir: Path, name: str, version: str, payload: str) -> Path:
    stage = workdir / f"pkg-{name}-{version}"
    probe = stage / "usr" / "share" / "angelos" / "update-e2e" / "probe.txt"
    probe.parent.mkdir(parents=True, exist_ok=True)
    probe.write_text(payload, encoding="utf-8")
    pkginfo = stage / ".PKGINFO"
    pkginfo.write_text(
        f"pkgname = {name}\n"
        f"pkgver = {version}\n"
        f"pkgdesc = AngelOS! update channel test package\n"
        f"arch = x86_64\n"
        f"size = {len(payload.encode('utf-8'))}\n",
        encoding="utf-8",
    )
    archive = workdir / f"{name}-{version}-x86_64.pkg.tar"
    run(["tar", "-C", str(stage), "-cf", str(archive), ".PKGINFO", "usr"])
    package = workdir / f"{archive.name}.zst"
    compressed = subprocess.run(["zstd", "-q", "-c", str(archive)], capture_output=True)
    if compressed.returncode != 0:
        raise RuntimeError(f"zstd failed: {compressed.stderr.decode('utf-8', 'replace')}")
    package.write_bytes(compressed.stdout)
    archive.unlink()
    return package


def build_database(packages: list[dict[str, str]]) -> bytes:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w") as archive:
        for entry in packages:
            desc = (
                f"%FILENAME%\n{entry['filename']}\n\n"
                f"%NAME%\n{entry['name']}\n\n"
                f"%VERSION%\n{entry['version']}\n\n"
                f"%DESC%\n{entry['desc']}\n\n"
                f"%CSIZE%\n{entry['csize']}\n\n"
                f"%SHA256SUM%\n{entry['sha256']}\n\n"
                f"%PGPSIG%\n{entry['pgpsig']}\n\n"
                f"%ARCH%\nx86_64\n\n"
                f"%BUILDDATE%\n0\n\n"
            ).encode("utf-8")
            info = tarfile.TarInfo(f"{entry['name']}-{entry['version']}/desc")
            info.size = len(desc)
            info.mode = 0o644
            archive.addfile(info, io.BytesIO(desc))
    compressed = subprocess.run(["zstd", "-q", "-c"], input=buffer.getvalue(),
                                capture_output=True)
    if compressed.returncode != 0:
        raise RuntimeError("zstd failed to build the repository database")
    return compressed.stdout


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        return


class Scenario:
    def __init__(self, directory: Path, serve_dir: Path, env: dict[str, str],
                 server: http.server.ThreadingHTTPServer, thread: threading.Thread) -> None:
        self.directory = directory
        self.serve_dir = serve_dir
        self.env = env
        self.server = server
        self.thread = thread
        self.etc = directory / "etc" / "angelos"
        self.repo_conf = Path(env["ANGELOS_REPO_CONF"])
        self.state_file = Path(env["FAKE_STATE"])
        self.fake_root = Path(env["FAKE_ROOT"])
        self.event_log = Path(env["FAKE_EVENT_LOG"])

    def angel(self, *args: str) -> subprocess.CompletedProcess[str]:
        return run(["bash", str(ANGEL), "update", *args], env=self.env, check=False)

    def events(self) -> list[str]:
        if not self.event_log.is_file():
            return []
        return self.event_log.read_text(encoding="utf-8").splitlines()

    def state(self) -> dict[str, str]:
        if not self.state_file.is_file():
            return {}
        result = {}
        for line in self.state_file.read_text(encoding="utf-8").splitlines():
            parts = line.split()
            if len(parts) >= 2:
                result[parts[0]] = parts[1]
        return result


class UpdateChannelEndToEnd(unittest.TestCase):
    root: Path
    tmp: tempfile.TemporaryDirectory[str]
    signing_home: Path
    keyring_home: Path
    public_asc: Path
    signing_fpr: str
    repo_source: Path
    payload: str
    package_filename: str

    @classmethod
    def setUpClass(cls) -> None:
        if not shutil.which("gpg") or not shutil.which("zstd"):
            raise unittest.SkipTest("gpg and zstd are required for the update e2e test")
        cls.tmp = tempfile.TemporaryDirectory(prefix="angelos-update-e2e-")
        cls.root = Path(cls.tmp.name)
        cls.signing_home = cls.root / "gnupg-signer"
        cls.keyring_home = cls.root / "gnupg-keyring"
        cls.signing_fpr, cls.public_asc = make_signing_key(cls.signing_home)
        cls.keyring_home.mkdir(mode=0o700)
        gpg(cls.keyring_home, "--import", str(cls.public_asc))
        cls.payload = (ROOT / "VERSION").read_text(encoding="utf-8")

        build_dir = cls.root / "build"
        build_dir.mkdir()
        package = build_package(build_dir, PACKAGE, REPO_VERSION, cls.payload)
        package_sig = sign_file(cls.signing_home, cls.signing_fpr, package)
        cls.package_filename = package.name
        entry = {
            "name": PACKAGE,
            "version": REPO_VERSION,
            "filename": package.name,
            "desc": "AngelOS! update channel test package",
            "csize": str(package.stat().st_size),
            "sha256": hashlib.sha256(package.read_bytes()).hexdigest(),
            "pgpsig": package_sig.read_text(encoding="utf-8"),
        }
        database = build_database([entry])
        db_path = build_dir / "angelos.db"
        db_path.write_bytes(database)
        db_sig = sign_file(cls.signing_home, cls.signing_fpr, db_path)
        tar_path = build_dir / "angelos.db.tar.zst"
        tar_path.write_bytes(database)
        tar_sig = build_dir / "angelos.db.tar.zst.sig"
        tar_sig.write_bytes(db_sig.read_bytes())

        cls.repo_source = cls.root / "repo-source"
        cls.repo_source.mkdir()
        for source in (package, package_sig, db_path, db_sig, tar_path, tar_sig):
            shutil.copy2(source, cls.repo_source / source.name)

        # Fixture sanity: the test keyring must accept the signed database.
        verify = gpg(cls.keyring_home, "--verify", str(db_sig), str(db_path), check=False)
        if verify.returncode != 0:
            raise RuntimeError(f"fixture signature does not verify:\n{verify.stderr}")

    @classmethod
    def tearDownClass(cls) -> None:
        cls.tmp.cleanup()

    @contextmanager
    def scenario(self, *, mutate=None, gnupghome: Path | None = None,
                 installed: str = BASE_VERSION, server_path: str = ""):
        directory = Path(tempfile.mkdtemp(prefix="scenario-", dir=self.root))
        serve_dir = directory / "serve"
        serve_dir.mkdir()
        for item in self.repo_source.iterdir():
            shutil.copy2(item, serve_dir / item.name)
        if mutate is not None:
            mutate(serve_dir)

        handler = functools.partial(QuietHandler, directory=str(serve_dir))
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        url = f"http://127.0.0.1:{server.server_address[1]}{server_path}"

        etc = directory / "etc" / "angelos"
        (etc / "channels").mkdir(parents=True)
        (etc / "channel").write_text("stable\n", encoding="utf-8")
        (etc / "channels" / "stable.conf").write_text(
            'CHANNEL_NAME="stable"\n'
            'CHANNEL_DESCRIPTION="Stable releases, fully tested"\n'
            f'CHANNEL_SERVER="{url}"\n'
            'CHANNEL_SIGLEVEL="Required DatabaseRequired"\n',
            encoding="utf-8",
        )
        repo_conf = directory / "etc" / "pacman.d" / "angelos-repo.conf"
        repo_conf.parent.mkdir(parents=True)
        repo_conf.write_text(
            "# generated by the update e2e test\n"
            "SigLevel = Required DatabaseRequired\n"
            f"Server = {url}\n",
            encoding="utf-8",
        )

        stubs = directory / "stubs"
        stubs.mkdir()
        pacman = stubs / "pacman"
        pacman.write_text(FAKE_PACMAN, encoding="utf-8")
        pacman.chmod(pacman.stat().st_mode | stat.S_IXUSR)
        sudo = stubs / "sudo"
        sudo.write_text(FAKE_SUDO, encoding="utf-8")
        sudo.chmod(sudo.stat().st_mode | stat.S_IXUSR)

        state_file = directory / "installed-state"
        state_file.write_text(f"{PACKAGE} {installed}\n", encoding="utf-8")
        fake_root = directory / "fake-root"
        fake_root.mkdir()
        event_log = directory / "events.log"
        event_log.write_text("", encoding="utf-8")
        keyring = gnupghome or self.keyring_home
        if gnupghome is not None:
            keyring.mkdir(parents=True, exist_ok=True)
            keyring.chmod(0o700)

        env = os.environ.copy()
        env.update({
            "ANGELOS_CLI_CORE": str(CORE),
            "ANGELOS_UPDATE_TOOL": str(HELPER),
            "ANGELOS_ETC": str(etc),
            "ANGELOS_REPO_CONF": str(repo_conf),
            "ANGELOS_GNUPGHOME": str(keyring),
            "ANGELOS_KEYRING_ASC": str(self.public_asc),
            "ANGELOS_PACMAN": str(pacman),
            "ANGELOS_HTTP_TIMEOUT": "10",
            "PATH": f"{stubs}:{os.environ.get('PATH', '')}",
            "FAKE_STATE": str(state_file),
            "FAKE_ROOT": str(fake_root),
            "FAKE_REPO_CONF": str(repo_conf),
            "FAKE_GNUPGHOME": str(keyring),
            "FAKE_EVENT_LOG": str(event_log),
        })
        scenario = Scenario(directory, serve_dir, env, server, thread)
        try:
            yield scenario
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=10)
            shutil.rmtree(directory, ignore_errors=True)

    def test_check_finds_update_and_accepts_signature(self) -> None:
        with self.scenario() as sc:
            result = sc.angel("check")
            output = result.stdout + result.stderr
            self.assertEqual(result.returncode, 0, output)
            self.assertIn("Channel: stable", output)
            self.assertIn("Database signature: OK", output)
            self.assertIn(self.signing_fpr, output)
            self.assertIn(f"{PACKAGE} {BASE_VERSION} -> {REPO_VERSION} (update)", output)
            self.assertIn("Updates available: 1", output)
            events = sc.events()
            self.assertIn("pacman -Q", events)
            self.assertNotIn("pacman -Syu", events)
            self.assertEqual(sc.state(), {PACKAGE: BASE_VERSION})

    def test_apply_upgrades_package_without_noconfirm(self) -> None:
        with self.scenario() as sc:
            result = sc.angel("apply")
            output = result.stdout + result.stderr
            self.assertEqual(result.returncode, 0, output)
            self.assertIn("Database signature: OK", output)
            self.assertIn("Updates available: 1", output)
            self.assertIn("Update complete.", output)
            events = sc.events()
            self.assertIn("pacman -Syu", events)
            for line in events:
                self.assertNotIn("--noconfirm", line)
            self.assertEqual(sc.state(), {PACKAGE: REPO_VERSION})
            probe = sc.fake_root / "usr" / "share" / "angelos" / "update-e2e" / "probe.txt"
            self.assertEqual(probe.read_text(encoding="utf-8"), self.payload)

    def test_invalid_database_signature_is_rejected(self) -> None:
        def tamper(serve_dir: Path) -> None:
            path = serve_dir / "angelos.db"
            data = bytearray(path.read_bytes())
            data[-1] ^= 0x01
            path.write_bytes(bytes(data))

        with self.scenario(mutate=tamper) as sc:
            for action in ("check", "apply"):
                result = sc.angel(action)
                output = result.stdout + result.stderr
                self.assertNotEqual(result.returncode, 0, output)
                self.assertIn("signature rejected", result.stderr.lower())
                self.assertIn("invalid signature", result.stderr.lower())
                self.assertNotIn("Traceback", output)
            self.assertNotIn("pacman -Syu", sc.events())
            self.assertEqual(sc.state(), {PACKAGE: BASE_VERSION})

    def test_missing_database_signature_is_rejected(self) -> None:
        def drop_sig(serve_dir: Path) -> None:
            (serve_dir / "angelos.db.sig").unlink()

        with self.scenario(mutate=drop_sig) as sc:
            result = sc.angel("apply")
            output = result.stdout + result.stderr
            self.assertNotEqual(result.returncode, 0, output)
            self.assertIn("signature missing", result.stderr.lower())
            self.assertNotIn("pacman -Syu", sc.events())
            self.assertEqual(sc.state(), {PACKAGE: BASE_VERSION})

    def test_bad_package_signature_is_rejected(self) -> None:
        def tamper_package(serve_dir: Path) -> None:
            path = serve_dir / self.package_filename
            data = bytearray(path.read_bytes())
            data[-1] ^= 0x01
            path.write_bytes(bytes(data))

        with self.scenario(mutate=tamper_package) as sc:
            result = sc.angel("apply")
            output = result.stdout + result.stderr
            self.assertNotEqual(result.returncode, 0, output)
            self.assertIn("invalid or corrupted package", result.stderr.lower())
            self.assertIn("Update failed", result.stderr)
            self.assertIn("pacman -Syu", sc.events())
            self.assertEqual(sc.state(), {PACKAGE: BASE_VERSION})
            probe = sc.fake_root / "usr" / "share" / "angelos" / "update-e2e" / "probe.txt"
            self.assertFalse(probe.exists())

    def test_untrusted_signing_key_is_rejected(self) -> None:
        empty_home = self.root / "gnupg-empty"
        with self.scenario(gnupghome=empty_home) as sc:
            result = sc.angel("check")
            output = result.stdout + result.stderr
            self.assertNotEqual(result.returncode, 0, output)
            self.assertIn("not in the pacman keyring", result.stderr)
            self.assertIn("pacman-key --lsign-key", result.stderr)
            self.assertNotIn("pacman -Syu", sc.events())

    def test_stale_and_unavailable_channel_are_reported_cleanly(self) -> None:
        with self.scenario(installed=NEWER_VERSION) as sc:
            result = sc.angel("check")
            output = result.stdout + result.stderr
            self.assertEqual(result.returncode, 0, output)
            self.assertIn(f"installed is newer than channel {REPO_VERSION}", output)
            self.assertIn("System is up to date.", output)
            self.assertNotIn("Traceback", output)

        with self.scenario(server_path="/no-such-release") as sc:
            result = sc.angel("check")
            output = result.stdout + result.stderr
            self.assertEqual(result.returncode, 2, output)
            self.assertIn("Update channel unavailable", result.stderr)
            self.assertIn("HTTP 404", result.stderr)
            self.assertNotIn("Traceback", output)
            self.assertNotIn("pacman -Syu", sc.events())

    def test_placeholder_channel_is_rejected_before_network(self) -> None:
        with self.scenario() as sc:
            (sc.etc / "channels" / "stable.conf").write_text(
                'CHANNEL_NAME="stable"\n'
                'CHANNEL_SERVER="https://angelos.invalid/repo"\n'
                'CHANNEL_SIGLEVEL="Required DatabaseRequired"\n',
                encoding="utf-8",
            )
            result = sc.angel("check")
            output = result.stdout + result.stderr
            self.assertEqual(result.returncode, 3, output)
            self.assertIn("not configured for a real signed repository", result.stderr)
            self.assertEqual(sc.events(), [])

    def test_system_integration_files(self) -> None:
        service = SERVICE.read_text(encoding="utf-8")
        timer = TIMER.read_text(encoding="utf-8")
        installer = "\n".join(
            path.read_text(encoding="utf-8")
            for path in (INSTALL_CORE, INSTALL_CORE.with_name("angelos-install-helpers.sh"),
                         INSTALL_CORE.with_name("angelos-install-steps.sh"))
        )
        core = CORE.read_text(encoding="utf-8")
        self.assertIn("ExecStart=/usr/local/bin/angel update check", service)
        self.assertNotIn("--noconfirm", service)
        self.assertIn("OnCalendar=daily", timer)
        self.assertIn("WantedBy=timers.target", timer)
        for unit in ("angelos-update-check.service", "angelos-update-check.timer"):
            self.assertIn(f"/etc/systemd/system/{unit}", installer)
        self.assertRegex(installer, r"(?s)for unit in .*?angelos-update-check\.timer.*?; do")
        self.assertIn('systemctl enable "$unit"', installer)
        self.assertIn("angel update [check|apply]", core)
        for conf in sorted(CHANNELS.glob("*.conf")):
            text = conf.read_text(encoding="utf-8")
            self.assertIn('CHANNEL_SIGLEVEL="Required DatabaseRequired"', text, conf.name)
            self.assertNotIn("angelos.invalid", text, conf.name)
        used = re.findall(r"^(CHANNEL_SERVER|CHANNEL_SIGLEVEL)=", (CHANNELS / "stable.conf").read_text(),
                          flags=re.M)
        self.assertEqual(sorted(used), ["CHANNEL_SERVER", "CHANNEL_SIGLEVEL"])


def dry_run() -> int:
    UpdateChannelEndToEnd.setUpClass()
    try:
        print("ok   offline fixtures built: throw-away signing key, signed test package, "
              "signed repository database")
        print(f"ok   fixture database signature verified with the test keyring ({UpdateChannelEndToEnd.signing_fpr})")
        # Config rejection must work without any network or HTTP server.
        directory = Path(tempfile.mkdtemp(prefix="dry-run-", dir=UpdateChannelEndToEnd.root))
        try:
            etc = directory / "etc" / "angelos"
            (etc / "channels").mkdir(parents=True)
            (etc / "channel").write_text("stable\n", encoding="utf-8")
            (etc / "channels" / "stable.conf").write_text(
                'CHANNEL_NAME="stable"\n'
                'CHANNEL_SERVER="https://angelos.invalid/repo"\n'
                'CHANNEL_SIGLEVEL="Required DatabaseRequired"\n',
                encoding="utf-8",
            )
            env = os.environ.copy()
            env.update({
                "ANGELOS_CLI_CORE": str(CORE),
                "ANGELOS_UPDATE_TOOL": str(HELPER),
                "ANGELOS_ETC": str(etc),
                "ANGELOS_REPO_CONF": str(directory / "missing-repo.conf"),
                "ANGELOS_GNUPGHOME": str(UpdateChannelEndToEnd.keyring_home),
                "ANGELOS_KEYRING_ASC": str(UpdateChannelEndToEnd.public_asc),
            })
            result = run(["bash", str(ANGEL), "update", "check"], env=env, check=False)
            if result.returncode != 3 or "not configured for a real signed repository" not in result.stderr:
                print("FAIL placeholder channel was not rejected offline", file=sys.stderr)
                print(result.stdout + result.stderr, file=sys.stderr)
                return 1
            print("ok   placeholder channel rejected offline with exit code 3")
        finally:
            shutil.rmtree(directory, ignore_errors=True)
        print("dry run complete: no network server started, no external network used")
        return 0
    finally:
        UpdateChannelEndToEnd.tearDownClass()


if __name__ == "__main__":
    args = [arg for arg in sys.argv[1:] if arg not in ("--dry-run",)]
    if "--dry-run" in sys.argv[1:]:
        sys.exit(dry_run())
    if args:
        print("usage: tools/test-update-e2e.py [--dry-run]", file=sys.stderr)
        sys.exit(2)
    unittest.main(argv=[sys.argv[0]], verbosity=2)
