"""AngelOS! Bar - gaming section backend for the control center.

Reads `angel game status --json`, runs `angel game setup` and
`angel game launch` in background threads. No GTK imports happen here; every
external call (runner, which, angel path) can be injected for tests.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from dataclasses import dataclass, field

BASE_ENV = {**os.environ, "LC_ALL": "C", "LANG": "C"}
STATUS_TIMEOUT = 25.0
SETUP_TIMEOUT = 1800.0
LAUNCH_TIMEOUT = 60.0


@dataclass
class GamingStatus:
    state: str = "unknown"            # unknown | ok | error
    error: str = ""
    driver: str = ""
    vulkan_ok: bool = False
    vulkan: str = ""
    steam: bool = False
    proton: list[str] = field(default_factory=list)
    gamemode: bool = False
    mangohud: bool = False
    multilib: bool = False
    missing_packages: list[str] = field(default_factory=list)


def extract_error(output: str, rc: int, fallback: str = "") -> str:
    """Pick one clear English error line from command output."""
    for raw in output.splitlines():
        line = raw.strip()
        if line.lower().startswith("error:"):
            message = line.split(":", 1)[1].strip()
            if message:
                return message
    lines = [line.strip() for line in output.splitlines() if line.strip()]
    if lines:
        return lines[-1][:300]
    return fallback or f"Command failed with exit code {rc}."


def status_from_json(data: object) -> GamingStatus:
    if not isinstance(data, dict):
        return GamingStatus(state="error", error="Invalid status output from angel game.")
    if "steam" not in data and "vulkan" not in data:
        return GamingStatus(state="error", error="Invalid status output from angel game.")
    proton = data.get("proton")
    missing = data.get("missing_packages")
    return GamingStatus(
        state="ok",
        driver=str(data.get("driver") or "unknown"),
        vulkan_ok=bool(data.get("vulkan_ok")),
        vulkan=str(data.get("vulkan") or "unknown"),
        steam=bool(data.get("steam")),
        proton=[str(item) for item in proton] if isinstance(proton, list) else [],
        gamemode=bool(data.get("gamemode")),
        mangohud=bool(data.get("mangohud")),
        multilib=bool(data.get("multilib")),
        missing_packages=[str(item) for item in missing] if isinstance(missing, list) else [],
    )


def headline(status: GamingStatus) -> str:
    if status.state == "unknown":
        return "Checking gaming status ..."
    if status.state == "error":
        return "Gaming status failed."
    if not status.steam and not status.vulkan_ok:
        return "Gaming tools are not installed."
    if status.steam and status.vulkan_ok and status.multilib:
        return "Steam and Vulkan are ready."
    if status.steam and not status.vulkan_ok:
        return "Steam is installed, but Vulkan is not ready."
    if not status.steam:
        return "Steam is not installed."
    return "Multilib is not enabled in pacman.conf."


def detail_lines(status: GamingStatus) -> str:
    if status.state == "error":
        return status.error or "Gaming status failed."
    if status.state != "ok":
        return ""
    proton = ", ".join(status.proton[:2]) if status.proton else "none found"
    lines = [
        f"GPU driver: {status.driver}",
        f"Vulkan: {'ok' if status.vulkan_ok else 'not ready'} - {status.vulkan}",
        f"Proton: {proton}",
        f"gamemode: {'yes' if status.gamemode else 'no'} \u00b7 "
        f"mangohud: {'yes' if status.mangohud else 'no'}",
        f"Multilib: {'enabled' if status.multilib else 'disabled'}",
    ]
    if status.missing_packages:
        lines.append(f"{len(status.missing_packages)} gaming package(s) missing; press Setup.")
    return "\n".join(lines)


def default_runner(args: list[str], timeout: float,
                   env: dict[str, str]) -> tuple[int, str, str]:
    try:
        proc = subprocess.run(args, capture_output=True, text=True, timeout=timeout,
                              env=env, stdin=subprocess.DEVNULL)
        return proc.returncode, proc.stdout or "", proc.stderr or ""
    except FileNotFoundError:
        return 127, "", f"{args[0]}: not installed"
    except subprocess.TimeoutExpired:
        return 124, "", "The command timed out."
    except OSError as exc:
        return 126, "", str(exc)


class GamingMonitor:
    """Talks to `angel game` for the control center Gaming section."""

    def __init__(self, *, env: dict[str, str] | None = None, runner=None, have=None,
                 angel_bin: str | None = None):
        self._env = dict(os.environ if env is None else env)
        self._runner = runner or default_runner
        self._have = have or shutil.which
        self._angel = (angel_bin or self._env.get("ANGELOS_ANGEL_BIN")
                       or self._have("angel") or "/usr/local/bin/angel")

    def _merged_env(self) -> dict[str, str]:
        env = dict(BASE_ENV)
        env.update(self._env)
        return env

    # --- status -----------------------------------------------------------

    def refresh(self) -> GamingStatus:
        args = [self._angel, "game", "status", "--json"]
        try:
            rc, out, err = self._runner(args, STATUS_TIMEOUT, self._merged_env())
        except Exception as exc:  # noqa: BLE001 - worker must never crash the bar
            return GamingStatus(state="error", error=f"Gaming status failed: {exc}")
        if rc != 0:
            message = extract_error(f"{err}\n{out}", rc, "Gaming status failed.")
            return GamingStatus(state="error", error=message)
        try:
            data = json.loads(out)
        except ValueError:
            return GamingStatus(state="error", error="Invalid status output from angel game.")
        return status_from_json(data)

    # --- setup ------------------------------------------------------------

    def setup_command(self) -> tuple[list[str] | None, str]:
        """Build the setup command. The user confirms in the panel first."""
        base = [self._angel, "game", "setup", "--yes"]
        if os.geteuid() == 0:
            return base, ""
        pkexec = self._have("pkexec")
        if not pkexec:
            return None, ("Cannot install gaming packages: pkexec is missing "
                          "(install polkit to allow setup from the control center).")
        return [pkexec, *base], ""

    def start_setup(self) -> tuple[bool, str]:
        command, error = self.setup_command()
        if command is None:
            return False, error
        try:
            rc, out, err = self._runner(command, SETUP_TIMEOUT, self._merged_env())
        except Exception as exc:  # noqa: BLE001
            return False, f"Gaming setup failed: {exc}"
        if rc == 0:
            return True, "Gaming packages installed. Start Steam once to sign in."
        message = extract_error(f"{err}\n{out}", rc, "Gaming setup failed.")
        return False, f"Gaming setup failed: {message}"

    # --- launch -----------------------------------------------------------

    def launch_command(self, appid: str, gamemode: bool = True,
                       mangohud: bool = True) -> list[str]:
        command = [self._angel, "game", "launch", appid]
        if not gamemode:
            command.append("--no-gamemode")
        if not mangohud:
            command.append("--no-mangohud")
        return command

    def start_launch(self, appid: str, gamemode: bool = True,
                     mangohud: bool = True) -> tuple[bool, str]:
        appid = appid.strip()
        if not appid.isdigit():
            return False, "Enter a numeric Steam App ID (for example 570)."
        args = self.launch_command(appid, gamemode, mangohud)
        try:
            rc, out, err = self._runner(args, LAUNCH_TIMEOUT, self._merged_env())
        except Exception as exc:  # noqa: BLE001
            return False, f"Launch failed: {exc}"
        if rc == 0:
            extras = []
            if gamemode:
                extras.append("gamemode")
            if mangohud:
                extras.append("mangohud")
            suffix = f" with {' and '.join(extras)}" if extras else ""
            return True, f"Started App {appid}{suffix}."
        message = extract_error(f"{err}\n{out}", rc, "Launch failed.")
        return False, (f"Launch failed: {message} "
                       f"See ProtonDB for App {appid}: https://www.protondb.com/app/{appid}")
