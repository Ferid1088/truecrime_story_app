"""The owner's title rules (2026-12-10): words that hurt reach and ads are blocked by code in every language with the safe words named; the victim's name (or a known serial killer's) may stand in a title,
cover text and Short title; the prompts carry the rules and the other languages ADAPT the released English texts."""

import asyncio
import json

import pytest
from test_text_gate import review  # noqa: F401
from test_theme_gate import RESULT, Models  # noqa: F401

from app.core.ai_config import ai_config
from app.core.prompts import prompt
from app.covers import text_gate as TG
from app.covers import theme_gate as TH
from app.covers import title_rules as TR
from app.db.models import Source
from app.naming import gates as G
from app.providers.generation.base import GenerationResult
from app.publishing import hook_titles as HT
from app.shortform import pack as PK


@pytest.mark.parametrize("language,text", [
    ("en", "Did the rape lead to her death?"), ("en", "The sexual secret of a small town"), ("en", "She was raped at seventeen"),
    ("de", "Vergewaltigt und verschwunden"), ("de", "Das sexuelle Geheimnis"), ("es", "La violación de Ana"), ("es", "El sexo y la muerte"),
    ("it", "Lo stupro di Anna"), ("fr", "Le viol de la jeune Anna"), ("pt", "O estupro de Ana"), ("tr", "Tecavüz ve cinayet"), ("ar", "اغتصاب وقتل"),
])
def test_a_discouraged_word_is_found_in_every_language(language, text):
    assert TR.discouraged(text, language) and TR.refusal(text, language)


@pytest.mark.parametrize("language,text", [
    ("en", "Grape harvest, Essex, a sextet and an assault"), ("en", "The affair and the double life of Sarah Mayhew"), ("de", "Die heimliche Affäre"),
    ("es", "El sexto aviso y la violencia"), ("fr", "La violence et le violon"), ("it", "Il sesto giorno"), ("ar", "الجنسية الأمريكية"), ("pt", "A violência e o violão"),
])
def test_safe_words_and_look_alikes_pass(language, text):
    assert TR.refusal(text, language) is None


def test_the_refusal_names_the_word_and_the_safe_alternatives():
    reason = TR.refusal("Did the rape lead to her murder?", "en")
    assert "rape" in reason and "assault" in reason and "abused" in reason
    assert "affair" in TR.refusal("The sex scandal", "en") and "Affäre" in TR.refusal("Sex und Mord", "de")


def test_every_language_of_the_creative_pack_has_a_list_with_safe_words():
    lists = ai_config.creative_pack.title_rules.discouraged_words
    assert set(ai_config.creative_pack.languages) <= set(lists)
    assert all(any(e.use for e in lists[code]) for code in ai_config.creative_pack.languages)


def test_a_film_title_with_a_discouraged_word_fails_the_title_gates():
    assert "discouraged" in G.gate_discouraged("Did the rape of the girl lead to murder in the quiet town", "en")
    assert G.gate_discouraged("Did the affair of Sarah Mayhew lead to murder in the quiet town", "en") is None


def test_the_pack_reports_a_discouraged_word_in_a_title_and_a_cover_text_but_not_in_the_spoken_text():
    assert [p["type"] for p in PK._item_problems("en", "film", "title", "Did the rape lead to the death of Sarah Mayhew in Kent", kind="words")] == ["discouraged_word"]
    assert [p["type"] for p in PK._item_problems("en", "C1", "cover_text", "Sex, lies and one lonely girl in town", kind="words")] == ["discouraged_word"]
    assert PK._item_problems("en", "C1", "hook", "He raped nobody; the story says assault.") == []


def test_the_victims_name_is_allowed_in_a_title_by_the_switch_and_forbidden_without_it(monkeypatch):
    names = {"Sarah Mayhew"}
    title = "The secret double life of Sarah Mayhew before she vanished"
    assert PK._title_names(names) is None
    assert PK._item_problems("en", "film", "title", title, kind="words", names=PK._title_names(names)) == []
    monkeypatch.setattr(ai_config.creative_pack.title_rules, "victim_name_in_title", False)
    assert PK._title_names(names) == names
    assert [p["type"] for p in PK._item_problems("en", "film", "title", title, kind="words", names=PK._title_names(names))] == ["names_a_person_or_place"]
    assert PK._item_problems("en", "C1", "hook", "She met Sarah Mayhew", names=names)[0]["type"] == "names_a_person_or_place"


def test_a_cover_text_never_holds_a_name_even_when_a_title_may():
    names = {"Sarah Mayhew"}
    assert PK._title_names(names, "cover_text") == names and PK._title_names(names, "title") is None
    cover = "Did a secret affair lead Sarah Mayhew to a fatal door?"
    assert [p["type"] for p in PK._item_problems("en", "film", "cover_text", cover, kind="words", names=PK._title_names(names, "cover_text"))] == ["names_a_person_or_place"]
    assert PK._item_problems("en", "film", "cover_text", "Did a secret affair lead the young woman to a fatal door?", kind="words", names=PK._title_names(names, "cover_text")) == []


def test_a_role_entry_of_the_case_record_is_no_name_in_a_cover_text(db_session, review):  # noqa: F811
    review.people_json = json.dumps(["Unidentified teenage girl (victim)", "Diana Schmidt"])
    assert TR.cover_refusal("A teenage girl and signs of possible abuse", review) is None
    assert "diana" in TR.cover_refusal("What did Diana endure?", review)


def test_the_theme_gate_blocks_a_name_in_a_cover_text_by_code_but_lets_a_title_keep_it(db_session, review, monkeypatch):  # noqa: F811
    monkeypatch.setattr(TH, "story_of", lambda db, case: "story")
    review.people_json = json.dumps(["Sarah Mayhew"])
    db_session.commit()
    made = Models()
    monkeypatch.setattr(TH, "run_agent", made)
    texts = [{"id": "cover_text:long", "kind": "cover_text", "text": "Did a secret affair lead Sarah Mayhew to a fatal door?"},
             {"id": "film_title:film", "kind": "film_title", "text": "The secret double life of Sarah Mayhew before she vanished"},
             {"id": "cover_text:C1", "kind": "cover_text", "text": "Did a secret affair lead the young woman to a fatal door?"}]
    verdicts = asyncio.run(TH.judge(db_session, review, "en", object(), texts))
    assert verdicts["cover_text:long"]["ok"] is False and "sarah" in verdicts["cover_text:long"]["why"].casefold() and "no name" in verdicts["cover_text:long"]["why"]
    assert verdicts["film_title:film"]["ok"] is True and verdicts["cover_text:C1"]["ok"] is True
    assert [t["id"] for name, sent in made.asked if name == "texts_theme_judge" for t in sent["texts"]] == ["film_title:film", "cover_text:C1"]
    assert made.asked[0][1]["name_rule"]["cover_text_names"] is False


def test_a_known_label_of_the_case_makes_the_killers_name_the_title_name(db_session, review, monkeypatch):  # noqa: F811
    assert TR.name_rule(db_session, review)["killer_name_instead"] is False and TR.name_rule(db_session, review)["victim_name_in_title"] is True
    review.aliases_json = json.dumps(["Mountain Killer"])
    assert TR.name_rule(db_session, review)["killer_name_instead"] is True and TR.name_rule(db_session, review)["known_labels"] == ["Mountain Killer"]
    monkeypatch.setattr(ai_config.creative_pack.title_rules, "serial_killer_name_instead", False)
    assert TR.name_rule(db_session, review)["killer_name_instead"] is False


def test_a_wikipedia_source_naming_a_person_of_the_case_is_a_fame_signal(db_session, review):  # noqa: F811
    review.people_json = json.dumps(["Sarah Mayhew", "Samson Raphael"])
    db_session.add_all([Source(case_id=review.id, title="Samson Raphael - Wikipedia", url="https://en.wikipedia.org/wiki/Samson", source_type="web"),
                        Source(case_id=review.id, title="Samson Raphael news", url="https://example.com/a", source_type="web")])
    db_session.commit()
    assert TR.name_rule(db_session, review)["fame_sources"] == ["Samson Raphael - Wikipedia"]


def test_the_theme_gate_refuses_a_discouraged_word_by_code_without_asking_the_judge(db_session, review, monkeypatch):  # noqa: F811
    monkeypatch.setattr(TH, "story_of", lambda db, case: "He had an affair and she betrayed him.")
    made = Models()
    monkeypatch.setattr(TH, "run_agent", made)
    texts = [{"id": "film_title:film", "kind": "film_title", "text": "Did the rape lead to her death in the quiet town"}, {"id": "cover_text:long", "kind": "cover_text", "text": "The affair that nobody knew about"}]
    verdicts = asyncio.run(TH.judge(db_session, review, "en", object(), texts))
    assert verdicts["film_title:film"]["ok"] is False and "assault" in verdicts["film_title:film"]["why"]
    assert verdicts["cover_text:long"]["ok"] is True
    judged = [t["id"] for name, sent in made.asked if name == "texts_theme_judge" for t in sent["texts"]]
    assert judged == ["cover_text:long"] and made.asked[0][1]["name_rule"]["victim_name_in_title"] is True
    assert TH.verdicts_of(db_session, review.id, "en", texts)["film_title:film"]["ok"] is False


def test_the_theme_writer_is_given_the_rules_with_the_refusal_reason(db_session, review, monkeypatch):  # noqa: F811
    monkeypatch.setattr(TH, "story_of", lambda db, case: "story")
    made = Models(rewrites=["The affair of Sarah Mayhew"])
    monkeypatch.setattr(TH, "run_agent", made)
    reason = TR.refusal("the rape", "en")
    text = asyncio.run(TH.rewrite(db_session, review, "en", object(), {"kind": "film_title", "label": "Film title", "text": "the rape"}, reason, [], {"words": [8, 18]}))
    sent = made.asked[0][1]
    assert text == "The affair of Sarah Mayhew" and "assault" in sent["reason"] and sent["discouraged_words"] and "name_rule" in sent


def test_a_short_title_with_a_discouraged_word_is_reported_as_blocked_and_never_kept(db_session):
    from test_hook_titles import Titles, _plan_story

    from app.db.models import ShortClip

    case, master, _ = _plan_story(db_session)
    db_session.add(ShortClip(case_id=case.id, language="en", clip_key="C1", kind="native", story_version_id=master.id, version=1, status="valid",
                             script_json=json.dumps({"hook": "h", "story": "s", "avatar": "a", "package": {"title": "old"}})))
    db_session.commit()
    gen = Titles({"candidates": [{"title": "The rape that shook the town", "angle": "a", "why": "w"}, {"title": "The double life of Sarah Mayhew", "angle": "b", "why": "w"}], "winner": 0, "backup": 1})
    out = asyncio.run(HT.write(gen, db_session, case, "en", "C1"))
    assert [c["title"] for c in out["candidates"]] == ["The double life of Sarah Mayhew"] and out["blocked"][0]["title"] == "The rape that shook the town"
    assert "assault" in out["blocked"][0]["reason"] and gen.calls[0][2]["name_rule"]["victim_name_in_title"] is True
    with pytest.raises(ValueError, match="blocked"):
        asyncio.run(HT.write(Titles({"candidates": [{"title": "Sex and murder in the quiet town", "angle": "a", "why": "w"}]}), db_session, case, "en", "C1"))


def test_the_prompts_carry_the_name_rule_the_word_rule_and_the_adaptation_rule():
    for name in ("covers/theme_judge", "covers/theme_writer", "covers/source_writer", "agents/creative_pack", "agents/creative_polisher", "agents/case_naming_agent"):
        text = prompt(name)
        assert "rape" in text and ("name_rule" in text or "title_name_rule" in text), name
    assert "adaptation, not a translation" in prompt("covers/source_writer") and "own idiom" in prompt("covers/source_writer")
    assert "ADAPTS" in prompt("agents/creative_pack") and "VICTIM'S" in prompt("agents/creative_pack")
    assert "Did the severity of the rape" not in prompt("agents/creative_pack")


def test_the_dry_preview_returns_a_title_a_cover_text_and_a_description_and_writes_nothing(db_session, review, monkeypatch):  # noqa: F811
    from app.covers import title_preview as TP
    from app.db.models import AppSetting, CaseTitleCandidate, CoverProposal

    monkeypatch.setattr(TH, "story_of", lambda db, case: "story")
    monkeypatch.setattr(TP, "build_context", lambda db, case: {})
    monkeypatch.setattr(TP.G, "run_gates", lambda *a, **k: None)

    async def tags(db, case, gen):
        return {"tags": ["Sarah Mayhew", "double life"], "ok": True}

    monkeypatch.setattr(TP, "_tags", tags)
    titles = iter(["Did the rape of the girl lead to murder in the quiet town", "The secret double life of Sarah Mayhew before she vanished", "The hidden affair of Sarah Mayhew before she vanished"])

    class Gen:
        async def generate_structured(self, role, system, user, images=None):
            sent = json.loads(user)
            usage = {"model": "m", "provider": "p", "cost_usd": 0.01, "input_tokens": 100, "output_tokens": 10}
            if role == "texts_theme_judge":
                return {"verdicts": [{"id": t["id"], "ok": True, "why": "betrayal"} for t in sent["texts"]]}, GenerationResult(text="{}", **usage)
            text = {"description": "The affair of Sarah Mayhew\n\nShe led a double life.", "cover_text": "The secret affair nobody ever knew about her"}.get(sent["kind"]) or next(titles)
            return {"text": text}, GenerationResult(text="{}", **usage)

    before = (db_session.query(AppSetting).count(), db_session.query(CaseTitleCandidate).count(), db_session.query(CoverProposal).count())
    out = asyncio.run(TP.preview(db_session, review, Gen(), title_candidates=2))
    assert out["film_title"] == "The hidden affair of Sarah Mayhew before she vanished" and out["saved"] is False               # the refused first title was written again with the reason and out["tags"]["tags"] == ["Sarah Mayhew", "double life"]
    assert not out["verdicts"]["film_title:0"]["code"] and out["film_title_candidates"][0] == out["film_title"]
    assert out["description"].count("\n\n") == 1 and out["usage"]["requests"] == 7 and out["usage"]["cost_eur"] == pytest.approx(7 * 0.01 * ai_config.budget.usd_to_eur, abs=1e-3)
    db_session.rollback()
    assert (db_session.query(AppSetting).count(), db_session.query(CaseTitleCandidate).count(), db_session.query(CoverProposal).count()) == before


def test_the_description_is_a_reviewed_text_item_and_an_empty_one_blocks_the_release(db_session, review):  # noqa: F811
    from app.covers import description_draft as DD

    DD.put(db_session, review.id, "en", "")
    items = TG.items(db_session, review, "en")
    assert items[-1]["kind"] == "description" and items[-1]["text"] == ""
    with pytest.raises(TG.TextError, match="YouTube description"):
        TG.release(db_session, review, "en")


def test_enforce_writes_an_empty_english_description_but_never_another_languages_alone(db_session, review, monkeypatch):  # noqa: F811
    from app.covers import description_draft as DD

    monkeypatch.setattr(TH, "story_of", lambda db, case: "story")
    DD.put(db_session, review.id, "en", "")
    made = Models(rewrites=["The affair nobody knew about.\n\nSarah Mayhew led a double life.", *[f"Die heimliche Affäre {i} der Sarah Mayhew" for i in range(12)]])
    monkeypatch.setattr(TH, "run_agent", made)
    monkeypatch.setattr(ai_config.covers_settings(), "text_review_languages", ["en"])
    asyncio.run(TG.enforce(db_session, review, "en", object()))
    assert DD.get(db_session, review.id, "en") == "The affair nobody knew about.\n\nSarah Mayhew led a double life."
    writes = [sent for name, sent in made.asked if name == "texts_theme_writer"]
    assert writes[0]["kind"] == "description" and writes[0]["limits"]["characters_max"] == ai_config.covers_settings().description_max_characters
    asked_before, stored = len(made.asked), []
    monkeypatch.setattr(TG, "edit", lambda db, case, language, kind, key, text, **kw: stored.append(kind))
    asyncio.run(TG.enforce(db_session, review, "de", object()))
    assert stored and "description" not in stored
    assert [sent["kind"] for name, sent in made.asked[asked_before:] if name == "texts_theme_writer"].count("description") == 0
    assert DD.get(db_session, review.id, "de") == ""


def test_a_description_with_a_discouraged_word_is_refused_by_the_theme_gate_and_the_description_check(db_session, review, monkeypatch):  # noqa: F811
    from app.documentary import youtube_description as YD

    monkeypatch.setattr(TH, "story_of", lambda db, case: "story")
    monkeypatch.setattr(TH, "run_agent", Models())
    text = "She was raped and nobody knew."
    verdict = asyncio.run(TH.judge(db_session, review, "en", object(), [{"id": "description:film", "kind": "description", "text": text}]))
    assert verdict["description:film"]["ok"] is False and "assault" in verdict["description:film"]["why"]
    issues = YD.check(text * 30, review, "en", None, set())
    assert any(i["type"] == "discouraged_word" and i["severity"] == "error" for i in issues)

