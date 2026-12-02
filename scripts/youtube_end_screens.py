"""Give every live full film on YouTube its end screen now (the application does it by itself, one video at every poll; this is for doing a language at once). Start Chrome first with its own
profile and a debugging port, sign in to YouTube Studio once, then:
    PYTHONPATH=. .venv/bin/python scripts/youtube_end_screens.py [language ...]
What happened is written as an event of each film, exactly as the application does."""

from __future__ import annotations

import sys

from app.db.base import SessionLocal
from app.youtube_publishing.end_screens import apply_after_public, films_without_end_screen


def main(languages: set[str]) -> int:
    with SessionLocal() as db:
        todo = [row for row in films_without_end_screen(db) if not languages or row[1] in languages]
    failed = 0
    for publication_id, language, _channel_id, video_id in todo:
        result = apply_after_public(publication_id)
        failed += result.startswith("failed")
        print(f"publication {publication_id} ({language}, {video_id}): {result}", flush=True)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(set(sys.argv[1:])))
