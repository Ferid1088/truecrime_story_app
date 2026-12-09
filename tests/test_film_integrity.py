"""The two gates over every film's spoken text: the disclosure comes first, and no withheld name is said before the act that reveals it."""

from __future__ import annotations

import json

import pytest
from test_film_perspective import master_and_spoken

from app.agents.story import stored_sections
from app.core.ai_config import ai_config
from app.documentary import film_integrity as FI
from app.documentary.film_integrity import DisclosureMissing, PoirotViolation


def test_every_language_has_a_disclosure_and_the_spoken_text_must_begin_with_it(db_session):
    for language in ["en", *ai_config.audiodrama_settings().film_adaptation.languages]:
        assert "true story" in FI.disclosure("en") and FI.disclosure(language)
    case, master, spoken = master_and_spoken(db_session)
    assert FI.disclosure_issues(spoken, "en")
    saved = FI.ensure_disclosure(db_session, case, master, spoken, "en")
    first = stored_sections(saved)[0]["text"].split("\n\n")[0]
    assert first == FI.disclosure("en")
    assert saved.id != spoken.id and first.startswith(FI.disclosure("en")) and not FI.disclosure_issues(saved, "en")
    assert json.loads(saved.narrative_structure)["blueprint_id"] == json.loads(spoken.narrative_structure)["blueprint_id"]
    counts = lambda v: [len(s["text"].split("\n\n")) for s in stored_sections(v)]           # noqa: E731
    assert counts(saved)[0] == counts(spoken)[0] + 1 and counts(saved)[1:] == counts(spoken)[1:]          # the disclosure is a paragraph of its own
    assert FI.ensure_disclosure(db_session, case, master, saved, "en").id == saved.id
    with pytest.raises(DisclosureMissing, match="no disclosure text"):
        FI.disclosure("xx")


def test_a_withheld_name_before_its_act_is_found_in_every_beat_paragraph_and_after_its_act_it_is_allowed(db_session, monkeypatch):
    case, master, spoken = master_and_spoken(db_session)
    sections = stored_sections(spoken)
    monkeypatch.setattr(FI, "withheld", lambda db, c, struct: ({"sarah": 2, "sansom": 6}, {s["id"]: 1 for s in sections[:3]} | {s["id"]: 6 for s in sections[3:]}))
    assert FI.poirot_issues(db_session, case, spoken) == []
    struct = json.loads(spoken.narrative_structure)
    edit = lambda: setattr(spoken, "story_text", "\n\n".join(x["text"] for x in struct["sections"]))           # noqa: E731
    struct["sections"][1]["text"] = "Paragraph one.\n\nThe bones of Sarah lay under the plate."
    spoken.narrative_structure = json.dumps(struct)
    edit()
    issues = FI.poirot_issues(db_session, case, spoken)
    assert issues and "«sarah» is said before act 2" in issues[0] and issues[0].startswith("B02 paragraph 2")
    struct["sections"][4]["text"] = "Paragraph one.\n\nSansom was arrested."
    spoken.narrative_structure = json.dumps(struct)
    edit()
    assert not any("sansom" in i for i in FI.poirot_issues(db_session, case, spoken))          # beat 5 is in act 6: the culprit may be named
    with pytest.raises(PoirotViolation):
        FI.assert_clean(db_session, case, FI.ensure_disclosure(db_session, case, master, spoken, "en"), "en")


def test_the_opening_the_subtitles_and_the_overlays_are_held_to_the_same_rule(db_session, monkeypatch):
    case, master, spoken = master_and_spoken(db_session)
    monkeypatch.setattr(FI, "withheld", lambda db, c, struct: ({"sarah": 2, "mayhew": 2}, {"B01": 1, "B02": 2}))
    script = {"beats": [{"beat_id": "B01", "start": 12.0, "end": 40.0}, {"beat_id": "B02", "start": 40.0, "end": 80.0}],
              "subtitles": [{"start": 13.0, "text": "A dog found a bone."}, {"start": 50.0, "text": "Sarah was last seen on the bus."}, {"start": 20.0, "text": "Sarah's bones lay under a plate."}],
              "overlays": [{"kind": "label", "start": 15.0, "text": "Sarah Mayhew"}, {"kind": "credit", "start": 15.0, "text": "Sarah Mayhew photo credit"}]}
    problems = FI.script_issues(db_session, case, spoken, script)
    assert any("subtitle at 20s" in p for p in problems) and any("overlay at 15s" in p for p in problems) and not any("at 50s" in p for p in problems) and not any("credit" in p for p in problems)
    from app.db.models import FilmOpening

    db_session.add(FilmOpening(case_id=case.id, language="en", kind="master", story_version_id=spoken.id, version=1, status="valid", opening_json=json.dumps({"hook": "Some of Sarah Mayhew's remains lay under a sheet.", "context": "A dog walker found them."}), validation_json="{}"))
    db_session.commit()
    assert any(p.startswith("opening hook") for p in FI.script_issues(db_session, case, spoken, {"beats": script["beats"]}))
    with pytest.raises(PoirotViolation):
        FI.assert_script_clean(db_session, case, spoken, script)


def test_the_opening_writer_is_refused_a_withheld_name_and_is_not_given_a_title_that_holds_one():
    from app.agents.opening import OpeningWriter
    from app.documentary import opening_block as OB
    from app.documentary.host_story import HostStory

    story = HostStory(case_title="Murder of Sarah Mayhew", central_question="?", language="en", acts=())
    issues = OB.opening_issues({"hook": "Some of Sarah Mayhew's remains lay beneath a metal sheet.", "context": "A dog walker made the discovery in a field in the south of the city."}, story, "en", withheld={"sarah": 2, "mayhew": 2})
    assert any(i["type"] == "names_before_reveal" and "act 2" in i["fix"] for i in issues)
    assert not any(i["type"] == "names_before_reveal" for i in OB.opening_issues({"hook": "A metal sheet covered some of the remains.", "context": "A dog walker made the discovery in a field in the south of the city."}, story, "en", withheld={"sarah": 2}))
    assert OpeningWriter._label(story, {"sarah": 2}) == "the case" and OpeningWriter._label(story, {"smith": 2}) == "Murder of Sarah Mayhew"
    with pytest.raises(PoirotViolation):
        OpeningWriter._gate(issues)
