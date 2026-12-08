"""Every prompt that writes story text tells the writer that filler is not allowed."""

from __future__ import annotations

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent / "prompts" / "language_pipeline"
WRITERS = [ROOT / "draft_writer.md", *sorted(ROOT.glob("*/final_writer.md")), *sorted(ROOT.glob("*/rewrite_writer.md"))]


def test_the_writer_prompts_are_all_found():
    assert len(WRITERS) == 19            # the draft writer and the final and rewrite writers of the eight languages (Persian is off), and the three of the Christie style


@pytest.mark.parametrize("path", WRITERS, ids=lambda p: str(p.relative_to(ROOT)))
def test_a_writer_prompt_forbids_filler_and_allows_a_repeat_only_on_purpose(path):
    text = path.read_text(encoding="utf-8")
    assert "NO FILLER" in text and "Filler is not allowed" in text
    assert "only in a changed form that adds something" in text
