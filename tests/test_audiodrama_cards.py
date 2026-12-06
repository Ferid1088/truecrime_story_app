"""The cards are read strictly: a missing, unknown or out-of-vocabulary field is an error the Director repairs."""

import pytest
from audiodrama_plan_support import CFG, good_cards, good_cast, good_source

from app.audiodrama.cards import CardError, card_from_dict, cards_from_list, cast_plan_from_dict


def test_a_valid_card_and_cast_plan_are_read():
    cards = cards_from_list(good_cards(), CFG)
    assert [c.id for c in cards] == ["act1-1", "act1-2", "act2-1"] and cards[0].speaking == ["detective", "officer"] and cards[2].time_layer == "past"
    assert cast_plan_from_dict(good_cast(), CFG).role("mother").grief_class == "close_family"


def test_a_missing_unknown_or_out_of_vocabulary_field_is_an_error_naming_it():
    card = good_cards()[0]
    del card["want"]
    card["colour"] = 1
    card["ending_type"] = "explosion"
    with pytest.raises(CardError) as error:
        card_from_dict(card, CFG)
    assert "unknown fields ['colour']" in str(error.value) and "ending_type" in str(error.value)


def test_a_state_that_is_not_on_the_ladder_is_an_error():
    card = good_cards()[0]
    card["characters"][0]["entry_state"] = "joyful"
    with pytest.raises(CardError, match="entry_state"):
        card_from_dict(card, CFG)


def test_a_role_listed_twice_in_the_cast_plan_is_an_error():
    cast = good_cast()
    cast["roles"].append(cast["roles"][0])
    with pytest.raises(CardError, match="listed twice"):
        cast_plan_from_dict(cast, CFG)


def test_sentences_get_ids_and_a_source_finds_them():
    source = good_source()
    assert source.acts[0].sentences() == [("act1.s1", "The detective came."), ("act1.s2", "The mother wept.")]
    assert source.sentence("act2.s2") == "Zed Quill left."


def test_the_first_cards_are_the_whole_cards_nearest_to_the_wanted_minutes():
    from app.audiodrama.cards import first_cards
    cards = cards_from_list(good_cards(), CFG)
    wps = CFG.drama.words_per_second
    each = cards[0].seconds(wps)
    assert len(first_cards(cards, each / 60 * 2.1, wps)) == 2 and len(first_cards(cards, each / 60 * 0.4, wps)) == 1 and len(first_cards(cards, None, wps)) == 3
