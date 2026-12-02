"""Give every live Short on YouTube its full film as the related video. Start Chrome first with its own profile and a debugging port, sign in to YouTube Studio once, then:
    PYTHONPATH=. .venv/bin/python scripts/youtube_related_videos.py [language ...]"""

from __future__ import annotations

import sys

from playwright.sync_api import sync_playwright

from app.db.base import SessionLocal
from app.youtube_publishing.end_screens import ChromeStudio, EndScreenError
from app.youtube_publishing.related_video import RelatedVideoMaker, apply_to, shorts_without_related_video


def main(languages: set[str]) -> int:
    with SessionLocal() as db:
        todo = [row for row in shorts_without_related_video(db) if not languages or row[1] in languages]
        failed = 0
        with sync_playwright() as playwright:
            maker = RelatedVideoMaker(ChromeStudio(playwright))
            for publication_id, language in todo:
                try:
                    print(f"publication {publication_id} ({language}): {apply_to(db, publication_id, maker)}", flush=True)
                except EndScreenError as exc:
                    failed += 1
                    print(f"publication {publication_id} ({language}): FAILED {exc.reason}: {exc}", flush=True)
                    maker.studio.recover()
                except Exception as exc:  # noqa: BLE001 - one Short's browser trouble does not stop the others
                    failed += 1
                    print(f"publication {publication_id} ({language}): FAILED {type(exc).__name__}: {exc}", flush=True)
                    maker.studio.recover()
            maker.studio.close()
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(set(sys.argv[1:])))
