from datetime import date
from pathlib import Path

import pytest

from scripts.release_notes import release_notes


def test_prepare_and_read_release_notes(tmp_path: Path):
    path = tmp_path / "release-notes.md"
    latest = "# Release Notes\n\n## Latest Changes\n"
    changes = "### Features\n\n* Add coverage reports."
    previous = "## 0.0.1 (2026-12-01)\n\n* Initial release."
    path.write_text(f"{latest}\n{changes}\n\n{previous}\n")

    release_notes(path=path, version="0.0.2", prepare=date(2026, 12, 4))

    assert (
        path.read_text()
        == f"{latest}\n## 0.0.2 (2026-12-04)\n\n{changes}\n\n{previous}\n"
    )
    assert release_notes(path=path, version="0.0.2") == changes
    assert release_notes(path=path, version="0.0.1") == "* Initial release."
    with pytest.raises(ValueError, match="already exist"):
        release_notes(path=path, version="0.0.2", prepare=date(2026, 12, 4))


def test_empty_latest_changes(tmp_path: Path):
    path = tmp_path / "release-notes.md"
    content = "# Release Notes\n\n## Latest Changes\n\n## 0.0.1 (2026-12-01)\n\n* Initial release.\n"
    path.write_text(content)

    with pytest.raises(ValueError, match="empty"):
        release_notes(path=path, version="0.0.2", prepare=date(2026, 12, 4))
    assert path.read_text() == content
