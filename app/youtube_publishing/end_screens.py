"""The end screen of a full film: two video elements (left the one best for the viewer, right the latest upload), set in YouTube Studio's editor. YouTube's Data API has no end-screen
resource, so the editor is driven through the owner's own signed-in Chrome, reached over its debugging port (config/youtube_publishing.json, `end_screen`). A film that has an end
screen already is left alone."""

from __future__ import annotations

import logging
from typing import Protocol

from sqlalchemy.orm import Session

from app.db.models import Publication
from app.youtube_publishing.channels import YouTubeChannels
from app.youtube_publishing.config import EndScreenSettings, youtube_config

log = logging.getLogger(__name__)
APPLIED, ALREADY = "applied", "already_had_one"


class EndScreenError(RuntimeError):
    """`reason`: wrong_channel, not_on_channel, editor_not_found, template_not_found, not_saved."""

    def __init__(self, reason: str, message: str):
        super().__init__(message)
        self.reason = reason


class Studio(Protocol):
    """What the maker needs from the browser page (Playwright's page is wrapped in `ChromeStudio`)."""

    def open(self, url: str) -> None: ...
    def address(self) -> str: ...
    def lists_video(self, video_id: str) -> bool: ...
    def open_video(self, video_id: str) -> None: ...
    def back_to_contents(self, label: str) -> None: ...
    def choose_channel(self, handle: str) -> None: ...
    def has_button(self, label: str) -> bool: ...
    def choose_related_video(self, field: str, search: str, title: str) -> None: ...
    def click_text(self, label: str) -> None: ...
    def click_card_above(self, label: str, pixels: int) -> None: ...
    def press_button(self, label: str) -> None: ...
    def dismiss(self, label: str) -> None: ...
    def shows(self, text: str) -> bool: ...
    def recover(self) -> None: ...
    def close(self) -> None: ...


class EndScreenMaker:
    def __init__(self, studio: Studio, cfg: EndScreenSettings | None = None):
        self.studio, self.cfg = studio, cfg or youtube_config().end_screen

    def make_active(self, language: str, probe_url: str, marker: str) -> None:
        """Studio only edits the videos of the channel that is active in the signed-in account: when the page of the video does not show `marker`, switch to the language's channel in the account menu and
        look again. The page of the video itself decides (Studio's neutral address keeps leading to the channel last visited, whichever one the account menu made active)."""
        cfg, studio = self.cfg, self.studio
        studio.open(probe_url)
        if studio.shows(marker):
            return
        try:
            studio.open(cfg.studio_url)
            studio.choose_channel(cfg.handles[language])
        except Exception as exc:                           # the account menu did not behave: reported for this language, the others go on
            raise EndScreenError("wrong_channel", f"switching to the {language} channel failed: {type(exc).__name__}") from exc
        studio.open(probe_url)
        if not studio.shows(marker):
            raise EndScreenError("wrong_channel", f"the page of the video did not open after switching to the {language} channel")

    def open_video_from_contents(self, language: str, channel_id: str, video_id: str) -> None:
        """The way the owner goes: the channel's contents, the video in the list, its page. The right channel is active when the contents page opens (a channel that is not active shows an error page)."""
        cfg, labels, studio = self.cfg, self.cfg.labels, self.studio
        self.make_active(language, cfg.content_url.format(channel_id=channel_id), labels.contents)
        if not studio.lists_video(video_id):
            raise EndScreenError("not_on_channel", f"video {video_id} is not among the contents of the {language} channel (deleted or never public)")
        studio.open_video(video_id)

    def apply(self, language: str, channel_id: str, video_id: str) -> str:
        """Contents, the video, Editor, Abspann, Vorlage anwenden, "2 Videos" (the first element chosen by YouTube as best for the viewer, the second the latest upload), Speichern, then back to the
        channel's contents. Before each click the page must show what the click needs; otherwise the run stops with the reason and goes back."""
        cfg, labels, studio = self.cfg, self.cfg.labels, self.studio
        self.open_video_from_contents(language, channel_id, video_id)
        try:
            if not studio.shows(labels.editor_menu):
                raise EndScreenError("editor_not_found", f"the page of video {video_id} shows no {labels.editor_menu!r}: the signed-in account may not own it")
            studio.click_text(labels.editor_menu)
            studio.dismiss(labels.welcome)
            if not studio.shows(labels.end_screen):
                raise EndScreenError("editor_not_found", f"the editor of video {video_id} did not open on channel {channel_id}")
            if studio.has_button(labels.edit):
                return ALREADY
            studio.click_text(labels.end_screen)
            if not studio.shows(labels.apply_template):
                raise EndScreenError("template_not_found", f"video {video_id}: the end screen offers no {labels.apply_template!r}")
            studio.click_text(labels.apply_template)
            studio.click_card_above(labels.template, cfg.template_card_above_label_px)
            studio.press_button(labels.save)
            studio.open(cfg.editor_url.format(video_id=video_id))
            if not studio.has_button(labels.edit):
                raise EndScreenError("not_saved", f"the end screen of video {video_id} was not saved")
            return APPLIED
        finally:
            studio.back_to_contents(labels.back_to_contents)


class ChromeStudio:
    """The owner's Chrome, attached over its debugging port."""

    def __init__(self, playwright, cfg: EndScreenSettings | None = None):
        self.cfg = cfg or youtube_config().end_screen
        self.page = playwright.chromium.connect_over_cdp(self.cfg.cdp_url).contexts[0].new_page()          # a tab of its own: the owner's tabs are never driven or closed
        self.page.set_viewport_size({"width": self.cfg.viewport[0], "height": self.cfg.viewport[1]})

    def close(self) -> None:
        try:
            self.page.close()
        except Exception as exc:  # noqa: BLE001 - the tab may be closed already
            log.warning("the tab of the studio driver could not be closed: %s", exc)

    def open(self, url: str) -> None:
        self.page.goto(url)
        self.page.wait_for_timeout(self.cfg.load_wait_ms)
        for _ in range(self.cfg.recovery_reloads):          # Studio's error page is often only a failed load
            if not self._error_shown():
                return
            self.page.reload()
            self.page.wait_for_timeout(self.cfg.load_wait_ms)

    def _error_shown(self) -> bool:
        return self.page.get_by_text(self.cfg.labels.error, exact=False).count() > 0

    def recover(self) -> None:
        """After a failure the owner's Chrome must not be left on an error page: go back, one page after the other, until a page that works is reached (at most `recovery_back_steps`), else
        open Studio's start page."""
        try:
            for _ in range(self.cfg.recovery_back_steps):
                if not self._error_shown() and self.page.url not in ("", "about:blank"):
                    return
                self.page.go_back()
                self.page.wait_for_timeout(self.cfg.step_wait_ms)
            if self._error_shown():
                self.page.goto(self.cfg.studio_url)
                self.page.wait_for_timeout(self.cfg.load_wait_ms)
        except Exception as exc:  # noqa: BLE001 - the browser may be gone: nothing more can be done here
            log.warning("the browser could not be taken back to a working page: %s", exc)

    def address(self) -> str:
        return self.page.url

    def choose_channel(self, handle: str) -> None:
        self.page.locator(self.cfg.avatar_button).first.click(timeout=self.cfg.click_timeout_ms)
        self.page.wait_for_timeout(self.cfg.step_wait_ms)
        self.click_text(self.cfg.labels.switch_account)
        self.page.locator("ytd-account-item-renderer", has_text=handle).first.click(timeout=self.cfg.click_timeout_ms)
        self.page.wait_for_timeout(self.cfg.load_wait_ms)          # in Studio the choice sticks at once

    def lists_video(self, video_id: str) -> bool:
        if "/videos/" not in self.page.url:                # Studio sends the first visit of a channel to its dashboard: the list is opened from the side menu
            self.click_text(self.cfg.labels.contents)
        try:
            self.page.locator("a[href*='/video/']").first.wait_for(state="attached", timeout=self.cfg.editor_wait_ms)          # the list renders late on some channels
        except Exception:
            return False
        return self.page.locator(f"a[href*='/video/{video_id}/']").count() > 0

    def open_video(self, video_id: str) -> None:
        self.page.locator(f"a[href*='/video/{video_id}/']").first.click(timeout=self.cfg.click_timeout_ms)
        self.page.wait_for_timeout(self.cfg.load_wait_ms)

    def back_to_contents(self, label: str) -> None:
        """The back arrow at the top left of a video's page (it reads "back to the channel's contents"); a page without it is left as it is."""
        try:
            self.page.get_by_text(label, exact=True).first.click(timeout=3000)
            self.page.wait_for_timeout(self.cfg.step_wait_ms)
        except Exception:
            return

    def has_button(self, label: str) -> bool:
        return self.page.get_by_role("button", name=label, exact=True).count() > 0

    def choose_related_video(self, field: str, search: str, title: str) -> None:
        """Open the field's dialog, search the channel's videos for the title, click the first video found. The dialog lists only the newest videos until a search narrows it."""
        self.page.get_by_text(field, exact=False).first.click(timeout=self.cfg.click_timeout_ms)
        self.page.wait_for_timeout(self.cfg.step_wait_ms)
        self.page.get_by_placeholder(search).first.fill(title[:40])
        self.page.keyboard.press("Enter")
        self.page.wait_for_timeout(self.cfg.step_wait_ms)
        card = self.page.locator(self.cfg.video_card_selector).get_by_text(title[:30], exact=False).first      # the card only: the Short's own description can name the film too
        try:
            card.wait_for(state="visible", timeout=self.cfg.click_timeout_ms)
            box = card.bounding_box()
        except Exception:                                  # the search found no card: the reason below is the one that is reported
            box = None
        if box is None:
            raise EndScreenError("film_not_offered", f"the dialog of the related video does not offer {title!r}")
        self.page.mouse.click(box["x"] + 40, box["y"] - 30)          # the picture above the title is the clickable part of the card
        self.page.wait_for_timeout(self.cfg.step_wait_ms)

    def click_text(self, label: str) -> None:
        self.page.get_by_text(label, exact=True).first.click(timeout=self.cfg.click_timeout_ms)
        self.page.wait_for_timeout(self.cfg.step_wait_ms)

    def click_card_above(self, label: str, pixels: int) -> None:
        box = self.page.get_by_text(label, exact=True).first.bounding_box()
        if box is None:
            raise EndScreenError("template_not_found", f"no template named {label!r} is offered")
        self.page.mouse.click(box["x"] + box["width"] / 2, box["y"] - pixels)
        self.page.wait_for_timeout(self.cfg.step_wait_ms)

    def press_button(self, label: str) -> None:
        self.page.get_by_role("button", name=label).first.click(timeout=self.cfg.click_timeout_ms)
        self.page.wait_for_timeout(self.cfg.step_wait_ms)

    def dismiss(self, label: str) -> None:
        try:
            self.page.get_by_role("button", name=label).first.click(timeout=3000)
            self.page.wait_for_timeout(self.cfg.step_wait_ms)
        except Exception:                                  # the first-visit welcome is not there any more
            return

    def shows(self, text: str) -> bool:
        try:
            self.page.get_by_text(text, exact=True).first.wait_for(state="visible", timeout=self.cfg.editor_wait_ms)
        except Exception:
            return False
        return True


def films_without_end_screen(db: Session) -> list[tuple[int, str, str, str]]:
    """(publication id, language, channel id, video id) of every full film that is live on YouTube."""
    films = db.query(Publication).filter(Publication.platform == "youtube", Publication.kind == "film", Publication.status == "published", Publication.remote_id.isnot(None)).order_by(Publication.language, Publication.id).all()
    channels = YouTubeChannels(db)
    return [(p.id, p.language, channels.channel_id(p.language), p.remote_id) for p in films if channels.channel_id(p.language)]


def apply_after_public(publication_id: int) -> str:
    """The end screen of a film that has just become public (every full film gets one). It never undoes the publication: what happened, or why it failed, is written as an event of the publication, and
    `scripts/youtube_end_screens.py` gives a film its end screen later. Runs in a thread of its own (the browser driver is synchronous)."""
    from playwright.sync_api import sync_playwright

    from app.db.base import SessionLocal
    from app.publishing.registry import PublicationRegistry

    with SessionLocal() as db:
        pub = db.get(Publication, publication_id)
        registry = PublicationRegistry(db)
        try:
            channel_id = YouTubeChannels(db).channel_id(pub.language)
            with sync_playwright() as playwright:
                studio = ChromeStudio(playwright)
                try:
                    result = EndScreenMaker(studio).apply(pub.language, channel_id, pub.remote_id)
                finally:
                    studio.close()
            registry.event(pub, "youtube_end_screen", result)
        except Exception as exc:  # noqa: BLE001 - the film is public already: a missing end screen is reported, not raised
            result = f"failed: {type(exc).__name__}: {exc}"[:300]
            registry.event(pub, "youtube_end_screen_failed", result)
            log.warning("end screen of publication %s: %s", publication_id, result)
        db.commit()
        return result
