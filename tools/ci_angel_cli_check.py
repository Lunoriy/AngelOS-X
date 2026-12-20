"""Angel CLI checks used by tools/ci-static-check.py."""

from __future__ import annotations

import re


def check_angel_cli(repo: Repo, report: Report) -> None:
    # The suite lives in the angelos-suite package source tree since it is
    # installed as a package, not as loose files in the ISO profile.
    suite = "packages/angelos-suite/rootfs/"
    core_path = suite + "usr/share/angelos/tools/angel-core"
    wrapper_path = suite + "usr/local/bin/angel"
    install_wrapper = suite + "usr/local/bin/angelos-install"
    helper_dir = suite + "usr/local/bin/"
    for path in (core_path, wrapper_path, install_wrapper):
        if not repo.is_file(path):
            report.error(f"angel CLI file is missing: {path}")
            return

    core = repo.read_text(core_path)
    wrapper = repo.read_text(wrapper_path)

    marker = "# --- Entry"
    entry = core.split(marker, 1)[1] if marker in core else ""
    if not entry:
        report.error(f"{core_path}: entry dispatcher section is missing")
        return

    dispatch: dict[str, str] = {}
    dispatch_groups: list[set[str]] = []
    for match in re.finditer(r"^  ([A-Za-z0-9_| -]+)\)(.*)$", entry, re.M):
        labels = [part.strip() for part in match.group(1).split("|") if part.strip()]
        if not labels or labels[0] == "*":
            continue
        dispatch[labels[0]] = match.group(2).strip()
        dispatch_groups.append(set(labels))

    help_match = re.search(r"^cmd_help\(\) \{\n  cat <<'EOF'\n(.*?)\nEOF\n\}", core, re.M | re.S)
    if not help_match:
        report.error(f"{core_path}: cmd_help block not found")
        return
    help_commands = set(re.findall(r"^  angel ([a-z][a-z0-9-]*)", help_match.group(1), re.M))

    known = set().union(*dispatch_groups) if dispatch_groups else set()
    for group in dispatch_groups:
        if not (group & help_commands):
            report.error(
                f"{core_path}: subcommand '{sorted(group)[0]}' is missing from the help text"
            )
    for name in sorted(help_commands - known):
        report.error(f"{core_path}: help lists 'angel {name}' but no dispatcher arm exists")

    functions = set(re.findall(r"^(cmd_[a-z0-9_]+)\(\)\s*\{", core, re.M))
    for called in sorted(set(re.findall(r"\b(cmd_[a-z0-9_]+)\b", entry))):
        if called not in functions:
            report.error(f"{core_path}: dispatcher calls undefined function {called}")

    if re.search(r"^  vlc\)\s*shift;\s*exec vlc\b", entry, re.M):
        report.error(f"{core_path}: 'vlc' must dispatch to angel-vlc, not plain vlc")
    if "VLC with the AngelOS glass interface" not in help_match.group(1):
        report.error(f"{core_path}: help text does not describe the glass VLC front end")

    helpers = set(re.findall(r"\bexec\s+(angel[A-Za-z0-9_-]*)", entry))
    helpers |= set(re.findall(r"\brun_helper\s+(angel[A-Za-z0-9_-]*)", wrapper))
    for helper in sorted(helpers):
        if not repo.is_file(helper_dir + helper):
            report.error(f"{helper}: referenced helper is not tracked in {helper_dir}")

    core_refs = set(re.findall(r"ANGEL_SHARE/tools/([A-Za-z0-9_.-]+)", core))
    core_refs |= {"angel-core", "angelos-install-core"}
    for name in sorted(core_refs):
        path = suite + "usr/share/angelos/tools/" + name
        if not repo.is_file(path):
            report.error(f"{path}: referenced script is not tracked")

    source_match = re.search(
        r"source\s+[\"']?\$?_angel_core_dir/([A-Za-z0-9_.-]+)", core
    )
    if not source_match:
        report.error(f"{core_path}: sourced helper library is not declared")
    elif not repo.is_file(
        suite + "usr/share/angelos/tools/" + source_match.group(1)
    ):
        report.error(
            f"{core_path}: sourced library {source_match.group(1)} is not tracked"
        )

    report.note(
        f"Angel CLI: {len(dispatch)} subcommands, {len(help_commands)} help entries, "
        f"{len(helpers)} helper targets checked"
    )
