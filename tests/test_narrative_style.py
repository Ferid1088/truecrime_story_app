"""The narrative style of a case: the riddle (Agatha Christie) for new cases, the earlier documentary style for the cases made before it,
and the owner rule that only solved cases are produced."""

from __future__ import annotations

from string import Formatter

from app.autopilot import production
from app.core.ai_config import ai_config
from app.core.prompts import prompt
from app.db.models import Case
from app.language_pipeline.materials import SharedMaterial
from app.language_pipeline.narrative_style import styled


def _case(db, title, **kw) -> Case:
    case = Case(canonical_title=title, slug=title.lower().replace(" ", "-"), language="en", **kw)
    db.add(case)
    db.commit()
    return case


def _fields(text: str) -> set[str]:
    return {name for _, name, _, _ in Formatter().parse(text) if name}


def test_a_new_case_gets_the_default_style_and_an_earlier_case_keeps_the_documentary_one(db_session):
    new = _case(db_session, "New Case")
    assert new.narrative_style == ai_config.language_pipeline.default_narrative_style == "christie"
    old = _case(db_session, "Old Case", narrative_style="documentary")
    assert styled(old, "language.draft") == "language.draft"
    assert styled(new, "language.draft") == "language.draft.christie"
    assert styled(new, "language.fidelity") == "language.fidelity"          # an agent the style does not replace stays


def test_every_styled_prompt_takes_the_same_placeholders_as_the_prompt_it_replaces_and_opens_with_the_persona():
    for style, table in ai_config.language_pipeline.narrative_styles.items():
        for base, replacement in table.items():
            base_prompt, new_prompt = prompt(ai_config.agents[base].prompt), prompt(ai_config.agents[replacement].prompt)
            assert _fields(new_prompt) == _fields(base_prompt), (style, replacement)
            assert ai_config.agents[replacement].role == ai_config.agents[base].role
            assert ai_config.agents[replacement].output == ai_config.agents[base].output
    assert prompt("language_pipeline/christie/draft_writer").startswith("You are Agatha Christie, and you write true-crime stories")
    assert "virtual Agatha Christie inspector" in prompt("language_pipeline/christie/inspector")


def test_the_riddle_rules_are_in_every_writer_and_the_design(db_session):
    for name in ("language_pipeline/christie/draft_writer", "language_pipeline/christie/rewrite_writer", "language_pipeline/christie/final_writer"):
        text = prompt(name)
        assert "THE RIDDLE" in text and "Fair play" in text and "resolved_loops" in text
    design = prompt("agents/story/design_christie")
    assert "4 to 6 different questions" in design and "THE OUTCOME IS WITHHELD" in design


def test_the_inspector_reads_the_questions_each_act_opens_and_answers():
    plan = {"acts": [{"id": "act1", "title": "A", "purpose": "p", "open_loops": ["Who called?"], "resolved_loops": []},
                     {"id": "act2", "title": "B", "purpose": "q", "resolved_loops": ["Who called?"]}]}
    material = SharedMaterial(case_id=1, plan_id=1, plan=plan, pack={}, draft_pack={}, fingerprint="x")
    acts = material.inspector_plan_view()["acts"]
    assert acts[0]["open_loops"] == ["Who called?"] and acts[1]["resolved_loops"] == ["Who called?"]


def test_only_a_solved_case_can_start_the_autopilot(db_session):
    solved = _case(db_session, "Solved Case", resolution_status="SOLVED")
    unsolved = _case(db_session, "Unsolved Case", resolution_status="UNSOLVED")
    assert not any("not worked on" in r for r in production.blockers(db_session, solved))
    reasons = production.blockers(db_session, unsolved)
    assert any("UNSOLVED" in r and "not worked on" in r for r in reasons)
    assert any("UNKNOWN" in r for r in production.blockers(db_session, _case(db_session, "Unknown Case")))


def test_the_shape_of_the_story_is_in_the_design_the_writers_and_the_inspector():
    design = prompt("agents/story/design_christie")
    assert "THE SHAPE OF THE STORY" in design and "critical_moment" in design and "Back to the beginning" in design
    for name in ("language_pipeline/christie/draft_writer", "language_pipeline/christie/rewrite_writer", "language_pipeline/christie/final_writer"):
        text = prompt(name)
        assert "The shape of the story" in text and "first responders" in text and "unsurvivable" in text
    inspector = prompt("language_pipeline/christie/inspector")
    assert "first responders" in inspector and "goes back to the first alarm" in inspector
