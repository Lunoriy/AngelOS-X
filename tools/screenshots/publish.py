#!/usr/bin/env python3
"""Publish captured screenshots to docs/images and update the README.

Reads `<out>/manifest.json`, copies only non-empty images with status PASS
from a real run into the docs image directory, and writes a README section
between the screenshots markers. Scenes without a real image are left out.
When no images exist, nothing is changed.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from screenshots.mapping import README_END, README_IMAGES, README_START  # noqa: E402


def select_images(out: Path) -> list[tuple[str, str, str, Path]]:
    """Return (scene, filename, caption, source) for verified manifest images."""
    manifest_path = Path(out) / "manifest.json"
    if not manifest_path.is_file():
        return []
    try:
        manifest = json.loads(manifest_path.read_text())
    except (OSError, json.JSONDecodeError):
        return []
    by_file: dict[str, dict] = {}
    for entry in manifest.get("images", []):
        if not isinstance(entry, dict):
            continue
        if entry.get("status", "PASS") != "PASS" or not entry.get("non_empty"):
            continue
        filename = entry.get("file", "")
        source = Path(out) / filename
        if not filename or not source.is_file() or source.stat().st_size <= 0:
            continue
        by_file[filename] = entry

    selected: list[tuple[str, str, str, Path]] = []
    for scene, filename, caption in README_IMAGES:
        entry = by_file.get(filename)
        if entry and entry.get("scene") == scene:
            selected.append((scene, filename, caption, Path(out) / filename))
    return selected


def render_block(selected: list[tuple[str, str, str, Path]],
                 readme: Path, images_dir: Path) -> str:
    lines = [
        README_START,
        "## Screenshots",
        "",
        "Real screenshots from the live AngelOS! ISO booted in QEMU.",
        "",
    ]
    for _scene, filename, caption, _source in selected:
        target = (images_dir / filename).resolve()
        try:
            link = Path(os.path.relpath(target, readme.resolve().parent)).as_posix()
        except ValueError:
            link = (images_dir / filename).as_posix()
        lines += [f"![{caption}]({link})", ""]
    lines.append(README_END)
    return "\n".join(lines)


def update_readme(readme: Path, block: str) -> bool:
    """Insert or replace the screenshot block; return True when it changed."""
    if not readme.is_file():
        return False
    text = readme.read_text()
    if README_START in text and README_END in text:
        start = text.index(README_START)
        end = text.index(README_END, start) + len(README_END)
        updated = text[:start] + block + text[end:]
    else:
        updated = text.rstrip("\n") + "\n\n" + block + "\n"
    if updated == text:
        return False
    readme.write_text(updated)
    return True


def publish(out: Path, readme: Path, images_dir: Path, *, dry_run: bool = False) -> dict:
    """Copy verified screenshots and update the README. Returns a result dict."""
    out = Path(out)
    readme = Path(readme)
    images_dir = Path(images_dir)
    selected = select_images(out)
    result: dict = {"copied": [], "readme_updated": False, "selected": len(selected)}
    if not selected:
        return result
    if not dry_run:
        images_dir.mkdir(parents=True, exist_ok=True)
        for _scene, filename, _caption, source in selected:
            shutil.copyfile(source, images_dir / filename)
            result["copied"].append(filename)
        block = render_block(selected, readme, images_dir)
        result["readme_updated"] = update_readme(readme, block)
    else:
        result["copied"] = [filename for _scene, filename, _caption, _src in selected]
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Publish verified live screenshots to docs/images and README.md")
    parser.add_argument("--out", default="out/screenshots",
                        help="screenshot output directory with manifest.json")
    parser.add_argument("--readme", default="README.md", help="README file to update")
    parser.add_argument("--images-dir", default="docs/images",
                        help="documentation image directory")
    parser.add_argument("--dry-run", action="store_true",
                        help="list what would be published without changing files")
    args = parser.parse_args(argv)

    result = publish(Path(args.out), Path(args.readme), Path(args.images_dir),
                     dry_run=args.dry_run)
    if not result["selected"]:
        print("No verified screenshots in manifest; nothing published.")
        return 0
    action = "Would publish" if args.dry_run else "Published"
    print(f"{action} {len(result['copied'])} image(s): {', '.join(result['copied'])}")
    if result["readme_updated"]:
        print(f"Updated {args.readme}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
