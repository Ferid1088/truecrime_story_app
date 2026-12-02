"""The narrative style of a case: which agents tell its English story (config language_pipeline.narrative_styles)."""

from __future__ import annotations

from app.core.ai_config import ai_config
from app.db.models import Case


def styled(case: Case, agent: str) -> str:
    """The agent of the case's narrative style that takes the place of the base `agent` (the agent itself when the style has none)."""
    return ai_config.language_pipeline.styled_agent(case.narrative_style, agent)
