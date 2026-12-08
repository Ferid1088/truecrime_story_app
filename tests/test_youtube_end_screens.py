"""The end screen of a full film: two video elements set in YouTube Studio's editor. The browser is a fake page here; the real Studio is not reachable from a test."""

from __future__ import annotations

import pytest

from app.youtube_publishing.config import youtube_config
from app.youtube_publishing.end_screens import ALREADY, APPLIED, EndScreenError, EndScreenMaker


class FakeStudio:
    """`correct`: the language's channel is the one the account menu made active, so the page of a video opens. The channel menu switches only when `switchable`."""

    def __init__(self, *, has_editor=True, has_end_screen=False, saves=True, correct=True, switchable=True, listed=True):
        self.has_editor, self.has_end_screen, self.saves, self.correct, self.switchable, self.listed, self.log, self.url = has_editor, has_end_screen, saves, correct, switchable, listed, [], ""

    def open(self, url):
        self.log.append(("open", url))
        self.url = url

    def address(self):
        return self.url

    def lists_video(self, video_id):
        return self.listed

    def choose_channel(self, handle):
        self.log.append(("choose", handle))
        if self.switchable:
            self.correct = True

    def open_video(self, video_id):
        self.log.append(("video", video_id))

    def back_to_contents(self, label):
        self.log.append(("back", label))

    def has_button(self, label):
        return label == "Bearbeiten" and self.has_end_screen

    def click_text(self, label):
        self.log.append(("text", label))

    def click_card_above(self, label, pixels):
        self.log.append(("card", label, pixels))

    def press_button(self, label):
        self.log.append(("button", label))
        if label == "Speichern" and self.saves:
            self.has_end_screen = True

    def dismiss(self, label):
        self.log.append(("dismiss", label))

    def shows(self, text):
        return self.has_editor and self.correct

    def recover(self):
        self.log.append(("recover",))


def test_the_two_video_template_is_applied_and_saved_on_the_right_channel():
    studio = FakeStudio()
    assert EndScreenMaker(studio).apply("en", "UCchannel", "vid123") == APPLIED
    cfg = youtube_config().end_screen
    assert studio.log[0] == ("open", cfg.content_url.format(channel_id="UCchannel")) and not any(step[0] == "choose" for step in studio.log)          # the right channel is active already: nothing is switched
    clicks = [step for step in studio.log if step[0] in ("video", "text", "card", "button", "back")]
    assert clicks == [("video", "vid123"), ("text", "Editor"), ("text", "Abspann"), ("text", "Vorlage anwenden"), ("card", "2 Videos", cfg.template_card_above_label_px), ("button", "Speichern"),
                      ("back", "Inhalte des Kanals")], "the owner's way: the video from the contents, Editor, Abspann, template, two videos, save, back to the contents"
    assert ("card", "2 Videos", cfg.template_card_above_label_px) in studio.log and ("button", "Speichern") in studio.log


def test_a_film_that_has_an_end_screen_is_left_alone():
    studio = FakeStudio(has_end_screen=True)
    assert EndScreenMaker(studio).apply("en", "UCchannel", "vid123") == ALREADY
    assert not any(step[0] in ("card", "button") for step in studio.log) and studio.log[-1] == ("back", "Inhalte des Kanals")


def test_an_editor_that_does_not_open_and_a_save_that_does_not_stick_are_reported_not_hidden():
    with pytest.raises(EndScreenError) as caught:
        EndScreenMaker(FakeStudio(has_editor=False)).apply("en", "UCchannel", "vid123")
    assert caught.value.reason == "wrong_channel"
    with pytest.raises(EndScreenError) as caught:
        EndScreenMaker(FakeStudio(saves=False)).apply("en", "UCchannel", "vid123")
    assert caught.value.reason == "not_saved"


def test_another_active_channel_is_switched_to_the_languages_channel_by_its_handle_and_a_switch_that_fails_is_reported():
    studio = FakeStudio(correct=False)
    assert EndScreenMaker(studio).apply("en", "UCother", "vid123") == APPLIED
    assert ("choose", youtube_config().end_screen.handles["en"]) in studio.log
    with pytest.raises(EndScreenError) as caught:
        EndScreenMaker(FakeStudio(correct=False, switchable=False)).apply("en", "UCother", "vid123")
    assert caught.value.reason == "wrong_channel"


def test_a_film_that_is_not_among_the_channels_contents_is_reported_and_nothing_is_changed_in_its_editor():
    studio = FakeStudio(listed=False)
    with pytest.raises(EndScreenError) as caught:
        EndScreenMaker(studio).apply("en", "UCchannel", "vid123")
    assert caught.value.reason == "not_on_channel"
    assert not any(step[0] in ("text", "card", "button", "dismiss") for step in studio.log)


def test_an_account_menu_that_fails_is_reported_as_a_channel_that_could_not_be_made_active():
    class Broken(FakeStudio):
        def choose_channel(self, handle):
            raise TimeoutError("no account list")

    with pytest.raises(EndScreenError) as caught:
        EndScreenMaker(Broken(correct=False)).apply("en", "UCother", "vid123")
    assert caught.value.reason == "wrong_channel"


class FakeDetailsPage(FakeStudio):
    """The details page of a Short: its related-video field shows a title once it is chosen and saved."""

    def __init__(self, *, offered=True, **kw):
        super().__init__(**kw)
        self.offered, self.related = offered, ""

    def choose_related_video(self, field, search, title):
        self.log.append(("related", field, search, title))
        if not self.offered:
            raise EndScreenError("film_not_offered", "not offered")
        self.chosen = title

    def press_button(self, label):
        self.log.append(("button", label))
        if label == "Speichern" and self.saves:
            self.related = getattr(self, "chosen", "")

    def shows(self, text):
        labels = youtube_config().end_screen.labels
        return self.correct and (text in (labels.related_video, labels.contents, self.related))


def test_a_short_gets_its_film_as_the_related_video_and_a_short_that_has_it_is_left_alone():
    from app.youtube_publishing.related_video import RelatedVideoMaker

    studio = FakeDetailsPage(correct=False)
    assert RelatedVideoMaker(studio).apply_related("en", "UCchannel", "short1", "The Film Title") == APPLIED
    cfg = youtube_config().end_screen
    assert ("choose", cfg.handles["en"]) in studio.log and ("related", cfg.labels.related_video, cfg.labels.related_search, "The Film Title") in studio.log and ("button", "Speichern") in studio.log
    assert RelatedVideoMaker(studio).apply_related("en", "UCchannel", "short1", "The Film Title") == ALREADY


def test_a_related_video_that_is_not_offered_or_does_not_stick_is_reported():
    from app.youtube_publishing.related_video import RelatedVideoMaker

    with pytest.raises(EndScreenError) as caught:
        RelatedVideoMaker(FakeDetailsPage(offered=False)).apply_related("en", "UCchannel", "short1", "The Film Title")
    assert caught.value.reason == "film_not_offered"
    with pytest.raises(EndScreenError) as caught:
        RelatedVideoMaker(FakeDetailsPage(saves=False)).apply_related("en", "UCchannel", "short1", "The Film Title")
    assert caught.value.reason == "not_saved"


class FakePage:
    """A browser page whose history is a list of addresses; an address in `broken` shows Studio's error page."""

    def __init__(self, history, broken, fixed_by_reload=False):
        self.history, self.broken, self.fixed_by_reload, self.log = list(history), set(broken), fixed_by_reload, []

    @property
    def url(self):
        return self.history[-1]

    def set_viewport_size(self, size):
        pass

    def goto(self, url):
        self.history.append(url)

    def reload(self):
        self.log.append("reload")
        if self.fixed_by_reload:
            self.broken.discard(self.url)

    def go_back(self):
        self.log.append("back")
        if len(self.history) > 1:                       # a browser has nothing before its first page
            self.history.pop()

    def wait_for_timeout(self, ms):
        pass

    def close(self):
        self.log.append("close")

    def get_by_text(self, text, exact=False):
        broken = self.url in self.broken
        return type("Found", (), {"count": lambda self_: 1 if broken and text == youtube_config().end_screen.labels.error else 0})()


def _studio(page):
    from app.youtube_publishing.end_screens import ChromeStudio

    context = type("Context", (), {"new_page": lambda self: page})()
    playwright = type("PW", (), {"chromium": type("Chromium", (), {"connect_over_cdp": lambda self, url: type("Browser", (), {"contexts": [context]})()})()})()
    return ChromeStudio(playwright)


def test_an_error_page_is_reloaded_and_a_browser_left_on_one_goes_back_until_a_page_works():
    page = FakePage(["https://studio.youtube.com/channel/UCa", "https://studio.youtube.com/video/x/editor"], {"https://studio.youtube.com/video/x/editor"}, fixed_by_reload=True)
    studio = _studio(page)
    studio.open("https://studio.youtube.com/video/x/editor")
    assert page.log == ["reload"], "a failed load is tried again before anything else"
    page = FakePage(["https://studio.youtube.com/channel/UCa", "https://studio.youtube.com/video/x/details", "https://studio.youtube.com/video/x/editor"],
                    {"https://studio.youtube.com/video/x/editor", "https://studio.youtube.com/video/x/details"})
    _studio(page).recover()
    assert page.log == ["back", "back"] and page.url == "https://studio.youtube.com/channel/UCa"
    page = FakePage(["https://studio.youtube.com/video/x/editor"], {"https://studio.youtube.com/video/x/editor"})
    _studio(page).recover()
    assert page.url == youtube_config().end_screen.studio_url, "no page that works to go back to: Studio's start page is opened"


def test_the_studio_driver_works_in_a_tab_of_its_own_and_closes_it():
    page = FakePage(["about:blank"], set())
    studio = _studio(page)
    studio.close()
    assert page.log == ["close"]


class FakeDialogPage:
    """The related-video dialog as Studio shows it: a lookup over the whole page finds the film's title first in hidden text (no box), the card of the dialog shows it."""

    def __init__(self, card_box):
        self.card_box, self.clicks, self.typed = card_box, [], []
        self.keyboard = type("Keyboard", (), {"press": lambda self_, key: None})()
        self.mouse = type("Mouse", (), {"click": lambda self_, x, y: self.clicks.append((x, y))})()

    def set_viewport_size(self, size):
        pass

    def wait_for_timeout(self, ms):
        pass

    def get_by_text(self, text, exact=False):
        hidden = type("Hidden", (), {"bounding_box": lambda self_: None, "click": lambda self_, timeout=None: None})()
        return type("Found", (), {"first": hidden})()

    def get_by_placeholder(self, text):
        field = type("Field", (), {"fill": lambda self_, value: self.typed.append(value)})()
        return type("Found", (), {"first": field})()

    def locator(self, selector):
        box = self.card_box if selector == youtube_config().end_screen.video_card_selector else None
        def wait_for(self_, state=None, timeout=None):
            if box is None:
                raise TimeoutError("no card")

        card = type("Card", (), {"bounding_box": lambda self_: box, "wait_for": wait_for})()
        return type("Scope", (), {"get_by_text": lambda self_, text, exact=False: type("Found", (), {"first": card})()})()


FILM = "Sara Graham: il furgone c’è, lei dov’è?"


def test_the_film_is_picked_from_its_card_even_when_the_title_is_also_in_hidden_text_of_the_page():
    page = FakeDialogPage({"x": 451.0, "y": 401.0, "width": 120.0, "height": 46.0})
    _studio(page).choose_related_video("Ähnliches Video", "Deine Videos durchsuchen", FILM)
    assert page.typed == [FILM[:40]]
    assert page.clicks == [(491.0, 371.0)], "the click lands on the picture above the title on the card"


def test_a_film_whose_card_is_not_in_the_dialog_is_reported():
    with pytest.raises(EndScreenError) as caught:
        _studio(FakeDialogPage(None)).choose_related_video("Ähnliches Video", "Deine Videos durchsuchen", FILM)
    assert caught.value.reason == "film_not_offered"
