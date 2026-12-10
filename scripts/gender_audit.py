"""Read-only gender audit and repair dry run of spoken versions (any language): every word of the text that contradicts the gender of the person it speaks as or about (beat, paragraph, person, gender, word),
the paragraphs a targeted repair (`app/audiodrama/gender_repair.py`) would touch and what re-voicing them would cost at most (the config price of a voiced character). No model call, nothing saved.
Usage: PYTHONPATH=. python scripts/gender_audit.py <spoken version id> [...]"""

from __future__ import annotations

import argparse
import json

from app.audiodrama.gender_repair import GenderRepair
from app.db.base import SessionLocal
from app.db.models import StoryVersion
from app.services.cost_model import load_pricing


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("versions", type=int, nargs="+")
    args = parser.parse_args()
    price = float(load_pricing()["tts"]["eleven_v4"]["eur_per_1m_characters"]) / 1_000_000
    with SessionLocal() as db:
        for vid in args.versions:
            version = db.get(StoryVersion, vid)
            plan = GenderRepair(db, version.case_id, object()).plan(version)
            meta = json.loads(version.narrative_structure)["perspective"]
            women = sum(1 for rows in meta["paragraphs"].values() for role in rows.values() if meta["roles"][role].get("gender") == "female")
            print(f"== version {vid} ({version.language}): {meta['turns']} turns, {women} by women")
            print(f"-- flagged places: {len(plan['flags'])} in {len(plan['paragraphs'])} paragraphs; wrong role titles: {len(plan['titles'])}")
            print(f"-- re-voice: {plan['characters']} characters (EUR {plan['characters'] * price:.2f}), up to {plan['characters_with_neighbours']} with the neighbouring paragraphs (EUR {plan['characters_with_neighbours'] * price:.2f})")
            for flag in plan["flags"]:
                print("  ", json.dumps(flag.as_dict(), ensure_ascii=False))
            for title, wrong in plan["titles"].items():
                print("   title", json.dumps({"title": title, "wrong_words": wrong}, ensure_ascii=False))


if __name__ == "__main__":
    main()
