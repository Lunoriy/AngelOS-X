#!/usr/bin/env python3
"""Apply the round 21 delta bundle: merge commit, then push main."""
import json
import os
import subprocess
from pathlib import Path

BASE = Path(__file__).resolve().parent
manifest = json.loads((BASE / "manifest.json").read_text())

branches = [st["branch"] for st in manifest["stages"] if st.get("branch")]
if branches:
    refspecs = [f"+refs/heads/{b}:refs/remotes/origin/{b}" for b in branches]
    subprocess.run(["git", "fetch", "origin"] + refspecs, check=True)

prev = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
if prev != manifest["base_main"]:
    raise SystemExit(f"HEAD {prev} != expected main {manifest['base_main']}")

for st in manifest["stages"]:
    for entry in st["changes"]:
        dest = Path(entry["path"])
        typ = entry["type"]
        if typ == "delete":
            if dest.is_symlink() or dest.exists():
                dest.unlink()
        elif typ == "symlink":
            dest.parent.mkdir(parents=True, exist_ok=True)
            if dest.is_symlink() or dest.exists():
                dest.unlink()
            os.symlink(entry["target"], dest)
        else:
            dest.parent.mkdir(parents=True, exist_ok=True)
            if dest.is_symlink():
                dest.unlink()
            dest.write_bytes((BASE / "objects" / entry["object"]).read_bytes())
            os.chmod(dest, 0o755 if entry["mode"] == "100755" else 0o644)

    subprocess.run(["git", "add", "-A"], check=True)
    tree = subprocess.check_output(["git", "write-tree"], text=True).strip()
    env = os.environ.copy()
    env["GIT_AUTHOR_NAME"] = "Lunoriy"
    env["GIT_AUTHOR_EMAIL"] = "297418407+Lunoriy@users.noreply.github.com"
    env["GIT_COMMITTER_NAME"] = "Lunoriy"
    env["GIT_COMMITTER_EMAIL"] = "297418407+Lunoriy@users.noreply.github.com"
    cmd = ["git", "commit-tree", tree, "-p", prev]
    if st.get("parent2"):
        cmd += ["-p", st["parent2"]]
    cmd += ["-m", st["message"]]
    commit = subprocess.check_output(cmd, env=env, text=True).strip()
    prev = commit
    print(f"COMMIT {st.get('branch', '(cleanup)')} {commit} tree={tree} parents=({st.get('parent2', '-')})", flush=True)

subprocess.run(["git", "push", "origin", f"{prev}:refs/heads/main"], check=True)
print("PUSHED main", prev, flush=True)
