"""Scene status tracking, manifest.json and Markdown summary."""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


@dataclass
class SceneEntry:
    status: str
    name: str
    detail: str = ""
    files: list[str] = field(default_factory=list)


class ShotReport:
    """Collects scene results, captured images, manifest data and summary."""

    def __init__(self) -> None:
        self.scenes: list[SceneEntry] = []
        self.files: list[tuple[str, str]] = []
        self.images: list[dict] = []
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

    def add_image(self, scene: str, filename: str, info: dict | None = None,
                  status: str = "PASS") -> None:
        """Record one captured image for manifest.json."""
        info = dict(info or {})
        width = info.get("width")
        height = info.get("height")
        resolution = info.get("resolution")
        if not resolution and width and height:
            resolution = f"{width}x{height}"
        self.images.append({
            "scene": scene,
            "file": filename,
            "status": status.upper(),
            "time": info.get("time") or utc_now(),
            "width": width,
            "height": height,
            "resolution": resolution,
            "bytes": info.get("bytes"),
            "non_empty": bool(info.get("non_empty", True)),
        })

    def has_pass(self) -> bool:
        return any(entry.status == "PASS" for entry in self.scenes)

    def verdict(self) -> str:
        if self.fatal or not self.has_pass():
            return "FAIL"
        if any(entry.status in ("FAIL", "WARN") for entry in self.scenes):
            return "PARTIAL"
        return "PASS"

    def missing_scenes(self) -> list[str]:
        """Scene names that did not produce a passing result."""
        return [entry.name for entry in self.scenes if entry.status != "PASS"]

    def manifest(self, verdict: str | None = None) -> dict:
        return {
            "generated_at": utc_now(),
            "verdict": verdict or self.verdict(),
            "iso": self.meta.get("ISO", ""),
            "meta": dict(self.meta),
            "images": list(self.images),
            "missing": self.missing_scenes(),
            "failed": [e.name for e in self.scenes if e.status == "FAIL"],
            "skipped": [e.name for e in self.scenes if e.status == "SKIP"],
        }

    def write_manifest(self, out: Path, verdict: str | None = None) -> Path:
        path = Path(out) / "manifest.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(self.manifest(verdict), indent=2) + "\n")
        return path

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
        missing = self.missing_scenes()
        if missing and verdict != "PASS":
            out.append("## Missing / not captured")
            out.append("")
            for name in missing:
                out.append(f"- {name}")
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
        out.append("The run writes `manifest.json` next to the PNG files. To add")
        out.append("verified images to the repository, run the Screenshots workflow")
        out.append("with `publish_images=true` (it commits `docs/images/` and the")
        out.append("README section on a separate branch and opens a pull request), or")
        out.append("run locally:")
        out.append("")
        out.append("    python3 tools/screenshots/publish.py --out out/screenshots \\")
        out.append("        --readme README.md --images-dir docs/images")
        out.append("")
        out.append("Only images in `manifest.json` with `non_empty=true` are used.")
        out.append("See `tools/README-screenshots.md` for the README image mapping.")
        out.append("")
        if self.excerpt:
            out.append("## Serial log excerpt")
            out.append("")
            out.append("```")
            out.append(self.excerpt.strip()[:8000])
            out.append("```")
            out.append("")
        return ("\n".join(out) + "\n")[:120000]
