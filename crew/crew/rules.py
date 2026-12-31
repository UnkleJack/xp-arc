"""Folders that are counted as one group and skipped, and why."""

import os
from pathlib import Path

BY_NAME = {
    "node_modules": "downloaded code library",
    "site-packages": "downloaded code library",
    ".venv": "downloaded code library",
    "venv": "downloaded code library",
    "__pycache__": "files Python makes for itself",
    ".git": "git history",
}


def skip_reason(folder: Path) -> str | None:
    if folder.name in BY_NAME:
        return BY_NAME[folder.name]
    # Git history that was renamed, such as ".git.OFF".
    # os.path answers False for a locked folder; Path.is_file raises on Python 3.11.
    if (
        os.path.isfile(folder / "HEAD")
        and os.path.isdir(folder / "objects")
        and os.path.isdir(folder / "refs")
    ):
        return "git history"
    return None
