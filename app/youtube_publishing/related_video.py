"""The related video of a YouTube Short: the field in YouTube Studio's details page that points a viewer of the Short to the language's full film. YouTube's Data API has no such field, so the page is
driven through the owner's own signed-in Chrome, exactly as the end screen of a film is (end_screens.py). A Short that has its film in the field is left alone."""

from __future__ import annotations

import json
import logging

from sqlalchemy.orm import Session

from app.db.models import Publication
from app.youtube_publishing.channels import YouTubeChannels
from app.youtube_publishing.end_screens import ALREADY, APPLIED, ChromeStudio, EndScreenError, EndScreenMaker

log = logging.getLogger(__name__)


def film_of(db: Session, short: Publication) -> Publication | None:
    """The full film of the Short's case and language that is live on YouTube."""
    return (db.query(Publication).filter(Publication.case_id == short.case_id, Publication.language == short.language, Publication.platform == "youtube", Publication.kind == "film",
                                         Publication.status == "published", Publication.remote_id.isnot(None)).order_by(Publication.id.desc()).first())


def film_title(film: Publication) -> str:
    return (json.loads(film.metadata_json or "{}").get("title") or "").strip()


class RelatedVideoMaker(EndScreenMaker):
    def apply_related(self, language: str, channel_id: str, short_id: str, title: str) -> str:
        """Contents (the Shorts tab is not needed: the Short's page is opened by its address once the channel is active), the field "related video", the film, Speichern, back to the contents."""
        cfg, labels, studio = self.cfg, self.cfg.labels, self.studio
        url = cfg.details_url.format(video_id=short_id)
        self.make_active(language, cfg.content_url.format(channel_id=channel_id), labels.contents)
        studio.open(url)
        try:
            if not studio.shows(labels.related_video):
                raise EndScreenError("details_not_found", f"the page of {short_id} shows no {labels.related_video!r}")
            if studio.shows(title):                                  # the field already shows the film
                return ALREADY
            studio.choose_related_video(labels.related_video, labels.related_search, title)
            studio.press_button(labels.save)
            studio.open(url)
            if not studio.shows(title):
                raise EndScreenError("not_saved", f"the related video of {short_id} was not saved")
            return APPLIED
        finally:
            studio.back_to_contents(labels.back_to_contents)


def shorts_without_related_video(db: Session) -> list[tuple[int, str]]:
    """(publication id, language) of every Short that is live on YouTube and whose language has a live film."""
    shorts = db.query(Publication).filter(Publication.platform == "youtube", Publication.kind == "short", Publication.status == "published", Publication.remote_id.isnot(None)).order_by(Publication.language, Publication.id).all()
    return [(p.id, p.language) for p in shorts if film_of(db, p) is not None and YouTubeChannels(db).channel_id(p.language)]


def apply_to(db: Session, publication_id: int, maker: RelatedVideoMaker) -> str:
    pub = db.get(Publication, publication_id)
    film = film_of(db, pub)
    if film is None or not film_title(film):
        raise EndScreenError("no_film", f"the {pub.language} film of this case is not live on YouTube yet")
    return maker.apply_related(pub.language, YouTubeChannels(db).channel_id(pub.language), pub.remote_id, film_title(film))


def apply_after_public(publication_id: int) -> str:
    """The related video of a Short that has just become public. It never undoes the publication: what happened, or why it failed, is written as an event of the publication, and
    `scripts/youtube_related_videos.py` gives a Short its related video later. Runs in a thread of its own (the browser driver is synchronous)."""
    from playwright.sync_api import sync_playwright

    from app.db.base import SessionLocal
    from app.publishing.registry import PublicationRegistry

    with SessionLocal() as db:
        pub = db.get(Publication, publication_id)
        registry = PublicationRegistry(db)
        try:
            with sync_playwright() as playwright:
                studio = ChromeStudio(playwright)
                try:
                    result = apply_to(db, publication_id, RelatedVideoMaker(studio))
                finally:
                    studio.close()
            registry.event(pub, "youtube_related_video", result)
        except Exception as exc:  # noqa: BLE001 - the Short is public already: a missing related video is reported, not raised
            result = f"failed: {type(exc).__name__}: {exc}"[:300]
            registry.event(pub, "youtube_related_video_failed", result)
            log.warning("related video of publication %s: %s", publication_id, result)
        db.commit()
        return result
