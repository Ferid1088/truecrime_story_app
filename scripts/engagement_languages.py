"""Derives the call-to-action of the other production languages from the approved English text, stores it in config/parameters/engagement.json as
`derived_pending_owner_check`, voices each in the narrator's voice and writes the owner's samples.

    .venv/bin/python scripts/engagement_languages.py --out DIR     (paid: the native writer and ElevenLabs, only for what is not stored yet)
"""

from __future__ import annotations

import argparse
import asyncio
import json
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.ai_config import CONFIG_DIR, ai_config  # noqa: E402
from app.engagement.derive import NativeCtaWriter  # noqa: E402
from app.engagement.voice import CtaVoice  # noqa: E402

CONFIG = CONFIG_DIR / "parameters" / "engagement.json"


async def run(out: Path) -> None:
    cfg = ai_config.engagement_settings()
    raw = json.loads(CONFIG.read_text(encoding="utf-8"))
    writer, voice, lines = NativeCtaWriter(), CtaVoice(), []
    english = cfg.wording_for("en")
    lines.append(f"en | channel {ai_config.channels['en'].name} | approved by the owner\n  {english.text}\n  back-translation: (the approved English)\n")
    for language in ai_config.multilingual.production_languages:
        if language == "en":
            continue
        stored = raw["engagement"]["wording"].get(language)
        if stored is None:
            derived = await writer.derive(language)
            stored = {"status": "derived_pending_owner_check", "text": derived.text, "headline": derived.headline, "subline": derived.subline,
                      "back_translation": derived.back_translation}
            raw["engagement"]["wording"][language] = stored
            CONFIG.write_text(json.dumps(raw, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        cta = await voice.render_async(language, stored["text"])
        shutil.copyfile(cta.mp3, out / f"CTA {language.upper()} - Audio.mp3")
        lines.append(f"{language} | channel {ai_config.channels[language].name} | {stored['status']} | {cta.seconds:.1f} s"
                     f"{' | paid ' + str(cta.characters) + ' characters' if cta.paid else ' | from cache'}\n  {stored['text']}\n"
                     f"  card: {stored['headline']} / {stored['subline']}\n  back-translation: {stored.get('back_translation')}\n")
    (out / "CTA - Languages.txt").write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--out", required=True)
    asyncio.run(run(Path(p.parse_args().out)))
