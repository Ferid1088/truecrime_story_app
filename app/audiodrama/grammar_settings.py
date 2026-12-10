"""The settings of the grammar review of a film's spoken text (config `audiodrama.grammar_review`)."""

from __future__ import annotations

from pydantic import BaseModel, Field


class GrammarGateSettings(BaseModel):
    """Whether the adaptation's repair loop also asks the grammar review, and for which languages."""

    enabled: bool
    languages: list[str]


class GrammarReviewSettings(BaseModel):
    """`chunk_beats` beats per model call; `problem_types` is the closed list a finding names; a finding below `min_confidence_report` is the reviewer's own doubt and is not reported, one below `min_confidence_gate` does not stop an adaptation, below `min_confidence_repair` it is not applied
    by a repair; a snippet is at most `max_snippet_words` words and at most `max_changed_words` of its words may disappear (a grammar fix is minimal); `instructions` is the grammar checklist of each language."""

    chunk_beats: int = Field(ge=1)
    problem_types: list[str]
    min_confidence_report: float = Field(ge=0, le=1)
    min_confidence_gate: float = Field(ge=0, le=1)
    min_confidence_repair: float = Field(ge=0, le=1)
    max_snippet_words: int = Field(ge=1)
    max_changed_words: int = Field(ge=1)
    gate: GrammarGateSettings
    instructions: dict[str, str]
