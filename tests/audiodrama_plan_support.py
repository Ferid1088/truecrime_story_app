"""A small valid plan (cast plan, three scene cards, a two-act source, a voice pool) for the plan tests: each test breaks one thing and expects the rule that guards it."""

import copy

from app.audiodrama.cards import cards_from_list, cast_plan_from_dict
from app.audiodrama.settings import CastVoice
from app.audiodrama.source import ActSource, CaseSource
from app.core.ai_config import ai_config

CFG = ai_config.audiodrama_settings()


def voice(name, gender, age):
    return CastVoice(name=name, id=(name * 20)[:20], gender=gender, age=age, character="test", label_source="test")


POOL = [voice("Aran", "male", "middle_aged"), voice("Arash", "male", "young"), voice("Mard", "male", "old"), voice("Mohsen", "male", "middle_aged"), voice("Amitis", "female", "young"),
        voice("Hengameh", "female", "middle_aged")]


def install_pool(monkeypatch):
    monkeypatch.setitem(CFG.voices_by_language, "xx", POOL)


def role(name, function, gender, age, kind, first, by, tokens, grief="none", method="M1", **extra):
    return {"role": name, "function": function, "name_status": "never", "kind": kind, "first_scene": first,
            "introduction": {"method": method, "line": " ".join(tokens) + " please", "tokens": tokens, "by": by}, "reinforcements": ["again", "once more"], "gender": gender, "age_band": age,
            "register": "plain", "age_words": "middle", "verbal_tic": "", "address_forms": {}, "grief_class": grief, "traits": {}, **extra}


def person(name, entry, peak, exit_, first=False, grief="none"):
    return {"role": name, "first_appearance": first, "entry_state": entry, "peak": peak, "exit_state": exit_, "trigger": "", "grief_class": grief, "register": "plain", "relationship": {}, "overlay": []}


def card(cid, act, location, layer, phase, people, ref, speaker, spots=("phone_ring", "door_close", "keyboard"), **extra):
    base = {"id": cid, "act": act, "tier": "A", "function": "establish", "title": "a scene", "location": location, "time_layer": layer, "phase": phase, "characters": people,
            "ambience": {"spots": list(spots), "recurring_sound": "a clock"}, "entry_walla": [{"role": "clerk", "text": "morning", "perspective": "far"}, {"role": "clerk", "text": "coffee", "perspective": "far"}],
            "place_anchor": {"text": "welcome to the desk", "words": ["desk"]}, "want": "to know the name", "obstacle": "a long silence", "turning_point": "the name is said", "state_change": "worry grows",
            "ending_type": "button", "transition_in": {"type": "none", "motif": ""}, "words_target": 250, "since_last_scene": "an hour passed", "action": "the detective hands over the torn coat",
            "anchors": [{"id": f"{cid}.a1", "claim": "a fact", "cls": "sourced", "refs": [ref], "keywords": ["one", "two", "three"], "spoken_by": speaker}], "narrator_line": ""}
    base.update(extra)
    if base["transition_in"]["type"] in ("to_past", "to_present") and not base["narrator_line"]:
        base["narrator_line"] = "سه هفته قبل"          # the jump line of relative time that a scene opening a jump in time carries
    return base


def good_cast():
    return {"roles": [role("detective", "detective", "male", "middle_aged", "major", "act1-1", "officer", ["detective"]),
                      role("officer", "officer", "male", "young", "major", "act1-1", "detective", ["officer"]),
                      role("mother", "mother", "female", "middle_aged", "major", "act1-2", "father", ["mother"], grief="close_family"),
                      role("father", "father", "male", "old", "major", "act1-2", "mother", ["father"], grief="close_family"),
                      role("neighbour", "neighbour", "male", "middle_aged", "minor", "act2-1", "mother", ["neighbour"]),
                      role("clerk", "clerk", "female", "middle_aged", "walla", "act1-1", "detective", ["clerk"])],
            "warnings": [], "withheld_forms": {"Zed Quill": ["zedquill"]}}


def good_cards():
    return [card("act1-1", "act1", "police_office", "present", "before_death", [person("detective", "neutral", "worried", "worried", True), person("officer", "neutral", "uneasy", "uneasy", True)], "act1.s1", "detective"),
            card("act1-2", "act1", "home_kitchen", "present", "after_death", [person("mother", "sad", "crying", "sad", True, "close_family"), person("father", "sad", "sad", "sad", True, "close_family")], "act1.s2", "mother",
                 spots=("kettle", "cup_down", "tap")),
            card("act2-1", "act2", "home_living", "past", "before_death", [person("mother", "neutral", "uneasy", "uneasy"), person("father", "neutral", "neutral", "neutral"), person("neighbour", "neutral", "neutral", "neutral", True)], "act2.s1", "mother",
                 spots=("door_front", "sofa", "floorboard"), transition_in={"type": "to_past", "motif": "past"}, time_gap=True)]


def good_source():
    acts = [ActSource(id="act1", plan={"title": "One"}, text="The detective came. The mother wept.", words=6), ActSource(id="act2", plan={"title": "Two"}, text="It was earlier. Zed Quill left.", words=6)]
    return CaseSource(case_id=0, plan_id=1, final_id=2, central_question="q", last_answer="a", withheld_names=[{"name": "Zed Quill", "role": "culprit", "reveal_act": "act2"}], acts=acts)


def parsed(cast=None, cards=None):
    cast_d = copy.deepcopy(cast or good_cast())
    cards_d = copy.deepcopy(cards or good_cards())
    return cast_plan_from_dict(cast_d, CFG), cards_from_list(cards_d, CFG)
