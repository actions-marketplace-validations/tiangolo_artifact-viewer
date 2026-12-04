import argparse
import re
from datetime import date
from pathlib import Path

LATEST = "# Release Notes\n\n## Latest Changes\n"


def release_notes(*, path: Path, version: str, prepare: date | None = None) -> str:
    content = path.read_text(encoding="utf-8")
    heading = re.compile(rf"^## {re.escape(version)}(?: \([^)\n]+\))?$", re.MULTILINE)
    if prepare is not None:
        if not content.startswith(LATEST):
            raise ValueError(f"{path} must start with the Latest Changes section")
        if heading.search(content):
            raise ValueError(f"Release notes already exist for {version}")
        content = content.replace(LATEST, f"{LATEST}\n## {version} ({prepare})\n", 1)

    match = heading.search(content)
    if match is None:
        raise ValueError(f"No release notes for {version}")
    body = content[match.end() :].partition("\n## ")[0].strip()
    if not body:
        raise ValueError(f"Release notes for {version} are empty")
    if prepare is not None:
        path.write_text(content, encoding="utf-8")
    return body


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Read or prepare release notes.")
    parser.add_argument("version")
    parser.add_argument(
        "--prepare",
        type=date.fromisoformat,
        metavar="DATE",
        help="Move Latest Changes into a new release section dated YYYY-MM-DD.",
    )
    args = parser.parse_args()
    print(
        release_notes(
            path=Path("release-notes.md"), version=args.version, prepare=args.prepare
        )
    )
