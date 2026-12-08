from __future__ import annotations

import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.shortform.character import plan as P
from app.shortform.character import render as R
from app.shortform.character.rubric import Candidate, Rubric
from app.shortform.character.selection import choose, windows
from app.shortform.character.settings import settings
from app.shortform.character.timeline import Role, SpeakerTimeline, Turn, from_drama

NARRATOR = settings().narrator_key


def narrator(i: int, start: float, seconds: float, text: str) -> Turn:
    return Turn(f"L{i:03d}", NARRATOR, "narrator", "Bill", text, start, start + seconds)


def character(i: int, start: float, seconds: float, text: str, role: str = "officer", tone: str = "uneasy") -> Turn:
    return Turn(f"L{i:03d}", role, "character", "Dan", text, start, start + seconds, tone, "performed_reading", hesitations=2)


def timeline(turns: list[Turn], visual: bool = False) -> SpeakerTimeline:
    return SpeakerTimeline("en", "/none.mp3", turns, [Role(NARRATOR, "Bill", "narrator"), Role("officer", "Dan", "character", ["officer"]), Role("mother", "Lil", "character", ["mother"])], [], visual)


OFFICER = "We found arms and a head under a metal sheet, and I knew we had a long search ahead of us."
MOTHER = "I lost my daughter and I am broken by it, and I do not know how to say more than that today."


def story() -> SpeakerTimeline:
    return timeline([
        narrator(1, 5, 10, "A dog had uncovered a bone in the field. The officer described the search."),
        character(2, 16, 12, OFFICER),
        narrator(3, 29, 14, "There was nothing she wore to give them a name. And how long had she been there?"),
        narrator(4, 44, 10, "Her family had lost a daughter. The mother tried to put it into words."),
        character(5, 55, 14, MOTHER, "mother"),
        narrator(6, 70, 12, "She was thirty-eight and had two children. Where had she gone after that evening?"),
    ])


def test_config_holds_the_ten_criteria_the_nine_invitations_and_the_weights_add_up() -> None:
    cfg = settings()
    assert len(cfg.score.weights) == 10 and abs(sum(cfg.score.weights.values()) - 1) < 1e-6
    assert set(cfg.cta) >= {"en", "de", "es", "tr", "fr", "it", "pt", "ar", "fa"} and set(cfg.labels["disclosure"]) == set(cfg.cta)


def test_a_decorative_or_third_person_turn_is_no_character_contribution() -> None:
    rubric = Rubric(story())
    assert rubric.meaningful(character(9, 0, 3, "Yes, that is right.")) == 0.0
    assert rubric.meaningful(character(9, 0, 9, "The officers searched the field for several hours that day and then they left again.")) == 0.0
    assert rubric.meaningful(character(9, 0, 12, OFFICER)) > 0.5


def test_hard_rule_no_character_means_rejected() -> None:
    tl = story()
    only_narrator = Rubric(tl).score(Candidate([tl.turns[2], tl.turns[3]], 2, 3))
    assert only_narrator.scores["character_contribution"] == 0.0
    assert any(r.startswith("hard rule") for r in only_narrator.rejected)


def test_generic_opening_scores_zero_hook() -> None:
    tl = timeline([narrator(1, 0, 10, "This story is based on a real case."), character(2, 11, 12, OFFICER)])
    assert Rubric(tl).hook_strength(Candidate(tl.turns, 0, 1))[0] == 0.0


def test_windows_never_cut_a_turn_and_keep_the_bounds() -> None:
    cfg = settings()
    for c in windows(story()):
        assert cfg.seconds.min <= c.seconds <= cfg.seconds.max and c.characters


def test_chosen_shorts_share_no_turn_and_a_shortfall_is_flagged_not_filled() -> None:
    selection = choose(story())
    ids = [c.ids() for c in selection.chosen]
    assert selection.chosen and all(a.isdisjoint(b) for i, a in enumerate(ids) for b in ids[i + 1:])
    assert len(selection.chosen) < selection.requested
    assert selection.shortfall == selection.requested - len(selection.chosen)
    assert any("nothing was made up" in f for f in selection.flags)


def test_a_documentary_without_speaker_metadata_yields_nothing_and_says_so() -> None:
    single = timeline([narrator(i, i * 15, 14, "The search went on in the field for days and nobody knew why.") for i in range(1, 8)])
    selection = choose(single)
    assert selection.chosen == [] and any("no speaker metadata" in f for f in selection.flags)


def test_near_duplicate_sequences_are_not_both_chosen() -> None:
    twin = [narrator(1, 0, 10, "The officer described the search."), character(2, 11, 12, OFFICER), narrator(3, 24, 10, "Nothing was found."),
            narrator(4, 40, 10, "The officer described the search."), character(5, 51, 12, OFFICER), narrator(6, 64, 10, "Nothing was found.")]
    chosen = choose(timeline(twin)).chosen
    assert len(chosen) == 1


def test_plan_writes_only_the_invitation_and_labels_every_speaker() -> None:
    tl = story()
    selection = choose(tl)
    plan = P.plan_of("c1", selection.chosen[0], tl)
    assert plan.generated_narration == [settings().cta["en"]]
    assert set(plan.labels) == set(plan.turn_ids) and plan.source_labels[next(t for t in plan.turn_ids if tl.turn(t).kind == "character")] == settings().labels["performed"]["en"]
    assert any("no visual timeline" in f for f in plan.flags)
    assert plan.visual["mode"] == "placeholder"


def test_derivation_keeps_the_turns_and_refuses_other_speakers() -> None:
    tl = story()
    plan = P.plan_of("c1", choose(tl).chosen[0], tl)
    german = SpeakerTimeline("de", "/de.mp3", [Turn(**{**t.__dict__, "start": t.start + 3, "end": t.end + 3, "voice": "Hans" if t.kind == "character" else t.voice}) for t in tl.turns], tl.cast)
    derived = P.derive(plan, german)
    assert derived.turn_ids == plan.turn_ids and derived.cta == settings().cta["de"] and derived.start == plan.start + 3
    assert any("voice identity" in f for f in derived.flags)
    swapped = SpeakerTimeline("de", "/de.mp3", [Turn(**{**t.__dict__, "kind": "narrator"}) if t.kind == "character" else t for t in tl.turns], tl.cast)
    with pytest.raises(P.DerivationError):
        P.derive(plan, swapped)


def test_audio_is_cut_without_a_word_of_the_neighbouring_turns() -> None:
    tl = story()
    plan = P.plan_of("c1", choose(tl).chosen[0], tl)
    start, end = R.bounds(plan, tl)
    first, last = tl.turn(plan.turn_ids[0]), tl.turn(plan.turn_ids[-1])
    before, after = tl.turns.index(first) - 1, tl.turns.index(last) + 1
    assert start >= (tl.turns[before].end if before >= 0 else 0) and end <= (tl.turns[after].start if after < len(tl.turns) else end)


def test_from_drama_reads_real_placement_times_and_the_cast() -> None:
    narrator_c = SimpleNamespace(is_narrator=True, voice_name="Bill", key=NARRATOR)
    officer_c = SimpleNamespace(is_narrator=False, voice_name="Dan", key="officer")
    lines = [SimpleNamespace(id="L001", speaker=NARRATOR, text="Intro.", tone="calm", performance_text="Intro."),
             SimpleNamespace(id="L002", speaker="officer", text=OFFICER, tone="measured", performance_text="Er… " + OFFICER)]
    script = SimpleNamespace(scenes=[SimpleNamespace(id="S1", items=lines)], characters={NARRATOR: narrator_c, "officer": officer_c})
    report = {"placements": [{"line_id": "L002", "speech_at": 10.0, "entering_end": 22.0, "holder_end": 9.0}]}
    tl = from_drama(script, report, {"L001": 4.0, "L002": 12.0}, {"roles": [{"role": "officer", "introduction": {"tokens": ["Officer"]}}]}, "/m.mp3", "en")
    assert [(t.id, t.start, t.end, t.kind) for t in tl.turns] == [("L001", 5.0, 9.0, "narrator"), ("L002", 10.0, 22.0, "character")]
    assert tl.turns[1].hesitations == 2 and tl.role("officer").tokens == ["officer"] and tl.has_speakers()


def test_the_existing_shorts_path_does_not_depend_on_the_character_module() -> None:
    for path in Path("app/shortform").glob("*.py"):
        assert not re.search(r"shortform\.character|from app\.shortform import character", path.read_text(encoding="utf-8")), path.name
