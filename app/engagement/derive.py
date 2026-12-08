"""The call-to-action of the other languages, derived from the approved English text by the app's native writer (role `opening_native_writer`, the model
that writes a language's opening in its own words). Each text is then back-translated by a second call that never sees the English, so the owner can check
what it really says. A derived text is stored in config as `derived_pending_owner_check`."""

from __future__ import annotations

import json
from dataclasses import dataclass

from app.agents.runner import run_agent
from app.core.ai_config import ai_config
from app.core.prompts import prompt
from app.providers.generation import get_generation_provider

ROLE = "opening_native_writer"


@dataclass
class Derived:
    language: str
    channel: str
    text: str
    headline: str
    subline: str
    back_translation: str


class DerivationError(RuntimeError):
    pass


class NativeCtaWriter:
    def __init__(self):
        self.gen = get_generation_provider()
        self.cfg = ai_config.engagement_settings()

    async def _ask(self, prompt_name: str, payload: dict) -> dict:
        data, _ = await run_agent(ROLE, self.gen, json.dumps(payload, ensure_ascii=False), system=prompt(prompt_name))
        if not isinstance(data, dict):
            raise DerivationError(f"{prompt_name}: the writer did not answer with JSON")
        return data

    async def derive(self, language: str) -> Derived:
        english = self.cfg.wording_for("en")
        channel = ai_config.channels[language].name
        got = await self._ask("engagement/native_cta", {"language": language, "channel": channel, "english": english.text,
                                                         "headline_english": english.headline.format(brand=ai_config.channels["en"].name),
                                                         "subline_english": english.subline})
        text, headline, subline = (str(got.get(k) or "").strip() for k in ("text", "headline", "subline"))
        if channel not in text:
            raise DerivationError(f"{language}: the text does not name the channel {channel!r}")
        if headline.count("{brand}") != 1 or not subline:
            raise DerivationError(f"{language}: the card lines are not usable: {headline!r} / {subline!r}")
        back = await self._ask("engagement/back_translation", {"language": language, "text": text})
        return Derived(language, channel, text, headline, subline, str(back.get("english") or "").strip())
