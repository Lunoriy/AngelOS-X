"""AngelOS! key bindings overview - pure data model (no GTK, no third-party modules).

The source of truth is the Hyprland configuration `keybinds.lua`. Each
`hl.bind(...)` line carries an inline `-- @<Group>: <Label>` comment. This
module reads those lines, evaluates the small Lua expression subset used in
the file (string literals, `..` concatenation, `mod`, `term`, `optional_app()`
and the workspace `for` loop) and builds a grouped model for the terminal
output (`angel keybinds`), the JSON output and the GTK overlay.
"""

from __future__ import annotations

import json
import os
import re
import shlex
from pathlib import Path

VERSION = "1.0"

GROUP_ORDER = ("Windows", "Workspaces", "Apps", "System", "Media")
GROUP_ALIASES = {
    "window": "Windows",
    "windows": "Windows",
    "workspace": "Workspaces",
    "workspaces": "Workspaces",
    "app": "Apps",
    "apps": "Apps",
    "system": "System",
    "media": "Media",
    "other": "Other",
}

# Friendly names for keysyms that look cryptic in a list.
_KEY_DISPLAY = {
    "slash": "/",
    "backslash": "\\",
    "minus": "-",
    "equal": "=",
    "comma": ",",
    "period": ".",
    "semicolon": ";",
    "apostrophe": "'",
    "grave": "`",
    "bracketleft": "[",
    "bracketright": "]",
    "mouse:272": "Mouse Left",
    "mouse:273": "Mouse Right",
    "mouse_down": "Scroll Down",
    "mouse_up": "Scroll Up",
    "XF86AudioRaiseVolume": "Volume +",
    "XF86AudioLowerVolume": "Volume -",
    "XF86AudioMute": "Mute",
    "XF86AudioMicMute": "Mic Mute",
}

_META_RE = re.compile(r"^\s*@([A-Za-z][A-Za-z0-9 _-]*?)\s*:\s*(.+?)\s*$")
_FOR_RE = re.compile(r"^for\s+([A-Za-z_]\w*)\s*=\s*(\d+)\s*,\s*(\d+)\s+do$")
_LOCAL_MOD_RE = re.compile(r"^local\s+([A-Za-z_]\w*)\s*=\s*([A-Za-z_]\w*)\s*%\s*(\d+)$")


class _OptionalApp:
    """Value returned by the optional_app("name") helper."""

    def __init__(self, name: str) -> None:
        self.name = name

    def __str__(self) -> str:
        return self.name


def group_id(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", title.casefold()).strip("-") or "other"


def canonical_group(title: str) -> str:
    key = " ".join((title or "").split())
    return GROUP_ALIASES.get(key.casefold(), key.title() or "Other")


def display_keys(keys: str) -> str:
    """Turn a canonical combo into a readable one (slash -> /, mouse:272 -> Mouse Left)."""
    parts = [part.strip() for part in (keys or "").split("+")]
    out = []
    for part in parts:
        out.append(_KEY_DISPLAY.get(part, _KEY_DISPLAY.get(part.casefold(), part)))
    return " + ".join(out)


# --- Lua expression subset -------------------------------------------------

def _tokenize(text: str) -> list[tuple[str, str]]:
    tokens: list[tuple[str, str]] = []
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch.isspace():
            i += 1
            continue
        if ch in "\"'":
            quote = ch
            j = i + 1
            out: list[str] = []
            while j < n:
                c = text[j]
                if c == "\\" and j + 1 < n:
                    nxt = text[j + 1]
                    out.append({"n": "\n", "t": "\t", "r": "\r"}.get(nxt, nxt))
                    j += 2
                    continue
                if c == quote:
                    break
                out.append(c)
                j += 1
            if j >= n:
                raise ValueError("unterminated string literal")
            tokens.append(("str", "".join(out)))
            i = j + 1
            continue
        if ch.isdigit():
            j = i
            while j < n and (text[j].isdigit() or text[j] == "."):
                j += 1
            tokens.append(("num", text[i:j]))
            i = j
            continue
        if ch.isalpha() or ch == "_":
            j = i
            while j < n and (text[j].isalnum() or text[j] == "_"):
                j += 1
            tokens.append(("name", text[i:j]))
            i = j
            continue
        if text.startswith("..", i):
            tokens.append(("op", ".."))
            i += 2
            continue
        if ch in "(),":
            tokens.append(("op", ch))
            i += 1
            continue
        raise ValueError(f"unexpected character {ch!r}")
    return tokens


def _to_text(value: object) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    if isinstance(value, (int, float, _OptionalApp)):
        return str(value)
    return ""


def _parse_call_args(tokens: list[tuple[str, str]], pos: int) -> tuple[list[object], int]:
    args: list[object] = []
    while pos < len(tokens) and tokens[pos] != ("op", ")"):
        value, pos = _eval_concat(tokens, {}, pos)
        args.append(value)
        if pos < len(tokens) and tokens[pos] == ("op", ","):
            pos += 1
        elif pos < len(tokens) and tokens[pos] != ("op", ")"):
            raise ValueError("expected ',' or ')'")
    if pos >= len(tokens):
        raise ValueError("unterminated call")
    return args, pos + 1


def _eval_primary(tokens: list[tuple[str, str]], env: dict[str, object], pos: int):
    if pos >= len(tokens):
        raise ValueError("unexpected end of expression")
    kind, value = tokens[pos]
    if kind == "str":
        return value, pos + 1
    if kind == "num":
        return (int(value) if value.isdigit() else float(value)), pos + 1
    if kind == "name":
        if pos + 1 < len(tokens) and tokens[pos + 1] == ("op", "("):
            if value != "optional_app":
                raise ValueError(f"unsupported call {value}()")
            args, pos = _parse_call_args(tokens, pos + 2)
            if len(args) != 1 or not isinstance(args[0], str):
                raise ValueError("optional_app() expects one string")
            return _OptionalApp(args[0]), pos
        if value not in env:
            raise ValueError(f"unknown variable {value}")
        return env[value], pos + 1
    if (kind, value) == ("op", "("):
        inner, pos = _eval_concat(tokens, env, pos + 1)
        if pos >= len(tokens) or tokens[pos] != ("op", ")"):
            raise ValueError("missing ')'")
        return inner, pos + 1
    raise ValueError(f"unexpected token {value!r}")


def _eval_concat(tokens: list[tuple[str, str]], env: dict[str, object], pos: int):
    value, pos = _eval_primary(tokens, env, pos)
    while pos < len(tokens) and tokens[pos] == ("op", ".."):
        right, pos = _eval_primary(tokens, env, pos + 1)
        value = _to_text(value) + _to_text(right)
    return value, pos


def eval_value(expr: str, env: dict[str, object]):
    """Evaluate a Lua value expression from the supported subset."""
    tokens = _tokenize(expr)
    if not tokens:
        raise ValueError("empty expression")
    value, pos = _eval_concat(tokens, env, 0)
    if pos != len(tokens):
        raise ValueError("trailing tokens in expression")
    return value


def _render_args(text: str, env: dict[str, object]) -> str:
    """Substitute loop variables in a dispatcher argument list, keeping strings."""
    out: list[str] = []
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch in "\"'":
            quote = ch
            j = i + 1
            while j < n:
                if text[j] == "\\" and j + 1 < n:
                    j += 2
                    continue
                if text[j] == quote:
                    j += 1
                    break
                j += 1
            out.append(text[i:j])
            i = j
            continue
        if ch.isalpha() or ch == "_":
            j = i
            while j < n and (text[j].isalnum() or text[j] == "_"):
                j += 1
            word = text[i:j]
            out.append(_to_text(env[word]) if word in env else word)
            i = j
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def _split_inline_comment(line: str) -> tuple[str, str]:
    """Split Lua code and its trailing `--` comment, ignoring `--` inside strings."""
    quote: str | None = None
    i = 0
    n = len(line)
    while i < n:
        ch = line[i]
        if quote:
            if ch == "\\" and i + 1 < n:
                i += 2
                continue
            if ch == quote:
                quote = None
            i += 1
            continue
        if ch in "\"'":
            quote = ch
            i += 1
            continue
        if ch == "-" and i + 1 < n and line[i + 1] == "-":
            return line[:i], line[i + 2:]
        i += 1
    return line, ""


def _split_after_open(text: str, open_pos: int) -> tuple[list[str], int]:
    """Split call arguments after the `(` at open_pos up to its matching `)`."""
    depth = 0
    quote: str | None = None
    i = open_pos + 1
    n = len(text)
    start = i
    args: list[str] = []
    while i < n:
        ch = text[i]
        if quote:
            if ch == "\\" and i + 1 < n:
                i += 2
                continue
            if ch == quote:
                quote = None
            i += 1
            continue
        if ch in "\"'":
            quote = ch
            i += 1
            continue
        if ch in "({[":
            depth += 1
        elif ch in ")}]":
            if depth == 0 and ch == ")":
                piece = text[start:i].strip()
                if piece or args:
                    args.append(piece)
                return args, i + 1
            depth -= 1
        elif ch == "," and depth == 0:
            args.append(text[start:i].strip())
            start = i + 1
        i += 1
    raise ValueError("unterminated call")


def _parse_options(arg: str) -> dict[str, object]:
    text = arg.strip()
    if not (text.startswith("{") and text.endswith("}")):
        return {}
    body = text[1:-1]
    options: dict[str, object] = {}
    for match in re.finditer(r"([A-Za-z_]\w*)\s*=\s*([^,}]+)", body):
        key = match.group(1)
        raw = match.group(2).strip()
        if raw in ("true", "false"):
            options[key] = raw == "true"
        elif re.fullmatch(r"-?\d+", raw):
            options[key] = int(raw)
        elif len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in "\"'":
            options[key] = raw[1:-1]
        else:
            options[key] = raw
    return options


def command_target(command: str | None) -> str | None:
    """Return the program name at the start of a command line."""
    if not command:
        return None
    try:
        parts = shlex.split(command)
    except ValueError:
        parts = command.split()
    return parts[0] if parts else None


def which(target: str | None, search_paths: list[str]) -> bool:
    if not target:
        return False
    if "/" in target:
        return os.path.isfile(target) and os.access(target, os.X_OK)
    for directory in search_paths:
        candidate = os.path.join(directory, target)
        if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return True
    return False


# --- Parsing keybinds.lua --------------------------------------------------

def _parse_bind(code: str, group: str, label: str, env: dict[str, object],
                search_paths: list[str]) -> dict | None:
    match = re.match(r"^\s*hl\.bind\s*\(", code)
    if not match:
        return None
    open_pos = code.index("(", match.start())
    args, _end = _split_after_open(code, open_pos)
    if len(args) < 2:
        raise ValueError("hl.bind() needs a key combo and an action")
    keys_raw = _to_text(eval_value(args[0], env))
    keys = " ".join(keys_raw.split())

    action_expr = args[1].strip()
    options = _parse_options(args[2]) if len(args) > 2 else {}
    kind = "action"
    dispatcher = action_expr
    action_text = action_expr
    command: str | None = None
    optional = False

    exec_match = re.match(r"^hl\.dsp\.exec_cmd\s*\(", action_expr)
    if exec_match:
        kind = "exec"
        dispatcher = "exec_cmd"
        call_args, _ = _split_after_open(action_expr, action_expr.index("(", exec_match.start()))
        inner = call_args[0].strip() if call_args else ""
        value: object = None
        if inner:
            try:
                value = eval_value(inner, env)
            except ValueError:
                value = None
        if isinstance(value, _OptionalApp):
            command = value.name
            optional = True
        elif isinstance(value, str) and value.strip():
            text = value.strip()
            if text.startswith("command -v "):
                # Optional apps are guarded: "command -v NAME ... && exec NAME ..."
                optional = True
                command = text[len("command -v "):].split()[0].strip("'\"")
            else:
                command = text
        action_text = command if command is not None else (inner or action_expr)
    else:
        dsp_match = re.match(r"^hl\.dsp\.([A-Za-z_][A-Za-z0-9_.]*)\s*\(", action_expr)
        if dsp_match:
            dispatcher = dsp_match.group(1)
            call_args, _ = _split_after_open(action_expr, action_expr.index("(", dsp_match.start()))
            rendered = [_render_args(arg.strip(), env) for arg in call_args]
            action_text = dispatcher + ("(" + ", ".join(rendered) + ")" if rendered else "")
        else:
            dispatcher = None
            action_text = _render_args(action_expr, env)

    target = command_target(command) if kind == "exec" else None
    if kind == "exec":
        available = command is not None and which(target, search_paths)
    else:
        available = True

    if not label:
        label = command or action_text or keys

    return {
        "group": group_id(group),
        "keys": keys,
        "display_keys": display_keys(keys),
        "label": label,
        "kind": kind,
        "action": action_text,
        "dispatcher": dispatcher,
        "command": command,
        "target": target,
        "available": available,
        "optional": optional,
        "options": options,
    }


def parse_keybinds_text(text: str, search_paths: list[str] | None = None) -> list[tuple[str, dict]]:
    """Parse keybinds.lua text into (group title, binding) pairs in source order."""
    if search_paths is None:
        search_paths = []
    base_env: dict[str, object] = {"mod": "SUPER", "term": "kitty"}
    results: list[tuple[str, dict]] = []
    loop_var: str | None = None
    loop_range: tuple[int, int] = (0, 0)
    loop_locals: list[tuple[str, str, int]] = []

    for number, raw_line in enumerate(text.splitlines(), 1):
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("--"):
            continue
        loop_match = _FOR_RE.match(stripped)
        if loop_match and loop_var is None:
            loop_var = loop_match.group(1)
            loop_range = (int(loop_match.group(2)), int(loop_match.group(3)))
            loop_locals = []
            continue
        if loop_var is not None:
            if stripped == "end":
                loop_var = None
                loop_locals = []
                continue
            mod_match = _LOCAL_MOD_RE.match(stripped)
            if mod_match:
                loop_locals.append((mod_match.group(1), mod_match.group(2), int(mod_match.group(3))))
                continue

        code, comment = _split_inline_comment(raw_line)
        if "hl.bind" not in code:
            continue
        meta = _META_RE.match(comment)
        if meta:
            group_title = canonical_group(meta.group(1))
            label = meta.group(2).strip()
        else:
            group_title = "Other"
            label = ""

        iterations = range(loop_range[0], loop_range[1] + 1) if loop_var else [None]
        for loop_value in iterations:
            env = dict(base_env)
            if loop_var is not None and loop_value is not None:
                env[loop_var] = loop_value
                for name, source, modulus in loop_locals:
                    if source == loop_var:
                        env[name] = loop_value % modulus
            rendered_label = label
            for name in sorted(env, key=len, reverse=True):
                if name in ("mod", "term"):
                    continue
                rendered_label = rendered_label.replace("{" + name + "}", str(env[name]))
            try:
                binding = _parse_bind(code, group_title, rendered_label, env, search_paths)
            except ValueError as exc:
                raise ValueError(f"keybinds.lua line {number}: {exc}") from None
            if binding is not None:
                results.append((group_title, binding))

    order = {title: index for index, title in enumerate(GROUP_ORDER)}
    results.sort(key=lambda item: order.get(item[0], len(GROUP_ORDER)))
    return results


def default_config_path(env: dict[str, str] | None = None) -> Path | None:
    """Find the active keybinds.lua: env override, user config, skel or repo."""
    env = os.environ if env is None else env
    forced = env.get("ANGELOS_KEYBINDS_CONFIG", "").strip()
    if forced:
        return Path(forced)
    candidates: list[Path] = []
    if env.get("XDG_CONFIG_HOME"):
        candidates.append(Path(env["XDG_CONFIG_HOME"]) / "hypr" / "conf" / "keybinds.lua")
    elif env.get("HOME"):
        candidates.append(Path(env["HOME"]) / ".config" / "hypr" / "conf" / "keybinds.lua")
    candidates.append(Path("/etc/skel/.config/hypr/conf/keybinds.lua"))
    here = Path(__file__).resolve().parent
    # Repository layout: <root>/packages/angelos-suite/rootfs/usr/share/angelos/keybinds
    if len(here.parents) >= 4:
        repo_root = here.parents[3]
        candidates.append(repo_root / "etc" / "skel" / ".config" / "hypr" / "conf" / "keybinds.lua")
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return candidates[0] if candidates else None


def default_search_paths(config_path: Path | str | None = None,
                         env: dict[str, str] | None = None) -> list[str]:
    """PATH plus the repository's usr/local/bin when the config lives in the repo."""
    env = os.environ if env is None else env
    dirs = [item for item in env.get("PATH", "").split(os.pathsep) if item]
    if config_path is not None:
        try:
            resolved = Path(config_path).resolve()
        except OSError:
            resolved = None
        if resolved is not None:
            for parent in resolved.parents:
                candidate = parent / "usr" / "local" / "bin"
                if candidate.is_dir() and (parent / "etc").is_dir():
                    if str(candidate) not in dirs:
                        dirs.append(str(candidate))
                    break
    return dirs


def _totals(groups: list[dict]) -> dict[str, int]:
    bindings = sum(len(group["bindings"]) for group in groups)
    unavailable = sum(
        1 for group in groups for binding in group["bindings"] if not binding["available"]
    )
    return {"bindings": bindings, "groups": len(groups), "unavailable": unavailable}


def build_model(config_path: Path | str | None = None,
                search_paths: list[str] | None = None,
                env: dict[str, str] | None = None) -> dict:
    """Read keybinds.lua and return the grouped model dict."""
    env = os.environ if env is None else env
    path = Path(config_path) if config_path is not None else default_config_path(env)
    if path is None:
        raise FileNotFoundError("keybinds.lua not found")
    text = path.read_text(encoding="utf-8")
    if search_paths is None:
        search_paths = default_search_paths(path, env)
    pairs = parse_keybinds_text(text, search_paths)

    grouped: dict[str, list[dict]] = {}
    order: list[str] = []
    for title, binding in pairs:
        if title not in grouped:
            grouped[title] = []
            order.append(title)
        grouped[title].append(binding)
    groups = [
        {"id": group_id(title), "title": title, "bindings": grouped[title]}
        for title in order
    ]
    return {
        "source": str(path),
        "groups": groups,
        "totals": _totals(groups),
    }


# --- Filtering, overlay rows, text output ----------------------------------

def all_bindings(model: dict) -> list[dict]:
    items: list[dict] = []
    for group in model["groups"]:
        for binding in group["bindings"]:
            item = dict(binding)
            item["group"] = group["id"]
            items.append(item)
    return items


def _haystack(group_title: str, binding: dict) -> str:
    parts = [
        binding.get("display_keys", ""),
        binding.get("keys", ""),
        binding.get("label", ""),
        binding.get("command") or "",
        binding.get("action") or "",
        group_title,
        "unavailable" if not binding.get("available") else "available",
    ]
    return " ".join(parts).casefold()


def filter_model(model: dict, query: str) -> dict:
    """Keep bindings that contain all query tokens (keys, label, command, group)."""
    tokens = (query or "").casefold().split()
    groups: list[dict] = []
    for group in model["groups"]:
        matched: list[dict] = []
        for binding in group["bindings"]:
            if not tokens or all(token in _haystack(group["title"], binding) for token in tokens):
                item = dict(binding)
                item["group"] = group["id"]
                matched.append(item)
        if matched:
            groups.append({"id": group["id"], "title": group["title"], "bindings": matched})
    return {"source": model["source"], "groups": groups, "totals": _totals(groups)}


def overlay_rows(model: dict) -> list[dict]:
    """Flat row list for the GTK overlay: group headers and binding rows."""
    rows: list[dict] = []
    for group in model["groups"]:
        rows.append({"type": "group", "title": group["title"], "count": len(group["bindings"])})
        for binding in group["bindings"]:
            rows.append({
                "type": "binding",
                "keys": binding["display_keys"],
                "label": binding["label"],
                "available": binding["available"],
                "optional": binding["optional"],
                "target": binding["target"],
                "detail": binding.get("command") or binding.get("action") or "",
                "group": group["title"],
            })
    return rows


def to_json(model: dict) -> str:
    return json.dumps(model, indent=2, ensure_ascii=False)


def render_text(model: dict) -> str:
    totals = model["totals"]
    lines = [f"AngelOS! key bindings - {model['source']}", ""]
    binding_word = "binding" if totals["bindings"] == 1 else "bindings"
    group_word = "group" if totals["groups"] == 1 else "groups"
    summary = f"{totals['bindings']} {binding_word} in {totals['groups']} {group_word}"
    if totals["unavailable"]:
        summary += f", {totals['unavailable']} not available on this system"
    lines.append(summary)
    lines.append("")
    if not model["groups"]:
        lines.append("No matching key bindings.")
        return "\n".join(lines) + "\n"
    width = max(len(b["display_keys"]) for g in model["groups"] for b in g["bindings"])
    width = min(max(width, 12), 34)
    for group in model["groups"]:
        lines.append(f"{group['title'].upper()} ({len(group['bindings'])})")
        for binding in group["bindings"]:
            keys = binding["display_keys"]
            pad = " " * max(2, width - len(keys) + 2)
            line = f"  {keys}{pad}{binding['label']}"
            if not binding["available"]:
                line += f"  [not available: {binding['target'] or 'command'}]"
            lines.append(line)
        lines.append("")
    if totals["unavailable"]:
        lines.append("A binding marked [not available] stays listed, but its command is not installed on this system.")
        lines.append("")
    return "\n".join(lines)
