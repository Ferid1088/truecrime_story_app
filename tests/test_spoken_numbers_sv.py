"""Swedish numbers for the voice: cardinals, years, dates, clock, money, percents, units and phone numbers come out as the words a native narrator says, with no digit left."""

import pytest

from app.core.ai_config import ai_config
from app.documentary.spoken_numbers import reader_for
from app.documentary.spoken_numbers.sv_words import cardinal, ordinal, year


def say(text: str) -> str:
    return reader_for("sv", ai_config.voice.number_words["sv"], ai_config.voice.number_max).text(text)


@pytest.mark.parametrize("value,words", [
    (0, "noll"), (1, "ett"), (11, "elva"), (21, "tjugoett"), (100, "hundra"), (234, "tvåhundratrettiofyra"), (1000, "tusen"), (1001, "tusen ett"),
    (3500, "tretusen femhundra"), (100000, "hundratusen"), (1000000, "en miljon"), (2500000, "två miljoner femhundratusen"), (21000000, "tjugoen miljoner"),
])
def test_cardinals_are_written_in_swedish_groups(value, words):
    assert cardinal(value) == words


def test_a_closing_one_is_ett_bare_and_en_before_money():
    assert cardinal(21, "en") == "tjugoen" and cardinal(21) == "tjugoett" and say("1 kr") == "en krona"


def test_ordinals_and_years():
    assert ordinal(3) == "tredje" and ordinal(22) == "tjugoandra" and ordinal(30) == "trettionde" and ordinal(100) is None
    assert year(1999) == "nittonhundranittionio" and year(2007) == "tvåtusen sju"


@pytest.mark.parametrize("text,words", [
    ("Den 8 mars 2024", "Den åttonde mars tvåtusen tjugofyra"), ("2020-03-05", "femte mars tvåtusen tjugo"), ("kl. 12:15", "klockan tolv femton"),
    ("klockan 7", "klockan sju"), ("12,50 kr", "tolv kronor femtio öre"), ("15 %", "femton procent"), ("1 500 kr", "tusen femhundra kronor"),
    ("120 km/h", "hundratjugo kilometer i timmen"), ("10–12 km", "tio till tolv kilometer"), ("1990-talet", "nittiotalet"), ("2,5", "två komma fem"),
    ("Ring 112 nu", "Ring ett ett två nu"), ("+46 70 123 45 67", "plus fyra sex, sju noll ett två tre, fyra fem, sex sju"),
])
def test_what_a_native_narrator_says(text, words):
    assert say(text) == words


def test_no_digit_is_left_in_a_mixed_sentence():
    assert not any(c.isdigit() for c in say("Den 3 maj 1999 kl. 7.30 hittades 3 000 kr, 38 personer, 15 % och 5 kg."))
