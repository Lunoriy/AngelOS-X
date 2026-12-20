"""AngelOS! Bar - CUPS backend for the control center printing section.

No GTK imports live here. Every external command goes through an injectable
runner, so the parsers and actions can be tested offline with fake lpstat /
lpadmin / cancel / systemctl answers. Errors are returned as short English
messages, never as exceptions or tracebacks.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from dataclasses import dataclass

BASE_ENV = {**os.environ, "LC_ALL": "C", "LANG": "C"}

URI_SCHEMES = ("ipp", "ipps", "ipp14", "http", "https", "socket", "usb", "lpd", "smb")
PRINTER_RE = re.compile(r"^printer\s+(\S+)\s*(.*)$")
DEFAULT_RE = re.compile(r"^system default destination:\s*(\S+)")
JOB_ID_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]*$")
NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")
HOST_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*(:\d{1,5})?$")


def default_runner(args: list[str], timeout: float = 8.0,
                   input_text: str | None = None) -> tuple[int, str, str]:
    """Run a command and return (returncode, stdout, stderr)."""
    try:
        proc = subprocess.run(
            args, capture_output=True, text=True, timeout=timeout,
            env={**os.environ, "LC_ALL": "C", "LANG": "C"}, input=input_text,
        )
        return proc.returncode, proc.stdout or "", proc.stderr or ""
    except FileNotFoundError:
        return 127, "", f"{args[0]} is not installed"
    except subprocess.TimeoutExpired:
        return 124, "", f"{args[0]} timed out"
    except OSError as exc:
        return 126, "", str(exc)


@dataclass(frozen=True)
class Printer:
    name: str
    state: str = "idle"
    enabled: bool = True
    is_default: bool = False


@dataclass(frozen=True)
class PrintJob:
    id: str
    printer: str = ""
    owner: str = ""
    raw: str = ""


@dataclass(frozen=True)
class PrintState:
    available: bool = False
    service_active: bool | None = None
    printers: tuple[Printer, ...] = ()
    default: str = ""
    jobs: tuple[PrintJob, ...] = ()
    error: str = ""


def _clean_line(text: str) -> str:
    for line in reversed((text or "").splitlines()):
        line = line.strip()
        if not line:
            continue
        for prefix in ("lpstat: ", "lpadmin: ", "cancel: ", "Error: "):
            if line.startswith(prefix):
                line = line[len(prefix):].strip()
        return line
    return ""


def error_text(out: str, err: str, fallback: str) -> str:
    """Return one short English error line from command output."""
    line = _clean_line(err) or _clean_line(out)
    return line or fallback


def parse_lpstat_printers(text: str) -> tuple[list[Printer], str]:
    """Parse `lpstat -p -d` output into (printers, default printer name)."""
    entries: list[tuple[str, str, bool]] = []
    default = ""
    for raw in (text or "").splitlines():
        line = raw.strip()
        if not line:
            continue
        match = DEFAULT_RE.match(line)
        if match:
            default = match.group(1)
            continue
        match = PRINTER_RE.match(line)
        if not match:
            continue
        name, rest = match.group(1), match.group(2)
        low = rest.lower()
        enabled = "disabled" not in low
        if not enabled:
            state = "disabled"
        elif "now printing" in low:
            state = "printing"
        elif "is idle" in low:
            state = "idle"
        else:
            state = "idle"
        entries.append((name, state, enabled))
    printers = [
        Printer(name=name, state=state, enabled=enabled, is_default=(name == default))
        for name, state, enabled in entries
    ]
    return printers, default


def parse_lpstat_jobs(text: str) -> list[PrintJob]:
    """Parse `lpstat -o` queue lines such as `HP_LaserJet-14 angel 1024 ...`."""
    jobs: list[PrintJob] = []
    for raw in (text or "").splitlines():
        line = raw.strip()
        if not line:
            continue
        parts = line.split()
        token = parts[0]
        if "-" not in token:
            continue
        printer, _, job_id = token.rpartition("-")
        if not job_id.isdigit():
            continue
        owner = parts[1] if len(parts) > 1 else ""
        jobs.append(PrintJob(id=token, printer=printer, owner=owner, raw=line))
    return jobs


def validate_printer_uri(value: str) -> tuple[bool, str]:
    """Validate a simple printer address. Returns (ok, normalized or error)."""
    address = (value or "").strip()
    if not address:
        return False, "Enter a printer address such as ipp://printer.local:631/ipp/print."
    if any(ch.isspace() for ch in address):
        return False, "The printer address must not contain spaces."
    match = re.match(r"^([A-Za-z][A-Za-z0-9+.-]*)://(.*)$", address)
    if not match:
        return False, "The printer address must start with ipp:// or ipps://."
    scheme, rest = match.group(1).lower(), match.group(2)
    if scheme not in URI_SCHEMES:
        return False, f"Unsupported printer address scheme: {scheme}://. Use ipp:// or ipps://."
    host = rest.split("/", 1)[0].split("?", 1)[0]
    if "@" in host:
        host = host.rsplit("@", 1)[1]
    if not host or not HOST_RE.match(host):
        return False, "The printer address has no valid host name."
    if ":" in host and int(host.rsplit(":", 1)[1]) > 65535:
        return False, "The printer address has an invalid port."
    normalized = f"{scheme}://{rest}"
    return True, normalized


def suggest_printer_name(uri: str, existing: tuple[str, ...] = ()) -> str:
    """Build a CUPS-safe printer name from an address, unique in `existing`."""
    rest = uri.split("://", 1)[1] if "://" in uri else uri
    host = rest.split("/", 1)[0].split("@")[-1].split(":", 1)[0]
    base = re.sub(r"[^A-Za-z0-9_.-]+", "-", host).strip("-._") or "ipp"
    base = ("printer-" + base)[:40].rstrip("-._") or "printer-ipp"
    if not NAME_RE.match(base):
        base = "printer-ipp"
    taken = {name.lower() for name in existing}
    if base.lower() not in taken:
        return base
    index = 2
    while True:
        suffix = f"-{index}"
        candidate = base[: 63 - len(suffix)] + suffix
        if candidate.lower() not in taken:
            return candidate
        index += 1


def state_message(state: PrintState) -> tuple[str, str]:
    """Return (English text, message level) for the printing status line."""
    if state.error:
        return state.error, "error"
    if not state.available:
        return "lpstat is missing. Install cups to manage printers.", "error"
    if state.service_active is False:
        return "CUPS is not running (cups.service / cups.socket).", "error"
    count = len(state.printers)
    if count == 0:
        return "No printers configured.", "warn"
    if not state.default:
        return f"{count} printer(s) configured. No default printer is set.", "warn"
    return f"{count} printer(s) configured. Default: {state.default}.", "ok"


class PrintBackend:
    """Reads CUPS state and runs the few lpadmin/cancel actions the bar needs."""

    def __init__(self, runner=default_runner, have=None):
        self._run = runner
        self._have = have or shutil.which

    def _call(self, args: list[str], timeout: float = 8.0) -> tuple[int, str, str]:
        if not self._have(args[0]):
            return 127, "", f"{args[0]} is not installed"
        try:
            return self._run(args, timeout=timeout)
        except Exception as exc:  # never leak a traceback into the UI
            return 126, "", str(exc) or exc.__class__.__name__

    def service_state(self) -> bool | None:
        """True when cups.service or cups.socket is active, False when stopped."""
        if not self._have("systemctl"):
            return None
        rc, out, _ = self._call(["systemctl", "is-active", "cups.service"], timeout=4)
        if rc == 0 and out.strip() == "active":
            return True
        rc, out, _ = self._call(["systemctl", "is-active", "cups.socket"], timeout=4)
        if rc == 0 and out.strip() == "active":
            return True
        return False

    def read_state(self) -> PrintState:
        """Read printers, default destination and queued jobs. Never raises."""
        try:
            service = self.service_state()
            if not self._have("lpstat"):
                return PrintState(
                    available=False, service_active=service,
                    error="lpstat is missing. Install cups to manage printers.",
                )
            rc, out, err = self._call(["lpstat", "-p", "-d"])
            if rc != 0:
                detail = error_text(out, err, "")
                low = (out + "\n" + err).lower()
                if "scheduler is not running" in low or "unable to connect" in low:
                    return PrintState(
                        available=True, service_active=False,
                        error="CUPS is not running (cups.service / cups.socket).",
                    )
                message = "Could not read printers"
                if detail:
                    message += f": {detail}."
                else:
                    message += ". Is CUPS running?"
                return PrintState(available=True, service_active=service, error=message)
            printers, default = parse_lpstat_printers(out)
            if service is None and printers:
                service = True
            rc_jobs, out_jobs, _ = self._call(["lpstat", "-o"])
            jobs = parse_lpstat_jobs(out_jobs) if rc_jobs == 0 else []
            return PrintState(
                available=True, service_active=service,
                printers=tuple(printers), default=default, jobs=tuple(jobs),
            )
        except Exception as exc:  # defensive: the UI must show text, not a crash
            return PrintState(available=False, error=str(exc) or "Could not read the printing state.")

    def set_default(self, name: str) -> tuple[bool, str]:
        name = (name or "").strip()
        if not NAME_RE.match(name):
            return False, "Invalid printer name."
        rc, out, err = self._call(["lpadmin", "-d", name])
        if rc == 0:
            return True, f"Default printer set to {name}."
        return False, error_text(out, err, f"Could not set the default printer to {name}.")

    def cancel_job(self, job_id: str) -> tuple[bool, str]:
        job_id = (job_id or "").strip()
        if not JOB_ID_RE.match(job_id):
            return False, "Invalid print job id."
        rc, out, err = self._call(["cancel", job_id])
        if rc == 0:
            return True, f"Print job {job_id} cancelled."
        return False, error_text(out, err, f"Could not cancel print job {job_id}.")

    def add_printer(self, uri: str, name: str = "", existing: tuple[str, ...] = ()) -> tuple[bool, str]:
        ok, result = validate_printer_uri(uri)
        if not ok:
            return False, result
        address = result
        printer_name = (name or "").strip() or suggest_printer_name(address, existing)
        if not NAME_RE.match(printer_name):
            return False, "Invalid printer name."
        if printer_name.lower() in {item.lower() for item in existing}:
            printer_name = suggest_printer_name(address, existing)
        args = ["lpadmin", "-p", printer_name, "-E", "-v", address, "-m", "everywhere"]
        rc, out, err = self._call(args, timeout=20.0)
        if rc != 0 and "unknown model" in (out + "\n" + err).lower():
            # Older devices do not answer IPP Everywhere; install the raw queue.
            rc, out, err = self._call(
                ["lpadmin", "-p", printer_name, "-E", "-v", address], timeout=20.0)
        if rc == 0:
            return True, f"Printer {printer_name} added."
        return False, error_text(out, err, f"Could not add the printer at {address}.")
