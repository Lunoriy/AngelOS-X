"""System access for the AngelOS! terminal apps.

All external tools run with LC_ALL=C so their output stays parseable
regardless of the system language. Write NetworkManager/BlueZ commands run
normally first and are repeated over sudo only on a permission error. The sudo
password is passed only over stdin and is never shown or logged.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

ANGEL_ETC = Path("/etc/angelos")
ANGEL_SHARE = Path("/usr/share/angelos")
USER_CONF = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "angelos" / "settings.conf"

_ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
_AUTH_HINTS = (
    "not authorized",
    "not permitted",
    "access denied",
    "permission denied",
    "interactive authentication required",
    "insufficient privileges",
    "operation not permitted",
    "authentication is required",
    "password is required",
    "terminal is required",
    "polkit",
)

BASE_ENV = {**os.environ, "LC_ALL": "C", "LANG": "C"}


def have(program: str) -> bool:
    return shutil.which(program) is not None


def run(args: list[str], timeout: float = 15, input_text: str | None = None) -> tuple[int, str, str]:
    """Run a command and return (returncode, stdout, stderr)."""
    try:
        proc = subprocess.run(
            args,
            input=input_text,
            capture_output=True,
            text=True,
            timeout=timeout,
            env=BASE_ENV,
        )
        return proc.returncode, proc.stdout or "", proc.stderr or ""
    except FileNotFoundError:
        return 127, "", f"{args[0]}: not installed"
    except subprocess.TimeoutExpired as exc:
        out = exc.stdout or ""
        err = exc.stderr or ""
        if isinstance(out, bytes):
            out = out.decode("utf-8", "replace")
        if isinstance(err, bytes):
            err = err.decode("utf-8", "replace")
        return 124, out, (err + "\nTimed out").strip()
    except OSError as exc:
        return 126, "", str(exc)


def strip_ansi(text: str) -> str:
    return _ANSI.sub("", text)


def is_auth_error(text: str) -> bool:
    low = text.lower()
    return any(hint in low for hint in _AUTH_HINTS)


def angel_command() -> str:
    return shutil.which("angel") or "/usr/local/bin/angel"


def split_colon(line: str) -> list[str]:
    """Split nmcli -t output; \\: and \\\\ are escaped."""
    parts: list[str] = []
    current: list[str] = []
    escaped = False
    for char in line:
        if escaped:
            current.append(char)
            escaped = False
        elif char == "\\":
            escaped = True
        elif char == ":":
            parts.append("".join(current))
            current = []
        else:
            current.append(char)
    parts.append("".join(current))
    return parts


def read_settings() -> dict[str, str]:
    values: dict[str, str] = {}
    for path in (ANGEL_ETC / "terminal.conf", ANGEL_ETC / "boot.conf", USER_CONF):
        try:
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        for line in lines:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            values[key.strip()] = value.strip().strip('"')
    return values


def setting(key: str, default: str = "") -> str:
    return read_settings().get(key, default)


def write_setting(key: str, value: str) -> None:
    USER_CONF.parent.mkdir(parents=True, exist_ok=True)
    try:
        lines = USER_CONF.read_text(encoding="utf-8").splitlines()
    except OSError:
        lines = ["# AngelOS! - user settings"]
    out: list[str] = []
    replaced = False
    for line in lines:
        if line.startswith(key + "="):
            out.append(f"{key}={value}")
            replaced = True
        else:
            out.append(line)
    if not replaced:
        out.append(f"{key}={value}")
    with tempfile.NamedTemporaryFile("w", dir=str(USER_CONF.parent), delete=False, encoding="utf-8") as handle:
        handle.write("\n".join(out).rstrip() + "\n")
        temp = handle.name
    os.replace(temp, USER_CONF)


def backup(path: Path) -> Path | None:
    if not path.exists():
        return None
    from datetime import datetime

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    target = path.with_name(path.name + f".bak-{stamp}")
    try:
        if path.is_dir():
            shutil.copytree(path, target)
        else:
            shutil.copy2(path, target)
        return target
    except OSError:
        return None


def install_preset_configs() -> list[str]:
    """Copy fastfetch and btop from /usr/share/angelos/preset to ~/.config."""
    messages: list[str] = []
    config_home = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    source = ANGEL_SHARE / "preset"
    targets = [
        (source / "fastfetch", config_home / "fastfetch"),
        (source / "btop" / "angelos.theme", config_home / "btop" / "themes" / "angelos.theme"),
    ]
    for src, dst in targets:
        if not src.exists():
            messages.append(f"missing: {src}")
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        backup(dst)
        try:
            if src.is_dir():
                if dst.exists():
                    shutil.rmtree(dst)
                shutil.copytree(src, dst)
            else:
                shutil.copy2(src, dst)
            messages.append(f"installed: {dst}")
        except OSError as exc:
            messages.append(f"Error {dst}: {exc}")
    if read_settings().get("PRESET_ICONS", "1") == "0":
        plain = source / "fastfetch" / "config-plain.jsonc"
        active = config_home / "fastfetch" / "config.jsonc"
        if plain.exists() and active.parent.is_dir():
            shutil.copy2(plain, active)
            messages.append(f"fastfetch without icons: {active}")
    btop_conf = config_home / "btop" / "btop.conf"
    btop_conf.parent.mkdir(parents=True, exist_ok=True)
    if not btop_conf.exists():
        btop_conf.write_text(
            'color_theme = "angelos"\ntheme_background = False\ntruecolor = True\n',
            encoding="utf-8",
        )
        messages.append(f"created: {btop_conf}")
    else:
        text = btop_conf.read_text(encoding="utf-8", errors="replace")
        original = text
        if re.search(r"^color_theme\s*=", text, re.M):
            text = re.sub(r"^color_theme\s*=.*$", 'color_theme = "angelos"', text, flags=re.M)
        else:
            text += '\ncolor_theme = "angelos"'
        if re.search(r"^theme_background\s*=", text, re.M):
            text = re.sub(r"^theme_background\s*=.*$", "theme_background = False", text, flags=re.M)
        else:
            text += "\ntheme_background = False"
        if text != original:
            btop_conf.write_text(text, encoding="utf-8")
            messages.append(f"btop theme active: {btop_conf}")
    return messages


class Privileged:
    """Run commands and escalate to sudo only when needed."""

    def __init__(self, screen):
        self.screen = screen
        self._password: str | None = None

    def _sudo(self, args: list[str], timeout: float, allow_prompt: bool, input_text: str | None) -> tuple[int, str, str]:
        cmd = [shutil.which(args[0]) or args[0], *args[1:]]
        rc, out, err = run(["sudo", "-n", "--", *cmd], timeout=timeout, input_text=input_text)
        if rc == 0 or not is_auth_error(out + err):
            return rc, out, err

        if self._password is not None:
            rc, out, err = run(["sudo", "-S", "--", *cmd], timeout=timeout,
                               input_text=self._password + "\n" + (input_text or ""))
            if rc == 0:
                return rc, out, err
            self._password = None

        if not allow_prompt:
            return rc, out, err

        for attempt in range(3):
            title = "sudo password" if attempt == 0 else "sudo password (wrong, try again)"
            password = self.screen.prompt(
                title,
                secret=True,
                hint=f"{args[0]} requires administrator rights",
            )
            if password is None:
                return 1, "", "Cancelled"
            rc, out, err = run(["sudo", "-S", "--", *cmd], timeout=timeout,
                               input_text=password + "\n" + (input_text or ""))
            if rc == 0:
                self._password = password
                return rc, out, err
            if not is_auth_error(out + err) and "incorrect password" not in (out + err).lower():
                return rc, out, err
        return rc, out, err

    def run(self, args: list[str], timeout: float = 25, allow_prompt: bool = True,
            input_text: str | None = None) -> tuple[int, str, str]:
        rc, out, err = run(args, timeout=timeout, input_text=input_text)
        if rc == 0:
            return rc, out, err
        if is_auth_error(out + err):
            return self._sudo(args, timeout, allow_prompt, input_text)
        return rc, out, err

    def root(self, args: list[str], timeout: float = 60, allow_prompt: bool = True,
             input_text: str | None = None) -> tuple[int, str, str]:
        if os.geteuid() == 0:
            return run(args, timeout=timeout, input_text=input_text)
        return self._sudo(args, timeout, allow_prompt, input_text)


def read_release() -> dict[str, str]:
    values: dict[str, str] = {}
    for path in (Path("/etc/angelos/release"), Path("/etc/os-release")):
        try:
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        for line in lines:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            values[key.strip()] = value.strip().strip('"')
    return values


def service_active(name: str) -> bool:
    rc, out, _ = run(["systemctl", "is-active", name], timeout=4)
    return rc == 0 and out.strip() == "active"


def service_enabled(name: str) -> bool:
    rc, out, _ = run(["systemctl", "is-enabled", name], timeout=4)
    return rc == 0 and out.strip() in ("enabled", "enabled-runtime", "static")


def last_error_line(out: str, err: str, fallback: str) -> str:
    text = "\n".join(part for part in (err, out) if part and part.strip())
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return lines[-1] if lines else fallback
