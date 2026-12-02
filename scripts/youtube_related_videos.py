"""Give every live Short on YouTube its full film as the related video now (the application does it by itself, one video at every poll; this is for doing a language at once). Start Chrome first
with its own profile and a debugging port, sign in to YouTube Studio once, then:
    PYTHONPATH=. .venv/bin/python scripts/youtube_related_videos.py [language ...]
What happened is written as an event of each Short, exactly as the application does."""

from __future__ import annotations

import sys

from app.db.base import SessionLocal
from app.youtube_publishing.related_video import apply_after_public, shorts_without_related_video


def main(languages: set[str]) -> int:
    with SessionLocal() as db:
        todo = [row for row in shorts_without_related_video(db) if not languages or row[1] in languages]
    failed = 0
    for publication_id, language in todo:
        result = apply_after_public(publication_id)
        failed += result.startswith("failed")
        print(f"publication {publication_id} ({language}): {result}", flush=True)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(set(sys.argv[1:])))
