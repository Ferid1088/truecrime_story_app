"""The YouTube publishing settings (config/youtube_publishing.json). Uploads are private in this phase: the initial privacy is a fixed value the uploader refuses to leave."""

from __future__ import annotations

import json
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

CONFIG_PATH = Path(__file__).resolve().parents[2] / "config" / "youtube_publishing.json"


class ChannelLabel(BaseModel):
    """How the owner knows a channel. The channel id itself lives in `publication_accounts` (the registry), never here."""

    model_config = ConfigDict(extra="forbid")

    label: str
    name: str = ""          # the channel's name once the owner has given it
    awaiting: str = ""      # why no channel can be connected yet ("channel_creation": the channel does not exist); empty when it exists


class OAuthSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    authorize_url: str
    token_url: str
    revoke_url: str
    scopes: list[str]
    redirect_path: str
    state_ttl_seconds: int = Field(gt=0)
    refresh_margin_seconds: int = Field(ge=0)
    client_secret_env: str
    client_secret_file: str
    token_file: str            # one file per channel: `{language}` is replaced


class ApiSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    base_url: str
    upload_url: str
    timeout_seconds: float = Field(gt=0)
    upload_timeout_seconds: float = Field(gt=0)


class UploadSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    initial_privacy: Literal["private"]
    public_after_processing: bool                    # owner decision 2026-11-18: a video that was uploaded private, processed and given its thumbnail and subtitles is made public at once
    category_id: str                                  # 1 is "Film & Animation" (videoCategories)
    studio_url: str                                   # where a video is edited by hand in YouTube Studio ({video_id}); the related video of a Short is set there
    self_declared_made_for_kids: bool
    contains_synthetic_media: bool
    chunk_bytes: int = Field(gt=0)
    max_retries: int = Field(ge=0)
    retry_base_seconds: float = Field(ge=0)
    retry_max_seconds: float = Field(ge=0)
    processing_poll_seconds: float = Field(ge=0)
    processing_max_wait_seconds: float = Field(gt=0)
    session_max_age_hours: int = Field(gt=0)
    caption_languages: list[str]
    evidence: str


class EndScreenLabels(BaseModel):
    model_config = ConfigDict(extra="forbid")

    end_screen: str
    edit: str
    apply_template: str
    template: str
    save: str
    welcome: str
    contents: str                                     # the side menu's entry that opens the channel's contents (its videos)
    switch_account: str
    editor_menu: str                                  # the entry of a video's side menu that opens the editor
    back_to_contents: str                             # the back arrow at the top left of a video's page: back to the channel's contents
    error: str                                        # what Studio's error page says ("an error occurred")
    related_video: str                                # the details page's field "related video" (a Short points to its full film)
    related_search: str                               # the placeholder of the search box in the dialog that lists the channel's videos


class StudioExtrasSettings(BaseModel):
    """The reconciler that gives every published YouTube film its end screen and every published Short its related video."""

    model_config = ConfigDict(extra="forbid")

    enabled: bool
    since: datetime                                   # only items published at or after this time are looked after
    retry_minutes: int = Field(gt=0)                  # a failed try is repeated after this long
    per_poll: int = Field(gt=0)                       # how many videos are checked at one poll of the automatic publisher
    note: str


class EndScreenSettings(BaseModel):
    """The end screen of a full film (two video elements: the one best for the viewer and the latest upload), set in YouTube Studio's editor."""

    model_config = ConfigDict(extra="forbid")

    cdp_url: str
    viewport: tuple[int, int]
    studio_url: str                                   # the neutral address: Studio redirects it to the channel that is active
    avatar_button: str                                # Studio's account menu (top right); "switch account" in it lists the account's channels, clicking one makes it the active channel
    handles: dict[str, str]                           # language -> the channel's handle as that list shows it
    content_url: str
    editor_url: str                                   # {video_id}
    details_url: str                                  # {video_id}: the page with the field "related video"
    load_wait_ms: int = Field(gt=0)
    step_wait_ms: int = Field(gt=0)
    click_timeout_ms: int = Field(gt=0)
    video_card_selector: str                          # a video's card in the related-video dialog (measured on Studio 2026-12-08: the title also sits in hidden page text and in the Short's description)
    editor_wait_ms: int = Field(gt=0)                 # how long the editor may take to show its entries
    labels: EndScreenLabels
    template_card_above_label_px: int = Field(gt=0)
    min_film_seconds: int = Field(gt=0)
    extras: StudioExtrasSettings
    max_steps: int = Field(gt=0)                      # a run never makes more than this many clicks for one video
    recovery_reloads: int = Field(ge=0)               # how often an error page is reloaded before the browser goes back
    recovery_back_steps: int = Field(gt=0)            # how many pages the browser goes back at most to reach a page that works
    note: str


class YouTubeConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    live_enabled: bool
    channels: dict[str, ChannelLabel]
    ui_base_url: str
    api_public_url: str
    oauth: OAuthSettings
    api: ApiSettings
    upload: UploadSettings
    end_screen: EndScreenSettings

    @model_validator(mode="after")
    def _token_files_are_per_language(self) -> YouTubeConfig:
        if "{language}" not in self.oauth.token_file:
            raise ValueError("oauth.token_file must contain {language}: every channel keeps its own credentials")
        return self

    @property
    def redirect_uri(self) -> str:
        return self.api_public_url.rstrip("/") + self.oauth.redirect_path


@lru_cache(maxsize=1)
def youtube_config() -> YouTubeConfig:
    return YouTubeConfig.model_validate(json.loads(CONFIG_PATH.read_text(encoding="utf-8")))
