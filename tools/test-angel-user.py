#!/usr/bin/env python3
"""Offline tests for `angel user` and angel-user.py.

Fake useradd, usermod, passwd and userdel commands in PATH change fake copies
of /etc/passwd, /etc/group and /etc/shadow under ANGEL_USER_ROOT. No root
rights, real accounts or network are needed.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CORE = ROOT / "packages/angelos-suite/rootfs/usr/share/angelos/tools/angel-core"
BASH = shutil.which("bash") or "/bin/bash"

FAKE_TOOL = r'''#!/usr/bin/env python3
import hashlib
import json
import os
import shutil
import sys
from pathlib import Path

ROOT = Path(os.environ["ANGEL_USER_ROOT"])
LOG = Path(os.environ["FAKE_USER_LOG"])
COMMAND = os.path.basename(sys.argv[0])
ARGS = sys.argv[1:]


def log(stdin_len=0):
    with LOG.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps({"cmd": COMMAND, "args": ARGS, "stdin_len": stdin_len}) + "\n")


def lines(name):
    path = ROOT / "etc" / name
    return path.read_text(encoding="utf-8").splitlines() if path.exists() else []


def save(name, items):
    (ROOT / "etc" / name).write_text("\n".join(items) + "\n", encoding="utf-8")


def field(name, user, index):
    for line in lines(name):
        parts = line.split(":")
        if parts[0] == user:
            return parts[index] if len(parts) > index else ""
    return None


def set_shadow(user, value):
    out = []
    found = False
    for line in lines("shadow"):
        parts = line.split(":")
        if parts[0] == user:
            parts[1] = value
            found = True
            line = ":".join(parts)
        out.append(line)
    if not found:
        out.append(f"{user}:{value}:19000:0:99999:7:::")
    save("shadow", out)


if COMMAND == "useradd":
    create_home = False
    shell = "/bin/sh"
    groups = []
    name = None
    i = 0
    while i < len(ARGS):
        arg = ARGS[i]
        if arg in ("-m", "--create-home"):
            create_home = True
            i += 1
        elif arg in ("-s", "--shell"):
            shell = ARGS[i + 1]
            i += 2
        elif arg in ("-G", "--groups"):
            groups = [item for item in ARGS[i + 1].split(",") if item]
            i += 2
        elif arg.startswith("-"):
            print(f"fake useradd: unknown option {arg}", file=sys.stderr)
            raise SystemExit(2)
        else:
            name = arg
            i += 1
    if not name or field("passwd", name, 0) is not None:
        print("fake useradd: invalid or existing user", file=sys.stderr)
        raise SystemExit(1)
    uids = [int(line.split(":")[2]) for line in lines("passwd") if len(line.split(":")) > 2]
    gids = [int(line.split(":")[2]) for line in lines("group") if len(line.split(":")) > 2]
    uid = max(uids + [999]) + 1
    gid = max(gids + [999]) + 1
    passwd = lines("passwd")
    passwd.append(f"{name}:x:{uid}:{gid}:AngelOS User:/home/{name}:{shell}")
    save("passwd", passwd)
    group_lines = lines("group")
    group_lines.append(f"{name}:x:{gid}:")
    out = []
    wanted = set(groups)
    for line in group_lines:
        parts = line.split(":")
        if len(parts) >= 4 and parts[0] in wanted:
            members = [m for m in parts[3].split(",") if m]
            if name not in members:
                members.append(name)
            parts[3] = ",".join(members)
            line = ":".join(parts)
        out.append(line)
    save("group", out)
    shadow = lines("shadow")
    shadow.append(f"{name}:!:19000:0:99999:7:::")
    save("shadow", shadow)
    if create_home:
        (ROOT / "home" / name).mkdir(parents=True, exist_ok=True)
    log()
    raise SystemExit(0)

if COMMAND == "passwd":
    if "--stdin" not in ARGS:
        print("fake passwd: expected --stdin", file=sys.stderr)
        raise SystemExit(2)
    names = [arg for arg in ARGS if not arg.startswith("-")]
    if len(names) != 1:
        print("fake passwd: missing user", file=sys.stderr)
        raise SystemExit(2)
    name = names[0]
    password = sys.stdin.readline().rstrip("\n")
    if field("passwd", name, 0) is None:
        print(f"fake passwd: unknown user {name}", file=sys.stderr)
        raise SystemExit(1)
    if not password:
        print("fake passwd: empty password", file=sys.stderr)
        raise SystemExit(1)
    digest = hashlib.sha256(password.encode("utf-8")).hexdigest()
    log(stdin_len=len(password))
    set_shadow(name, f"$6$fake${digest}")
    print(f"passwd: password updated successfully for {name}", file=sys.stderr)
    raise SystemExit(0)

if COMMAND == "usermod":
    args = list(ARGS)
    flag = args.pop(0) if args else ""
    if flag not in ("--lock", "--unlock") or len(args) != 1:
        print("fake usermod: unsupported arguments", file=sys.stderr)
        raise SystemExit(2)
    name = args[0]
    current = field("shadow", name, 1)
    if current is None:
        print(f"fake usermod: unknown user {name}", file=sys.stderr)
        raise SystemExit(1)
    if flag == "--lock":
        value = current if current.startswith("!") else "!" + current
    else:
        value = current[1:] if current.startswith("!") else current
    log()
    set_shadow(name, value)
    raise SystemExit(0)

if COMMAND == "userdel":
    remove_home = False
    names = []
    for arg in ARGS:
        if arg in ("-r", "--remove-home"):
            remove_home = True
        else:
            names.append(arg)
    if len(names) != 1 or field("passwd", names[0], 0) is None:
        print("fake userdel: unknown user", file=sys.stderr)
        raise SystemExit(1)
    name = names[0]
    save("passwd", [line for line in lines("passwd") if line.split(":")[0] != name])
    save("shadow", [line for line in lines("shadow") if line.split(":")[0] != name])
    out = []
    for line in lines("group"):
        parts = line.split(":")
        if len(parts) >= 4:
            members = [m for m in parts[3].split(",") if m and m != name]
            parts[3] = ",".join(members)
            line = ":".join(parts)
        out.append(line)
    save("group", out)
    if remove_home:
        shutil.rmtree(ROOT / "home" / name, ignore_errors=True)
    log()
    raise SystemExit(0)

print(f"fake tool: unsupported command {COMMAND}", file=sys.stderr)
raise SystemExit(2)
'''

failures = 0
total = 0


def check(name: str, condition: bool, detail: str = "") -> None:
    global failures, total
    total += 1
    if condition:
        print(f"ok   {name}")
    else:
        failures += 1
        print(f"FAIL {name}{': ' + detail if detail else ''}")


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


class Fixture:
    def __init__(self, base: Path, *, wheel_users: tuple[str, ...] = ("admin", "alice"),
                 current: str = "admin", with_root: bool = True):
        self.base = base
        self.root = base / "root"
        self.bin_dir = base / "bin"
        self.log = base / "calls.jsonl"
        self.current = current
        base.mkdir(parents=True, exist_ok=True)
        (self.root / "etc").mkdir(parents=True, exist_ok=True)
        (self.bin_dir).mkdir(parents=True, exist_ok=True)
        self.log.write_text("", encoding="utf-8")
        fake = self.bin_dir / "fake-user.py"
        write(fake, FAKE_TOOL)
        fake.chmod(0o755)
        for name in ("useradd", "usermod", "passwd", "userdel"):
            target = self.bin_dir / name
            if not target.exists():
                os.symlink(fake, target)

        passwd = []
        if with_root:
            passwd.append("root:x:0:0:root:/root:/bin/bash")
        passwd += [
            "admin:x:1000:1000:Admin:/home/admin:/bin/zsh",
            "alice:x:1001:1001:Alice:/home/alice:/bin/zsh",
            "bob:x:1002:1002:Bob:/home/bob:/bin/zsh",
        ]
        groups = ["root:x:0:"]
        groups.append("wheel:x:10:" + ",".join(wheel_users))
        for extra in ("video", "audio", "networkmanager"):
            members = ",".join(user for user in wheel_users if user == "admin")
            gid = {"video": "986", "audio": "985", "networkmanager": "984"}[extra]
            groups.append(f"{extra}:x:{gid}:{members}")
        groups += ["admin:x:1000:", "alice:x:1001:", "bob:x:1002:"]
        shadow = [
            "root:!*:19000:0:99999:7:::",
            "admin:$6$existing$admin:19000:0:99999:7:::",
            "alice:!$6$existing$alice:19000:0:99999:7:::",
            "bob::19000:0:99999:7:::",
        ]
        write(self.root / "etc/passwd", "\n".join(passwd) + "\n")
        write(self.root / "etc/group", "\n".join(groups) + "\n")
        write(self.root / "etc/shadow", "\n".join(shadow) + "\n")
        for home in ("admin", "alice", "bob"):
            (self.root / "home" / home).mkdir(parents=True, exist_ok=True)

    def run(self, *args: str, stdin: str = "", allow_nonroot: bool = True,
            unset_root: bool = False) -> subprocess.CompletedProcess[str]:
        env = {
            "PATH": f"{self.bin_dir}:/usr/bin:/bin",
            "HOME": str(self.base / "runner-home"),
            "LC_ALL": "C",
            "FAKE_USER_LOG": str(self.log),
            "ANGEL_USER_CURRENT": self.current,
            "ANGELOS_CLI_CORE": str(CORE),
        }
        if unset_root:
            env["ANGEL_USER_ALLOW_NONROOT"] = "1" if allow_nonroot else "0"
            env["ANGEL_USER_ROOT"] = ""
            env.pop("ANGEL_USER_ALLOW_NONROOT", None)
        else:
            env["ANGEL_USER_ROOT"] = str(self.root)
            if allow_nonroot:
                env["ANGEL_USER_ALLOW_NONROOT"] = "1"
        return subprocess.run(
            [BASH, str(CORE), "user", *args], input=stdin, capture_output=True,
            text=True, env=env, timeout=30,
        )

    def calls(self) -> list[dict]:
        text = self.log.read_text(encoding="utf-8")
        return [json.loads(line) for line in text.splitlines() if line.strip()]

    def passwd(self) -> str:
        return (self.root / "etc/passwd").read_text(encoding="utf-8")

    def group(self) -> str:
        return (self.root / "etc/group").read_text(encoding="utf-8")

    def shadow(self) -> str:
        return (self.root / "etc/shadow").read_text(encoding="utf-8")

    def shadow_value(self, name: str) -> str:
        for line in self.shadow().splitlines():
            fields = line.split(":")
            if fields[0] == name:
                return fields[1] if len(fields) > 1 else ""
        return ""

    def group_members(self, group: str) -> list[str]:
        for line in self.group().splitlines():
            fields = line.split(":")
            if fields[0] == group and len(fields) >= 4:
                return [item for item in fields[3].split(",") if item]
        return []


def no_traceback(result: subprocess.CompletedProcess[str]) -> bool:
    return "Traceback (most recent call last)" not in (result.stdout + result.stderr)


def main() -> int:
    if not CORE.is_file():
        print(f"FAIL angel-core not found: {CORE}")
        return 1
    tool = CORE.parent / "angel-user.py"
    check("angel-user.py exists", tool.is_file(), str(tool))

    with tempfile.TemporaryDirectory(prefix="angel-user-test-") as tmp:
        base = Path(tmp)

        # ---------------------------------------------------------------- list
        fx = Fixture(base / "list")
        res = fx.run("list")
        check("list exits 0", res.returncode == 0, res.stderr)
        for expected in ("NAME", "UID", "GROUPS", "HOME", "SHELL", "PASSWORD",
                         "admin", "1000", "wheel", "video", "/home/admin", "/bin/zsh",
                         "alice", "locked", "bob", "not set"):
            check(f"list shows {expected}", expected in res.stdout, res.stdout[:600])
        check("list shows set password status", any(
            "admin" in line and line.rstrip().endswith("set") for line in res.stdout.splitlines()
        ), res.stdout[:600])
        jres = fx.run("list", "--json")
        try:
            rows = json.loads(jres.stdout)
            by_name = {row["name"]: row for row in rows}
            check("list --json includes status and groups",
                  by_name["bob"]["password"] == "not set" and "wheel" in by_name["admin"]["groups"],
                  jres.stdout[:400])
        except (ValueError, KeyError) as exc:
            check("list --json parses", False, str(exc))
        check("list writes no files or commands", fx.calls() == [], str(fx.calls()))

        # ----------------------------------------------------------- add valid
        add_dir = base / "add"
        fx = Fixture(add_dir)
        password = "Very-Secret-Pass-42!"
        res = fx.run("add", "dave", stdin=password + "\n")
        out_all = res.stdout + res.stderr + fx.log.read_text(encoding="utf-8")
        check("add valid exits 0", res.returncode == 0, res.stderr)
        check("add valid creates account", "dave:" in fx.passwd(), fx.passwd())
        check("add valid creates home", (fx.root / "home/dave").is_dir())
        for group in ("wheel", "video", "audio", "networkmanager"):
            check(f"add valid adds {group}", "dave" in fx.group_members(group), fx.group())
        check("add valid calls useradd and passwd",
              [call["cmd"] for call in fx.calls()] == ["useradd", "passwd"], str(fx.calls()))
        check("add valid password goes over stdin",
              fx.calls()[-1]["stdin_len"] == len(password), str(fx.calls()))
        check("add valid password not in argv or log",
              password not in out_all and all(password not in str(call) for call in fx.calls()))
        check("add valid stores a hash, not plaintext", fx.shadow_value("dave").startswith("$6$fake$"))
        check("add valid no traceback", no_traceback(res))

        res2 = fx.run("add", "dave", stdin="Another-Secret-43!\n")
        check("add duplicate refused", res2.returncode != 0 and "already exists" in res2.stderr,
              res2.stderr)

        # --------------------------------------------------------- add invalid
        inv_dir = base / "invalid"
        fx = Fixture(inv_dir)
        bad_names = ("BadName", "1dave", "-dave", "dave smith", "dave;id", "a" * 33,
                     "däve", "dave.name", "")
        for index, bad in enumerate(bad_names):
            res = fx.run("add", bad, stdin="Very-Secret-Pass-42!\n")
            check(f"add invalid name refused [{index}:{bad!r}]",
                  res.returncode != 0 and "Invalid user name" in res.stderr and no_traceback(res),
                  f"rc={res.returncode} err={res.stderr!r}")
        check("add invalid names run no command", fx.calls() == [], str(fx.calls()))
        check("add invalid names leave passwd unchanged", "dave:" not in fx.passwd())

        # ------------------------------------------------------ password stdin
        fx = Fixture(base / "passwd")
        secret = "Second-Secret-99!"
        res = fx.run("passwd", "bob", stdin=secret + "\n")
        all_text = res.stdout + res.stderr + fx.log.read_text(encoding="utf-8")
        expected_hash = "$6$fake$" + hashlib.sha256(secret.encode()).hexdigest()
        check("passwd exits 0", res.returncode == 0, res.stderr)
        check("passwd updates shadow hash", fx.shadow_value("bob") == expected_hash,
              fx.shadow_value("bob"))
        check("passwd never exposes password", secret not in all_text)
        check("passwd uses stdin not argv",
              fx.calls() == [{"cmd": "passwd", "args": ["--stdin", "bob"], "stdin_len": len(secret)}],
              str(fx.calls()))
        mismatch = fx.run("passwd", "bob", stdin="First-Secret-11!\nOther-Secret-22!\n")
        check("passwd rejects mismatched stdin lines",
              mismatch.returncode != 0 and "do not match" in mismatch.stderr, mismatch.stderr)
        check("passwd mismatch does not call passwd", len(fx.calls()) == 1, str(fx.calls()))
        empty = fx.run("passwd", "bob", stdin="\n")
        check("passwd rejects empty password",
              empty.returncode != 0 and "must not be empty" in empty.stderr, empty.stderr)
        root_res = fx.run("passwd", "root", stdin="Very-Secret-Pass-42!\n")
        check("passwd UID 0 refused", root_res.returncode != 0 and "UID 0" in root_res.stderr,
              root_res.stderr)
        check("passwd UID 0 did not call command", len(fx.calls()) == 1, str(fx.calls()))
        root_add = fx.run("add", "root", stdin="Very-Secret-Pass-42!\n")
        check("add root refused", root_add.returncode != 0 and "reserved account" in root_add.stderr,
              root_add.stderr)

        # ---------------------------------------------------------- lock/unlock
        fx = Fixture(base / "lock")
        res = fx.run("lock", "admin")
        check("lock exits 0", res.returncode == 0, res.stderr)
        check("lock prefixes shadow hash", fx.shadow_value("admin").startswith("!$6$existing$admin"),
              fx.shadow_value("admin"))
        check("lock calls usermod --lock",
              fx.calls()[-1] == {"cmd": "usermod", "args": ["--lock", "admin"], "stdin_len": 0},
              str(fx.calls()))
        res = fx.run("unlock", "admin")
        check("unlock exits 0", res.returncode == 0, res.stderr)
        check("unlock removes lock prefix", fx.shadow_value("admin") == "$6$existing$admin",
              fx.shadow_value("admin"))
        check("unlock calls usermod --unlock",
              fx.calls()[-1] == {"cmd": "usermod", "args": ["--unlock", "admin"], "stdin_len": 0},
              str(fx.calls()))
        root_lock = fx.run("lock", "root")
        check("lock UID 0 refused", root_lock.returncode != 0 and "UID 0" in root_lock.stderr,
              root_lock.stderr)
        root_unlock = fx.run("unlock", "root")
        check("unlock UID 0 refused", root_unlock.returncode != 0 and "UID 0" in root_unlock.stderr,
              root_unlock.stderr)

        # ---------------------------------------------------------------- groups
        fx = Fixture(base / "groups")
        res = fx.run("groups", "admin")
        check("groups exits 0", res.returncode == 0, res.stderr)
        check("groups shows primary and supplementary",
              res.stdout.strip().startswith("admin:") and "admin" in res.stdout
              and "wheel" in res.stdout and "video" in res.stdout
              and "audio" in res.stdout, res.stdout)
        bad = fx.run("groups", "Bad Name")
        check("groups invalid name refused", bad.returncode != 0 and "Invalid user name" in bad.stderr,
              bad.stderr)
        missing = fx.run("groups", "ghost")
        check("groups missing user refused", missing.returncode != 0 and "not found" in missing.stderr,
              missing.stderr)

        # ------------------------------------------------- last wheel protected
        fx = Fixture(base / "lastwheel", wheel_users=("admin",), current="bob")
        res = fx.run("del", "admin", stdin="y\n")
        check("last wheel user refused", res.returncode != 0 and "last user in the wheel" in res.stderr,
              res.stderr)
        check("last wheel user still exists", "admin:" in fx.passwd())
        check("last wheel user no userdel", fx.calls() == [], str(fx.calls()))
        res = fx.run("del", "admin", "--remove-home", stdin="y\n")
        check("last wheel user + home refused", res.returncode != 0 and "last user in the wheel" in res.stderr,
              res.stderr)
        check("last wheel user home remains", (fx.root / "home/admin").is_dir())

        # ------------------------------------------------ logged-in protected
        fx = Fixture(base / "self", wheel_users=("admin", "alice"), current="admin")
        res = fx.run("del", "admin", stdin="y\n")
        check("logged-in user delete refused",
              res.returncode != 0 and "logged-in user" in res.stderr, res.stderr)
        check("logged-in user still exists", "admin:" in fx.passwd())
        check("logged-in user no userdel", fx.calls() == [], str(fx.calls()))

        # ------------------------------------------------------- del semantics
        fx = Fixture(base / "del")
        fx.run("add", "dave", stdin="Very-Secret-Pass-42!\n")
        fx.log.write_text("", encoding="utf-8")
        res = fx.run("del", "dave")
        check("del without home exits 0", res.returncode == 0, res.stderr)
        check("del removes account", "dave:" not in fx.passwd(), fx.passwd())
        check("del keeps home without --remove-home", (fx.root / "home/dave").is_dir())
        check("del calls userdel without -r",
              fx.calls() == [{"cmd": "userdel", "args": ["dave"], "stdin_len": 0}], str(fx.calls()))

        fx.run("add", "erin", stdin="Very-Secret-Pass-42!\n")
        fx.log.write_text("", encoding="utf-8")
        res = fx.run("del", "erin", "--remove-home", stdin="n\n")
        check("del --remove-home declines confirmation",
              res.returncode != 0 and "Cancelled" in res.stderr and "erin:" in fx.passwd(),
              res.stderr)
        check("del --remove-home decline runs no command", fx.calls() == [], str(fx.calls()))
        res = fx.run("del", "erin", "--remove-home", stdin="yes\n")
        check("del --remove-home confirmed exits 0", res.returncode == 0, res.stderr)
        check("del --remove-home removes home", not (fx.root / "home/erin").exists())
        check("del --remove-home calls userdel -r",
              fx.calls() == [{"cmd": "userdel", "args": ["-r", "erin"], "stdin_len": 0}],
              str(fx.calls()))
        check("del --remove-home no traceback", no_traceback(res))

        root_del = fx.run("del", "root")
        check("del UID 0 refused", root_del.returncode != 0 and "UID 0" in root_del.stderr,
              root_del.stderr)

        # --------------------------------------------- real root requirement
        fx = Fixture(base / "realroot")
        res = fx.run("add", "frank", stdin="Very-Secret-Pass-42!\n", unset_root=True)
        check("non-root real system add refused",
              res.returncode != 0 and "Root privileges" in res.stderr, res.stderr)
        check("non-root real system no fake command", fx.calls() == [], str(fx.calls()))

        # --------------------------------------------------------- usage errors
        res = fx.run("bogus")
        check("unknown subcommand refused",
              res.returncode != 0 and "Unknown command" in res.stderr and no_traceback(res),
              res.stderr)
        res = fx.run("del")
        check("del without name refused",
              res.returncode != 0 and "Usage: angel user del" in res.stderr, res.stderr)
        res = fx.run("add")
        check("add without name refused",
              res.returncode != 0 and "Usage: angel user add" in res.stderr, res.stderr)
        help_res = fx.run("--help")
        check("help lists all commands and exits 0",
              help_res.returncode == 0 and all(word in help_res.stdout for word in
                                               ("list", "add NAME", "passwd NAME", "lock NAME",
                                                "unlock NAME", "groups NAME", "del NAME")),
              help_res.stdout)

    print(f"\n{total} checks, {failures} failures")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
