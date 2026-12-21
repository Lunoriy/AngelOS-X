#!/usr/bin/env python3
"""Checks for the angelos-suite package (offline, no Arch build needed).

Checks:
  * PKGBUILD syntax (bash -n), install script syntax (bash -n), field values
    (pkgname, pkgrel=1, arch=any, install=angelos-suite.install)
  * Version: pkgver read from VERSION (evaluated by bash, not by regex only)
  * File inventory: every suite file lives exactly once in
    packages/angelos-suite/rootfs and not in profile/airootfs; no path is
    tracked in both trees; every rootfs file matches the suite inventory rules
  * backup=: every config under /etc/angelos and /etc/skel is in backup=,
    every backup entry exists in rootfs and is under /etc; no duplicates
  * depends / optdepends: every name exists in the package lists
    (profile/packages.x86_64, install/packages, extra-packages.tsv) or is
    provided by `base`; the required desktop dependencies are declared
  * installer: installs the package, does not copy suite files; the copied
    paths are not suite paths
  * ISO wiring: profile/packages.x86_64, profiledef.sh, build.sh and
    tools/make-iso-repo.sh use the package; no suite file_permissions remain
  * optional makepkg --printsrcinfo when makepkg is installed (Arch only)
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PKG_DIR = ROOT / "packages" / "angelos-suite"
ROOTFS = PKG_DIR / "rootfs"
PROFILE = ROOT / "profile" / "airootfs"
VERSION_FILE = ROOT / "VERSION"
PKGBUILD = PKG_DIR / "PKGBUILD"
INSTALL_SCRIPT = PKG_DIR / "angelos-suite.install"
PACKAGE_LIST = ROOT / "profile" / "packages.x86_64"
TARGET_LIST = ROOTFS / "usr" / "share" / "angelos" / "install" / "packages"
EXTRA_CATALOG = ROOTFS / "usr" / "share" / "angelos" / "install" / "extra-packages.tsv"
INSTALLER_CORE = ROOTFS / "usr" / "share" / "angelos" / "tools" / "angelos-install-core"
INSTALLER_STEPS = ROOTFS / "usr" / "share" / "angelos" / "tools" / "angelos-install-steps.sh"

# Packages that `base` always installs; they are in neither package list.
BASE_PACKAGES = {"bash", "coreutils", "util-linux", "systemd", "pacman", "glibc"}
# Optional packages that are not in the lists (AUR).
EXTRA_OPT_ALLOWED = {"mpvpaper"}

# Suite directories under /etc/skel/.config that belong to the package.
SKEL_SUITE_DIRS = {"angelos", "angelvd", "hypr", "kitty", "yazi", "btop", "fastfetch"}
# Required dependencies named in the task (plus the core desktop stack).
REQUIRED_DEPENDS = {
    "gtk3", "python-gobject", "gtk-layer-shell", "python-cairo",
    "brightnessctl", "grim", "slurp", "wf-recorder", "cliphist", "vlc", "yazi",
}

# Generated files that may exist in the working tree of profile/airootfs but
# are not tracked and not part of the suite package.
PROFILE_GENERATED = (
    "usr/local/bin/angelbootd",
    "usr/share/angelos/keys/",
    "usr/share/angelos/repo/",
    "usr/share/angelos/splash/",
)

passed = 0
failed = 0


def ok(name: str) -> None:
    global passed
    passed += 1
    print(f"ok   {name}")


def bad(name: str, detail: str) -> None:
    global failed
    failed += 1
    print(f"FAIL {name}: {detail}", file=sys.stderr)


def check(name: str, condition: bool, detail: str = "") -> bool:
    if condition:
        ok(name)
    else:
        bad(name, detail or "condition is false")
    return condition


def is_suite_path(rel: str) -> bool:
    """Inventory rule: does airootfs-relative path belong to angelos-suite?"""
    rel = rel.strip("/")
    if rel == "usr/local/bin/mai":
        return True
    if rel.startswith("usr/local/bin/angel"):
        # angelbootd is compiled by `make angelbootd`; it is never tracked.
        return rel != "usr/local/bin/angelbootd"
    if rel.startswith("Wings/Mai/"):
        return True
    if rel.startswith("usr/share/angelos/"):
        # Owned by the kernel package or generated at ISO build time.
        generated = ("kernel", "keys", "repo", "splash")
        if rel == "usr/share/angelos/VERSION":
            return False
        if any(rel == f"usr/share/angelos/{name}" or rel.startswith(f"usr/share/angelos/{name}/")
               for name in generated):
            return False
        return True
    if rel.startswith("usr/share/applications/angel"):
        return True
    if rel.startswith("usr/share/doc/angelos/"):
        return True
    if rel == "usr/lib/firefox/distribution/policies.json":
        return True
    if rel.startswith("etc/angelos/"):
        return True
    if rel.startswith("etc/zsh/"):
        return True
    if rel.startswith("etc/skel/.config/"):
        return rel.split("/")[3] in SKEL_SUITE_DIRS
    if rel.startswith("etc/systemd/system/"):
        rest = rel[len("etc/systemd/system/"):]
        name = rest.split("/")[0]
        if name.startswith("angel"):
            return True
        return rest in (
            "getty@tty1.service.d/boot-video.conf",
            "systemd-firstboot.service.d/disable.conf",
        )
    if rel == "etc/systemd/logind.conf.d/angelos-power.conf":
        return True
    if rel in (
        "etc/tmpfiles.d/angelos.conf",
        "etc/polkit-1/rules.d/50-angelos-network-bluetooth.rules",
        "etc/pacman.d/angelos-repo.conf",
    ):
        return True
    return False


def walk_files(base: Path) -> list[str]:
    files: list[str] = []
    if not base.is_dir():
        return files
    for dirpath, dirnames, filenames in os.walk(base):
        dirnames.sort()
        for name in sorted(filenames):
            rel = Path(dirpath, name).relative_to(base).as_posix()
            if rel.endswith("/.gitkeep") or rel == ".gitkeep":
                continue
            files.append(rel)
    return files


def pkgbuild_array(_text: str, name: str) -> list[str]:
    """Read an array from the PKGBUILD with bash (real parsing)."""
    env = dict(os.environ, startdir=str(PKG_DIR))
    proc = subprocess.run(
        ["bash", "-c", f'source PKGBUILD >/dev/null 2>&1; printf "%s\\0" "${{{name}[@]}}"'],
        cwd=PKG_DIR, env=env, capture_output=True, text=True,
    )
    return [item for item in proc.stdout.split("\0") if item]


def read_package_list(path: Path) -> set[str]:
    names: set[str] = set()
    if not path.is_file():
        return names
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        names.add(line.split()[0])
    return names


def read_catalog(path: Path) -> set[str]:
    names: set[str] = set()
    if not path.is_file():
        return names
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        field = line.split("\t", 1)[0].strip()
        if field:
            names.add(field)
    return names


def version_value() -> str:
    text = VERSION_FILE.read_text(encoding="utf-8")
    match = re.search(r'^ANGELOS_VERSION="([^"]+)"\s*$', text, re.M)
    return match.group(1) if match else ""


def check_pkgbuild_fields(pkgbuild: str) -> None:
    check("PKGBUILD: bash -n", subprocess.run(
        ["bash", "-n", str(PKGBUILD)], capture_output=True).returncode == 0,
        "bash -n reported a syntax error")
    check("install script: bash -n", subprocess.run(
        ["bash", "-n", str(INSTALL_SCRIPT)], capture_output=True).returncode == 0,
        "bash -n reported a syntax error")
    check("PKGBUILD: pkgname=angelos-suite",
          re.search(r"(?m)^pkgname=angelos-suite\s*$", pkgbuild) is not None)
    check("PKGBUILD: pkgrel=1", re.search(r"(?m)^pkgrel=1\s*$", pkgbuild) is not None)
    arch = pkgbuild_array(pkgbuild, "arch")
    check("PKGBUILD: arch=('any')", arch == ["any"], f"got {arch}")
    check("PKGBUILD: install=angelos-suite.install",
          re.search(r"(?m)^install=angelos-suite\.install\s*$", pkgbuild) is not None)
    check("PKGBUILD: install script exists", INSTALL_SCRIPT.is_file())

    install_text = INSTALL_SCRIPT.read_text(encoding="utf-8")
    check("install script: no automatic service enable",
          "systemctl" not in install_text,
          "install script must not call systemctl")
    check("install script: no keyring or user changes",
          "pacman-key" not in install_text and "useradd" not in install_text)

    # Evaluate pkgver with bash in the real PKGBUILD directory.
    env = dict(os.environ, startdir=str(PKG_DIR))
    proc = subprocess.run(
        ["bash", "-c", 'source PKGBUILD >/dev/null 2>&1; printf "%s" "$pkgver"'],
        cwd=PKG_DIR, env=env, capture_output=True, text=True,
    )
    expected = version_value()
    check("VERSION: ANGELOS_VERSION is readable", bool(expected), "VERSION has no ANGELOS_VERSION")
    check("PKGBUILD: pkgver equals VERSION", proc.stdout.strip() == expected and bool(expected),
          f"pkgver={proc.stdout.strip()!r}, VERSION={expected!r}")
    check("PKGBUILD: pkgver is read from ../../VERSION",
          "../../VERSION" in pkgbuild and "_angelos_version" in pkgbuild)


def check_inventory() -> None:
    rootfs_files = walk_files(ROOTFS)
    check("suite rootfs: files present", len(rootfs_files) > 100, f"only {len(rootfs_files)} files")

    wrong = [rel for rel in rootfs_files if not is_suite_path(rel)]
    check("suite rootfs: every file matches the suite inventory", not wrong,
          f"non-suite files in rootfs: {wrong[:10]}")

    leaked: list[str] = []
    generated: list[str] = []
    for rel in walk_files(PROFILE):
        if is_suite_path(rel):
            leaked.append(rel)
        elif any(rel.startswith(prefix) or rel == prefix.rstrip("/") for prefix in PROFILE_GENERATED):
            generated.append(rel)
    check("profile/airootfs: no suite file left loose", not leaked,
          f"still in profile/airootfs: {leaked[:10]}")
    if generated:
        print(f"note generated build artifacts present in profile/airootfs: {len(generated)}")

    duplicated = sorted(set(rootfs_files) & set(walk_files(PROFILE)))
    check("no path exists in both profile/airootfs and the package", not duplicated,
          f"duplicates: {duplicated[:10]}")

    # Every suite file must be in the package tree exactly once (no duplicate
    # entries in the filesystem walk).
    check("suite rootfs: no duplicate path", len(rootfs_files) == len(set(rootfs_files)))

    # The package must not carry files owned by other packages.
    forbidden = (
        "usr/share/angelos/VERSION",
        "usr/share/angelos/kernel/",
        "usr/share/angelos/keys/",
        "usr/share/angelos/repo/",
        "usr/share/angelos/splash/",
        "usr/local/bin/angelbootd",
        "boot/",
        "usr/lib/modules/",
    )
    clashes = [rel for rel in rootfs_files if rel.startswith(forbidden)]
    check("suite rootfs: no kernel, keyring or generated file", not clashes,
          f"clashes with other packages or build artifacts: {clashes[:10]}")

    # Required paths must be present.
    for rel in (
        "usr/local/bin/angel",
        "usr/local/bin/angelos-install",
        "usr/local/bin/mai",
        "Wings/Mai/mai",
        "usr/share/angelos/tools/angel-core",
        "usr/share/angelos/tools/angelos-install-core",
        "usr/share/angelos/install/packages",
        "usr/share/applications/angelvd.desktop",
        "etc/angelos/boot.conf",
        "etc/skel/.config/hypr/hyprland.lua",
        "etc/systemd/system/angelos-update-check.timer",
    ):
        check(f"suite rootfs: {rel} present", (ROOTFS / rel).is_file())


def check_backup(pkgbuild: str) -> None:
    backup = pkgbuild_array(pkgbuild, "backup")
    check("PKGBUILD: backup= is not empty", bool(backup))
    check("PKGBUILD: backup= has no duplicates", len(backup) == len(set(backup)),
          "duplicate backup entries")
    missing = [entry for entry in backup if not (ROOTFS / entry).is_file()]
    check("backup=: every entry exists in the package", not missing, f"missing: {missing[:10]}")
    outside = [entry for entry in backup if not entry.startswith("etc/")]
    check("backup=: every entry is under /etc", not outside, f"not under /etc: {outside[:10]}")

    expected = {
        rel for rel in walk_files(ROOTFS)
        if rel.startswith("etc/angelos/") or rel.startswith("etc/skel/.config/")
    }
    uncovered = sorted(expected - set(backup))
    check("backup=: covers /etc/angelos and skel configs", not uncovered,
          f"not in backup=: {uncovered[:10]}")


def check_depends(pkgbuild: str) -> None:
    depends = set(pkgbuild_array(pkgbuild, "depends"))
    optdepends = [entry.split(":", 1)[0].strip() for entry in pkgbuild_array(pkgbuild, "optdepends")]
    check("PKGBUILD: depends= is not empty", bool(depends))

    missing_required = sorted(REQUIRED_DEPENDS - depends)
    check("depends: required desktop dependencies declared", not missing_required,
          f"missing: {missing_required}")

    known = read_package_list(PACKAGE_LIST) | read_package_list(TARGET_LIST) | BASE_PACKAGES
    unknown = sorted(depends - known)
    check("depends: every name is in the package lists or base", not unknown,
          f"not in package lists: {unknown}")

    optional_known = (
        read_package_list(PACKAGE_LIST) | read_package_list(TARGET_LIST)
        | read_catalog(EXTRA_CATALOG) | EXTRA_OPT_ALLOWED | BASE_PACKAGES
    )
    unknown_opt = sorted(set(optdepends) - optional_known)
    check("optdepends: every name is in the package lists, catalog or allowed extras",
          not unknown_opt, f"not in package lists: {unknown_opt}")
    overlap = sorted(set(optdepends) & depends)
    check("optdepends: no overlap with depends", not overlap, f"in both: {overlap}")


def check_installer(pkgbuild: str) -> None:
    core = INSTALLER_CORE.read_text(encoding="utf-8")
    steps = INSTALLER_STEPS.read_text(encoding="utf-8")

    check("installer: SUITE_PACKAGE is defined", 'readonly SUITE_PACKAGE="angelos-suite"' in core)
    check("installer: pacstrap adds the suite package", 'packages+=("$SUITE_PACKAGE")' in steps)
    check("installer: offline repository is checked for the suite package",
          'pacman -Si --config "$PACMAN_LIVE" "$SUITE_PACKAGE"' in steps)
    check("installer: verifies the installed suite package",
          "was not installed into the target system" in steps)

    # The copied live paths must not be suite paths.
    match = re.search(r"(?ms)for path in \\\n(.*?); do", core)
    copied: list[str] = []
    if match:
        copied = [line.strip().rstrip("\\").strip()
                  for line in match.group(1).splitlines() if line.strip()]
    check("installer: live copy list is present", bool(copied), "copy list not found")
    suite_copied = [path for path in copied if is_suite_path(path.lstrip("/"))]
    check("installer: does not copy suite files", not suite_copied,
          f"suite paths still copied: {suite_copied}")
    for path in ("/usr/local/bin/angelbootd", "/usr/share/angelos/keys/angelos-repo.asc",
                 "/usr/share/angelos/splash"):
        check(f"installer: copies non-package artifact {path}", path in copied)
    check("installer: no loose /usr/share/angelos glob copy",
          "for angelos_item in /usr/share/angelos/*" not in core)

    # The installer itself is part of the package.
    check("package: installer wrapper is in the package",
          (ROOTFS / "usr/local/bin/angelos-install").is_file())
    check("package: installer core is in the package",
          (ROOTFS / "usr/share/angelos/tools/angelos-install-core").is_file())


def check_iso_wiring() -> None:
    live_list = read_package_list(PACKAGE_LIST)
    check("profile/packages.x86_64: lists angelos-suite", "angelos-suite" in live_list)

    profiledef = (ROOT / "profile" / "profiledef.sh").read_text(encoding="utf-8")
    permissions = re.findall(r'\["([^"]+)"\]="([^"]+)"', profiledef)
    stale = [path for path, _ in permissions if is_suite_path(path.lstrip("/"))]
    check("profiledef.sh: no suite file_permissions entries", not stale,
          f"still declared: {stale}")

    makefile = (ROOT / "Makefile").read_text(encoding="utf-8")
    check("Makefile: suite target exists", re.search(r"(?m)^suite:\s*$", makefile) is not None)
    check("Makefile: suite target runs makepkg", "makepkg" in makefile.split("suite:", 1)[-1].split("\n\n", 1)[0])
    check("Makefile: iso-repo depends on suite",
          re.search(r"(?m)^iso-repo:[^\n]*\bsuite\b", makefile) is not None)

    repo_script = (ROOT / "tools" / "make-iso-repo.sh").read_text(encoding="utf-8")
    check("make-iso-repo.sh: reads the package tree",
          "packages/angelos-suite/rootfs/usr/share/angelos/install/packages" in repo_script)
    check("make-iso-repo.sh: copies and resolves angelos-suite",
          "angelos-suite-*.pkg.tar.zst" in repo_script and 'SUITE_PACKAGE="angelos-suite"' in repo_script)
    check("make-iso-repo.sh: no old profile install paths",
          "profile/airootfs/usr/share/angelos/install" not in repo_script)

    build = (ROOT / "build.sh").read_text(encoding="utf-8")
    check("build.sh: requires angelos-suite in the offline repository",
          "angelos-suite-*.pkg.tar.zst" in build)

    # The ISO profile tree no longer holds suite directories.
    for path in ("usr/share/angelos", "usr/local/bin/angel", "etc/angelos",
                 "etc/systemd/system/angelos-update-check.timer"):
        check(f"profile/airootfs: {path} is gone", not (PROFILE / path).exists())


def check_makepkg() -> None:
    makepkg = shutil.which("makepkg")
    if not makepkg:
        print("skip makepkg --printsrcinfo: makepkg not installed in this environment")
        return
    with tempfile.TemporaryDirectory(prefix="angelos-suite-") as tmp:
        tree = Path(tmp)
        (tree / "packages" / "angelos-suite").mkdir(parents=True)
        shutil.copy2(VERSION_FILE, tree / "VERSION")
        for name in ("PKGBUILD", "angelos-suite.install"):
            shutil.copy2(PKG_DIR / name, tree / "packages" / "angelos-suite" / name)
        proc = subprocess.run(
            [makepkg, "--printsrcinfo"],
            cwd=tree / "packages" / "angelos-suite", capture_output=True, text=True,
        )
        check("makepkg --printsrcinfo succeeds", proc.returncode == 0,
              (proc.stdout + proc.stderr).strip().splitlines()[-1] if (proc.stdout + proc.stderr).strip() else "no output")
        check("makepkg --printsrcinfo prints pkgbase = angelos-suite",
              "pkgbase = angelos-suite" in proc.stdout, proc.stdout[:200])
        check("makepkg --printsrcinfo prints the VERSION as pkgver",
              f"pkgver = {version_value()}" in proc.stdout, proc.stdout[:300])


def main() -> int:
    pkgbuild = PKGBUILD.read_text(encoding="utf-8")
    check_pkgbuild_fields(pkgbuild)
    check_inventory()
    check_backup(pkgbuild)
    check_depends(pkgbuild)
    check_installer(pkgbuild)
    check_iso_wiring()
    check_makepkg()

    print(f"\n{passed} passed, {failed} failed")
    if passed == 0:
        print("NO TESTS RAN", file=sys.stderr)
        return 1
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
