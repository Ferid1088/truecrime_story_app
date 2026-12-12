"""Intelligent visual selection: the per-segment decision, the rights gate, labels, continuity, cost steps, the prompt guard, the inspector and the
integration with the existing library and the existing critics. The image model is faked: nothing is paid in these tests."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime

import pytest

from app.db.models import Case, VisualAsset
from app.documentary.visual_selection import inspector as INS
from app.documentary.visual_selection import labels as LB
from app.documentary.visual_selection import reconstruct as RC
from app.documentary.visual_selection import rights_gate as RG
from app.documentary.visual_selection import scene as SC
from app.documentary.visual_selection.continuity import Registry, continuity_key
from app.documentary.visual_selection.cost import COST_STEPS, motion_for
from app.documentary.visual_selection.decision import decide
from app.documentary.visual_selection.model import AssetView, Segment
from app.documentary.visual_selection.report import render_text
from app.documentary.visual_selection.settings import LANGUAGES, settings


def segment(**kw) -> Segment:
    base = dict(segment_id="B01", scene_id="full", speaker="narrator", purpose="orientation", summary="A quiet scene is described.", visual_intent="place_orientation",
                attention="look", human_focus=None, seconds=40.0, region="Testshire, Testland", setting="Mill Lane", period="set in 1999",
                verified_details=["The house on Mill Lane is a ground floor flat in a low block.", "It was a winter evening."], unknown_details=["interior layout"])
    base.update(kw)
    return Segment(**base)


def asset(code="VIS_1", usable=True, entity="mill_lane", subject="place", status="public_domain", verified=True) -> AssetView:
    return AssetView(code=code, kind="photo", subject=subject, title="Mill Lane house", entity=entity, verified=verified, usable=usable, rights_status=status, rights_note="")


def decision_of(seg, registry=None, previous=None, cost=0.03):
    return decide(seg, registry or Registry(), previous, cost)


# --- decision hierarchy -------------------------------------------------------------------------------------------------------------------------------------

def test_usable_authentic_material_wins(tmp_path):
    seg = segment(entities=[{"key": "mill_lane", "type": "place", "name": "Mill Lane", "role_needed": "evidence", "need": ""}], assets=[asset()])
    d = decision_of(seg)
    assert d.selected_category == "A" and d.transparency_class == "AUTHENTIC_CASE_IMAGE" and d.estimated_generation_cost_eur == 0.0 and d.existing_reusable_asset == "VIS_1"


def test_authentic_without_established_rights_falls_to_the_next_category():
    seg = segment(entities=[{"key": "mill_lane", "type": "place", "name": "Mill Lane", "role_needed": "evidence", "need": ""}],
                  assets=[asset(usable=False, status="editorial_review_required")])
    d = decision_of(seg)
    assert d.selected_category == "B" and d.authentic_availability == "unusable_rights"
    assert any("rights are not established" in w for w in d.warnings)


def test_reconstruction_b_needs_documented_visual_details_otherwise_c():
    assert decision_of(segment()).selected_category == "B"
    undocumented = segment(verified_details=["He was last seen near Mill Lane.", "It was a Tuesday."])
    assert decision_of(undocumented).selected_category == "C"
    assert decision_of(segment(verified_details=[])).selected_category == "C"


def test_existing_technique_is_kept_unchanged_and_never_replaced_by_an_image():
    seg = segment(visual_intent="timeline_date", date_text="3 March 1999", entities=[], seconds=8.0)
    d = decision_of(seg)
    assert d.selected_category == "E" and d.kept_unchanged and d.existing_technique == "timeline_or_date_card" and d.cost_step == "graphic_instead_of_image"
    assert decision_of(segment(visual_intent="document", entities=[{"key": "report", "type": "document", "name": "Report", "role_needed": "evidence", "need": ""}])).selected_category == "E"


def test_a_person_without_a_usable_photo_is_never_given_an_invented_face():
    seg = segment(visual_intent="person", human_focus="A Person", setting=None, entities=[{"key": "a_person", "type": "person", "name": "A Person", "role_needed": "evidence", "need": ""}],
                  assets=[asset("VIS_P", usable=False, entity="a_person", subject="person", status="editorial_review_required")])
    d = decision_of(seg)
    assert d.selected_category == "D" and "no recognisable face" in " ".join(d.warnings)
    assert d.generation_requirements["no_people"] is True


def test_holding_segment_keeps_the_current_visual_without_cost():
    first = decision_of(segment())
    held = decision_of(segment(segment_id="B02", visual_intent="hold_current", purpose="transition"), previous=first)
    assert held.selected_category == "K" and held.estimated_generation_cost_eur == 0.0 and held.transparency_class == first.transparency_class
    assert held.required_disclosure == first.required_disclosure


def test_a_speaker_change_alone_does_not_change_the_visual():
    first = decision_of(segment(speaker="narrator"))
    second = decision_of(segment(segment_id="B02", speaker="witness"), Registry(), first)
    assert second.selected_category == "K" and "speaker change alone" in second.selection_rationale


def test_speaker_preferences_order_the_eligible_categories():
    assert decision_of(segment()).selected_category == "B"                                         # narrator: evidence-based before illustrative
    assert decision_of(segment(speaker="witness")).selected_category == "C"                         # witness: illustrative before evidence-based
    assert decision_of(segment(speaker="family")).selected_category == "D"                          # family: respectful symbolic imagery before reconstructions


def test_short_segment_keeps_the_current_visual_instead_of_a_new_image():
    first = decision_of(segment())
    short = decision_of(segment(segment_id="B02", seconds=3.0, setting="Elm Road", verified_details=[]), previous=first)
    assert short.selected_category == "K"


def test_same_place_reuses_the_first_reconstruction_at_no_cost():
    registry = Registry()
    first = decision_of(segment(verified_details=[]), registry)
    registry.add(first.continuity_requirements["key"], {"asset_code": "VIS_G1", "category": "C", "anchor": first.generation_requirements["anchor"]})
    again = decision_of(segment(segment_id="B05", verified_details=[]), registry, decision_of(segment(segment_id="B04", setting="Elm Road", verified_details=[]), registry))
    assert again.existing_reusable_asset == "VIS_G1" and again.estimated_generation_cost_eur == 0.0 and again.cost_step == "reuse_existing_asset"
    assert again.continuity_requirements["same_as"] == "VIS_G1"


def test_combination_generated_base_with_existing_overlay_and_card():
    seg = segment(verified_details=[], existing_layers=["date overlay '3 March 1999'", "detective_board card 'x' (time)"])
    d = decision_of(seg)
    assert d.combination["base"] == "C" and d.combination["mode"] == "base_then_card" and "date overlay '3 March 1999'" in d.combination["layers"]
    overlay_only = decision_of(segment(verified_details=[], existing_layers=["date overlay '3 March 1999'"]))
    assert overlay_only.combination["mode"] == "overlay"


def test_combination_lead_in_before_a_timeline_card_keeps_the_card_unchanged():
    d = decision_of(segment(visual_intent="timeline_date", date_text="3 March 1999", seconds=40, existing_layers=["detective_board card 'x' (time)"]))
    assert d.selected_category == "E" and d.combination["mode"] == "lead_in" and d.combination["base"] == "B" and d.existing_technique == "timeline_or_date_card"
    assert d.reconstruction_status == "needs_generation" and d.estimated_generation_cost_eur == 0.03


def test_sensitive_segments_are_limited_to_indirect_imagery():
    d = decision_of(segment(summary="Severed remains are found near the lane.", verified_details=[]))
    assert d.sensitive and d.generation_requirements["indirect_only"] and d.generation_requirements["no_people"]


def test_decisions_are_deterministic():
    assert decision_of(segment()).as_dict() == decision_of(segment()).as_dict()


def test_every_decision_carries_the_planning_metadata_of_the_spec():
    keys = decision_of(segment()).as_dict().keys()
    for k in ("segment_id", "scene_id", "speaker_id", "narrative_purpose", "selected_category", "visual_description", "selection_rationale", "authentic_availability", "source_references",
              "verified_details", "unknown_details", "copyright_status", "reconstruction_status", "required_disclosure", "existing_reusable_asset", "generation_requirements",
              "animation_requirements", "continuity_requirements", "estimated_generation_cost_eur"):
        assert k in keys


# --- rights ------------------------------------------------------------------------------------------------------------------------------------------------

def test_rights_gate_does_not_depend_on_the_enforce_switch(monkeypatch):
    from app.core.ai_config import ai_config

    monkeypatch.setattr(ai_config.rights, "enforce", False)
    news = VisualAsset(case_id=1, asset_code="X", rights_status="editorial_review_required", verification_status="verified", editorial_approved_at=None)
    assert RG.usable(news) is False
    news.editorial_approved_at = datetime.now(UTC)
    assert RG.usable(news) is True
    assert RG.usable(VisualAsset(case_id=1, asset_code="Y", rights_status="public_domain", verification_status="verified")) is True
    assert RG.usable(VisualAsset(case_id=1, asset_code="Z", rights_status="public_domain", verification_status="unverified")) is False
    assert RG.usable(VisualAsset(case_id=1, asset_code="W", rights_status="permission_required", verification_status="verified")) is False


def test_rights_record_keeps_the_spec_metadata():
    a = VisualAsset(case_id=1, asset_code="X", rights_status="creative_commons", license="CC BY 4.0", credit="Someone", source_url="https://example.org/a", verification_status="verified")
    rec = RG.rights_record(a)
    assert rec["source_url"] == "https://example.org/a" and rec["owner"] == "Someone" and rec["licence"] == "CC BY 4.0" and rec["attribution_required"] is True
    assert RG.rights_record(VisualAsset(case_id=1, asset_code="U", rights_status="unknown"))["commercial_rights"] == "not_established"


# --- transparency -------------------------------------------------------------------------------------------------------------------------------------------

def test_every_label_exists_in_all_ten_languages():
    assert len(LANGUAGES) == 10
    for key, table in settings()["labels"].items():
        assert set(table) == set(LANGUAGES), key
        assert all(table[lang].strip() for lang in LANGUAGES)


def test_generated_classes_carry_a_label_and_ai_disclosure_authentic_and_graphics_do_not():
    for klass in ("EVIDENCE_BASED_RECONSTRUCTION", "ILLUSTRATIVE_RECONSTRUCTION", "SYMBOLIC_VISUALIZATION"):
        d = LB.disclosure(klass)
        assert d["ai_disclosure"] and all(d["labels"][lang] for lang in LANGUAGES)
    for klass in ("AUTHENTIC_CASE_IMAGE", "MAP_OR_TIMELINE", "DOCUMENT_VISUALIZATION", "INVESTIGATIVE_GRAPHIC"):
        assert not LB.disclosure(klass)["ai_disclosure"] and LB.disclosure(klass)["label_key"] is None
    assert LB.needs_ai_disclosure(["AUTHENTIC_CASE_IMAGE", "SYMBOLIC_VISUALIZATION"]) and not LB.needs_ai_disclosure(["MAP_OR_TIMELINE"])


def test_symbolic_label_reuses_the_existing_illustration_label():
    from app.documentary.visuals.generated import LABELS

    assert LB.label_text("illustration", "de") == LABELS["illustration"]["de"]
    overlay = LB.label_overlay("ILLUSTRATIVE_RECONSTRUCTION", "fa", 1.0, 5.0)
    assert overlay["kind"] == "label" and overlay["text"] == settings()["labels"]["illustrative_reconstruction"]["fa"]


# --- prompt guard, scene brief, cost -----------------------------------------------------------------------------------------------------------------------

def _req(category="C", setting="A residential street in Testshire", **kw):
    return {"category": category, "setting": setting, "period": "set in 1999", "no_people": True, "anchor": {"conditions": "overcast", "grade": "muted"}, **kw}


def test_prompt_is_built_from_the_template_and_has_no_text_faces_or_evidence():
    text = RC.build_prompt(_req(), ["Jane Roe"])
    assert "Absolutely no text" in text and "A residential street in Testshire" in text and "no recognisable faces" in text


def test_prompt_guard_refuses_names_faces_evidence_and_injury():
    with pytest.raises(RC.PromptRefused):
        RC.build_prompt(_req(setting="The street where Jane Roe lived"), ["Jane Roe"])
    for bad in ("a portrait of a woman", "a photograph of the suspect", "a body on the ground", "blood on the floor"):
        with pytest.raises(RC.PromptRefused):
            RC.build_prompt(_req(setting=bad), [])


def test_scene_brief_names_no_person_and_does_not_name_a_real_place_for_c():
    seg = segment(setting="Roe's flat", entities=[{"key": "jane_roe", "type": "person", "name": "Jane Roe", "role_needed": "x", "need": ""}], people_names=["Jane Roe"],
                  verified_details=["He went to a ground floor flat at about 11pm on 8 March."], date_text="8 March 1999")
    b = SC.brief(seg, "B", ["Jane Roe"], "Testshire")
    assert "Roe" not in b["prompt_setting"] and "flat" in b["prompt_setting"].lower() and "night" in b["conditions"]
    c = SC.brief(segment(setting="Mill Lane"), "C", [], "Testshire")
    assert "Mill Lane" not in c["prompt_setting"] and "not a specific real place" in c["prompt_setting"]
    assert SC.MONTH.search("it may have been") is None and SC.MONTH.search("on 8 March")


def test_cost_steps_and_motion_rotation():
    assert COST_STEPS[0] == "reuse_existing_asset" and COST_STEPS[-1] == "new_image"
    moves = {motion_for("C", i) for i in range(6)}
    assert len(moves) > 1 and settings()["cost"]["ai_video_allowed"] is False


# --- inspector ----------------------------------------------------------------------------------------------------------------------------------------------

def test_inspector_flags_unsupported_missing_label_repetition_and_needless_cost():
    good = decision_of(segment(verified_details=[])).as_dict()
    unsupported = decision_of(segment()).as_dict() | {"segment_id": "B02", "verified_details": []}
    nolabel = good | {"segment_id": "B03", "required_disclosure": {"ai_disclosure": False, "label_key": None, "labels": {}}}
    face = good | {"segment_id": "B04", "generation_requirements": dict(good["generation_requirements"], no_people=False)}
    needless = good | {"segment_id": "B05", "existing_reusable_asset": "VIS_9"}
    codes = {i["check"] for i in INS.inspect_plan([good, unsupported, nolabel, face, needless])}
    assert {"vs_unsupported_factual", "vs_missing_disclosure", "vs_invented_face", "vs_needless_cost"} <= codes
    run = [good | {"segment_id": f"B{n}", "existing_reusable_asset": "VIS_2", "reconstruction_status": "reuse_existing"} for n in range(4)]
    assert any(i["check"] == "vs_repetition" for i in INS.inspect_plan(run))
    assert all(i["fix"] for i in INS.inspect_plan([unsupported, nolabel, face]))


def test_inspector_flags_copyright_and_inconsistent_environment():
    base = decision_of(segment(verified_details=[])).as_dict()
    a = decision_of(segment(assets=[], entities=[])).as_dict() | {"selected_category": "A", "source_references": [], "copyright_status": "n/a"}
    other = base | {"segment_id": "B09", "continuity_requirements": dict(base["continuity_requirements"], anchor={"grade": "different"})}
    codes = {i["check"] for i in INS.inspect_plan([base, other, a])}
    assert {"vs_copyright", "vs_inconsistent_environment"} <= codes


def test_shot_pass_requires_the_label_on_screen_and_blocks_evidence_role():
    meta = {"visual_selection": {"transparency_class": "ILLUSTRATIVE_RECONSTRUCTION", "category": "C"}}
    gen = VisualAsset(case_id=1, asset_code="G", provider="generated", spec_json=json.dumps(meta))
    shot = {"index": 3, "asset_id": "G", "start": 10.0, "end": 16.0, "role": "illustration"}
    script = {"shots": [shot], "overlays": []}
    assert [i["check"] for i in INS.shot_issues(script, {"G": gen})] == ["vs_missing_disclosure"]
    script["overlays"] = [{"kind": "label", "start": 9.9, "end": 16.1, "text": "x"}]
    assert INS.shot_issues(script, {"G": gen}) == []
    script["shots"] = [shot | {"role": "evidence"}]
    assert [i["check"] for i in INS.shot_issues(script, {"G": gen})] == ["vs_misleading"]
    assert INS.film_ai_disclosure(script, {"G": gen}) is True


def test_critics_run_the_visual_selection_checks():
    from app.documentary.production import critics

    assert critics.VSI is INS


# --- registration of a generated asset in the library and the director's pool ---------------------------------------------------------------------------

def test_generated_asset_is_registered_as_an_owned_illustration_and_offered_to_the_director(db_session, tmp_path):
    case = Case(canonical_title="Selection test", slug=uuid.uuid4().hex, language="en")
    db_session.add(case)
    db_session.commit()
    d = decision_of(segment(verified_details=[])).as_dict()
    from PIL import Image

    Image.new("RGB", (8, 6), (1, 2, 3)).save(tmp_path / "x.png")
    record = type("Rec", (), {"file_path": str(tmp_path / "x.png"), "id": 7})()
    a = RC.register_asset(db_session, case, record, d["generation_requirements"], d, "prompt text")
    assert a.provider == "generated" and a.rights_status == "owned" and a.asset_role == "illustration" and a.verification_status == "verified"
    meta = json.loads(a.spec_json)["visual_selection"]
    assert meta["transparency_class"] == "ILLUSTRATIVE_RECONSTRUCTION" and meta["continuity_key"] == continuity_key("place", "Mill Lane")
    reg = Registry.load(db_session, case.id)
    assert reg.lookup(continuity_key("place", "Mill Lane"))["asset_code"] == a.asset_code


def test_report_renders_every_segment_and_marks_kept_elements():
    seg = segment(visual_intent="timeline_date", date_text="3 March 1999")
    plan = {"case_id": 1, "blueprint_id": 2, "needs_plan_id": 3, "first_segment": "B01", "seconds": 40, "per_image_eur": 0.03, "per_image_eur_source": "test",
            "segments": [{"segment": seg.__dict__, "decision": decision_of(seg).as_dict()}], "inspection": []}
    text = render_text(plan, "Title")
    assert "KEPT UNCHANGED" in text and "B01" in text and "Label:" in text


class FakeImages:
    """The gateway's image endpoint: a small PNG and the real response's usage shape."""

    def __init__(self):
        self.prompts = []

    async def generate(self, model, prompt, size, timeout_s):
        import io

        from PIL import Image

        from app.providers.image.apimaster import ImageResult

        self.prompts.append(prompt)
        buf = io.BytesIO()
        Image.new("RGB", (8, 8), (90, 90, 90)).save(buf, "PNG")
        return ImageResult(ok=True, content=buf.getvalue(), usage={"input_tokens": 100, "output_tokens": 1372, "output_tokens_details": {"image_tokens": 1372, "text_tokens": 0}}, request_id="1")


def test_generation_records_the_image_and_books_the_ledger(db_session, tmp_path, monkeypatch):
    import asyncio

    from app.core.ai_config import ai_config
    from app.db.models import ProviderCall

    monkeypatch.setattr(ai_config.documentary, "storage_dir", str(tmp_path / "cases"))
    case = Case(canonical_title="Selection gen", slug=uuid.uuid4().hex, language="en")
    db_session.add(case)
    db_session.commit()
    d = decision_of(segment(segment_id="B101", verified_details=[])).as_dict()
    fake = FakeImages()
    record, text = asyncio.run(RC.generate(db_session, case, d["generation_requirements"], [], tmp_path / "out", "B101", fake))
    assert record.ok and record.cover_key == "vs_B101" and record.file_path and fake.prompts == [text]
    booked = db_session.query(ProviderCall).filter(ProviderCall.case_id == case.id, ProviderCall.stage == settings()["cost"]["ledger_stage"]).all()
    assert len(booked) == 1 and booked[0].cost_eur is not None and booked[0].estimated


def test_plan_is_built_from_the_blueprint_the_needs_plan_the_assets_and_the_board(db_session):
    from factories import make_blueprint, make_story_version

    from app.db.models import BoardPlan, MvpCandidate, MvpRequirement, VisualPlan
    from app.documentary.visual_selection.plan import build_plan

    case = Case(canonical_title="Plan test", slug=uuid.uuid4().hex, language="en", location="Mill Lane, Testtown, Testshire, Testland")
    db_session.add(case)
    db_session.commit()
    story = make_story_version(db_session, case)
    bp = make_blueprint(db_session, case, story_version=story)
    beats = [{"id": "B01", "purpose": "hook", "summary": "The lane.", "visual_intent": "place_orientation", "attention": "look", "words": 130, "reveals": [], "relies_on": []},
             {"id": "B02", "purpose": "timeline", "summary": "The date.", "visual_intent": "timeline_date", "attention": "orient", "words": 130, "reveals": [], "relies_on": []}]
    bp.blueprint_json = json.dumps({"beats": beats})
    needs = {"entities": [{"key": "mill_lane", "type": "place", "name": "Mill Lane"}],
             "beats": [{"beat_id": "B01", "requirements": [{"entity": "mill_lane", "role_needed": "evidence", "need": "the lane"}], "map_place": None, "date_text": None},
                       {"beat_id": "B02", "requirements": [], "map_place": None, "date_text": "3 March 1999"}]}
    plan = VisualPlan(case_id=case.id, blueprint_id=bp.id, version=1, status="requirements", requirements_json=json.dumps(needs),
                      validation_json=json.dumps({"mvp": {"language": None, "reveal_graph_id": None}}))
    db_session.add(plan)
    db_session.add(VisualAsset(case_id=case.id, asset_code="VIS_T1", provider="brave_images", subject_type="place", title="Mill Lane", rights_status="editorial_review_required", verification_status="verified"))
    db_session.commit()
    asset = db_session.query(VisualAsset).filter_by(asset_code="VIS_T1", case_id=case.id).one()
    req = MvpRequirement(case_id=case.id, visual_plan_id=plan.id, requirement_key="B01.1", beat_id="B01", function="orientation", entity_key="mill_lane", spec_json="{}")
    db_session.add(req)
    db_session.flush()
    db_session.add(MvpCandidate(requirement_id=req.id, visual_asset_id=asset.id, final_status="approved"))
    db_session.add(BoardPlan(case_id=case.id, blueprint_id=bp.id, version=1, status="approved", languages_json='["en"]',
                             plan_json=json.dumps({"cards": [{"id": "card1", "kind": "time", "beat_id": "B02", "title": {"en": "The date"}, "links": []}]})))
    db_session.commit()
    result = build_plan(db_session, case, bp.id, "B01", 400)
    first, second = (s["decision"] for s in result["segments"])
    assert first["authentic_availability"] == "unusable_rights" and first["selected_category"] in ("B", "C")
    assert second["selected_category"] == "E" and second["existing_technique"] == "timeline_or_date_card"
    assert any("detective_board card 'The date'" in layer for layer in second["existing_layers"])
    assert result["per_image_eur_source"].startswith("configured fallback")


def photo(code, title, subject="place", usable=True, beats=("B01",), priority=None, entity="mill_lane"):
    return AssetView(code=code, kind="photo", subject=subject, title=title, entity=entity, verified=True, usable=usable, rights_status="editorial_review_required", rights_note="",
                     beats=list(beats), draw_priority=priority, source="example.org", licence="unknown", approval="owner approval of the picture package")


def test_released_photo_is_used_with_its_provenance_and_picks_the_best_fit():
    seg = segment(entities=[{"key": "mill_lane", "type": "place", "name": "Mill Lane", "role_needed": "evidence", "need": ""}],
                  assets=[photo("VIS_S", "Stock photo, Shutterstock ID 1"), photo("VIS_A", "Mill Lane at dusk")])
    d = decision_of(seg)
    assert d.selected_category == "A" and d.existing_reusable_asset == "VIS_A" and d.authentic_assets[0]["approval"].startswith("owner approval")
    assert d.estimated_generation_cost_eur == 0.0


def test_person_photo_follows_the_owner_priority_and_never_shows_another_person():
    ents = [{"key": "jane", "type": "person", "name": "Jane Roe", "role_needed": "evidence", "need": ""}]
    seg = segment(visual_intent="person", human_focus="Jane Roe", setting=None, entities=ents, people_names=["Jane Roe", "Max Doe"], assets=[
        photo("VIS_1", "Max Doe, 44, pictured after the arrest", "person", priority=1, entity="jane"), photo("VIS_2", "Jane Roe smiling", "person", priority=3, entity="jane"),
        photo("VIS_3", "Body parts found, Jane Roe", "person", priority=2, entity="jane"), photo("VIS_4", "Jane Roe at home", "person", priority=2, entity="jane")])
    assert decision_of(seg).existing_reusable_asset == "VIS_4"


def test_document_segment_keeps_its_card_and_gets_a_portrait_hold_from_a_released_photo():
    ents = [{"key": "jane", "type": "person", "name": "Jane Roe", "role_needed": "evidence", "need": ""}]
    seg = segment(visual_intent="document", human_focus="Jane Roe", setting=None, entities=ents + [{"key": "report", "type": "document", "name": "Report", "role_needed": "evidence", "need": ""}],
                  people_names=["Jane Roe"], seconds=50, assets=[photo("VIS_2", "Jane Roe smiling", "person", entity="jane")])
    d = decision_of(seg)
    assert d.selected_category == "E" and d.existing_technique == "document_card" and d.combination["base"] == "A" and d.combination["base_asset"] == "VIS_2"


def test_variety_a_photo_shown_earlier_is_not_the_first_choice():
    ents = [{"key": "mill_lane", "type": "place", "name": "Mill Lane", "role_needed": "evidence", "need": ""}]
    seg = segment(entities=ents, assets=[photo("VIS_A", "Mill Lane 1"), photo("VIS_B", "Mill Lane 2")])
    assert decide(seg, Registry(), None, 0.03, 0, {"VIS_A"}).existing_reusable_asset == "VIS_B"


def test_package_approval_releases_only_verified_editorial_pictures():
    news = VisualAsset(case_id=1, asset_code="N", rights_status="editorial_review_required", verification_status="verified")
    assert RG.usable_with_package(news, False) is False and RG.usable_with_package(news, True) is True
    assert RG.usable_with_package(VisualAsset(case_id=1, asset_code="P", rights_status="permission_required", verification_status="verified"), True) is False
    assert RG.usable_with_package(VisualAsset(case_id=1, asset_code="U", rights_status="editorial_review_required", verification_status="unverified"), True) is False


def _filled_case(db_session, tmp_path, monkeypatch):
    from factories import make_blueprint, make_story_version

    from app.core.ai_config import ai_config
    from app.db.models import VisualPlan

    monkeypatch.setattr(ai_config.documentary, "storage_dir", str(tmp_path / "cases"))
    case = Case(canonical_title="Fill test", slug=uuid.uuid4().hex, language="en", location="Mill Lane, Testtown, Testshire, Testland")
    db_session.add(case)
    db_session.commit()
    bp = make_blueprint(db_session, case, story_version=make_story_version(db_session, case))
    bp.blueprint_json = json.dumps({"beats": [{"id": "B01", "purpose": "investigation", "summary": "People work along the river.", "visual_intent": "hold_current",
                                              "attention": "listen", "words": 100, "reveals": [], "relies_on": []}]})
    needs = {"entities": [{"key": "jane", "type": "person", "name": "Jane Roe"}], "beats": [{"beat_id": "B01", "requirements": []}]}
    plan = VisualPlan(case_id=case.id, blueprint_id=bp.id, version=1, status="requirements", requirements_json=json.dumps(needs),
                      validation_json=json.dumps({"mvp": {"language": None, "reveal_graph_id": None}}))
    db_session.add(plan)
    db_session.commit()
    return case, bp, plan


def test_images_needed_follows_the_bare_seconds_of_each_beat():
    from app.core.ai_config import ai_config
    from app.documentary.visual_selection.fill import images_needed

    still = ai_config.motion.max_map_seconds
    gaps = [{"beat": "B1", "start": 0, "end": still * 2.5}, {"beat": "B1", "start": 100, "end": 100 + still}, {"beat": "B2", "start": 0, "end": 1.0}]
    assert images_needed(gaps) == {"B1": 3 + 1}
    assert images_needed([{"beat": "B3", "start": 0, "end": 10_000}]) == {"B3": settings()["fill"]["max_images_per_beat"]}


def test_gap_fill_generates_labelled_pictures_for_bare_stretches_and_offers_them_to_the_director(db_session, tmp_path, monkeypatch):
    import asyncio

    from app.db.models import ProviderCall
    from app.documentary.mvp.direct import approved_items
    from app.documentary.visual_selection.fill import fill_gaps

    case, bp, plan = _filled_case(db_session, tmp_path, monkeypatch)
    gaps = [{"beat": "B01", "start": 0.0, "end": 30.0, "said": "They searched along the river."}]
    fake = FakeImages()
    report = asyncio.run(fill_gaps(db_session, case, plan, bp, gaps, fake))
    assert report["generated"] == 3 and report["failures"] == [] and report["ledger_eur"] > 0
    assert all("Jane Roe" not in p and "river" in p.lower() for p in fake.prompts)
    assert len(set(fake.prompts)) == 3                                                           # one angle each: no two pictures alike
    items = approved_items(db_session, plan)["B01"]
    assert len(items) == 3 and all(i.role == "illustration" and i.asset.provider == "generated" and i.asset.relevance_tier == 5 for i in items)
    meta = json.loads(items[0].asset.spec_json)["visual_selection"]
    assert meta["label_key"] in ("illustrative_reconstruction", "ai_reconstruction", "illustration") and meta["continuity_key"]
    assert db_session.query(ProviderCall).filter(ProviderCall.case_id == case.id, ProviderCall.stage == settings()["cost"]["ledger_stage"]).count() == 3
    again = asyncio.run(fill_gaps(db_session, case, plan, bp, gaps, FakeImages()))
    assert again["generated"] == 0 and approved_items(db_session, plan)["B01"].__len__() == 3     # a second run pays for nothing


def test_gap_fill_reports_a_failed_picture_and_stops_on_the_budget(db_session, tmp_path, monkeypatch):
    import asyncio

    from app.documentary.visual_selection.fill import fill_gaps
    from app.services.budget import BudgetStopped

    case, bp, plan = _filled_case(db_session, tmp_path, monkeypatch)

    class Broken:
        async def generate(self, *a, **k):
            from app.providers.image.apimaster import ImageResult

            return ImageResult(ok=False, error="500: down")

    report = asyncio.run(fill_gaps(db_session, case, plan, bp, [{"beat": "B01", "start": 0.0, "end": 10.0, "said": "x"}], Broken()))
    assert report["generated"] == 0 and report["failures"] and "ImageProviderError" in report["failures"][0]["error"]
    case.total_cost_cap_eur = 0.5
    from app.services.budget import BudgetService

    BudgetService(db_session).record(case_id=case.id, stage="x", model=None, units=1, cost_eur=1.0, is_test_data=False)
    db_session.commit()
    with pytest.raises(BudgetStopped):
        asyncio.run(fill_gaps(db_session, case, plan, bp, [{"beat": "B01", "start": 0.0, "end": 10.0, "said": "x"}], FakeImages()))


def test_a_reconstruction_carries_its_own_label_on_screen_and_other_illustrations_keep_theirs():
    from app.documentary.production.script import label_overlays

    shots = [{"role": "illustration", "kind": "image", "start": 0.0, "end": 5.0, "label_key": "illustrative_reconstruction"},
             {"role": "illustration", "kind": "image", "start": 5.0, "end": 9.0},
             {"role": "illustration", "kind": "image", "start": 9.0, "end": 12.0}]
    out = label_overlays(shots, "de", 12.0)
    assert [o["text"] for o in out] == ["Illustrative Rekonstruktion", "Symbolbild"] and out[1]["end"] == 12.0


def test_the_production_flow_asks_for_the_gap_fill_before_it_repeats_pictures():
    import inspect

    from app.documentary.mvp import pipeline

    source = inspect.getsource(pipeline.stage_direct)
    assert source.index("VSF.fill_gaps") < source.index("DR.cover_approved(needs_plan)") and "is_reference_film" in source[source.index("VSF.fill_gaps") - 200:source.index("VSF.fill_gaps")]
