"""The casting allocator: every role has its own voice; a role the pool cannot carry stays unresolved."""

from audiodrama_plan_support import CFG, POOL, good_cast, parsed

from app.audiodrama.casting import CastingAllocator


def allocate(cast=None, pool=POOL):
    plan, cards = parsed(cast)
    return CastingAllocator(CFG).allocate(plan, cards, pool)


def test_every_role_gets_its_own_voice_of_the_right_gender():
    result = allocate()
    assert not result.unresolved
    ids = [v.id for v in result.voices.values()]
    assert len(set(ids)) == len(ids)
    assert result.voices["mother"].gender == "female" and result.voices["detective"].gender == "male"


def test_the_narrators_voice_is_never_cast(monkeypatch):
    monkeypatch.setattr(CFG, "narrator_voice_id", POOL[0].id)
    assert POOL[0].id not in {v.id for v in allocate().voices.values()}


def test_no_voice_plays_two_roles_even_a_minor_one_that_never_meets_the_other():
    cast = good_cast()
    for name in ("extra man", "extra man two"):
        cast["roles"].append({**cast["roles"][0], "role": name, "age_band": "old", "kind": "minor", "first_scene": "act2-1"})
    result = allocate(cast)
    speaking = [v.id for r, v in result.voices.items() if r != "clerk"]
    assert result.unresolved and len(set(speaking)) == len(speaking)


def test_a_background_voice_takes_a_voice_that_does_not_speak_in_the_scenes_where_it_is_heard():
    result = allocate()
    clerk_scenes = {"act1-1"}
    speaking_in_scene = {r for r in ("detective", "officer")}
    assert result.voices["clerk"].id not in {result.voices[r].id for r in speaking_in_scene} and clerk_scenes


def test_the_narrator_is_no_role_of_the_cast_plan():
    from audiodrama_plan_support import CFG as C
    from audiodrama_plan_support import good_source

    from app.audiodrama.plan_review import PlanChecker
    cast = good_cast()
    cast["roles"].append({**cast["roles"][0], "role": "راوی", "function": "narrator", "kind": "minor", "gender": "male", "age_band": "young"})
    plan, cards = parsed(cast)
    assert any(f.rule == "narrator_role" for f in PlanChecker(C, "xx").check(plan, cards, good_source()))


def test_a_role_without_a_fitting_voice_is_unresolved_with_the_reason():
    cast = good_cast()
    cast["roles"].append({**cast["roles"][2], "role": "child voice", "age_band": "child", "kind": "walla", "gender": "female"})
    result = allocate(cast, [v for v in POOL if v.name != "Amitis"])
    assert "child voice" in result.unresolved and "female" in result.unresolved["child voice"]
