"""The words of Swedish numbers: cardinals (a group of up to three digits is one word, "tvåhundratrettiofyra"; the groups are written apart), ordinals,
years, digit by digit, and decimals. "ett" is the bare form and the neuter ("ett barn"), "en" the common-gender form ("en man")."""

from __future__ import annotations

ONES = ["noll", "ett", "två", "tre", "fyra", "fem", "sex", "sju", "åtta", "nio"]
TEENS = ["tio", "elva", "tolv", "tretton", "fjorton", "femton", "sexton", "sjutton", "arton", "nitton"]
TENS = ["", "", "tjugo", "trettio", "fyrtio", "femtio", "sextio", "sjuttio", "åttio", "nittio"]
ORDINAL_ONES = ["nollte", "första", "andra", "tredje", "fjärde", "femte", "sjätte", "sjunde", "åttonde", "nionde"]
ORDINAL_TEENS = ["tionde", "elfte", "tolfte", "trettonde", "fjortonde", "femtonde", "sextonde", "sjuttonde", "artonde", "nittonde"]
ORDINAL_TENS = ["", "", "tjugonde", "trettionde", "fyrtionde", "femtionde", "sextionde", "sjuttionde", "åttionde", "nittionde"]
MAX_CARDINAL = 10 ** 12 - 1


def _below_hundred(value: int, one: str) -> str:
    if value < 10:
        return one if value == 1 else ONES[value]
    if value < 20:
        return TEENS[value - 10]
    tens, ones = divmod(value, 10)
    return TENS[tens] + ("" if ones == 0 else (one if ones == 1 else ONES[ones]))


def _group(value: int, one: str) -> str:
    """A number from 1 to 999 as one word: 100 is "hundra" and 200 is "tvåhundra"."""
    hundreds, rest = divmod(value, 100)
    head = "" if hundreds == 0 else ("hundra" if hundreds == 1 else ONES[hundreds] + "hundra")
    return head + ("" if rest == 0 else _below_hundred(rest, one))


def cardinal(value: int, one: str = "ett") -> str:
    """The cardinal in words; `one` is what a closing 1 is ("ett" bare, "en" before a common-gender noun). 0 is "noll"."""
    if value == 0:
        return "noll"
    thousands, rest = divmod(value, 1000)
    words = []
    for scale, singular, plural in ((10 ** 9, "miljard", "miljarder"), (10 ** 6, "miljon", "miljoner")):
        count, value_rest = divmod(value, scale)
        if count:
            words.append(f"en {singular}" if count == 1 else f"{cardinal(count, 'en')} {plural}")
            value = value_rest
        thousands, rest = divmod(value, 1000)
    if thousands:
        words.append("tusen" if thousands == 1 else _group(thousands, "ett") + "tusen")
    if rest:
        words.append(_group(rest, one))
    return " ".join(words)


def ordinal(value: int) -> str | None:
    """The ordinal up to 99 ("tredje", "tjugoandra", "trettionde"); larger values have none here."""
    if not 1 <= value <= 99:
        return None
    if value < 10:
        return ORDINAL_ONES[value]
    if value < 20:
        return ORDINAL_TEENS[value - 10]
    tens, ones = divmod(value, 10)
    return ORDINAL_TENS[tens] if ones == 0 else TENS[tens] + ORDINAL_ONES[ones]


def year(value: int) -> str:
    """1100-1999 in hundreds ("nittonhundranittionio"), 2000 and later as a cardinal ("tjugohundra" is not said: "tvåtusen tjugofyra")."""
    if 1100 <= value <= 1999:
        hundreds, rest = divmod(value, 100)
        return cardinal(hundreds) + "hundra" + ("" if rest == 0 else _below_hundred(rest, "ett"))
    return cardinal(value)


def digits(text: str) -> str:
    """Digit by digit: a code, a phone number, a figure too long to be a quantity."""
    return " ".join(ONES[int(char)] for char in text if char.isdigit())


def decimals(fraction: str) -> str:
    """What follows "komma": digit by digit ("2,05" is "två komma noll fem")."""
    return digits(fraction)
