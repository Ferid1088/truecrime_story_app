"""The end screen of a full film: two video elements set in YouTube Studio's editor. The browser is a fake page here; the real Studio is not reachable from a test."""

from __future__ import annotations

import pytest

from app.youtube_publishing.config import youtube_config
from app.youtube_publishing.end_screens import ALREADY, APPLIED, EndScreenError, EndScreenMaker


class FakeStudio:
    def __init__(self, *, has_editor=True, has_end_screen=False, saves=True, active="UCchannel", switchable=True, listed=True):
        self.has_editor, self.has_end_screen, self.saves, self.active, self.switchable, self.listed, self.log, self.url = has_editor, has_end_screen, saves, active, switchable, listed, [], ""

    def open(self, url):
        self.log.append(("open", url))
        self.url = f"https://studio.youtube.com/channel/{self.active}" if url == youtube_config().end_screen.studio_url else url.replace("UCchannel", self.active).replace("UCother", self.active)          # Studio shows the channel that is active, whichever one was asked for

    def address(self):
        return self.url

    def lists_video(self, video_id):
        return self.listed

    def choose_channel(self, handle):
        self.log.append(("choose", handle))
        if self.switchable:
            self.active = "UCother"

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
        return self.has_editor


def test_the_two_video_template_is_applied_and_saved_on_the_right_channel():
    studio = FakeStudio()
    assert EndScreenMaker(studio).apply("en", "UCchannel", "vid123") == APPLIED
    cfg = youtube_config().end_screen
    assert studio.log[0] == ("open", cfg.studio_url)          # the channel is made active before the editor opens
    assert ("card", "2 Videos", cfg.template_card_above_label_px) in studio.log and ("button", "Speichern") in studio.log


def test_a_film_that_has_an_end_screen_is_left_alone():
    studio = FakeStudio(has_end_screen=True)
    assert EndScreenMaker(studio).apply("en", "UCchannel", "vid123") == ALREADY
    assert not any(step[0] in ("card", "button") for step in studio.log)


def test_an_editor_that_does_not_open_and_a_save_that_does_not_stick_are_reported_not_hidden():
    with pytest.raises(EndScreenError) as caught:
        EndScreenMaker(FakeStudio(has_editor=False)).apply("en", "UCchannel", "vid123")
    assert caught.value.reason == "editor_not_found"
    with pytest.raises(EndScreenError) as caught:
        EndScreenMaker(FakeStudio(saves=False)).apply("en", "UCchannel", "vid123")
    assert caught.value.reason == "not_saved"


def test_another_active_channel_is_switched_to_the_languages_channel_by_its_handle_and_a_switch_that_fails_is_reported():
    studio = FakeStudio(active="UCsomethingelse")
    assert EndScreenMaker(studio).apply("en", "UCother", "vid123") == APPLIED
    assert ("choose", youtube_config().end_screen.handles["en"]) in studio.log
    with pytest.raises(EndScreenError) as caught:
        EndScreenMaker(FakeStudio(active="UCsomethingelse", switchable=False)).apply("en", "UCother", "vid123")
    assert caught.value.reason == "wrong_channel"


def test_a_film_that_is_not_among_the_channels_contents_is_reported_and_its_editor_never_opened():
    studio = FakeStudio(listed=False)
    with pytest.raises(EndScreenError) as caught:
        EndScreenMaker(studio).apply("en", "UCchannel", "vid123")
    assert caught.value.reason == "not_on_channel"
    assert not any("/editor" in step[1] for step in studio.log if step[0] == "open")


def test_an_account_menu_that_fails_is_reported_as_a_channel_that_could_not_be_made_active():
    class Broken(FakeStudio):
        def choose_channel(self, handle):
            raise TimeoutError("no account list")

    with pytest.raises(EndScreenError) as caught:
        EndScreenMaker(Broken(active="UCsomethingelse")).apply("en", "UCother", "vid123")
    assert caught.value.reason == "wrong_channel"
