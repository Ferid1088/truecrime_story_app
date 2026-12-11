"""Deterministic hard gates for a title candidate (no LLM, no network).

Each gate returns a rejection reason or None. Memorability, curiosity and
native quality are NOT decided here — those are critic opinions that only
rank candidates which passed these gates."""

from __future__ import annotations

import re

from app.core.ai_config import ai_config
from app.identity.titles import clean_title, title_budget
from app.naming.normalize import norm_title

_ARABIC = re.compile(r"[؀-ۿݐ-ݿ]")
_LATIN = re.compile(r"[A-Za-zÀ-ɏ]")
_SHOUT = re.compile(r"\b[A-ZÄÖÜ]{4,}\b")


def word_count(title: str) -> int:
    return len(norm_title(title).split())


def brevity_score(title: str) -> float:
    cfg = ai_config.case_naming
    n = word_count(title)
    lo, hi = cfg.preferred_words
    if lo <= n <= hi:
        return 1.0
    if n < lo:
        return max(0.0, n / lo)
    return max(0.0, 1.0 - (n - hi) / max(cfg.max_words - hi + 1, 1))


def gate_length(title: str, language: str) -> str | None:
    cfg = ai_config.case_naming
    n = word_count(title)
    if n < cfg.min_words:
        return f"too short ({n} words: a title says what happened, at least {cfg.min_words} words)"
    if n > cfg.max_words:
        return f"too long ({n} words, max {cfg.max_words})"
    room = min(cfg.max_chars, title_budget(language))
    if len(title) > room:
        return f"too long ({len(title)} characters, max {room} once the status and the channel are added)"
    return None


def gate_style(title: str, language: str) -> str | None:
    cfg = ai_config.case_naming
    if clean_title(title) != title.strip():
        return "contains an episode number or stray punctuation"
    if _SHOUT.search(title):
        return "ALL CAPS word"
    if "!" in title or title.strip().endswith("…"):
        return "exclamation or trailing ellipsis"
    if cfg.reject_bare_questions and re.search(r"[?؟]\s*$", title.strip()) and not re.search(r"[.:;–—،؛]\s", title.rsplit("?", 1)[0].rsplit("؟", 1)[0]):
        return "a bare question (false-question clickbait): state what happened first"
    return None


def gate_generic(title: str, language: str) -> str | None:
    n = norm_title(title)
    for phrase in ai_config.case_naming.generic_phrases.get(language, []):
        p = norm_title(phrase)
        if n == p or (n.startswith(p + " ") and len(n.split()) <= len(p.split()) + 1):
            return f"generic title ('{phrase}')"
    return None


def gate_hint(title: str, language: str) -> str | None:
    """A title states what was reported without a word that casts doubt on it (alleged, supposed, 'angeblich') and without asking whether an account is true."""
    from app.documentary.youtube_description import stem_in

    term = stem_in(title, language, ai_config.description_settings().hint_stems.get(language, []))
    return f"signals doubt about an account or hints at staging ('{term}'): state what was reported plainly" if term else None


def gate_not_just_the_name(title: str, ctx: dict) -> str | None:
    n = norm_title(title)
    names = [ctx.get("canonical_case_name") or "", *ctx.get("known_public_names", [])]
    for name in names:
        if n and n == norm_title(str(name)):
            return "is the case name, not an editorial title"
    return None


def gate_script(title: str, language: str) -> str | None:
    """Right script for the language (no Latin transliteration of fa/ar)."""
    letters = [c for c in title if c.isalpha()]
    if not letters:
        return "no letters"
    arabic = sum(1 for c in letters if _ARABIC.match(c))
    entry = ai_config.multilingual.language_catalog.get(language)
    arabic_script = language in ("fa", "ar") or (entry is not None and entry.direction == "rtl")
    if arabic_script and arabic / len(letters) < 0.8:
        return f"{language} title must be written in Arabic script"
    if not arabic_script and arabic:
        return f"{language} title contains Arabic script"
    return None


def gate_not_copy_of(title: str, language: str, others: dict[str, list[str]]) -> str | None:
    """A non-English title identical to another language's title is a copy,
    not a native title (proper nouns excepted when the title is just one)."""
    n = norm_title(title)
    for lang, titles in others.items():
        if lang != language and n in {norm_title(t) for t in titles}:
            return f"identical to the {lang} title (not native)"
    return None


def gate_discouraged(title: str, language: str) -> str | None:
    """A title with a word that suppresses reach or ads (config creative_pack.title_rules.discouraged_words) is rejected, naming the safe words."""
    from app.covers import title_rules

    return title_rules.refusal(title, language)


def gate_epistemic(title: str, language: str, ctx: dict) -> str | None:
    if ctx.get("claim_limits", {}).get("may_state_guilt"):
        return None
    stems = [norm_title(s) + ("=" if s.endswith("=") else "") for s in ai_config.case_naming.accusation_terms.get(language, [])]
    for tok in norm_title(title).split():
        forms = {tok}
        if language == "ar":              # definite article / clitics: القاتل, والقاتل
            forms |= {tok[2:], tok[3:]} if tok.startswith(("ال", "لل")) or tok.startswith("وال") else set()
        for stem in stems:
            if not stem:
                continue
            if stem.endswith("="):             # a whole word only: the stem alone is a different word with other endings (وحش monster, but وحشي brutal)
                hit = stem[:-1] in forms
            else:                              # German compounds (Kindermörder) carry the stem inside the word
                hit = any((stem in f if language == "de" and len(stem) >= 5 else f.startswith(stem)) for f in forms if f)
            if hit:
                return f"states guilt or killing as fact ('{tok}') but responsibility is not established"
    return None


def run_gates(title: str, language: str, ctx: dict,
              others: dict[str, list[str]] | None = None) -> str | None:
    """First failing gate's reason, else None."""
    for reason in (gate_length(title, language), gate_style(title, language),
                   gate_script(title, language), gate_discouraged(title, language), gate_generic(title, language), gate_hint(title, language),
                   gate_not_just_the_name(title, ctx),
                   gate_epistemic(title, language, ctx),
                   gate_not_copy_of(title, language, others or {})):
        if reason:
            return reason
    return None


def run_owner_gates(title: str, language: str, ctx: dict) -> str | None:
    """The only checks a title the owner wrote himself must pass (owner order 2026-12-11: no style, collision, wording or critic rules for his own titles): it fits what YouTube
    accepts once the status and the channel are added, and, while a case's responsibility is not established, it does not state guilt as fact."""
    room = min(ai_config.case_naming.max_chars, title_budget(language))
    if len(title) > room:
        return f"too long ({len(title)} characters, max {room} once the status and the channel are added)"
    return gate_epistemic(title, language, ctx)
