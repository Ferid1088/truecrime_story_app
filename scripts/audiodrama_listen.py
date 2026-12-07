"""The voice listener on the dry takes of a test: what a listening model hears in each line (words, feeling, natural, glitch). Written to <work>/voice_listener.json.

    PYTHONPATH=. .venv/bin/python scripts/audiodrama_listen.py --case 448 --work data/audiodrama/test4
"""

from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path

from app.audiodrama.parser import ScriptParser
from app.audiodrama.voice_listener import VoiceListener
from app.core.ai_config import ai_config
from app.db.base import SessionLocal


async def main(args) -> None:
    cfg, work = ai_config.audiodrama_settings(), Path(args.work)
    script = ScriptParser(cfg).parse((work / "performed.txt").read_text(encoding="utf-8"), args.language)
    with SessionLocal() as db:
        heard = await VoiceListener(db, args.case).hear_all(script, work / "review")
    (work / "voice_listener.json").write_text(json.dumps([h.__dict__ for h in heard], ensure_ascii=False, indent=1), encoding="utf-8")
    bad = [h for h in heard if h.words == "different" or h.feeling_matches == "no" or not h.natural or h.glitch not in ("none", "")]
    print(f"{len(heard)} lines heard, {len(bad)} with a problem")
    for h in bad:
        print(f"  {h.line} {h.role} [{h.delivery}] words {h.words}, feeling {h.feeling} ({h.feeling_matches}), natural {h.natural}, glitch {h.glitch}: {h.note}")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--case", type=int, required=True)
    p.add_argument("--language", default="fa")
    p.add_argument("--work", required=True)
    asyncio.run(main(p.parse_args()))
