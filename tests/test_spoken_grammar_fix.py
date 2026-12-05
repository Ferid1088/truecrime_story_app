"""Owner decision 2026-12-05: a cheap model proofreads the grammar of every spoken version once; a fix that changes too much, touches a digit or loses a name is not taken."""

import asyncio

from test_spoken_audio import SpokenGen, _narrate  # noqa: F401  (the spoken tests' fake provider and runner)

from app.core.ai_config import ai_config
from app.documentary.spoken import grammar_fix_problem


def test_a_small_grammar_fix_is_taken_and_a_big_rewrite_a_digit_change_and_a_lost_name_are_not():
    before = "Sarah went to Sutton on 8 March and she meet Gemma Watts there in the evening, and they talked about the weekend for a long while after dinner."
    assert grammar_fix_problem(before, before.replace("she meet", "she met"), "en") is None
    assert "changed" in grammar_fix_problem(before, "Sarah traveled somewhere that evening and talked with somebody she knew a long time.", "en")
    assert grammar_fix_problem(before, before.replace("8 March", "9 March"), "en") == "touched a digit"
    assert grammar_fix_problem(before, before.replace("Gemma Watts", "her friend"), "en") == "lost a name"
    assert grammar_fix_problem(before, "", "en") == "empty"


def test_the_grammar_pass_is_on_in_config_and_runs_on_the_cheap_model_of_its_own_role():
    assert ai_config.spoken.grammar_fix is True and ai_config.spoken.grammar_max_changed_share <= 0.2
    assert ai_config.alias_for("spoken_grammar_fixer") == "writer" and ai_config.model_for("spoken_grammar_fixer") == ai_config.model_for("language_draft_writer")


class FixesOneWord(SpokenGen):
    def proofread(self, text):
        return text.replace("walked to", "went to", 1)


class RewritesEverything(SpokenGen):
    def proofread(self, text):
        return text.replace("walked to the old house", "strolled over to the big building")


def test_the_proofreaders_fix_reaches_the_version_and_is_recorded(db_session, monkeypatch):
    case, master, version = _narrate(db_session, monkeypatch, FixesOneWord())
    import json

    grammar = json.loads(version.critic_notes)["spoken"]["grammar"]
    assert version.story_text.count("went to") == 1 and grammar["changed"] == ["B01"] and grammar["kept_original"] == {}


def test_a_proofreader_that_rewrites_instead_of_fixing_changes_nothing_and_the_version_says_so(db_session, monkeypatch):
    case, master, version = _narrate(db_session, monkeypatch, RewritesEverything())
    import json

    grammar = json.loads(version.critic_notes)["spoken"]["grammar"]
    assert "strolled" not in version.story_text and grammar["changed"] == [] and len(grammar["kept_original"]) == 5
