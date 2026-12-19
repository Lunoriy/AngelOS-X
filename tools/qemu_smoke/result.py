"""Result collection and PASS/FAIL/SKIP summary rendering."""
from __future__ import annotations

import re


def extract_key_lines(text: str, regex: str, limit: int = 30) -> list[str]:
    rx = re.compile(regex)
    hits = [ln.rstrip() for ln in text.replace("\r", "").splitlines() if rx.search(ln)]
    return hits[-limit:]


class Result:
    def __init__(self) -> None:
        self.lines: list[tuple[str, str, str]] = []  # (status, name, detail)
        self.findings: dict[str, list[str]] = {}
        self.excerpt: str = ""
        self.errors: list[str] = []
        self.meta: dict[str, str] = {}
        self.screenshots: list[str] = []

    def add(self, status: str, name: str, detail: str = "") -> None:
        status = status.upper()
        self.lines.append((status, name, detail))
        one = " ".join(detail.split())
        if len(one) > 300:
            one = one[:297] + "..."
        print(f"{status} {name}" + (f": {one}" if one else ""), flush=True)

    def fail(self, name: str, detail: str) -> None:
        self.add("FAIL", name, detail)
        self.errors.append(f"{name}: {' '.join(detail.split())[:500]}")

    def has_fail(self) -> bool:
        return any(s == "FAIL" for s, _, _ in self.lines)

    def verdict(self) -> str:
        return "FAIL" if self.has_fail() else "PASS"

    def summary(self, title: str, verdict: str,
                heading: str = "QEMU smoke test") -> str:
        out: list[str] = []
        out.append(f"# {heading} - {verdict}")
        out.append("")
        out.append(f"**Result:** {verdict} - {title}")
        out.append("")
        if self.meta:
            out.append("| Field | Value |")
            out.append("| --- | --- |")
            for k, v in self.meta.items():
                out.append(f"| {k} | {str(v).replace('|', '/')} |")
            out.append("")
        out.append("## Checks")
        out.append("")
        out.append("| Status | Check | Detail |")
        out.append("| --- | --- | --- |")
        for status, name, detail in self.lines:
            d = " ".join(detail.split())
            if len(d) > 400:
                d = d[:397] + "..."
            d = d.replace("|", "/")
            out.append(f"| **{status}** | {name} | {d} |")
        out.append("")
        for section, lines in self.findings.items():
            out.append(f"## {section}")
            out.append("")
            out.append("```")
            out.extend(lines[:80])
            if len(lines) > 80:
                out.append(f"... ({len(lines) - 80} more lines in the serial log artifact)")
            out.append("```")
            out.append("")
        if self.screenshots:
            out.append("## Screenshots")
            out.append("")
            for s in self.screenshots:
                out.append(f"- `{s}`")
            out.append("")
        if self.errors:
            out.append("## Errors")
            out.append("")
            for e in self.errors:
                out.append(f"- {e}")
            out.append("")
        if self.excerpt:
            out.append("## Serial log excerpt")
            out.append("")
            out.append("```")
            out.append(self.excerpt.strip()[:9000])
            out.append("```")
            out.append("")
        text = "\n".join(out) + "\n"
        return text[:120000]
