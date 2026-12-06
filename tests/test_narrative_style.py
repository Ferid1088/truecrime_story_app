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


# ---- the Poirot structure (owner decision 2026-12-05) -----------------------------------------------------------------------------------------------

def _plan(**changes):
    plan = {"central_question": "What lay under the metal sheet?", "last_answer": "Who put it there and why.",
            "withheld_names": [{"name": "Sarah Mayhew", "role": "victim", "reveal_act": "act2"},
                               {"name": "Gemma Watts", "role": "culprit", "reveal_act": "act5"}],
            "acts": [{"id": f"act{i}", "target_words": 1000, "open_loops": [f"question {i}.1", f"question {i}.2", f"question {i}.3"], "resolved_loops": []} for i in range(1, 6)]}
    plan["acts"][4]["resolved_loops"] = ["What lay under the metal sheet?"]
    plan.update(changes)
    return plan


def test_a_plan_with_the_poirot_structure_has_no_issue_and_each_lack_is_named():
    from app.language_pipeline.riddle import plan_issues

    assert plan_issues(_plan(), solved=True) == []
    assert any("central_question" in i for i in plan_issues(_plan(central_question=""), True))
    early = _plan(withheld_names=[{"name": "Sarah Mayhew", "role": "victim", "reveal_act": "act1"}, {"name": "Gemma Watts", "role": "culprit", "reveal_act": "act2"}])
    issues = plan_issues(early, True)
    assert any("victim" in i for i in issues) and any("culprit" in i and "70%" in i for i in issues)
    assert any("no culprit" in i for i in plan_issues(_plan(withheld_names=[{"name": "Sarah Mayhew", "role": "victim", "reveal_act": "act2"}]), True))
    assert not any("no culprit" in i for i in plan_issues(_plan(withheld_names=[{"name": "Sarah Mayhew", "role": "victim", "reveal_act": "act2"}]), False))
    unanswered = _plan()
    unanswered["acts"][4]["resolved_loops"] = []
    assert any("central_question" in i for i in plan_issues(unanswered, True))
    closed = _plan()
    closed["acts"][1]["open_loops"] = []
    assert any("act2 opens no question" in i for i in plan_issues(closed, True))
    thin = _plan()
    for act in thin["acts"]:
        act["open_loops"] = act["open_loops"][:1]
    assert any("questions are open" in i for i in plan_issues(thin, True))          # one question at a time is not enough: at least three stay open


def test_a_name_before_its_reveal_act_is_counted_as_a_leak():
    from app.language_pipeline.riddle import name_leaks

    text = "[[ACT:act1]]\nA woman was found. Sarah Mayhew had been missing.\n\n[[ACT:act2]]\nSarah Mayhew was thirty-eight.\n\n[[ACT:act3]]\nGemma Watts came in.\n\n[[ACT:act5]]\nGemma Watts spoke."
    leaks = name_leaks(_plan(), text)
    assert len(leaks) == 2 and "Sarah Mayhew (victim) is named in act1" in leaks[0] and "Gemma Watts (culprit) is named in act3" in leaks[1]


def test_the_poirot_craft_is_in_the_plan_the_writers_the_inspector_and_the_spoken_writer():
    from app.core.prompts import prompt
    from app.documentary.spoken import writer_system_prompt

    for name in ("agents/story/design_christie", "language_pipeline/christie/draft_writer", "language_pipeline/christie/rewrite_writer",
                 "language_pipeline/christie/final_writer", "language_pipeline/christie/inspector"):
        assert "POIROT" in prompt(name), name
    for craft in ("SEVERAL QUESTIONS AT ONCE", "THE LIST OF WHAT NOBODY CAN EXPLAIN", "THE OBVIOUS READING FIRST", "THE CLUE IN PLAIN SIGHT"):
        assert craft in prompt("language_pipeline/christie/draft_writer"), craft
    assert "Several questions at once" in prompt("agents/story/design_christie") and "Keep several questions alive" in prompt("documentary/spoken/christie_block")
    assert "withheld_names" in prompt("agents/story/design_christie") and "deterministic_findings" in prompt("language_pipeline/christie/inspector")
    assert "THE STORY HAS A RIDDLE" in writer_system_prompt("de", "christie") and "THE STORY HAS A RIDDLE" not in writer_system_prompt("de", "documentary")


def test_the_story_director_limits_its_reasoning_so_that_the_plan_is_not_an_empty_completion():
    """claude-sonnet-5-5 spent the whole 28000-token answer budget of the story director on reasoning twice in a row (case 448, 2026-12-06: 'APIMaster returned an
    empty completion', 56000 output tokens paid, then the plan came from the cheaper fallback model). With the reasoning effort set the same plan is answered in 26000 tokens."""
    settings = ai_config.generation_for("story_director")
    assert settings.reasoning_effort in ("low", "medium") and settings.max_tokens >= 40000


def test_a_withheld_name_that_stands_too_early_fails_the_reveal_names_gate():
    from types import SimpleNamespace

    from app.language_pipeline.gates import GateResult, FinalGates

    plan = {"acts": [{"id": "act1"}, {"id": "act2"}, {"id": "act3"}],
            "withheld_names": [{"name": "Gemma Watts", "role": "culprit", "reveal_act": "act3"}]}
    material = SimpleNamespace(plan=plan)
    early, fine = GateResult(), GateResult()
    FinalGates._reveal_names(early, material, "[[ACT:act1]]\nA flat.\n\n[[ACT:act2]]\nWatts was already there.\n\n[[ACT:act3]]\nGemma Watts spoke.")
    FinalGates._reveal_names(fine, material, "[[ACT:act1]]\nA flat.\n\n[[ACT:act2]]\nA woman was already there.\n\n[[ACT:act3]]\nGemma Watts spoke.")
    assert early.failures and early.failures[0]["gate"] == "reveal_names" and "act2" in early.failures[0]["problem"]
    assert fine.passed and fine.reports["reveal_names"]["pass"]
