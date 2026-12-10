"""The film inspector's answer, validated. An answer that does not fit is an error and fails the
stage; nothing is repaired and nothing is asked again."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, field_validator

FILM_SCORES = ("native_naturalness", "spoken_quality", "narrative_flow", "engagement")


class FilmItem(BaseModel):
    """One listening problem the film inspector found."""

    id: int
    severity: Literal["high", "medium", "low"]
    kind: Literal["native", "spoken", "flow", "engagement", "repetition", "selection", "ending",
                  "production"]
    act: str = ""
    quote: str = ""
    problem: str
    instruction: str

    @field_validator("act", "quote", mode="before")
    @classmethod
    def _blank(cls, value):
        return "" if value is None else str(value)


class FilmInspection(BaseModel):
    verdict: Literal["pass", "revise"]
    scores: dict[str, int]
    items: list[FilmItem]
    summary: str

    @field_validator("scores")
    @classmethod
    def _scores(cls, scores: dict[str, int]) -> dict[str, int]:
        missing = set(FILM_SCORES) - set(scores)
        if missing:
            raise ValueError(f"scores missing: {sorted(missing)}")
        if not all(0 <= v <= 100 for v in scores.values()):
            raise ValueError("scores must be 0-100")
        return scores
