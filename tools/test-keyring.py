#!/usr/bin/env python3
"""Check the keyring package wiring: PKGBUILD, Makefile, CI, installer, docs."""

from __future__ import annotations

import hashlib
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
KEY_SOURCE = ROOT / "keys" / "angelos-repo.asc"
KEY_NAME = "angelos-repo.gpg"
KEYRING_PATH = f"/usr/share/pacman/keyrings/{KEY_NAME}"
OLD_KEYRING_PATH = "/usr/share/pacman/keyrings/angelos-repo.asc"
FORBIDDEN_SOURCES = (".asc", ".sig", ".sig2", ".sign")

errors: list[str] = []


def check(cond: bool, msg: str) -> None:
    if not cond:
        errors.append(msg)


def text(path: str) -> str:
    return (ROOT / path).read_text(encoding="utf-8")


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check_pkgbuild() -> None:
    src = text("keyring/PKGBUILD")
    sources = re.findall(r"\bsource=\(([^)]*)\)", src, re.S)
    check(bool(sources), "keyring/PKGBUILD has no source=() entry")
    for block in sources:
        for item in re.findall(r"['\"]([^'\"]+)['\"]", block):
            check(
                not item.lower().endswith(FORBIDDEN_SOURCES),
                f"keyring/PKGBUILD source uses a signature suffix: {item}",
            )
            check(item != "angelos-repo.asc", "keyring/PKGBUILD still uses angelos-repo.asc")
    check(KEY_NAME in src, f"keyring/PKGBUILD does not mention {KEY_NAME}")
    sums = re.findall(r"sha256sums=\(([^)]*)\)", src, re.S)
    check(bool(sums), "keyring/PKGBUILD has no sha256sums=()")
    if sums:
        values = re.findall(r"['\"]([^'\"]+)['\"]", sums[0])
        check(bool(values) and all(v != "SKIP" for v in values),
              "keyring/PKGBUILD sha256sums must not be SKIP")
        if KEY_SOURCE.is_file() and values:
            actual = sha256(KEY_SOURCE)
            check(values[0] == actual,
                  f"keyring/PKGBUILD sha256sums[0] {values[0]} != {actual}")
    check(KEYRING_PATH in src, f"keyring/PKGBUILD does not install {KEYRING_PATH}")
    check(OLD_KEYRING_PATH not in src, "keyring/PKGBUILD still installs the .asc path")


def check_makefile() -> None:
    mk = text("Makefile")
    check("cp keys/angelos-repo.asc keyring/angelos-repo.gpg" in mk,
          "Makefile keyring target does not copy to keyring/angelos-repo.gpg")
    check("rm -f keyring/angelos-repo.asc" in mk,
          "Makefile keyring target does not remove the old .asc copy")


def check_ci() -> None:
    ci = text("tools/ci-iso-build.sh")
    check("preflight()" in ci and "MODE == preflight" in ci,
          "ci-iso-build.sh has no preflight mode")
    check("makepkg" in ci and "pacman -Qip" in ci and "bsdtar -tf" in ci,
          "preflight does not check the built package with makepkg/pacman/bsdtar")
    check(KEYRING_PATH in ci or KEYRING_PATH.lstrip("/") in ci,
          "ci-iso-build.sh does not verify the expected keyring path")
    check("cp \"$WORK_ROOT/keys/angelos-repo.asc\" \"$WORK_ROOT/keyring/angelos-repo.gpg\"" in ci,
          "ci-iso-build.sh does not copy the key to the new name")
    check("rm -f \"$WORK_ROOT/keyring/angelos-repo.asc\"" in ci,
          "ci-iso-build.sh does not remove the old key copy")
    check("\"$WORK_ROOT/keyring/angelos-repo.asc\"" not in
          ci.replace("rm -f \"$WORK_ROOT/keyring/angelos-repo.asc\"", ""),
          "ci-iso-build.sh still uses the old keyring file path")


def check_workflow() -> None:
    wf = text(".github/workflows/iso-build.yml")
    pre = wf.find("Keyring preflight")
    build = wf.find("- name: Build ISO")
    check(pre != -1, "workflow has no Keyring preflight step")
    check(build != -1, "workflow has no Build ISO step")
    if pre != -1 and build != -1:
        check(pre < build, "workflow Keyring preflight step is not before Build ISO")
    check("bash tools/ci-iso-build.sh preflight" in wf,
          "workflow preflight step does not run the preflight mode")


def check_install_and_docs() -> None:
    install = text("keyring/angelos-keyring.install")
    check(KEYRING_PATH in install, "keyring install script does not use the .gpg path")
    check(OLD_KEYRING_PATH not in install,
          "keyring install script still uses the .asc path")

    installer = text("profile/airootfs/usr/local/bin/angelos-install")
    check(KEYRING_PATH in installer, "installer does not target the .gpg keyring path")
    check(OLD_KEYRING_PATH not in installer,
          "installer still targets the .asc keyring path")

    for doc in ("keyring/README.md", "keys/README.md", "docs/update-channels.md"):
        content = text(doc)
        check(KEYRING_PATH in content, f"{doc} does not mention {KEYRING_PATH}")
        check(OLD_KEYRING_PATH not in content,
              f"{doc} still mentions the old .asc keyring path")


def check_repo_wide() -> None:
    self_path = Path(__file__).resolve()
    for path in ROOT.rglob("*"):
        if not path.is_file() or path.resolve() == self_path:
            continue
        if any(part in {".git", "kernel", "build", "out"} for part in path.parts):
            continue
        try:
            content = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        rel = path.relative_to(ROOT)
        check(OLD_KEYRING_PATH not in content,
              f"{rel} still references {OLD_KEYRING_PATH}")
        if path.name == "PKGBUILD":
            for block in re.findall(r"\bsource=\(([^)]*)\)", content, re.S):
                for item in re.findall(r"['\"]([^'\"]+)['\"]", block):
                    check(not item.lower().endswith(FORBIDDEN_SOURCES),
                          f"{rel} source uses a signature suffix: {item}")
    check(not (ROOT / "keyring" / "angelos-repo.asc").exists(),
          "keyring/angelos-repo.asc still exists")


def main() -> int:
    check(KEY_SOURCE.is_file(), "keys/angelos-repo.asc is missing")
    for fn in (check_pkgbuild, check_makefile, check_ci, check_workflow,
               check_install_and_docs, check_repo_wide):
        try:
            fn()
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{fn.__name__}: {exc}")
    if errors:
        for err in errors:
            print(f"FAIL: {err}", file=sys.stderr)
        return 1
    print("keyring tests: ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
