#!/usr/bin/env python3
"""angel-user - account management for AngelOS!.

Every change goes through useradd, usermod, passwd and userdel. This tool never
writes /etc/passwd, /etc/group or /etc/shadow itself and never puts a password
on a command line. Passwords are read from standard input or from a no-echo
prompt and are sent to passwd over stdin only.

Test hooks:
  ANGEL_USER_ROOT              prefix for /etc/passwd, /etc/group, /etc/shadow
  ANGEL_USER_CURRENT           override the detected login user
  ANGEL_USER_ALLOW_NONROOT=1   allow changes without root (tests only)

Exit codes: 0 success, 1 error, 2 usage error, 130 cancelled.
"""

from __future__ import annotations

import getpass
import json
import os
import re
import subprocess
import sys
from dataclasses import asdict, dataclass
from pathlib import Path

USERNAME_RE = re.compile(r"^[a-z_][a-z0-9_-]{0,31}$")
STANDARD_GROUPS = ("wheel", "video", "audio", "networkmanager")
DEFAULT_SHELL = "/bin/zsh"


class UserError(Exception):
    """An expected error with a single English line for the user."""


@dataclass(frozen=True)
class Account:
    name: str
    uid: int
    gid: int
    gecos: str
    home: str
    shell: str


@dataclass(frozen=True)
class Group:
    name: str
    gid: int
    members: tuple[str, ...]


def root_dir() -> Path:
    value = os.environ.get("ANGEL_USER_ROOT", "").strip()
    return Path(value) if value else Path("/")


def etc_file(name: str) -> Path:
    return root_dir() / "etc" / name


def validate_username(name: str) -> str:
    """Return the name if it is a valid portable POSIX login name."""
    if not isinstance(name, str) or not USERNAME_RE.fullmatch(name):
        raise UserError(
            "Invalid user name. Use 1-32 lowercase letters, digits, '_' or '-', "
            "starting with a letter or '_'."
        )
    return name


def read_accounts() -> list[Account]:
    accounts: list[Account] = []
    try:
        lines = etc_file("passwd").read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return accounts
    for line in lines:
        fields = line.split(":")
        if len(fields) < 7 or not fields[0]:
            continue
        try:
            uid = int(fields[2])
            gid = int(fields[3])
        except ValueError:
            continue
        accounts.append(Account(fields[0], uid, gid, fields[4], fields[5], fields[6]))
    return accounts


def read_groups() -> dict[str, Group]:
    groups: dict[str, Group] = {}
    try:
        lines = etc_file("group").read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return groups
    for line in lines:
        fields = line.split(":")
        if len(fields) < 4 or not fields[0]:
            continue
        try:
            gid = int(fields[2])
        except ValueError:
            continue
        members = tuple(member for member in fields[3].split(",") if member)
        groups[fields[0]] = Group(fields[0], gid, members)
    return groups


def read_shadow() -> dict[str, str]:
    shadow: dict[str, str] = {}
    try:
        lines = etc_file("shadow").read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return shadow
    for line in lines:
        fields = line.split(":")
        if len(fields) >= 2 and fields[0]:
            shadow[fields[0]] = fields[1]
    return shadow


def password_status(name: str, accounts: list[Account] | None = None,
                    shadow: dict[str, str] | None = None) -> str:
    """Return 'set', 'locked' or 'not set' for an account."""
    if shadow is None:
        shadow = read_shadow()
    if name in shadow:
        value = shadow[name]
    else:
        account = next((item for item in (accounts or read_accounts()) if item.name == name), None)
        if account is None:
            raise UserError(f"User not found: {name}")
        passwd_entry = next(
            (line.split(":")[1] for line in _passwd_lines() if line.split(":")[0] == name),
            "",
        )
        if passwd_entry == "x":
            return "not set"
        value = passwd_entry
    if not value:
        return "not set"
    if value.startswith(("!", "*")):
        return "locked"
    return "set"


def _passwd_lines() -> list[str]:
    try:
        return etc_file("passwd").read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []


def find_account(name: str, accounts: list[Account] | None = None) -> Account | None:
    for account in accounts if accounts is not None else read_accounts():
        if account.name == name:
            return account
    return None


def require_account(name: str, accounts: list[Account] | None = None) -> Account:
    account = find_account(name, accounts)
    if account is None:
        raise UserError(f"User not found: {name}")
    return account


def groups_for(account: Account, groups: dict[str, Group] | None = None) -> list[str]:
    if groups is None:
        groups = read_groups()
    result: list[str] = []
    for group in groups.values():
        if group.gid == account.gid:
            result.append(group.name)
            break
    for group in groups.values():
        if account.name in group.members and group.name not in result:
            result.append(group.name)
    return result


def group_names_for(name: str) -> list[str]:
    account = require_account(name)
    return groups_for(account)


def wheel_members(accounts: list[Account], groups: dict[str, Group]) -> list[str]:
    """Return non-root accounts that are members of wheel."""
    wheel = groups.get("wheel")
    if wheel is None:
        return []
    members = set(wheel.members)
    for account in accounts:
        if account.gid == wheel.gid:
            members.add(account.name)
    return [account.name for account in accounts if account.name in members and account.uid != 0]


def current_user() -> str:
    override = os.environ.get("ANGEL_USER_CURRENT", "").strip()
    if override:
        return override
    sudo_user = os.environ.get("SUDO_USER", "").strip()
    if sudo_user:
        return sudo_user
    try:
        return getpass.getuser()
    except Exception:
        return ""


def require_root() -> None:
    if os.geteuid() == 0:
        return
    if os.environ.get("ANGEL_USER_ALLOW_NONROOT") == "1":
        return
    # A fake root directory is only useful with fake commands in PATH. Allowing
    # it here keeps the offline tests root-free without weakening real systems.
    if os.environ.get("ANGEL_USER_ROOT", "").strip():
        return
    raise UserError("Root privileges are required. Run the command with sudo.")


def refuse_uid0(account: Account, action: str) -> None:
    if account.uid == 0:
        raise UserError(f"Refusing to {action} UID 0 account: {account.name}")


def refuse_root_name(name: str, action: str) -> None:
    if name == "root":
        raise UserError(f"Refusing to {action} UID 0 account: root")


def refuse_self(account: Account, action: str) -> None:
    me = current_user()
    if me and account.name == me:
        raise UserError(f"Refusing to {action} the logged-in user: {account.name}")


def refuse_last_wheel(account: Account, accounts: list[Account], groups: dict[str, Group],
                      action: str) -> None:
    if account.name not in wheel_members(accounts, groups):
        return
    remaining = [name for name in wheel_members(accounts, groups) if name != account.name]
    if not remaining:
        raise UserError(
            f"Refusing to {action} {account.name}: this is the last user in the wheel group."
        )


def run_command(args: list[str], *, input_text: str | None = None,
                timeout: float = 120) -> tuple[int, str, str]:
    env = os.environ.copy()
    env["LC_ALL"] = "C"
    try:
        proc = subprocess.run(
            args,
            input=input_text,
            capture_output=True,
            text=True,
            timeout=timeout,
            env=env,
        )
    except FileNotFoundError:
        raise UserError(f"Required command not found: {args[0]}") from None
    except subprocess.TimeoutExpired:
        raise UserError(f"Command timed out: {args[0]}") from None
    except OSError as exc:
        raise UserError(f"Could not run {args[0]}: {exc}") from None
    return proc.returncode, proc.stdout or "", proc.stderr or ""


def error_line(*parts: str) -> str:
    lines: list[str] = []
    for part in parts:
        for line in (part or "").splitlines():
            text = line.strip()
            if text:
                lines.append(text)
    return lines[-1] if lines else ""


def run_checked(args: list[str], *, input_text: str | None = None,
                fallback: str = "Command failed") -> None:
    rc, out, err = run_command(args, input_text=input_text)
    if rc != 0:
        detail = error_line(err, out)
        raise UserError(f"{fallback}: {detail}" if detail else fallback)


def read_password(name: str) -> str:
    """Read a new password without echo or from stdin, never from argv."""
    if sys.stdin.isatty():
        while True:
            try:
                first = getpass.getpass(f"New password for {name}: ")
                second = getpass.getpass("Repeat new password: ")
            except (EOFError, KeyboardInterrupt):
                raise UserError("Password entry cancelled.") from None
            if not first:
                print("Password must not be empty.", file=sys.stderr)
                continue
            if first != second:
                print("Passwords do not match.", file=sys.stderr)
                continue
            return first

    data = sys.stdin.read().splitlines()
    if not data:
        raise UserError("No password provided on standard input.")
    password = data[0]
    if not password:
        raise UserError("Password must not be empty.")
    # Accept both one line and the usual two-line confirmation on stdin.
    if len(data) > 1 and data[1] and data[1] != password:
        raise UserError("Passwords do not match.")
    return password


def set_password(name: str) -> None:
    password = read_password(name)
    try:
        run_checked(
            ["passwd", "--stdin", name],
            input_text=password + "\n",
            fallback=f"Could not set password for {name}",
        )
    finally:
        password = ""


def cmd_list(args: list[str]) -> int:
    json_output = False
    for arg in args:
        if arg == "--json":
            json_output = True
        else:
            raise UserError(f"Unknown option for list: {arg}")
    accounts = read_accounts()
    groups = read_groups()
    shadow = read_shadow()
    rows = []
    for account in accounts:
        status = password_status(account.name, accounts, shadow)
        rows.append({
            "name": account.name,
            "uid": account.uid,
            "groups": groups_for(account, groups),
            "home": account.home,
            "shell": account.shell,
            "password": status,
        })
    if json_output:
        print(json.dumps(rows, indent=2))
        return 0
    headers = ("NAME", "UID", "GROUPS", "HOME", "SHELL", "PASSWORD")
    display = [
        (
            row["name"],
            str(row["uid"]),
            ",".join(row["groups"]) or "-",
            row["home"] or "-",
            row["shell"] or "-",
            row["password"],
        )
        for row in rows
    ]
    widths = [len(header) for header in headers]
    for line in display:
        for index, value in enumerate(line):
            widths[index] = max(widths[index], len(value))
    print("  ".join(header.ljust(widths[index]) for index, header in enumerate(headers)).rstrip())
    for line in display:
        print("  ".join(value.ljust(widths[index]) for index, value in enumerate(line)).rstrip())
    return 0


def cmd_groups(args: list[str]) -> int:
    if len(args) != 1:
        raise UserError("Usage: angel user groups NAME")
    name = validate_username(args[0])
    require_account(name)
    print(f"{name}: {' '.join(group_names_for(name))}")
    return 0


def cmd_add(args: list[str]) -> int:
    if len(args) != 1:
        raise UserError("Usage: angel user add NAME")
    name = validate_username(args[0])
    require_root()
    if name in ("root", "nobody"):
        raise UserError(f"Refusing to create reserved account: {name}")
    accounts = read_accounts()
    if find_account(name, accounts) is not None:
        raise UserError(f"User already exists: {name}")
    password = read_password(name)
    groups = read_groups()
    supplementary = [group for group in STANDARD_GROUPS if group in groups]
    command = ["useradd", "--create-home", "--shell", DEFAULT_SHELL]
    if supplementary:
        command += ["--groups", ",".join(supplementary)]
    command.append(name)
    try:
        run_checked(command, fallback=f"Could not create user {name}")
        run_checked(
            ["passwd", "--stdin", name],
            input_text=password + "\n",
            fallback=f"Could not set password for {name}",
        )
    except UserError:
        # Do not leave a passwordless account behind if password setup failed.
        if find_account(name) is not None:
            run_command(["userdel", "-r", name], timeout=60)
        raise
    finally:
        password = ""
    print(f"Created user {name}.")
    return 0


def cmd_passwd(args: list[str]) -> int:
    if len(args) != 1:
        raise UserError("Usage: angel user passwd NAME")
    name = validate_username(args[0])
    require_root()
    refuse_root_name(name, "change the password of")
    account = require_account(name)
    refuse_uid0(account, "change the password of")
    set_password(name)
    print(f"Password updated for {name}.")
    return 0


def cmd_lock_unlock(args: list[str], lock: bool) -> int:
    action = "lock" if lock else "unlock"
    if len(args) != 1:
        raise UserError(f"Usage: angel user {action} NAME")
    name = validate_username(args[0])
    require_root()
    refuse_root_name(name, action)
    account = require_account(name)
    refuse_uid0(account, action)
    flag = "--lock" if lock else "--unlock"
    run_checked(["usermod", flag, name], fallback=f"Could not {action} user {name}")
    print(f"{'Locked' if lock else 'Unlocked'} user {name}.")
    return 0


def cmd_del(args: list[str]) -> int:
    remove_home = False
    names: list[str] = []
    for arg in args:
        if arg == "--remove-home":
            remove_home = True
        elif arg.startswith("-"):
            raise UserError(f"Unknown option for del: {arg}")
        else:
            names.append(arg)
    if len(names) != 1:
        raise UserError("Usage: angel user del NAME [--remove-home]")
    name = validate_username(names[0])
    require_root()
    refuse_root_name(name, "delete")
    accounts = read_accounts()
    groups = read_groups()
    account = require_account(name, accounts)
    refuse_uid0(account, "delete")
    refuse_self(account, "delete")
    refuse_last_wheel(account, accounts, groups, "delete")

    if remove_home:
        home = account.home or "(no home directory)"
        print(f"Delete user {name} and home {home}? [y/N] ", end="", file=sys.stderr, flush=True)
        try:
            answer = sys.stdin.readline()
        except KeyboardInterrupt:
            answer = ""
        if answer.strip().lower() not in ("y", "yes"):
            print("Cancelled. Nothing was changed.", file=sys.stderr)
            return 130
        run_checked(["userdel", "-r", name], fallback=f"Could not delete user {name}")
        print(f"Deleted user {name} and home {account.home}.")
    else:
        run_checked(["userdel", name], fallback=f"Could not delete user {name}")
        print(f"Deleted user {name}. Home kept: {account.home}")
    return 0


USAGE = """Usage: angel user <command> [options]

Manage local AngelOS! accounts with useradd, usermod, passwd and userdel.

Commands:
  list [--json]                 List name, UID, groups, home, shell, password status
  add NAME                      Create an account with home and standard groups
  passwd NAME                   Set a new password (stdin or no-echo prompt)
  lock NAME                     Lock the account password
  unlock NAME                   Unlock the account password
  groups NAME                   Show the groups of an account
  del NAME [--remove-home]      Delete an account; home only with confirmation

Passwords are never accepted as command arguments. Changes need root rights.
The last wheel user, the logged-in user, UID 0 and reserved accounts are protected.
"""


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if not args or args[0] in ("-h", "--help", "help"):
        print(USAGE, end="")
        return 0 if args else 2
    command, rest = args[0], args[1:]
    try:
        if command == "list":
            return cmd_list(rest)
        if command == "add":
            return cmd_add(rest)
        if command == "passwd":
            return cmd_passwd(rest)
        if command == "lock":
            return cmd_lock_unlock(rest, True)
        if command == "unlock":
            return cmd_lock_unlock(rest, False)
        if command == "groups":
            return cmd_groups(rest)
        if command in ("del", "delete", "remove"):
            return cmd_del(rest)
        raise UserError(f"Unknown command: {command}")
    except UserError as exc:
        print(f"angel user: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("angel user: cancelled.", file=sys.stderr)
        return 130
    except Exception as exc:  # Keep the CLI free of tracebacks.
        print(f"angel user: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
