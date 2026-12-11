"""Swedish numbers for the voice: what a native narrator says for the digits left in a script ("kl. 7" -> "klockan sju", "den 3 maj 1999" -> "den tredje maj
nittonhundranittionio", "12,50 kr" -> "tolv kronor femtio öre", "112" near "nödnummer" -> "ett ett två").

The Swedish writer is told to write numbers as words, so this is the safety net for what remains. Words come from `sv_words`; the rules run in a fixed order
(a rule that has said a number leaves no digits for the later ones)."""

from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel

from app.documentary.spoken_numbers.base import LanguageNumbers
from app.documentary.spoken_numbers.sv_words import MAX_CARDINAL, cardinal, decimals, digits, ordinal, year

MONTHS = ["januari", "februari", "mars", "april", "maj", "juni", "juli", "augusti", "september", "oktober", "november", "december"]
MONTH_PATTERN = "|".join(MONTHS)
CURRENCIES = {"kr": ("krona", "kronor", "öre"), "€": ("euro", "euro", "cent"), "$": ("dollar", "dollar", "cent"), "£": ("pund", "pund", "penny")}
UNITS = {"km/h": "kilometer i timmen", "km": "kilometer", "kg": "kilo", "cm": "centimeter", "mm": "millimeter", "m": "meter", "g": "gram", "l": "liter", "°C": "grader"}
EMERGENCY_WORDS = {"nödnummer", "nödnumret", "ring", "ringde", "ringer", "larma", "larmade", "sos", "polisen", "ambulans", "112", "nödsamtal", "jourhavande"}
UNIT_PATTERN = "|".join(re.escape(unit) for unit in sorted(UNITS, key=len, reverse=True))
CURRENCY_PATTERN = "|".join(re.escape(sign) for sign in CURRENCIES)


class Options(BaseModel):
    """What a project owner may reasonably flip; the defaults are the narrator habits."""

    emergency_numbers: Literal["digits_in_context", "digits_always", "number_always"] = "digits_in_context"  # 112: digit by digit near "nödnummer" and the like
    years_2000s: Literal["cardinal"] = "cardinal"  # 2024: "tvåtusen tjugofyra"
    round_the_clock: str = "dygnet runt"  # what "24/7" is


class Numbers(LanguageNumbers):
    """Turns the digits of a Swedish text into words, rule by rule in a fixed order."""

    DATE_TEXT = re.compile(rf"\b(?P<d>\d{{1,2}})(?::[ae])?\s+(?P<m>{MONTH_PATTERN})\b(?:\s+(?P<y>\d{{4}})\b)?", re.IGNORECASE)
    DATE_ISO = re.compile(r"\b(?P<y>(?:1[1-9]|20)\d{2})-(?P<m>0[1-9]|1[0-2])-(?P<d>0[1-9]|[12]\d|3[01])\b")
    ORDINAL = re.compile(r"\b(?P<n>\d{1,2}):(?:a|e)\b")
    TIME = re.compile(r"\b(?P<h>[01]?\d|2[0-3])[:.](?P<mi>[0-5]\d)\b(?!\d)")
    CLOCK_ABBREVIATION = re.compile(r"\bkl\.\s*(?=\d)", re.IGNORECASE)
    PERCENT = re.compile(r"(?P<int>\d+)(?:,(?P<dec>\d+))?\s?(?P<sign>%|‰)")
    MONEY_AFTER = re.compile(rf"(?P<int>\d[\d ]*)(?:,(?P<dec>\d{{1,2}}))?\s?(?P<cur>{CURRENCY_PATTERN})(?![\wåäö])")
    MONEY_BEFORE = re.compile(rf"(?P<cur>[€$£])\s?(?P<int>\d[\d ]*)(?:[.,](?P<dec>\d{{1,2}}))?")
    UNIT = re.compile(rf"(?P<int>\d+)(?:,(?P<dec>\d+))?\s?(?P<unit>{UNIT_PATTERN})(?![\wåäö/])")
    RANGE = re.compile(r"\b(?P<a>\d+)\s?[–-]\s?(?=\d)")
    SIGN = re.compile(r"(?<![\w])(?P<sign>[+−-])(?=\d)")
    ROUND = re.compile(r"\b24/7\b")
    PHONE = re.compile(r"(?<![\w])(?P<prefix>\+\d{2}|0)(?P<rest>[\d ()/-]{6,})")
    DECIMAL = re.compile(r"\b(?P<int>\d+),(?P<dec>\d+)\b")
    YEAR = re.compile(r"\b(?P<y>1[1-9]\d{2}|20\d{2})\b")
    DECADE = re.compile(r"\b(?P<n>(?:19|20)?\d0)-?talet\b")
    CARDINAL = re.compile(r"\b(?P<n>\d{1,3}(?: \d{3})+|\d+)\b")
    EMERGENCY = re.compile(r"\b(?P<n>112|114 14|113 13|1177)\b")

    def __init__(self, options: dict, max_value: int):
        super().__init__(options, max_value)
        self.settings = Options.model_validate(options)
        self.rules = [self._round_the_clock, self._dates, self._ordinals, self._times, self._phones, self._ranges, self._money, self._percents, self._units, self._signs,
                      self._emergency, self._decades, self._years, self._decimals, self._cardinals]

    def convert(self, text: str) -> str:
        text = re.sub(r"(?<=\d)[  ](?=\d{3}(?!\d))", "", text)
        for rule in self.rules:
            text = rule(text)
        return text

    # -- words --------------------------------------------------------------------------------------------------------------------------------------------
    def _number(self, value: int, one: str = "ett") -> str:
        return digits(str(value)) if value > min(self.max_value, MAX_CARDINAL) else cardinal(value, one)

    @staticmethod
    def _integer(text: str) -> int:
        return int(re.sub(r"\s", "", text))

    def _year_words(self, value: int) -> str:
        return year(value)

    # -- dates, ordinals, times -----------------------------------------------------------------------------------------------------------------------
    def _dates(self, text: str) -> str:
        text = self.DATE_ISO.sub(lambda m: f"{ordinal(int(m['d']))} {MONTHS[int(m['m']) - 1]} {self._year_words(int(m['y']))}", text)
        return self.DATE_TEXT.sub(self._date_text, text)

    def _date_text(self, match: re.Match) -> str:
        day = ordinal(int(match["d"]))
        if day is None or int(match["d"]) > 31:
            return match.group()
        words = f"{day} {match['m']}"
        return words + (f" {self._year_words(int(match['y']))}" if match["y"] else "")

    def _ordinals(self, text: str) -> str:
        return self.ORDINAL.sub(lambda m: ordinal(int(m["n"])) or m.group(), text)

    def _times(self, text: str) -> str:
        text = self.CLOCK_ABBREVIATION.sub("klockan ", text)
        return self.TIME.sub(lambda m: f"{cardinal(int(m['h']))} {cardinal(int(m['mi']))}" if int(m["mi"]) else cardinal(int(m["h"])), text)

    def _round_the_clock(self, text: str) -> str:
        return self.ROUND.sub(self.settings.round_the_clock, text)

    # -- codes ----------------------------------------------------------------------------------------------------------------------------------------------
    def _phones(self, text: str) -> str:
        return self.PHONE.sub(self._phone, text)

    def _phone(self, match: re.Match) -> str:
        """A telephone number digit by digit in its written groups; "+46" is "plus fyra sex"."""
        groups = [part for part in re.split(r"[ ()/-]+", match["rest"].strip(" ()/-")) if part]
        if len(match["prefix"].lstrip("+")) + sum(len(part) for part in groups) < 7:
            return match.group()
        head = "plus " + digits(match["prefix"][1:]) if match["prefix"].startswith("+") else digits(match["prefix"])
        return ", ".join([head, *(digits(group) for group in groups)])

    def _emergency(self, text: str) -> str:
        if self.settings.emergency_numbers == "number_always":
            return text
        return self.EMERGENCY.sub(self._emergency_number, text)

    def _emergency_number(self, match: re.Match) -> str:
        if self.settings.emergency_numbers == "digits_in_context" and not self._near_emergency_word(match):
            return match.group()
        return ", ".join(digits(part) for part in match["n"].split())

    @staticmethod
    def _near_emergency_word(match: re.Match) -> bool:
        before = re.split(r"[.!?]", match.string[: match.start()])[-1]
        after = re.split(r"[.!?]", match.string[match.end():])[0]
        words = [word.lower() for word in re.findall(r"[\wåäöÅÄÖ]+", before)[-8:] + re.findall(r"[\wåäöÅÄÖ]+", after)[:4]]
        return any(word in EMERGENCY_WORDS for word in words)

    # -- ranges, signs, money, percents, units --------------------------------------------------------------------------------------------------------------
    def _ranges(self, text: str) -> str:
        return self.RANGE.sub(lambda m: f"{self._number(int(m['a']))} till ", text)

    def _signs(self, text: str) -> str:
        return self.SIGN.sub(lambda m: "plus " if m["sign"] == "+" else "minus ", text)

    def _money(self, text: str) -> str:
        text = self.MONEY_AFTER.sub(self._money_amount, text)
        return self.MONEY_BEFORE.sub(self._money_amount, text)

    def _money_amount(self, match: re.Match) -> str:
        """"12,50 kr" as "tolv kronor femtio öre", "1 kr" as "en krona", "0,99 €" as "nittionio cent"."""
        singular, plural, subunit = CURRENCIES[match["cur"]]
        value, decimals_text = self._integer(match["int"]), match["dec"]
        minor = int(decimals_text.ljust(2, "0")) if decimals_text else 0
        if value == 0 and minor:
            return f"{cardinal(minor, 'en' if match['cur'] == '$' else 'ett')} {subunit}"
        words = f"{self._number(value, 'en')} {singular if value == 1 else plural}"
        return words if minor == 0 else f"{words} {cardinal(minor)} {subunit}"

    def _percents(self, text: str) -> str:
        return self.PERCENT.sub(self._percent, text)

    def _percent(self, match: re.Match) -> str:
        word = "procent" if match["sign"] == "%" else "promille"
        if match["dec"]:
            return f"{self._number(int(match['int']))} komma {decimals(match['dec'])} {word}"
        return f"{self._number(int(match['int']))} {word}"

    def _units(self, text: str) -> str:
        return self.UNIT.sub(self._unit, text)

    def _unit(self, match: re.Match) -> str:
        """"120 km/h" as "hundratjugo kilometer i timmen", "-5 °C" as "minus fem grader"; "5 kg" as "fem kilo"."""
        words = UNITS[match["unit"]]
        if match["dec"]:
            return f"{self._number(int(match['int']))} komma {decimals(match['dec'])} {words}"
        return f"{self._number(int(match['int']), 'en' if match['unit'] in {'l', 'm'} else 'ett')} {words}"

    # -- decades, years, decimals, cardinals ----------------------------------------------------------------------------------------------------------------
    def _decades(self, text: str) -> str:
        """"1990-talet" and "90-talet" as "nittiotalet"."""
        return self.DECADE.sub(lambda m: cardinal(int(m["n"]) % 100 or 100) + "talet", text)

    def _years(self, text: str) -> str:
        return self.YEAR.sub(lambda m: self._year_words(int(m["y"])), text)

    def _decimals(self, text: str) -> str:
        return self.DECIMAL.sub(lambda m: f"{self._number(int(m['int']))} komma {decimals(m['dec'])}", text)

    def _cardinals(self, text: str) -> str:
        return self.CARDINAL.sub(self._cardinal, text)

    def _cardinal(self, match: re.Match) -> str:
        """A plain number; one with a leading zero is read digit by digit."""
        raw = match["n"]
        return digits(raw) if len(raw) > 1 and raw.startswith("0") else self._number(self._integer(raw))
