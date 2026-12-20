"""AngelOS! Launcher - pure core logic (no GTK, no third-party modules).

Parses .desktop files, defines the fixed AngelOS! actions, scores and filters
entries, and builds launch argv lists.
"""

from __future__ import annotations

import os
import re
import shlex
import shutil
from dataclasses import dataclass, field
from pathlib import Path

VERSION = "1.0"

# Fixed actions wired to existing AngelOS! commands.
FIXED_ACTIONS = (
    ("action:terminal", "Open Terminal", "kitty", ">_"),
    ("action:files", "Files", "kitty --title 'AngelOS! Files' -e yazi", "▤"),
    ("action:angelvd", "AngelVD TUI", "angel vd", "▶"),
    ("action:settings", "Settings", "angel settings", "⚙"),
    ("action:network", "Network", "angel net", "⇅"),
    ("action:bluetooth", "Bluetooth", "angel bt", "ᛒ"),
    ("action:lock", "Lock", "hyprlock", "⊘"),
    ("action:logout", "Logout", "hyprctl dispatch exit", "⇥"),
    ("action:reboot", "Reboot", "systemctl reboot", "↻"),
    ("action:shutdown", "Shutdown", "systemctl poweroff", "⏻"),
)

# Icon-name/name fragments -> text glyph. No icon library is required.
GLYPH_HINTS = (
    ("terminal", ">_"), ("console", ">_"), ("kitty", ">_"), ("alacritty", ">_"),
    ("file", "▤"), ("folder", "▤"), ("yazi", "▤"), ("nautilus", "▤"),
    ("browser", "◍"), ("firefox", "◍"), ("chrom", "◍"), ("web", "◍"),
    ("mail", "✉"), ("thunder", "✉"), ("evolution", "✉"),
    ("settings", "⚙"), ("preference", "⚙"), ("control", "⚙"),
    ("network", "⇅"), ("wifi", "⇅"), ("internet", "⇅"),
    ("bluetooth", "ᛒ"),
    ("lock", "⊘"), ("logout", "⇥"), ("exit", "⇥"),
    ("reboot", "↻"), ("restart", "↻"), ("shutdown", "⏻"), ("power", "⏻"),
    ("video", "▶"), ("vlc", "▶"), ("media", "▶"), ("player", "▶"), ("glass", "▶"),
    ("audio", "♪"), ("music", "♪"), ("sound", "♪"),
    ("image", "▣"), ("photo", "▣"), ("picture", "▣"),
    ("text", "≡"), ("edit", "≡"), ("note", "≡"),
)
DEFAULT_GLYPH = "◆"

_FIELD_CODE = re.compile(r"%[fFuUdDnNickvm]")
_WORD_START_CACHE: dict[str, re.Pattern[str]] = {}


@dataclass(frozen=True)
class Entry:
    id: str
    name: str
    kind: str  # "app" | "action" | "command"
    exec: str
    icon: str = ""
    comment: str = ""
    generic: str = ""
    keywords: tuple[str, ...] = field(default_factory=tuple)
    terminal: bool = False
    source: str = ""
    glyph: str = ""
    path: str = ""


def normalize(text: str) -> str:
    return " ".join((text or "").casefold().split())


def glyph_for_icon(icon: str, name: str = "") -> str:
    """Pick a text glyph from the icon name or the app name."""
    for haystack in (icon or "", name or ""):
        low = haystack.casefold()
        for fragment, glyph in GLYPH_HINTS:
            if fragment in low:
                return glyph
    return DEFAULT_GLYPH


def clean_exec(value: str) -> str:
    """Strip .desktop field codes (%f, %U, ...) and unescape %%."""
    text = (value or "").replace("%%", "\0")
    text = _FIELD_CODE.sub("", text)
    return " ".join(text.replace("\0", "%").split())


def _is_true(value: str | None) -> bool:
    return (value or "").strip().lower() in {"true", "1", "yes"}


def _exec_available(exec_line: str) -> bool:
    """Best-effort TryExec check: executable exists in PATH."""
    first = clean_exec(exec_line)
    try:
        parts = shlex.split(first)
    except ValueError:
        parts = first.split()
    if not parts:
        return False
    prog = parts[0]
    if os.path.sep in prog:
        return os.access(prog, os.X_OK)
    return shutil.which(prog) is not None


def parse_desktop_text(text: str, desktop_id: str, source: str = "") -> Entry | None:
    """Parse the [Desktop Entry] group of a .desktop file."""
    values: dict[str, str] = {}
    in_entry = False
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("[") and line.endswith("]"):
            if in_entry:
                break
            in_entry = line == "[Desktop Entry]"
            continue
        if not in_entry or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        # Ignore localized keys (Name[de], Comment[fr], ...); plain keys win.
        if "[" in key:
            continue
        values[key] = value.strip()

    if not values:
        return None
    app_type = values.get("Type", "Application")
    if app_type and app_type != "Application":
        return None
    if _is_true(values.get("NoDisplay")) or _is_true(values.get("Hidden")):
        return None
    exec_line = clean_exec(values.get("Exec", ""))
    if not exec_line:
        return None
    try_exec = values.get("TryExec", "").strip()
    if try_exec and not _exec_available(try_exec):
        return None
    name = values.get("Name", "").strip() or desktop_id
    icon = values.get("Icon", "").strip()
    keywords = tuple(
        kw.strip() for kw in values.get("Keywords", "").split(";") if kw.strip()
    )
    return Entry(
        id=desktop_id,
        name=name,
        kind="app",
        exec=exec_line,
        icon=icon,
        comment=values.get("Comment", "").strip(),
        generic=values.get("GenericName", "").strip(),
        keywords=keywords,
        terminal=_is_true(values.get("Terminal")),
        source=source,
    )


def parse_desktop_file(path: Path | str) -> Entry | None:
    path = Path(path)
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    return parse_desktop_text(text, path.name, str(path))


def default_application_dirs(env: dict[str, str] | None = None) -> list[Path]:
    env = os.environ if env is None else env
    dirs: list[Path] = []
    home = env.get("HOME", "")
    if env.get("XDG_DATA_HOME"):
        dirs.append(Path(env["XDG_DATA_HOME"]) / "applications")
    elif home:
        dirs.append(Path(home) / ".local" / "share" / "applications")
    data_dirs = env.get("XDG_DATA_DIRS", "/usr/local/share:/usr/share")
    for item in data_dirs.split(":"):
        if item:
            dirs.append(Path(item) / "applications")
    if not dirs:
        dirs.append(Path("/usr/share/applications"))
    seen: set[Path] = set()
    unique: list[Path] = []
    for item in dirs:
        if item not in seen:
            seen.add(item)
            unique.append(item)
    return unique


def load_desktop_entries(dirs: list[Path] | None = None) -> list[Entry]:
    """Load entries from application dirs. Earlier dirs win on duplicate IDs."""
    dirs = default_application_dirs() if dirs is None else dirs
    seen: set[str] = set()
    entries: list[Entry] = []
    for directory in dirs:
        directory = Path(directory)
        if not directory.is_dir():
            continue
        try:
            files = sorted(directory.glob("*.desktop"), key=lambda p: p.name.casefold())
        except OSError:
            continue
        for path in files:
            if path.name in seen:
                continue
            entry = parse_desktop_file(path)
            if entry is None:
                continue
            seen.add(path.name)
            entries.append(entry)
    return entries


def fixed_entries() -> list[Entry]:
    return [
        Entry(id=ident, name=name, kind="action", exec=exec_line, icon="",
              glyph=glyph, source="angelos")
        for ident, name, exec_line, glyph in FIXED_ACTIONS
    ]


FILE_GLYPHS = {"folder": "▸", "file": "▤"}
FILE_KINDS = tuple(FILE_GLYPHS)
NON_SELECTABLE_KINDS = ("section", "notice")


def file_entry(hit) -> Entry:
    """Build a launcher entry from a file_search.FileHit or result dict."""
    if isinstance(hit, dict):
        path = str(hit.get("path", ""))
        name = str(hit.get("name") or os.path.basename(path))
        is_dir = bool(hit.get("is_dir"))
    else:
        path = str(getattr(hit, "path", ""))
        name = str(getattr(hit, "name", "") or os.path.basename(path))
        is_dir = bool(getattr(hit, "is_dir", False))
    kind = "folder" if is_dir else "file"
    return Entry(
        id=f"{kind}:{path}",
        name=name,
        kind=kind,
        exec=path,
        source="files",
        glyph=FILE_GLYPHS[kind],
        path=path,
    )


def should_search_files(query: str, app_results: list[Entry]) -> bool:
    """File search runs only for a non-empty query without app/action hits."""
    return bool(normalize(query)) and not any(
        entry.kind in ("app", "action") for entry in app_results
    )


def merge_results(app_items: list[Entry], file_items: list[Entry],
                  command: Entry | None = None, file_notice: str = "",
                  limit: int = 0) -> list[Entry]:
    """Combine app rows with a separate Files section and optional notice."""
    rows = list(app_items)
    if file_items or file_notice:
        rows.append(Entry(id="section:files", name="Files", kind="section", exec=""))
        rows.extend(file_items)
        if file_notice:
            rows.append(Entry(id="notice:files", name=file_notice, kind="notice", exec=""))
    if command is not None:
        rows.append(command)
    return rows[:limit] if limit else rows


def _glyph_of(entry: Entry) -> str:
    if entry.glyph:
        return entry.glyph
    if entry.kind == "command":
        return "›_"
    if entry.kind in FILE_GLYPHS:
        return FILE_GLYPHS[entry.kind]
    if entry.kind in NON_SELECTABLE_KINDS:
        return ""
    return glyph_for_icon(entry.icon, entry.name)


def _word_start_match(token: str, text: str) -> bool:
    pattern = _WORD_START_CACHE.get(token)
    if pattern is None:
        pattern = re.compile(r"(?:^|[\s\-_./:])" + re.escape(token))
        _WORD_START_CACHE[token] = pattern
    return pattern.search(text) is not None


def _subsequence(token: str, text: str) -> bool:
    it = iter(text)
    return all(ch in it for ch in token)


def _name_score(token: str, name: str) -> float:
    if not name:
        return 0.0
    if name == token:
        return 1000.0
    if name.startswith(token):
        return 820.0
    if _word_start_match(token, name):
        return 640.0
    if token in name:
        return 480.0
    if len(token) >= 2 and _subsequence(token, name):
        return 140.0
    return 0.0


def _token_score(token: str, entry: Entry) -> float:
    name = normalize(entry.name)
    best = _name_score(token, name)
    if token in normalize(entry.generic):
        best = max(best, 300.0)
    if any(token in normalize(kw) for kw in entry.keywords):
        best = max(best, 280.0)
    if token in normalize(entry.comment):
        best = max(best, 180.0)
    if token in normalize(entry.exec):
        best = max(best, 130.0)
    if best == 0.0 and entry.id and token in entry.id.casefold():
        best = 100.0
    return best


def score_entry(entry: Entry, query: str) -> float:
    """Score one entry against a query. 0 means no match."""
    tokens = normalize(query).split()
    if not tokens:
        return 0.0
    total = 0.0
    for token in tokens:
        part = _token_score(token, entry)
        if part <= 0.0:
            return 0.0
        total += part
    full = normalize(query)
    if len(tokens) > 1:
        total += 0.5 * _name_score(full, normalize(entry.name))
    return total


_KIND_ORDER = {"action": 0, "app": 1, "command": 2}


def search(entries: list[Entry], query: str, favorites: tuple[str, ...] = (),
           limit: int = 0) -> list[Entry]:
    """Filter and rank entries. Empty query lists favorites, actions, apps."""
    fav = tuple(favorites or ())
    fav_rank = {ident: index for index, ident in enumerate(fav)}
    text = normalize(query)
    if not text:
        items = [e for e in entries if e.kind != "command"]
        items.sort(key=lambda e: (
            0 if e.id in fav_rank else 1,
            fav_rank.get(e.id, 0),
            _KIND_ORDER.get(e.kind, 9),
            e.name.casefold(),
        ))
        return items[:limit] if limit else items

    scored: list[tuple[float, Entry]] = []
    for entry in entries:
        if entry.kind == "command":
            continue
        base = score_entry(entry, text)
        if base <= 0.0:
            continue
        if entry.id in fav_rank:
            base += 60.0
        scored.append((base, entry))
    scored.sort(key=lambda pair: (
        -pair[0],
        _KIND_ORDER.get(pair[1].kind, 9),
        pair[1].name.casefold(),
    ))
    result = [entry for _score, entry in scored]
    return result[:limit] if limit else result


def command_entry(query: str) -> Entry | None:
    text = (query or "").strip()
    if not text:
        return None
    return Entry(id="command:" + text, name="Run command: " + text, kind="command",
                 exec=text, source="command")


def favorites_path(env: dict[str, str] | None = None) -> Path:
    env = os.environ if env is None else env
    home = env.get("HOME", "")
    if env.get("XDG_CONFIG_HOME"):
        base = Path(env["XDG_CONFIG_HOME"])
    elif home:
        base = Path(home) / ".config"
    else:
        base = Path("/etc")
    return base / "angelos" / "launcher-favorites"


def load_favorites(path: Path | str | None = None) -> tuple[str, ...]:
    target = Path(path) if path is not None else favorites_path()
    try:
        lines = target.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return ()
    result: list[str] = []
    for line in lines:
        item = line.strip()
        if not item or item.startswith("#"):
            continue
        if item not in result:
            result.append(item)
    return tuple(result)


_SHELL_META = re.compile(r"[|&;<>()`$]")


def build_launch_argv(entry: Entry, terminal_cmd: str = "kitty") -> list[str]:
    """Build the argv list to start an entry in the background."""
    if entry.kind in FILE_KINDS:
        target = (entry.path or entry.exec or "").strip()
        return ["xdg-open", target] if target else []
    command = (entry.exec or "").strip()
    if entry.kind != "command":
        command = clean_exec(command)
    if entry.kind == "command" or _SHELL_META.search(command):
        argv = ["sh", "-lc", command]
    else:
        try:
            argv = shlex.split(command)
        except ValueError:
            argv = ["sh", "-lc", command]
    if not argv:
        return []
    if entry.terminal:
        return [terminal_cmd, "-e"] + argv
    return argv


def _file_path(entry: Entry) -> str:
    return (entry.path or entry.exec or "").strip()


def clipboard_text(entry: Entry) -> str:
    """Text copied by Shift+Enter: the full path of a file or folder hit."""
    if entry.kind in FILE_KINDS:
        return _file_path(entry)
    return ""


def open_in_yazi_argv(entry: Entry) -> list[str]:
    """Ctrl+Enter: open the hit's folder (or parent folder) in yazi."""
    if entry.kind not in FILE_KINDS:
        return []
    target = _file_path(entry)
    if not target:
        return []
    if entry.kind == "file":
        target = os.path.dirname(target) or "."
    return ["angel-files", target]


def all_entries(dirs: list[Path] | None = None) -> list[Entry]:
    """Fixed actions plus .desktop applications."""
    return fixed_entries() + load_desktop_entries(dirs)


def preview_lines(entry: Entry) -> tuple[str, str, str]:
    """Return (title, command, meta) shown in the preview pane."""
    glyph = _glyph_of(entry)
    title = f"{glyph}  {entry.name}"
    meta_parts = [{"app": "Application", "action": "AngelOS action",
                   "command": "Command", "folder": "Folder",
                   "file": "File"}.get(entry.kind, entry.kind)]
    if entry.terminal:
        meta_parts.append("terminal")
    if entry.kind == "app" and entry.id:
        meta_parts.append(entry.id)
    elif entry.kind == "action" and entry.source:
        meta_parts.append(entry.source)
    return title, entry.exec, " · ".join(meta_parts)


def subtitle(entry: Entry) -> str:
    if entry.kind == "action":
        return entry.exec
    if entry.kind == "command":
        return "Shell command"
    if entry.kind in FILE_KINDS:
        return entry.path or entry.exec
    if entry.kind == "notice":
        return entry.name
    if entry.kind == "section":
        return ""
    extra = entry.comment or entry.generic or entry.exec
    return extra


def row_glyph(entry: Entry) -> str:
    return _glyph_of(entry)
