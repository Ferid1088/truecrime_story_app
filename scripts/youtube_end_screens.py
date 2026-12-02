"""Give every live full film on YouTube its end screen (two video elements). Start Chrome first with its own profile and a debugging port, sign in to YouTube Studio once, then:
    PYTHONPATH=. .venv/bin/python scripts/youtube_end_screens.py [language ...]"""

from __future__ import annotations

import sys

from playwright.sync_api import sync_playwright

from app.db.base import SessionLocal
from app.youtube_publishing.end_screens import ChromeStudio, EndScreenError, EndScreenMaker, films_without_end_screen


def main(languages: set[str]) -> int:
    with SessionLocal() as db:
        todo = [row for row in films_without_end_screen(db) if not languages or row[1] in languages]
    failed = 0
    with sync_playwright() as playwright:
        maker = EndScreenMaker(ChromeStudio(playwright))
        for publication_id, language, channel_id, video_id in todo:
            try:
                print(f"publication {publication_id} ({language}, {video_id}): {maker.apply(language, channel_id, video_id)}", flush=True)
            except EndScreenError as exc:
                failed += exc.reason != "not_on_channel"          # a film that is no longer on its channel is skipped, not a failure
                print(f"publication {publication_id} ({language}, {video_id}): FAILED {exc.reason}: {exc}", flush=True)
                maker.studio.recover()
            except Exception as exc:  # noqa: BLE001 - one film's browser trouble does not stop the others
                failed += 1
                print(f"publication {publication_id} ({language}, {video_id}): FAILED {type(exc).__name__}: {exc}", flush=True)
                maker.studio.recover()
        maker.studio.close()
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(set(sys.argv[1:])))
