"""The folder of a language's covers."""

from __future__ import annotations

from pathlib import Path

from app.documentary import storage


def covers_dir(case_id: int, language: str) -> Path:
    d = storage.case_dir(case_id) / "covers" / language
    d.mkdir(parents=True, exist_ok=True)
    return d
