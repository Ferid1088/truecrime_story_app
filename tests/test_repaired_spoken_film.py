"""A repaired spoken version (gender or grammar repair of a finished film's text) is filmed as it is: a job can be told which spoken version to use, and the voice stages find the parent's direction and takes
for every sentence that did not change, so only the corrected places are directed and paid again."""

import asyncio
import json
import subprocess

import pytest
from factories import make_story_version
from test_autopilot_runner import case  # noqa: F401  (fixture)

from app.core.ai_config import ai_config
from app.db.models import DocumentaryJob, VoicePerformance
from app.documentary import film_integrity
from app.documentary import jobs as J
from app.documentary.spoken_lineage import ancestors, parent_id
from app.providers.voice import VoiceRequest

TURNS = {"perspective": {"turns": 3, "roles": {}, "paragraphs": {}}}


def spoken(db, case, final, text, **kw):
    version = make_story_version(db, case, kind="spoken", language="de", master_version_id=final.id, **kw)
    version.story_text = text
    db.commit()
    return version


@pytest.fixture
def films(db_session, case, monkeypatch):
    monkeypatch.setattr(film_integrity, "assert_clean", lambda *a, **k: None)
    monkeypatch.setattr(ai_config.audiodrama_settings().film_adaptation, "languages", ["de"])
    final = make_story_version(db_session, case, kind="final", language="en")
    old = spoken(db_session, case, final, "Der Richter kam. Er sprach.", narrative_structure=json.dumps(TURNS))
    return final, old


def repaired(db, case, final, parent, key, value, text="Die Richterin kam. Sie sprach."):
    return spoken(db, case, final, text, narrative_structure=json.dumps({**TURNS, key: value}))


def test_a_job_is_made_for_the_given_spoken_version_and_says_so(db_session, case, films):
    final, old = films
    fixed = repaired(db_session, case, final, old, "grammar_reviewed_from_version_id", old.id)
    job = J.create_job(db_session, case, final, ["de"], "full", None, "publish", spoken_version_id=fixed.id)
    assert job.spoken_version_id == fixed.id and J.job_dict(job)["spoken_version_id"] == fixed.id
    assert J.create_job(db_session, case, final, ["de"], "full", None, "publish").spoken_version_id is None


@pytest.mark.parametrize("change,message", [({"language": "fr"}, "no spoken version of this film in de"), ({"kind": "final"}, "no spoken version"), ({"master_version_id": None}, "no spoken version"),
                                            ({"status": "archived"}, "archived"), ({"narrative_structure": "{}"}, "no first-person turns")])
def test_a_given_version_that_is_no_finished_spoken_text_of_this_film_is_refused(db_session, case, films, change, message):
    final, old = films
    for key, value in change.items():
        setattr(old, key, value)
    db_session.commit()
    with pytest.raises(ValueError, match=message):
        J.create_job(db_session, case, final, ["de"], "full", None, "publish", spoken_version_id=old.id)
    assert db_session.query(DocumentaryJob).filter_by(case_id=case.id).count() == 0


def test_the_film_gate_still_judges_a_given_version(db_session, case, films, monkeypatch):
    final, old = films

    def refuse(*args, **kwargs):
        raise film_integrity.DisclosureMissing("no disclosure")

    monkeypatch.setattr(film_integrity, "assert_clean", refuse)
    with pytest.raises(film_integrity.DisclosureMissing):
        J.create_job(db_session, case, final, ["de"], "full", None, "publish", spoken_version_id=old.id)


def test_the_lineage_of_a_repair_of_a_repair_reaches_the_first_version(db_session, case, films):
    final, old = films
    gender = repaired(db_session, case, final, old, "gender_repair", {"from": old.id})
    grammar = repaired(db_session, case, final, gender, "grammar_reviewed_from_version_id", gender.id)
    assert parent_id(old) is None and parent_id(gender) == old.id and parent_id(grammar) == gender.id
    assert [v.id for v in ancestors(db_session, grammar)] == [gender.id, old.id]


def test_the_voice_direction_of_the_parent_is_the_start_of_a_repaired_version(db_session, case, films):
    from app.agents.voice_performance import VoicePerformanceDirector

    final, old = films
    beats = [{"beat_id": "full", "paragraphs": [[{"speech": "Der Richter kam.", "display": "Der Richter kam.", "tts": "[calm] Der Richter kam.", "level": 1, "directed": True, "raw": "[calm] Der Richter kam."},
                                                 {"speech": "Er sprach.", "display": "Er sprach.", "tts": "Er sprach.", "level": 1, "directed": True, "raw": "Er sprach."}]]}]
    db_session.add(VoicePerformance(case_id=case.id, story_version_id=old.id, language="de", status="ready", version=3,
                                    performance_json=json.dumps({"arc_raw": {"full": {}}, "beats": beats}), validation_json="{}"))
    db_session.commit()
    fixed = repaired(db_session, case, final, old, "grammar_reviewed_from_version_id", old.id, text="Der Richter kam. Er sprach.")
    row = asyncio.run(VoicePerformanceDirector().create(db_session, case, fixed, {"beats": [{"id": "full", "purpose": "timeline"}]}))
    assert row.story_version_id == fixed.id and row.version == 1
    sentences = [s for p in json.loads(row.performance_json)["beats"][0]["paragraphs"] for s in p]
    assert [s["directed"] for s in sentences] == [True, True] and sentences[0]["raw"] == "[calm] Der Richter kam."


class NoVoice:
    async def synthesize(self, request):
        raise AssertionError("a take that exists is never paid again")


def test_a_take_of_the_parent_is_found_by_its_content_and_not_paid_again(db_session, case, films, tmp_path):
    from app.documentary.voice_render import VoiceRenderer

    renderer = VoiceRenderer(provider=NoVoice(), use_asr=False)
    request = VoiceRequest(text="Er sprach.", voice_id="v", model_id="m", settings={}, previous_text="a", next_text="b")
    parent, child = tmp_path / "v1" / "blocks", tmp_path / "v2" / "blocks"
    parent.mkdir(parents=True)
    child.mkdir(parents=True)
    key = renderer.cache_key(request, ai_config.voice.elevenlabs.output_format)
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "anullsrc=r=24000:cl=mono", "-t", "0.5", str(parent / f"DE_B01_g01_01__{key}.mp3")], check=True)
    (parent / f"DE_B01_g01_01__{key}.json").write_text(json.dumps({"alignment": {"characters": ["E"], "starts": [0.0], "ends": [0.1]}, "character_cost": 10}), encoding="utf-8")
    renderer.parent_blocks = [parent]
    take = asyncio.run(renderer._take({"block_id": "DE_B01_g01_09"}, request, child, "de"))
    assert take["cache_hit"] is True and take["character_cost"] is None
