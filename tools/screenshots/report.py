"""Scene status tracking and Markdown summary for the screenshot run."""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class SceneEntry:
    status: str
    name: str
    detail: str = ""
    files: list[str] = field(default_factory=list)


class ShotReport:
    """Collects scene results, captured files and summary metadata."""

    def __init__(self) -> None:
        self.scenes: list[SceneEntry] = []
        self.files: list[tuple[str, str]] = []
        self.meta: dict[str, str] = {}
        self.findings: dict[str, list[str]] = {}
        self.excerpt: str = ""
        self.fatal = False

    def add(self, status: str, name: str, detail: str = "",
            files: list[str] | None = None, fatal: bool = False) -> None:
        status = status.upper()
        names = list(files or [])
        for filename in names:
            self.files.append((filename, name))
        self.scenes.append(SceneEntry(status, name, detail, names))
        if fatal:
            self.fatal = True
        one = " ".join(detail.split())
        if len(one) > 300:
            one = one[:297] + "..."
        print(f"{status} {name}" + (f": {one}" if one else ""), flush=True)

    def fail(self, name: str, detail: str, fatal: bool = False,
             files: list[str] | None = None) -> None:
        self.add("FAIL", name, detail, files=files, fatal=fatal)

    def has_pass(self) -> bool:
        return any(entry.status == "PASS" for entry in self.scenes)

    def verdict(self) -> str:
        if self.fatal or not self.has_pass():
            return "FAIL"
        if any(entry.status in ("FAIL", "WARN") for entry in self.scenes):
            return "PARTIAL"
        return "PASS"

    def summary(self, title: str, verdict: str) -> str:
        out: list[str] = []
        out.append(f"# AngelOS! X screenshots - {verdict}")
        out.append("")
        out.append(f"**Result:** {verdict} - {title}")
        out.append("")
        if self.meta:
            out.append("| Field | Value |")
            out.append("| --- | --- |")
            for key, value in self.meta.items():
                out.append(f"| {key} | {str(value).replace('|', '/')} |")
            out.append("")
        out.append("## Scenes")
        out.append("")
        out.append("| Status | Scene | Files | Detail |")
        out.append("| --- | --- | --- | --- |")
        for entry in self.scenes:
            files = ", ".join(f"`{name}`" for name in entry.files) or "-"
            detail = " ".join(entry.detail.split()).replace("|", "/")
            if len(detail) > 400:
                detail = detail[:397] + "..."
            out.append(
                f"| **{entry.status}** | {entry.name} | {files} | {detail} |"
            )
        out.append("")
        if self.files:
            out.append("## Captured files")
            out.append("")
            out.append("| File | Scene |")
            out.append("| --- | --- |")
            for filename, scene in self.files:
                out.append(f"| `{filename}` | {scene} |")
            out.append("")
        for section, lines in self.findings.items():
            out.append(f"## {section}")
            out.append("")
            out.append("```")
            out.extend(lines[:60])
            if len(lines) > 60:
                out.append(f"... ({len(lines) - 60} more lines in the serial log artifact)")
            out.append("```")
            out.append("")
        out.append("## Publishing the screenshots")
        out.append("")
        out.append("This workflow does not push to `main`. To add the images to the")
        out.append("repository:")
        out.append("")
        out.append("1. Download the `angelos-x-screenshots` artifact from this run.")
        out.append("2. Pick the files for the documentation (for example")
        out.append("   `shell.png`, `terminal-glass.png`, `control-center.png`,")
        out.append("   `app-launcher.png`, `angelplayer.png`, `angel-vlc.png`,")
        out.append("   `angelvd.png`, `yazi.png`, `boot-splash.png` and `installer.png`).")
        out.append("   `boot-01.png` ... are frames from the normal boot video.")
        out.append("3. Copy them to `docs/images/` (or `docs/images/screenshots/`),")
        out.append("   commit the files and open a pull request.")
        out.append("   See `tools/README-screenshots.md` for the README image mapping.")
        out.append("")
        if self.excerpt:
            out.append("## Serial log excerpt")
            out.append("")
            out.append("```")
            out.append(self.excerpt.strip()[:8000])
            out.append("```")
            out.append("")
        return ("\n".join(out) + "\n")[:120000]
