"""Central, typed loader for the layered configuration in config/.

Every non-secret AI parameter lives in that one file — agents request
models and generation settings by logical role and never hardcode
model IDs, temperatures, token limits or thresholds. The config is
validated at import time so a malformed file fails fast on startup
instead of degrading silently mid-pipeline.
"""

import json
import logging
import os
from pathlib import Path
from typing import Literal
from urllib.parse import urlparse

from dotenv import load_dotenv
from pydantic import BaseModel, Field, field_validator, model_validator

from app.audiodrama.settings import AudioDramaConfig
from app.engagement.settings import EngagementConfig

# Provider secrets are referenced by env-var NAME in the config below
# (secret_env). Loading .env here — once, alongside the module that
# defines those names — guarantees os.environ lookups resolve in any
# process that imports this module, whichever import order runs first.
load_dotenv()

# Layers (each file holds whole top-level sections; a section may be split
# over layers, e.g. generation_providers = connection in connections.json +
# models in models.json):
#   connections.json   where the services are: endpoints, secret env names, search, avatar
#   models.json        which model does which role: aliases, routing, per-role settings
#   agents.json        the agents: name -> model role, prompt file, output kind
#   parameters/*.json  how each area behaves: story, research, audio, documentary,
#                      visuals, lifecycle, identity
CONFIG_DIR = Path(__file__).resolve().parents[2] / "config"
CONFIG_FILES = ("connections.json", "models.json", "agents.json")
PARAMETER_DIR = "parameters"

# Every role the pipeline uses must have a routed model alias AND
# per-role generation settings in the config file. Research-side roles
# (search/planning/verification/normalization) route through the same
# table — agents never name a model ID.
REQUIRED_ROLES = {
    # Research intelligence roles — the ENGINE searches/fetches; these
    # LLM roles only plan and analyze retrieved content (search-engine
    # architecture: search is not an LLM task).
    "case_discovery_agent",
    "research_query_planner",
    "result_reranker",
    "fact_extractor",
    "timeline_builder",
    "contradiction_analyzer",
    "story_director",
    "grounding_validator",
    "consistency_checker",
    "evidence_normalizer",
    "semantic_consistency_checker",
    "transcript_normalizer",
    "transcript_intelligence_extractor",
    "claim_clusterer",
    "evidence_verifier",
    "research_evaluator",
    "research_assembler",
    # Documentary engine: editorial blueprint (beats, reveals, intents).
    "narrative_director",
    # Language pipeline: the shared English draft, then per language the native
    # rewrite, the independent inspection and the final text.
    "language_draft_writer",
    "language_rewrite_writer",
    "language_inspector",
    "language_safety_inspector",
    "language_final_writer",
    # The Persian and Arabic writers have their own roles, so that their model is chosen apart from
    # the English and German writers (owner decision, 2026-10-18).
    "language_rewrite_writer_fa_ar",
    "language_final_writer_fa_ar",
    "english_evidence_auditor",
    # Spoken storytelling adaptation (author) + its independent checks.
    "spoken_writer",
    # The one reviewer of a spoken text (owner decision 2026-12-05): facts against the script, the voice, grammar, what a native speaker would not say, the English
    # back-translation and the corrected text, in one call per language and round.
    "spoken_reviewer",
    "grammar_reviewer",
    # The audio drama: the screenplay writer and the director of who speaks over whom, and which sounds belong where.
    "drama_writer",
    "interaction_director",
    "owner_critic",
    # Voice performance: ElevenLabs v4 audio tags, emphasis and the
    # narrator's tension arc (neutral -> dark -> slow and plain climaxes, never whispered).
    "voice_performance_director",
    # Professional audio direction: breaths, music moments, silences.
    "audio_director",
    # Solved / unsolved: judges search evidence for discovery suggestions
    # and for the unsolved-case monitor's deep verification.
    "case_status_verifier",
    # The recurring on-screen host: when to appear and why (director),
    # the words natively per language (writer), and an independent check
    # of facts, memories, repetition and the persona (critic).
    "host_director",
    "host_angle",
    "opening_director",
    "opening_native_writer",
    "tag_generator",
    "texts_theme_writer",
    "texts_source_writer",
    "publishing_planner",
    "publishing_metadata_writer",
    "publishing_orthography_fixer",
    "publishing_proofreader",
    "host_writer",
    "host_writer_fa_ar",
    "host_critic",
    "host_meaning_checker",
    # Camera, outfit, posture, gestures and lighting of one host appearance,
    # decided from its real audio (Part 7c).
    "host_stage_director",
    # Reads the title, channel and description of a borderline YouTube candidate
    # and decides whether it is about the case.
    "video_relevance_checker",
    # Visual intelligence: needs per beat, image verification (vision),
    # shot direction, on-screen text per language.
    # The Main Visual Planner's own agents (config/parameters/main_visual_planner.json):
    # needs per beat from the reveal graph, search queries per unmet requirement, candidate
    # verification (vision) with an independent second verifier, video segment scouting
    # (vision) and shot direction. Rights and coverage are deterministic.
    "mvp_needs_planner",
    # Names the crime scene(s) of a case, once, from the evidence (every film's maps show them and no other place).
    "mvp_crime_scene_finder",
    # Detective toolkit (Section C): the investigative aim, scene direction and tool
    # choice behind every visual, map/direct/repair modes over app/documentary/memory.py.
    "detective_director",
    # The toolkit's new card pipeline: the text analyser (splits the narration into parts and says which card kinds suit
    # each), the card maker (one card of one kind from one part of the text) and the card inspector (checks one card
    # against the text it came from).
    "detective_text_analyser",
    "detective_card_maker",
    "detective_card_inspector",
    # Vision-capable: judges one dispatched detective visual's actual rendered frame(s) (Section G).
    "detective_design_director",
    # Checks the detective's achieved purpose and film continuity across plan/render/repair modes,
    # routing findings to their owning repair stage (Section J).
    "detective_film_reviewer",
    "mvp_query_planner",
    "mvp_candidate_verifier",
    "mvp_second_verifier",
    "mvp_segment_scout",
    # Moment cutting: picks the footage that may show what is said at a bare moment, finds the exact
    # window in it (vision), and checks the finished cut independently (vision).
    "mvp_moment_picker",
    "mvp_moment_cutter",
    "mvp_moment_checker",
    # Topical fill: which approved pictures and videos are related to what is said at a bare moment.
    "mvp_topic_matcher",
    # General imagery: what to search the web for (faceless, generic) at a still-bare moment, and the vision check
    # that a found picture shows no identifiable person and fits the words.
    # Other people's logos, watermarks and caption strips in a picture or footage: where they are (vision).
    "mvp_overlay_scanner",
    # Just before the film is planned: what each approved picture or clip shows and which of the case's people it shows (vision).
    "mvp_picture_describer",
    "cover_face_inspector",
    # Before the film is planned: for each person the text names for the first time, which approved photos of them give nothing away there.
    "mvp_person_inspector",
    # Before the film is directed in a language with its own script: how that language's narration writes the names of the case's people and places.
    "name_forms_reader",
    # After a Persian block is voiced (and after its avatar video is made): listens to the audio and judges it against the source text.
    "semantic_audio_reviewer",
    # The audio drama's library: listens to a made sound and names it, so that a sound is kept only if it is what was meant (no babble, no unclear noise).
    "audiodrama_sound_listener",
    # When in the story a picture or clip may first be shown: the earliest beat that has told what it shows.
    "mvp_timing_classifier",
    "mvp_scene_director",
    # A second, independent model looks at the same picture and the same inputs when the first
    # left a place, object, document or map in needs_review.
    # Independent of the planner: may this editorial-review picture be used at all (right
    # person, place and period; identity supported; caption matches the picture)?
    # Strict gate before render: is THIS picture/clip right for THESE
    # words (exact kind, tone, honesty)? Independent of the director.
    # Video pieces: the segmenter watches a whole video and cuts it by
    # MEANING (complete actions/moments, named and described); the video
    # auditor checks each piece frame by frame — the cut, the description,
    # the content — and judges it against the words before render.
    # Chapters and the running case timeline: the writer gives every
    # chapter a title and every dated event the story tells a short label
    # (all languages at once); an independent auditor checks each text —
    # faithful, no spoiler before its reveal, sober, a true translation.
    "chapter_writer",
    "chapter_auditor",
    "overlay_localizer",
    # Documentary critics (independent of the visual director).
    "automation_feel_critic",
    "attention_critic",
    "visual_accuracy_critic",
    "production_critic",
    # Case naming: native candidate titles per language, an independent
    # critic for quality/spoiler/epistemic risk, a native-language check.
    "case_naming_agent",
    "cover_subject_picker",
    "creative_pack",
    "creative_polisher",
    # Thumbnails: optional 0-4 word text, and the vision critic.
    "thumbnail_critic",
}

# Roles that send images and need a vision-capable model.
VISION_ROLES = {"mvp_candidate_verifier", "mvp_second_verifier", "mvp_segment_scout", "mvp_moment_cutter",
                "mvp_moment_checker", "mvp_overlay_scanner", "thumbnail_critic"}

# Strict provider split: the research PROVIDER is now infrastructure
# (the TrueCrime Search Engine — Brave Search + fetcher + index), not an LLM
# vendor, so no LLM role routes to it. Every intelligence role resolves
# through the GENERATION provider (APIMaster). The set is kept for the
# symmetric section lookup — an LLM-backed research provider would add
# roles here and re-enable the capability validation below.
RESEARCH_ROLES: set[str] = set()
GENERATION_ROLES = REQUIRED_ROLES - RESEARCH_ROLES

# Roles that cannot function without live web retrieval — validated at
# startup when the research provider is LLM-backed (type == "llm").
_WEB_SEARCH_ROLES: set[str] = set()

# Research-side roles that fetch URLs rather than search.
_WEB_FETCH_ROLES: set[str] = set()


class ProviderSelection(BaseModel):
    research: str
    generation: str


class UserMediaPolicies(BaseModel):
    require_rights_confirmation: bool
    preserve_original_audio: bool
    default_auto_audio_use: bool


class MediaReusePolicies(BaseModel):
    default_policy: Literal["no_repeat"]
    anchor_reuse_enabled: bool
    min_anchor_reuse_minutes: float = Field(ge=0.0)


class AudioRecoveryPolicies(BaseModel):
    max_repair_attempts: int = Field(ge=0, le=10)
    fallback_order: list[Literal[
        "room_tone", "verified_ambience", "valid_music", "intentional_silence"
    ]] = Field(min_length=1)

    @field_validator("fallback_order")
    @classmethod
    def _unique_fallbacks(cls, value: list[str]) -> list[str]:
        if len(value) != len(set(value)):
            raise ValueError("audio_recovery.fallback_order must not contain duplicates")
        return value


class ShortFormPolicies(BaseModel):
    status: Literal["prototype"]
    blocks_long_form_release: bool


class TimelinePolicies(BaseModel):
    multi_year_threshold_years: int = Field(ge=1)
    hide_labels: bool
    empty_calendar_markers: bool


class PublishingPolicies(BaseModel):
    default_visibility: Literal["private", "draft"]
    live_mode_default: bool


class RetryPolicyConfig(BaseModel):
    chapter_texts: Literal["STOP", "OMIT", "DEGRADE"]
    spoken_versions: Literal["STOP", "OMIT", "DEGRADE"]
    host_segments: Literal["STOP", "OMIT", "DEGRADE"]
    video_pieces: Literal["STOP", "OMIT", "DEGRADE"]
    audio_plan: Literal["STOP", "OMIT", "DEGRADE"]


class IncrementalPolicyConfig(BaseModel):
    mode: Literal["off", "verify", "enforce"] = "off"
    enforced_types: list[str] = Field(default_factory=list)


class ProductionPolicies(BaseModel):
    user_media: UserMediaPolicies
    media_reuse: MediaReusePolicies
    audio_recovery: AudioRecoveryPolicies
    short_form: ShortFormPolicies
    timeline: TimelinePolicies
    publishing: PublishingPolicies
    retry_policy: RetryPolicyConfig
    incremental: IncrementalPolicyConfig
    # Owner rule: the app produces only cases whose real-world status is one of these (an unsolved case is not worked on).
    processed_resolution_statuses: list[str]


class ModelCapabilities(BaseModel):
    """What a model can actually do — never send unsupported parameters.

    web_search / web_fetch: "native" (model retrieves on its own, e.g.
    Sonar), "plugin" (needs the provider's web plugin), or "none"."""

    web_search: str = "none"  # native | plugin | none
    web_fetch: str = "none"  # native | plugin | none
    structured_output: bool = True
    tool_calling: bool = False
    vision: bool = False
    # The model listens to audio parts (data:audio/... URLs among the images of a request). Declared from a live probe only.
    audio_input: bool = False
    # How the gateway lets a request reuse a repeated prompt prefix:
    # "cache_control" (an ephemeral marker on the prefix block), "prompt_cache_key"
    # (a stable key on the request) or "none". Declared from live probes only.
    prompt_caching: Literal["none", "cache_control", "prompt_cache_key"] = "none"
    # Whether the model takes `reasoning_effort` (the gateway validates the value).
    reasoning_effort: bool = False
    # The gateway streams this model's answer (with usage in the last chunk), so the
    # read timeout is a real inactivity timeout rather than a ceiling on the whole call.
    streaming: bool = False
    # The gateway sometimes drops the system message of a request with images (the model then
    # answers "there was no instruction"): the instructions are repeated in the user message.
    instructions_in_user_with_images: bool = False

    @field_validator("web_search", "web_fetch")
    @classmethod
    def _cap_value(cls, v: str) -> str:
        if v not in ("native", "plugin", "none"):
            raise ValueError(
                f"capability must be native|plugin|none, got {v!r}"
            )
        return v


class ResearchProviderSection(BaseModel):
    """The web-research provider.

    type="search_engine"  — first-party infrastructure (TrueCrime
        Search Engine: Brave Search + fetcher + index). No LLM credentials,
        no model routing; intelligence roles live in the generation
        provider instead.
    type="llm"            — an LLM-vendor research provider; requires
        model aliases, routing and declared capabilities.
    """
    enabled: bool
    role: str = "internet_research"
    type: str = "llm"
    secret_env: str | None = None
    base_url: str | None = None
    models: dict[str, str] = {}
    capabilities: dict[str, ModelCapabilities] = {}
    routing: dict[str, str] = {}
    fallbacks: dict[str, list[str]] = {}

    @model_validator(mode="before")
    @classmethod
    def _fold_model_specs(cls, v):
        if not isinstance(v, dict):
            return v
        caps = dict(v.get("capabilities") or {})
        models = {}
        for alias, spec in (v.get("models") or {}).items():
            if isinstance(spec, dict):
                models[alias] = spec.get("model")
                inline = spec.get("capabilities")
                if inline:
                    caps.setdefault(spec["model"], inline)
            else:
                models[alias] = spec
        return {**v, "models": models, "capabilities": caps}

    @model_validator(mode="after")
    def _validate(self):
        if self.type == "search_engine":
            # Infrastructure provider — no models or routing to check.
            return self
        if self.enabled and not self.models:
            raise ValueError("research provider must define model aliases")
        missing = RESEARCH_ROLES - set(self.routing)
        if missing:
            raise ValueError(
                f"research routing missing roles: {sorted(missing)}"
            )
        unknown = set(self.routing) - RESEARCH_ROLES
        if unknown:
            raise ValueError(
                f"research routing defines non-research roles: "
                f"{sorted(unknown)}"
            )
        bad = {r: a for r, a in self.routing.items() if a not in self.models}
        if bad:
            raise ValueError(
                f"research routing uses unknown aliases: {bad}. "
                f"Known: {sorted(self.models)}"
            )
        for alias, chain in self.fallbacks.items():
            if alias not in self.models:
                raise ValueError(
                    f"research fallback defined for unknown alias: {alias!r}"
                )
            for target in chain:
                if target not in self.models:
                    raise ValueError(
                        f"research fallback for {alias!r} targets unknown "
                        f"alias: {target!r}"
                    )
        unknown_caps = set(self.capabilities) - set(self.models.values())
        if unknown_caps:
            raise ValueError(
                f"research capabilities declared for unknown models: "
                f"{sorted(unknown_caps)}"
            )
        return self


class GenerationFailoverConfig(BaseModel):
    """A second OpenAI-compatible gateway the generation calls move to when the active provider is not available (providers/generation/
    failover.py). It is called with the same model IDs (it must list them). `on`: the failures that count as not available (`quota`: a 402);
    a content refusal, an invalid request or invalid output never moves a call, so quality failures stay visible. After a move every call goes
    to the second gateway for `cooldown_s`, so that a dead primary is not waited for on each call."""

    enabled: bool = True
    name: str
    label: str
    base_url: str
    secret_env: str
    inactivity_timeout_s: float = Field(default=90.0, gt=0.0, le=900.0)
    cooldown_s: float = Field(default=300.0, ge=0.0)
    # The share of the calls the second gateway takes while both are available (0 = it is only a fallback, 1 = it takes every call). A call goes to the
    # gateway that is less loaded for its share.
    secondary_share: float = Field(default=0.0, ge=0.0, le=1.0)
    # The HTTP status codes that mean "no quota left" (the failure `quota`); another permission refusal is never moved.
    quota_http_status: list[int] = [402]
    # A 403 whose message holds one of these texts (lower case) is also "no quota left": APIMaster answers an empty balance with a 403. A 403 without one
    # is a permission or content refusal and is never moved.
    quota_messages: list[str] = []
    # A model the second gateway names differently: active provider's model ID -> its ID there (the same ID when not listed).
    models: dict[str, str] = {}
    on: list[Literal["unreachable", "timeout", "provider_error", "model_unavailable", "rate_limited", "unauthorized", "quota"]]


class GenerationProviderSection(BaseModel):
    enabled: bool
    base_url: str
    secret_env: str
    # HTTP read/inactivity timeout: a provider call may run longer than this
    # overall, but must emit another response chunk within this interval.
    inactivity_timeout_s: float = Field(default=90.0, gt=0.0, le=900.0)
    models: dict[str, str]
    # Declared capabilities keyed by concrete model ID — never send a
    # server tool or parameter the model cannot use (Part 8).
    capabilities: dict[str, ModelCapabilities] = {}
    routing: dict[str, str]
    fallbacks: dict[str, list[str]] = {}
    # Aliases of the cheap models, and the roles that write or plan what viewers read and hear: a writing role never runs on a cheap alias and never falls back to one
    # (owner decision 2026-12-06: the app is not written by Flash, not even after a failure).
    cheap_aliases: list[str] = []
    writing_roles: list[str] = []

    @model_validator(mode="before")
    @classmethod
    def _fold_model_specs(cls, v):
        # Accepts either shape: "alias": "model/id" shorthand or
        # "alias": {"model": "...", "capabilities": {...}}; inline
        # capabilities fold into the model-ID-keyed capabilities map.
        if not isinstance(v, dict):
            return v
        caps = dict(v.get("capabilities") or {})
        models = {}
        for alias, spec in (v.get("models") or {}).items():
            if isinstance(spec, dict):
                models[alias] = spec.get("model")
                inline = spec.get("capabilities")
                if inline:
                    caps.setdefault(spec["model"], inline)
            else:
                models[alias] = spec
        return {**v, "models": models, "capabilities": caps}

    @model_validator(mode="after")
    def _validate(self):
        if not self.models:
            raise ValueError("generation provider must define at least one model alias")
        missing_roles = GENERATION_ROLES - set(self.routing)
        if missing_roles:
            raise ValueError(f"routing missing roles: {sorted(missing_roles)}")
        bad_routes = {r: a for r, a in self.routing.items() if a not in self.models}
        if bad_routes:
            raise ValueError(
                f"routing uses unknown model aliases: {bad_routes}. "
                f"Known aliases: {sorted(self.models)}"
            )
        unknown_roles = set(self.routing) - GENERATION_ROLES
        if unknown_roles:
            raise ValueError(
                f"routing defines non-generation roles: {sorted(unknown_roles)}"
            )
        for alias, chain in self.fallbacks.items():
            if alias not in self.models:
                raise ValueError(f"fallback defined for unknown alias: {alias!r}")
            for target in chain:
                if target not in self.models:
                    raise ValueError(
                        f"fallback for {alias!r} targets unknown alias: {target!r}"
                    )
                if target == alias:
                    raise ValueError(f"fallback for {alias!r} targets itself")
        unknown_writing = set(self.writing_roles) - set(self.routing)
        if unknown_writing:
            raise ValueError(f"writing_roles names unknown roles: {sorted(unknown_writing)}")
        unknown_cheap = set(self.cheap_aliases) - set(self.models)
        if unknown_cheap:
            raise ValueError(f"cheap_aliases names unknown aliases: {sorted(unknown_cheap)}")
        for role in self.writing_roles:
            alias = self.routing[role]
            if alias in self.cheap_aliases:
                raise ValueError(f"writing role {role!r} is routed to the cheap model {alias!r}")
            cheap_fallbacks = [a for a in self.fallbacks.get(alias, []) if a in self.cheap_aliases]
            if cheap_fallbacks:
                raise ValueError(f"writing role {role!r} would fall back to the cheap model {cheap_fallbacks[0]!r}")
        known_model_ids = set(self.models.values())
        unknown_caps = set(self.capabilities) - known_model_ids
        if unknown_caps:
            raise ValueError(
                f"capabilities declared for unknown models: "
                f"{sorted(unknown_caps)}. "
                f"Known model IDs: {sorted(known_model_ids)}"
            )
        return self


ReasoningEffort = Literal["none", "minimal", "low", "medium", "high", "xhigh", "max"]


class GenerationSettings(BaseModel):
    temperature: float = Field(ge=0.0, le=2.0)
    # None = no limit is sent: the model's own limit applies (a role whose answer must never be cut off, such as a small inspector that thinks before it answers).
    max_tokens: int | None = Field(default=None, ge=1, le=262144)
    seed: int | None = None
    # Sent as `reasoning_effort` to a model that declares the capability;
    # a role without it asks for the model's default.
    reasoning_effort: ReasoningEffort | None = None
    # Send `reasoning_effort` for this role although its model does not declare the capability for every role: a model
    # whose gateway accepts it (checked with a live call) can then be limited for one role without changing any other
    send_reasoning_effort: bool = False


class StoryConfig(BaseModel):
    default_target_minutes: int = Field(ge=1, le=120)
    # Allowed request range for story length. A low minimum enables short
    # pilot segments (e.g. a 3–5 minute documentary test) without code
    # changes; defaults keep the historical 10–90 minute range.
    min_target_minutes: int = Field(default=10, ge=1, le=120)
    max_target_minutes: int = Field(default=90, ge=1, le=240)

    @model_validator(mode="after")
    def _validate(self):
        if not (
            self.min_target_minutes
            <= self.default_target_minutes
            <= self.max_target_minutes
        ):
            raise ValueError(
                "story.default_target_minutes must lie within "
                "[min_target_minutes, max_target_minutes]"
            )
        return self


class StoryQualityConfig(BaseModel):
    """Gates that decide whether a StoryVersion may be marked ready."""

    minimum_grounding_score: float = Field(ge=0.0, le=1.0)
    max_unsupported_claims: int = Field(ge=0)
    max_grounding_repair_iterations: int = Field(ge=0, le=5)
    consistency_max_high_severity: int = Field(ge=0)
    disputed_confidence_threshold: float = Field(ge=0.0, le=1.0)
    strip_markdown_artifacts: bool = True
    section_marker_prefix: str = "[[ACT:"
    # An act's writer, grounding check and repair editor see at most this many
    # evidence items (the strongest); more would overrun the prompt limit.
    max_evidence_per_act: int = Field(ge=10, le=100, default=100)
    # The evidence pack every whole-story step reads holds at most this many
    # facts (the strongest, spread over the fact types): all of a large case's
    # facts overrun the model's prompt limit and are paid for on every call.
    max_evidence_per_story: int = Field(ge=20, le=100, default=100)
    # The long draft reads every promoted fact; set a number to cap it (none = no cap).
    max_evidence_for_long_draft: int | None = Field(default=None, ge=20)


# Brave's web-search `search_lang` enum, read verbatim off a live HTTP 422
# validation error from Brave itself (checked 2026-10-23): any value outside
# this set is rejected by Brave with HTTP 422, not treated as "no results".
VALID_BRAVE_SEARCH_LANG = frozenset({
    "ar", "eu", "bn", "bg", "ca", "zh-hans", "zh-hant", "hr", "cs", "da",
    "nl", "en", "en-gb", "et", "fi", "fr", "gl", "de", "el", "gu", "he",
    "hi", "hu", "is", "it", "ja", "jp", "kn", "ko", "lv", "lt", "ms", "ml",
    "mr", "nb", "pl", "pt-br", "pt-pt", "pa", "ro", "ru", "sr", "sk", "sl",
    "es", "sv", "ta", "te", "th", "tr", "uk", "vi",
})


class LanguageEntry(BaseModel):
    """One language the research can run in: how Brave is asked for it and
    the native query stems used to find videos about a case."""
    name: str
    # The writing direction of the language's script: the page shows its text that way.
    direction: Literal["ltr", "rtl"] = "ltr"
    # Brave's own search_lang code, or None when Brave rejects the parameter
    # (the query text then carries the language).
    brave_search_lang: str | None
    # Three stems (formatted with the case title as {t}); never a literal
    # translation of one English query.
    video_search_stems: list[str] = Field(min_length=1)
    video_query_stem: str

    @field_validator("brave_search_lang")
    @classmethod
    def _brave_search_lang_is_accepted_by_brave(cls, v: str | None) -> str | None:
        if v is not None and v not in VALID_BRAVE_SEARCH_LANG:
            raise ValueError(
                f"{v!r} is not a value Brave's search_lang accepts "
                f"(use one of {sorted(VALID_BRAVE_SEARCH_LANG)} or null to omit it)")
        return v


class MultilingualConfig(BaseModel):
    # Every language research or production can use. A language in here but
    # not in production_languages is ready to enable by
    # editing those lists.
    language_catalog: dict[str, LanguageEntry] = {}
    # Language the evidence is normalized into (summary_en, canonical_text_en).
    evidence_language: str = "en"
    # Languages a film is produced in. Each one is finished independently from the
    # shared draft, the shared plan and the shared evidence; none is the reference.
    production_languages: list[str] = ["en", "de", "ar", "es", "it", "fr", "pt", "tr"]
    # Languages the pipeline can produce when a run asks for them by name, and that no run produces
    # unasked: the default run, the readiness of a case and the documentary's default language stay
    # the production_languages'. Each one has the same agents and stage config as a production language.
    optional_production_languages: list[str] = []

    @model_validator(mode="after")
    def _validate(self):
        used = {self.evidence_language, *self.production_languages,
                *self.optional_production_languages}
        missing = sorted(used - set(self.language_catalog))
        if missing:
            raise ValueError(f"languages missing from language_catalog: {missing}")
        if len(set(self.production_languages)) != len(self.production_languages):
            raise ValueError("production_languages must not repeat a language")
        both = sorted(set(self.production_languages) & set(self.optional_production_languages))
        if both or len(set(self.optional_production_languages)) != len(self.optional_production_languages):
            raise ValueError(f"optional_production_languages must not repeat a language or one of the "
                             f"production_languages: {both}")
        return self

    @property
    def producible_languages(self) -> list[str]:
        """Every language a run may be asked to produce: the production languages, then the optional ones."""
        return [*self.production_languages, *self.optional_production_languages]

    def video_stems(self, language: str) -> list[str]:
        return (self.language_catalog.get(language) or self.language_catalog["en"]).video_search_stems

    def video_query_stem(self, language: str) -> str:
        return (self.language_catalog.get(language) or self.language_catalog["en"]).video_query_stem

    def brave_search_lang(self, language: str) -> str | None:
        """Brave's search_lang for a language, or None to omit the param.

        A language outside the catalog (e.g. a free-text "other" bucket, or
        any code we have not vetted) never gets its first two letters
        guessed into a Brave code — that produced invalid values Brave
        answers with HTTP 422 (checked live 2026-10-23: "other" -> "ot" ->
        422). Omitting the param lets Brave search without a language
        filter instead of failing the request."""
        entry = self.language_catalog.get(language)
        return entry.brave_search_lang if entry else None


class StoryPlanConfig(BaseModel):
    """Part 5a: the plan a master is written from."""
    # The writer does not run (API) without an approved plan.
    require_approved_plan: bool
    # A one-button documentary run plans and approves by itself, recorded as
    # "automatic", when the owner has not planned first.
    automatic_approval_in_pipeline: bool
    # The beats' target words may differ from the film target by this share
    # before the plan is invalid (half of it is a warning).
    max_total_words_deviation: float = Field(gt=0.0, le=1.0)
    # No act of a plan gets less than this share of the film's words.
    min_act_budget_share: float = Field(gt=0.0, le=0.5)


class WriterMetricsConfig(BaseModel):
    """Deterministic writer metrics (Part 5b2). The stock phrases are the
    genre's own clichés per language, matched case-insensitively."""
    stock_phrases: dict[str, list[str]]
    trigram_min_words: int = Field(ge=3, le=5)
    short_sentence_words: int = Field(ge=1, le=12)


class CalmConfig(BaseModel):
    """How calm the host is: hands rest, a gesture only at real emphasis (the owner finds a busy
    avatar annoying). The code rejects a direction that exceeds it."""

    # Seated postures with the hands at rest; any other needs a continuity_reason.
    seated_postures: list[str]
    # Gestures a direction may use at all (the rest of the vocabulary is too big).
    allowed_gestures: list[str]
    # The gestures that move the hands (counted against the limits below).
    hand_gestures: list[str]
    max_hand_gestures_per_minute: float = Field(gt=0)
    min_gap_seconds: float = Field(ge=0)
    # No gesture within this many seconds of a sentence's start.
    sentence_start_quiet_seconds: float = Field(ge=0)
    max_gesture_seconds: float = Field(gt=0)
    # HeyGen's expressiveness is never higher than this (low | medium | high).
    max_expressiveness: str


class StageDirectionConfig(BaseModel):
    """Deterministic guard-rails of the host's stage direction (Part 7c)."""
    min_shot_seconds: float = Field(gt=0)
    max_shot_seconds: float = Field(gt=0)
    cut_alignment_tolerance_seconds: float = Field(ge=0)
    max_close_shots_per_appearance: int = Field(ge=0)
    close_allowed_emotions: list[str]
    close_allowed_purposes: list[str]
    forbidden_emotions: list[str]
    sensitive_max_gestures: int = Field(ge=0)
    # How many of the newest appearances of the channel the director reads.
    visual_memory_appearances: int = Field(ge=1, le=40)
    # Words that make a segment victim-related (matched case-insensitively in
    # its dialogue and claims): soft lighting, one gesture, a static camera.
    sensitive_terms: dict[str, list[str]]
    # Owner choice: outfits that may appear per language; a language without an
    # entry may use every outfit.
    outfit_allow_list: dict[str, list[str]]
    # How a direction becomes HeyGen's natural-language motion prompt.
    gesture_phrases: dict[str, str]
    posture_phrases: dict[str, str]
    # {hands} in a gesture phrase: how the hands of an action are named.
    hands_phrases: dict[str, str]
    # Gestures a language's culture reads wrongly (pointing at the viewer, a thumbs-up, the OK sign
    # in the Middle East ...): the director may not choose them there.
    forbidden_gestures: dict[str, list[str]]
    # intensity below the first value -> low, below the second -> medium, else high
    expressiveness_thresholds: list[float]
    calm: CalmConfig


class PoseSetEntry(BaseModel):
    """One look of the standard set an outfit is given in one click."""

    label: str
    camera: str
    framing: str
    stance: str
    pose: str

    @model_validator(mode="after")
    def _valid(self):
        if self.stance not in ("SEATED", "STANDING"):
            raise ValueError("a pose set entry sits or stands")
        return self


class LookContinuity(BaseModel):
    """How far two neighbouring scenes of one video may differ in how the host looks: a change of
    stance weighs `stance_weight`, a step between cameras or framings one each."""

    max_change_per_cut: int = Field(ge=0)
    stance_weight: int = Field(ge=0)
    # position of each camera on the line from the left side view (-2) to the right (2)
    camera_position: dict[str, int]
    framing_order: list[str]


class HostLooksConfig(BaseModel):
    """Image generation of the host's looks (Part 7b). The model is one the
    gateway lists with the image-generation endpoint type (checked 2026-10-16);
    the first real generation verifies the edit endpoint's response."""
    image_model: str
    image_timeout_s: float = Field(gt=0)
    # The standard set of looks an outfit is given in one click.
    pose_set: list[PoseSetEntry]
    # The safe zone of the studio picture a stance needs (a seat for SEATED, free floor for
    # STANDING): a look is only requested where the studio has it.
    studio_zone: dict[str, str]
    # The pictures of the outfit (data/outfits/<slug>/<role>.png) a look is generated from, in
    # order of preference, per stance.
    continuity: LookContinuity


class LanguagePipelineGlossaryConfig(BaseModel):
    """The names and places of the evidence and how each language spells them. The owner
    approves the spellings; the facts check requires an approved spelling of every named
    entity of the evidence a text tells."""

    kinds: list[str]
    min_entity_chars: int = Field(ge=1)
    # Lower-case words that may stand inside a proper name ("Bay of Pigs", "van Gogh").
    name_connectors: list[str]
    # Languages whose spellings start as the evidence's own names (Latin script); the others
    # are proposed by the glossary agent. The owner approves both in the UI.
    seed_from_evidence: list[str]
    # Entities proposed to the glossary agent in one call.
    proposal_batch_entities: int = Field(ge=1, le=300)
    # Letters that attach to the front of a name in a script and still leave it spelled right.
    attached_prefixes: dict[str, list[str]]
    attached_suffixes: dict[str, list[str]]


class LanguagePipelineCrossLanguageConfig(BaseModel):
    glossary: LanguagePipelineGlossaryConfig
    # Scripts in which a name may be written with or without a space inside it.
    space_free_names: list[str]


class LanguagePipelineEstimateConfig(BaseModel):
    """Planning figures for the cost estimate printed before a run. They are
    assumptions, never provider prices and never an actual cost."""

    tokens_per_word: dict[str, float]
    chars_per_token: float = Field(gt=0.0)
    plan_tokens: int = Field(ge=0)
    critique_tokens: int = Field(ge=0)
    reasoning_tokens_ratio: dict[str, float]
    # Of the shared draft block, the share every call after the first reads from the cache when the
    # ledger holds no measurement yet. Nothing is assumed then: 0 (no cache) is the conservative figure.
    cache_share_without_data: float = Field(ge=0.0, le=1.0)
    # Planning figures for the checks of a delivered text (no ledger measured them before the first run):
    # what the correction of audit findings reads and the visible answers of the meaning check.
    audit_fix_input_tokens: int = Field(ge=0)
    fidelity_output_tokens: int = Field(ge=0)
    # Measured on a case's ledger, every attempt included (calibration.py measures them again):
    # the share of the range maximum a writer delivers and the draft's calls over its scenes
    # (failed and repeated scenes).
    words_share_of_max: dict[str, float]
    draft_attempt_factor: float = Field(ge=1.0)
    # The evidence audit's visible answer per call (planning assumption, no ledger measured it yet).
    audit_output_tokens_per_call: int = Field(ge=0)
    calibration_source: str
    note: str = ""


class VideoRightsHosts(BaseModel):
    """Hosts a video can be a film candidate from: host -> display name for the credits."""

    open_archives: dict[str, str]
    public_archives: dict[str, str]
    public_broadcasters: dict[str, str]


class TrueCrimeAllowance(BaseModel):
    """The owner's allowance: a few short clips of another true-crime channel's edited films (otherwise research only)."""

    enabled: bool
    max_videos_per_case: int = Field(ge=1)
    max_clip_seconds: float = Field(gt=1)
    include_news_reports: bool                  # a news broadcaster's edited report counts like another channel's film: a short credited clip, the same limits


class VideoRightsYouTube(BaseModel):
    film_candidate_license: str
    true_crime_allowance: TrueCrimeAllowance
    # Only these channel kinds (video classification) can be film candidates at all; the
    # videos of other true-crime channels (creator narration, analysis...) never are.
    film_candidate_classifications: list[str]
    reuploader_channel_patterns: list[str]


class VideoSourceClass(BaseModel):
    """What puts a video into one source class: the kind of channel (video classification), words in
    the channel name or the title, or the host of a direct media file. A class needs at least one."""

    classifications: list[str] = []
    channel_markers: list[str] = []
    title_markers: list[str] = []
    hosts: list[str] = []
    # Channel names that can never be this class even when a title marker matches —
    # for witness_family: a commentary outlet titled 'Bodycam' is not a witness's own video.
    blocked_channel_markers: list[str] = []


class YouTubeFramesConfig(BaseModel):
    """Photos taken from the scenes of a downloaded video (`app.documentary.visuals.youtube_frames`): how many an identity may
    have at most, what makes a frame good enough, and how alike two frames may be."""

    max_per_identity: int = Field(default=20, ge=1)
    scene_threshold: float = Field(default=0.3, gt=0.0, lt=1.0)       # ffmpeg's score of how much the picture changed
    into_scene_seconds: float = Field(default=0.6, ge=0.0)            # the frame is taken this long after a scene starts
    min_gap_seconds: float = Field(default=4.0, ge=0.0)
    min_sharpness: float = Field(default=60.0, ge=0.0)
    min_brightness: float = Field(default=30.0, ge=0.0, le=255.0)
    max_brightness: float = Field(default=225.0, ge=0.0, le=255.0)
    max_hash_distance: int = Field(default=6, ge=0, le=64)            # frames this alike (difference hash) are one picture
    width: int = Field(default=1280, ge=320)


class YouTubeClipsConfig(BaseModel):
    """The YouTube clip downloader (Settings switch, off by default): only videos of the allowed
    source classes, bounded in size, length of the source, length of a clip and share of a film."""

    default_enabled: bool = False
    max_height: int = Field(default=720, ge=144)
    max_source_seconds: float = Field(default=1800.0, gt=0)
    max_download_mb: float = Field(default=400.0, gt=0)
    # A clip from YouTube plays at most this long, and all of them at most this share of the film.
    max_clip_seconds: float = Field(default=16.0, gt=1)
    max_share: float = Field(default=0.08, ge=0.0, le=1.0)
    credit_suffix: str = "(YouTube)"


class VideoRightsConfig(BaseModel):
    """Which videos may ever go into our film, and why the others are research only.
    Doubt means research only."""

    film_candidate_hosts: VideoRightsHosts
    # The kinds of channel whose videos are other creators' edited films: always research only.
    research_only_classifications: list[str] = []
    # official_body, news_raw (a news agency's or broadcaster's raw source footage), witness_family,
    # creative_commons (a YouTube Creative Commons video of a channel that is not a commentator).
    source_classes: dict[str, VideoSourceClass] = {}
    youtube: VideoRightsYouTube
    open_license_markers: list[str]
    evidence_url_fields: list[str]
    reasons: dict[str, str]


class LanguagePipelineCoverageConfig(BaseModel):
    # A sentence tells an evidence item when their embeddings are at least this
    # similar; an item an act must withhold counts as told when it reaches reveal_similarity.
    min_similarity: float = Field(ge=0.0, le=1.0)
    reveal_similarity: float = Field(ge=0.0, le=1.0)
    max_reveal_violations: int = Field(ge=0)
    min_sentence_words: int = Field(ge=1)


class LanguagePipelineOriginalityConfig(BaseModel):
    """The originality guard: a final text may share facts with a research transcript but not
    its telling."""

    ngram_size: int = Field(ge=3, le=20)
    # Share of the text's n-word sequences that one source also contains.
    max_ngram_share: float = Field(ge=0.0, le=1.0)
    # Longest run of words the text shares with one source.
    max_run_words: int = Field(ge=3)
    # Sentences whose embedding is at least this close to a source sentence are near-verbatim
    # (the embedding is multilingual, so a copy across languages is found too).
    near_verbatim_similarity: float = Field(ge=0.5, le=1.0)
    max_near_verbatim_sentences: int = Field(ge=0)
    min_sentence_words: int = Field(ge=1)
    max_listed_sentences: int = Field(ge=1, le=100)


class LanguagePipelineGatesConfig(BaseModel):
    max_unsupported_figures: int = Field(ge=0)
    max_listed_passages: int = Field(ge=1, le=100)
    coverage: LanguagePipelineCoverageConfig
    originality: LanguagePipelineOriginalityConfig


class LanguagePipelineLedgerConfig(BaseModel):
    """The told_so_far ledger a draft scene call receives (see app/language_pipeline/ledger.py)."""

    # A sentence of the text so far that matches one of these (case-insensitive) already
    # explained an evidentiary limitation.
    limitation_patterns: list[str]
    max_limitation_words: int = Field(ge=5)
    max_limitations: int = Field(ge=1)


class LanguageAgentsConfig(BaseModel):
    """The agents of stages 2-4 for one language, by name (config/agents.json)."""

    rewrite: str
    inspect: str
    final: str
    # The one-time bounded length correction (stage 5); a language without it is a config error.
    length_correction: str
    # The meaning check of a translated language against the approved English text; required for a
    # language whose stage config says check "fidelity".
    fidelity: str | None = None


class LanguageStageConfig(BaseModel):
    """What one language's stages 2-4 are held to. Gates not listed here do not block."""

    blocking_gates: list[str]
    # A final text whose blocking gates pass is approved by the system itself (approved_by
    # "automatic" with the time, the stage versions and the cost); the owner approves nothing.
    automatic_approval: bool = False
    # What the post-master report compares besides numbers: the names both ways ("added_and_missing"),
    # only the master's names the text lacks ("missing"; a language that capitalises all nouns cannot
    # tell added names from other words), or none (another script cannot be matched).
    report_names: Literal["added_and_missing", "missing", "none"] = "none"
    # Also count what a right-to-left display or a voice can trip over (Persian-form letters,
    # mixed digit styles, bidirectional control characters, tatweel, Latin letters, text beside a
    # marker). Information only.
    report_script_hygiene: bool = False
    # No act's word target exceeds this many times the average act target (the targets add up to
    # the middle of the language's allowed word range; see lengths.act_word_targets).
    act_target_cap_ratio: float = Field(ge=1.0, le=5.0)
    # What the language is re-told from: the approved English draft (English itself) or the approved
    # English final text (every other language), and what its delivered text is checked for after the
    # inspection: the evidence ("evidence_audit", English) or the meaning of the English text ("fidelity").
    source: Literal["draft", "english_final"]
    check: Literal["evidence_audit", "fidelity"]


class ReviewConfig(BaseModel):
    """What the review of a delivered text (inspector, fidelity check, evidence audit) lets through."""

    # An unresolved item of one of these severities keeps the text open (no approval).
    blocking_severities: list[Literal["high", "medium", "low"]]
    # The items of these severities go into the one revision round.
    revision_severities: list[Literal["high", "medium", "low"]]


class AuditFixConfig(BaseModel):
    """The correction of confirmed factual findings in the English text: the findings are checked
    against the evidence first, and only a confirmed one is edited."""

    severities: list[Literal["high", "medium", "low"]]
    max_findings: int = Field(ge=1, le=100)
    # Facts nearest to a finding's quote (by embedding), besides the facts the finding cites.
    evidence_per_finding: int = Field(ge=0, le=30)
    # A paragraph repeats a finding's claim when this share of the quote's word trigrams stands in it.
    repeat_overlap: float = Field(gt=0.0, le=1.0)
    max_paragraphs_per_finding: int = Field(ge=1, le=20)
    # English's own fact audit/fix rounds across the whole case (every audit_fix version already produced
    # for this language, not per StoryVersion): once this many LLM rounds have run without a clean result
    # the text is accepted as it is (owner's decision 2026-11-21), with what was still open kept in its
    # notes — never a 4th model attempt. Not a per-language rule: de/fa/ar have no fact audit at all
    # (they run a meaning check against the approved English text instead), so this cap never applies to them.
    max_fix_rounds: int = Field(ge=1, le=20)


class DraftSceneCheckConfig(BaseModel):
    """A draft scene that runs long or retells what the draft already says is written again once."""

    max_words_ratio: float = Field(gt=1.0, le=3.0)
    # Share of the scene's word trigrams that already stand earlier in the draft.
    max_trigram_overlap: float = Field(gt=0.0, le=1.0)


class DraftPackagingConfig(BaseModel):
    """How much of the evidence a draft call carries and how many beats it writes."""

    # "full": every call carries the whole evidence block. "act": a call carries the evidence of its act only
    # (its assigned facts and timeline entries, its contradictions with the facts that stand against them).
    mode: Literal["full", "act"]
    # Consecutive beats of one act written in one call (one "part" for the writer).
    scenes_per_call: int = Field(ge=1, le=3)
    # Facts nearest to a contradiction (by embedding) that go in the act package beside it.
    related_facts_per_contradiction: int = Field(ge=0, le=20)


class LengthCorrectionConfig(BaseModel):
    """The bounded length correction: one expansion of the acts that are too short, from the master's
    material for the same act. The count (once per chain) is not configurable."""

    enabled: bool
    # The master must hold at least this many times an act's shortfall in extra words.
    min_material_ratio: float = Field(gt=0.0, le=5.0)
    # The correction is told which passages were removed on purpose (at most this many sentences per
    # act); an answer that brings one back is rejected when this share of its word trigrams returns.
    max_removed_sentences: int = Field(ge=0, le=50)
    reintroduction_overlap: float = Field(gt=0.0, le=1.0)
    # The correction aims at the needed words plus this share, so a slightly short answer still passes.
    goal_margin_ratio: float = Field(ge=0.0, le=1.0)
    # An act that needs fewer words than this is not sent for them alone (a handful of words is not worth
    # a rewrite of the act); they count again only if the whole text is still below its minimum.
    min_needed_words: int = Field(ge=0, le=200)
    # An expanded act longer than this many times its target rejects the correction.
    max_act_overshoot: float = Field(gt=1.0, le=2.0)
    # An act whose repeated-trigram rate rose by more than this factor is flagged "likely padded".
    repetition_flag_factor: float = Field(gt=1.0, le=5.0)
    # After the one correction the length gate accepts a text this far (share of the range's minimum)
    # below the range; the first final is still held to final_length_tolerance, so the correction runs.
    accepted_shortfall: float = Field(ge=0.0, le=0.5)


class PostMasterFactReportConfig(BaseModel):
    """A deterministic comparison of the film text's numbers, dates and names with the master;
    it reports and never blocks or costs a model call."""

    enabled: bool


class EvidenceAuditConfig(BaseModel):
    """The one-pass audit of the English draft against the supplied facts and source excerpts. It
    is a report: it blocks nothing, repairs nothing and runs once per draft."""

    enabled: bool
    # Acts in one call: the evidence block is the same in every call (cached), the chunk is small.
    acts_per_call: int = Field(ge=1, le=20)
    max_items_per_call: int = Field(ge=1, le=100)
    # The strongest facts of the evidence pack the story must not misstate (omission checks).
    key_fact_count: int = Field(ge=0, le=500)
    # An answer that does not validate is asked for again this many times; then the call is a failure.
    invalid_output_retries: int = Field(ge=0, le=3)


class DraftReviewConfig(BaseModel):
    """The English inspector on the shared draft, once, before any language is told from it: an
    editorial report on the draft as a listening text, handed to the English rewrite. It blocks
    nothing and changes no text."""

    enabled: bool


class RiddleConfig(BaseModel):
    """Owner decision 2026-12-05 (Poirot structure of a narrative style that has a riddle): where in the film the names are allowed to appear."""

    culprit_reveal_min_share: float = Field(ge=0.5, le=0.95)          # the act that names a culprit and answers the central question starts at this share of the words or later
    victim_reveal_max_share: float = Field(ge=0.0, le=0.5)            # the victim is named by the act that starts at this share at the latest
    min_open_questions: int = Field(ge=1, le=8)                       # after every act but the last at least this many questions are open (opened, not yet answered)
    min_name_chars: int = Field(ge=2, le=8)                           # a part of a name shorter than this is not looked for in the text
    plan_retries: int = Field(ge=0, le=3)                             # the director is asked again this many times with what its plan lacks


class LanguagePipelineConfig(BaseModel):
    """One shared draft, then an independent finishing pipeline per language."""

    draft_language: str
    long_draft_minutes: int = Field(ge=1, le=240)
    requested_minutes_default: int = Field(ge=1, le=240)
    rewrite_headroom_minutes: int = Field(ge=0, le=60)
    # Stage 2 of one language runs to the end first so the other languages' stage 2 reads the
    # shared prefix (plan, evidence, draft) from the provider's cache.
    stage2_cache_primer: bool
    final_length_tolerance: float = Field(ge=0.0, le=0.5)
    # A final text (any stage 2-4 gate, before or after the correction or the audit fix) is accepted from this many spoken minutes, whatever the requested length.
    final_accepted_minutes: float = Field(gt=0)
    # How far an act may stray from its word target before the non-blocking per-act report marks it.
    act_length_tolerance: float = Field(ge=0.0, le=0.5)
    words_per_minute: dict[str, int]
    max_inspector_items: int = Field(ge=1, le=200)
    job_timeout_seconds: int = Field(ge=60)
    originality_min_words: int = Field(ge=1)
    gates: LanguagePipelineGatesConfig
    cross_language: LanguagePipelineCrossLanguageConfig
    estimate: LanguagePipelineEstimateConfig
    evidence_audit: EvidenceAuditConfig
    draft_review: DraftReviewConfig
    draft_scene_check: DraftSceneCheckConfig
    draft_packaging: DraftPackagingConfig
    length_correction: LengthCorrectionConfig
    review: ReviewConfig
    audit_fix: AuditFixConfig
    ledger: LanguagePipelineLedgerConfig
    # Stages 2-4 of every production language: its own agents and what its final text is held to.
    # A language without an entry is a config error (validated against the production languages).
    language_agents: dict[str, LanguageAgentsConfig]
    language_stages: dict[str, LanguageStageConfig]
    post_master_fact_report: PostMasterFactReportConfig
    # Narrative styles: a case carries one (`Case.narrative_style`); a style swaps agents of the base pipeline
    # for its own (style -> {base agent -> styled agent}). A case whose style is not listed here (the earlier
    # "documentary" style) runs the base agents. New cases get `default_narrative_style`.
    default_narrative_style: str
    narrative_styles: dict[str, dict[str, str]]
    riddle: RiddleConfig

    def styled_agent(self, style: str | None, agent: str) -> str:
        """The agent a case of this narrative style runs in place of the base `agent`."""
        return self.narrative_styles.get(style or "", {}).get(agent, agent)

    def agents_for(self, language: str) -> LanguageAgentsConfig:
        try:
            return self.language_agents[language]
        except KeyError:
            raise KeyError(f"language_pipeline.language_agents has no entry for {language!r}") from None

    def stage_config_for(self, language: str) -> LanguageStageConfig:
        try:
            return self.language_stages[language]
        except KeyError:
            raise KeyError(f"language_pipeline.language_stages has no entry for {language!r}") from None

    def blocking_gates_for(self, language: str) -> list[str]:
        """The gates that block this language's final text."""
        return self.stage_config_for(language).blocking_gates

    def automatic_approval_for(self, language: str) -> bool:
        return self.stage_config_for(language).automatic_approval

    def minutes_range(self, requested: float | None = None) -> tuple[float, float]:
        """The film length stages 2-4 write to: the story's share of the requested minutes (all
        of them while the host's time comes on top, see host.time_accounting) up to the headroom
        above them."""
        low = ai_config.host.story_minutes(float(requested or self.requested_minutes_default))
        return low, low + self.rewrite_headroom_minutes

    def words_per_minute_for(self, language: str) -> int:
        try:
            return self.words_per_minute[language]
        except KeyError:
            raise KeyError(f"language_pipeline.words_per_minute has no entry for {language!r}") from None

    @model_validator(mode="after")
    def _validate(self):
        if self.long_draft_minutes < self.requested_minutes_default + self.rewrite_headroom_minutes:
            raise ValueError(
                "language_pipeline.long_draft_minutes must cover the longest final "
                "(requested_minutes_default + rewrite_headroom_minutes)")
        return self


class ScaledStageTimeBudgetConfig(BaseModel):
    base_seconds: float = Field(gt=0.0)
    seconds_per_target_minute: float = Field(ge=0.0)


class CostControlConfig(BaseModel):
    stage_time_budgets: dict[str, ScaledStageTimeBudgetConfig] = Field(default_factory=dict)


class BudgetConfig(BaseModel):
    """One case-wide spend policy, expressed in euros."""

    total_cap_eur: float = Field(default=20.0, gt=0.0)
    usd_to_eur: float = Field(default=0.92, gt=0.0)


class DiscoveryPolicies(BaseModel):
    """Discover-page (D4) soft-delete policy."""

    soft_delete_restore_days: int = Field(default=30, ge=0)
    # Search of the suggestions already found: a result needs a word match or this much meaning match.
    search_semantic_weight: float = Field(default=0.6, ge=0.0, le=1.0)
    search_min_semantic: float = Field(default=0.45, ge=0.0, le=1.0)
    search_max_results: int = Field(default=30, ge=1, le=200)


class ResearchDepthConfig(BaseModel):
    """Depth-weighted narrative capacity — deliberately conservative:
    full-text depth and evidence diversity drive the estimate, not raw
    source counts."""
    minutes_per_fulltext_source: float = Field(ge=0.0)
    minutes_per_partial_source: float = Field(ge=0.0)
    minutes_per_summary_source: float = Field(ge=0.0)
    minutes_per_metadata_source: float = Field(ge=0.0)
    minutes_per_evidence_item: float = Field(ge=0.0)
    minutes_per_human_detail: float = Field(ge=0.0)
    minutes_per_scene_detail: float = Field(ge=0.0)
    minutes_per_investigation_detail: float = Field(ge=0.0)
    minutes_per_quote: float = Field(ge=0.0)
    minutes_per_timeline_event: float = Field(ge=0.0)
    minutes_per_contradiction: float = Field(ge=0.0)
    minutes_per_independent_family: float = Field(ge=0.0)
    max_evidence_item_minutes: float = Field(ge=0.0)
    minimum_capacity_ratio: float = Field(gt=0.0, le=1.0)
    source_readiness_min_ratio: float = Field(default=0.5, gt=0.0, le=1.0)
    min_retrieved_sources: int = 1
    weak_area_minimums: dict[str, int] = {}


class SourceChunkingConfig(BaseModel):
    target_tokens: int = Field(gt=0)
    min_tokens: int = Field(gt=0)
    max_tokens: int = Field(gt=0)
    max_chunks_per_source_for_extraction: int = Field(ge=1, le=20)
    max_sources_per_extraction_call: int = Field(ge=1, le=20)
    # Extraction batches in flight at once; each uses its own session.
    extraction_concurrency: int = Field(ge=1, le=8)
    # Cosine similarity from which two extracted facts count as the same fact.
    merge_min_similarity: float = Field(ge=0.5, le=1.0)
    # Part 2(e): select before extracting. Only the top N sources per case
    # (ranked by reliability and content richness, after near-duplicate
    # removal) are ever sent to the fact extractor.
    max_sources_per_case_for_extraction: int = Field(ge=1, le=1000)
    # Cosine similarity from which two sources' content counts as a
    # near-duplicate/syndicated copy (one is skipped).
    duplicate_source_min_similarity: float = Field(ge=0.5, le=1.0)


class EvidenceStrengthConfig(BaseModel):
    weights: dict[str, float] = {}


class FollowUpResearchConfig(BaseModel):
    max_rounds: int = Field(ge=0, le=5)
    queries_per_gap: int = Field(ge=1, le=6)


class LanguageQualityConfig(BaseModel):
    minimum_target_script_ratio: float = Field(gt=0.0, le=1.0)
    max_foreign_token_ratio: float = Field(ge=0.0, lt=1.0)


class ResearchConfig(BaseModel):
    """Provider-neutral research controls (Part 21/23). The search and fetch limits of a research
    run are search_engine.* (connections.json); the spend limit is the case cap (policies.budget)."""
    provider: str
    dedupe_similarity_threshold: int = Field(ge=50, le=100)
    job_timeout_minutes: int = Field(ge=1)
    min_accept_score: float = Field(ge=0.0, le=1.0, default=0.2)
    default_profile: str = "DEEP_CASE_RESEARCH"


class VideoRelevanceConfig(BaseModel):
    """The only gate a discovered video passes: relevance to the case, never a count."""
    # Token-overlap score at or above this: relevant, no check needed.
    accept_from: float = Field(ge=0.0, le=1.0)
    # Below this: clearly unrelated, skipped with the reason "unrelated_to_case".
    unrelated_below: float = Field(ge=0.0, le=1.0)
    # In between: a cheap model reads title, channel and description and decides.
    check_batch_size: int = Field(ge=1, le=50)


class EvidenceSelectionConfig(BaseModel):
    """The fact cap shared by the story pack and the research stages."""
    # Facts the timeline builder and the contradiction analyzer receive.
    max_facts_per_research_stage: int = Field(ge=20, le=100)
    # A contradiction names sources, not facts: a fact stands in it when it
    # shares a source and at least this many terms (of this length) with it.
    term_min_length: int = Field(ge=2, le=10)
    contradiction_min_shared_terms: int = Field(ge=1, le=10)
    # A newly found contradiction whose topic is this similar (0-100) to a stored
    # one is the same contradiction and is not added again.
    same_contradiction_ratio: int = Field(ge=50, le=100)


class YouTubeDataAPIConfig(BaseModel):
    """P15d: quota settings for the YouTube Data API v3, read from its official docs
    (sources recorded in the field below) and verified against the project's live quota
    screen is the owner's own task — this records what the public docs say."""

    daily_quota_units: int = Field(default=10000, ge=1)
    daily_search_calls: int = Field(default=100, ge=1)
    reset_timezone: str = "America/Los_Angeles"
    cost_units: dict[str, int] = {}
    discovery_share_percent: float = Field(default=20.0, ge=0.0, le=100.0)
    uploads_reserved_percent: float = Field(default=10.0, ge=0.0, le=100.0)
    cache_expiry_hours: float = Field(default=24.0, gt=0.0)
    max_videos_per_channel_page: int = Field(default=50, ge=1, le=50)
    max_video_ids_per_call: int = Field(default=50, ge=1, le=50)
    clip_margin_seconds: float = Field(default=2.0, ge=0.0)
    max_candidates_per_sentence: int = Field(default=3, ge=1)
    # V2 clip wiring: how many search.list queries a case's clip discovery may send per run,
    # and how many results each asks for (search.list costs stay inside the discovery share).
    discovery_max_queries_per_case: int = Field(default=6, ge=0)
    discovery_max_results: int = Field(default=10, ge=1, le=50)


class OfficialSourcesConfig(BaseModel):
    """P2: automatic official-source discovery — no owner approval. A channel is proven
    official only when its score reaches proof_min_score AND (when proof_requires_domain_link)
    a real domain link exists either way: the channel links to the body's site, or the site
    links back to the channel. Everything else is skipped with the reason stored."""

    body_markers: dict[str, str] = {}
    standalone_bodies: list[str] = []
    channel_search_results: int = Field(default=3, ge=1, le=10)
    upload_titles_sampled: int = Field(default=20, ge=1, le=50)
    material_kinds: list[str] = []
    proof_scores: dict[str, int] = {}
    proof_min_score: int = Field(default=5, ge=1)
    proof_requires_domain_link: bool = True
    large_channel_subscribers: int = Field(default=50000, ge=0)
    official_upload_share: float = Field(default=0.3, ge=0.0, le=1.0)
    official_domain_suffixes: list[str] = []
    domain_fetch_seconds: float = Field(default=10.0, gt=0)
    # a channel's uploads playlist pages searched for case material (50 items per page)
    channel_upload_pages: int = Field(default=6, ge=1, le=20)


class YouTubeResearchConfig(BaseModel):
    languages: list[str] = ["en", "de", "ar", "es", "it", "fr", "pt", "tr"]
    max_results_per_language: int = Field(ge=1, le=50)
    discovery_provider: str = "auto"  # auto | youtube_api | engine
    # Discovery depth: query stems tried per language, results asked per query,
    # and the number of consecutive queries that add no new video before the
    # language is considered exhausted.
    max_queries_per_language: int = Field(ge=1, le=20)
    search_results_per_query: int = Field(ge=1, le=20)
    stop_after_empty_queries: int = Field(ge=1, le=10)
    relevance: VideoRelevanceConfig
    # Added to a candidate's relevance when ranking: the channel type matters.
    classification_rank_bonus: dict[str, float]


class PrimarySourceQuery(BaseModel):
    """One fixed search for primary material: `query` holds {case} (the case title) and optionally {place} (its location; a query with {place} is skipped
    when the case has none); `purpose` is one of the planner's query purposes."""

    query: str
    purpose: str


class PrimarySourceQueriesConfig(BaseModel):
    """Searches for court records, police and prosecutor statements and official reports, added to the planner's own queries in round 0 of the languages
    listed (the facts of a case are mostly secondary: news and videos). They come on top of max_queries_per_language, and `extra_fetches` pages more
    than max_fetches_per_language may be fetched in those languages, so the primary pages they find are read."""

    enabled: bool = False
    languages: list[str] = []
    extra_fetches: int = Field(default=0, ge=0, le=30)
    templates: list[PrimarySourceQuery] = []


class SearchEngineConfig(BaseModel):
    """Brave Search Web API plus the local fetch/ranking pipeline."""
    brave_api_key_env: str = "BRAVE_SEARCH_API_KEY"
    brave_base_url: str = "https://api.search.brave.com"
    request_timeout_s: int = Field(ge=5, le=120, default=10)
    search_min_interval_s: float = Field(ge=0.0, le=60.0, default=1.0)
    # The health endpoint is a discovery-style probe, not a live search.  Keep
    # its result for ten minutes so polling and load balancers cannot create a
    # stream of billable Brave requests.
    health_cache_seconds: float = Field(ge=0, le=3600, default=600.0)
    # Iterative loop (Part 6/38)
    max_results_per_query: int = Field(ge=1, le=20)
    max_queries_per_language: int = Field(ge=1, le=20)
    max_rounds_per_language: int = Field(ge=1, le=8)
    max_fetches_per_language: int = Field(ge=0, le=50)
    consecutive_low_novelty_stop: int = Field(ge=1, le=5, default=2)
    max_duration_s: float = Field(ge=60, le=3600, default=900)
    # Ranking / acceptance (Parts 23-25)
    min_accept_score: float = Field(ge=0.0, le=1.0, default=0.2)
    fetch_quality_floor: float = Field(ge=0.0, le=1.0, default=0.15)
    rerank_band_low: float = Field(ge=0.0, le=1.0, default=0.35)
    rerank_band_high: float = Field(ge=0.0, le=1.0, default=0.6)
    max_rerank_candidates: int = Field(ge=0, le=30, default=10)
    enable_llm_rerank: bool = True
    enable_gap_analysis: bool = True
    # Extraction (Parts 13-15)
    min_full_text_chars: int = Field(ge=200)
    # Fetcher (Parts 10-12)
    fetch_timeout_s: int = Field(ge=5, le=120, default=30)
    fetch_max_bytes: int = Field(ge=100_000, le=50_000_000, default=8_000_000)
    fetch_cache_max_age_s: float = Field(ge=0, default=7 * 24 * 3600)
    fetch_resolve_dns: bool = True
    min_delay_per_domain_s: float = Field(ge=0.0, le=30.0, default=1.0)
    max_fetch_concurrency: int = Field(ge=1, le=20, default=4)
    # Internal index (Part 20)
    primary_source_queries: PrimarySourceQueriesConfig = PrimarySourceQueriesConfig()
    bm25_weight: float = Field(ge=0.0, le=1.0, default=0.55)
    dense_weight: float = Field(ge=0.0, le=1.0, default=0.45)


class TranscriptIngestionConfig(BaseModel):
    preferred_languages: list[str] = ["en"]
    max_transcript_seconds: int = Field(ge=60)
    max_segments_per_video: int = Field(ge=10)
    # One YouTube request may take at most this long; the library has no timeout of its own.
    request_timeout_seconds: float = Field(gt=0)


class TranscriptChunkingConfig(BaseModel):
    target_tokens: int = Field(gt=0)
    min_tokens: int = Field(gt=0)
    max_tokens: int = Field(gt=0)
    # Caption segments are a few words each, so a chunk can hold 200 of them; one normalizer call translates at most this many, because the answer of the
    # cheap model is cut off above it (the calls with 162-219 segments fell back to the premium model, the ones below 204 did not).
    normalize_max_segments: int = Field(gt=0)


class TranscriptQualityConfig(BaseModel):
    """Part 3(e) item 3: cheap, deterministic auto-caption quality gating
    — no model call. Manual captions skip this entirely (trusted by type,
    per app.providers.transcript.youtube's existing preference)."""
    max_segment_noise_ratio: float = Field(ge=0.0, le=1.0, default=0.15)
    degraded_garbled_rate: float = Field(ge=0.0, le=1.0, default=0.15)
    max_acceptable_garbled_rate: float = Field(ge=0.0, le=1.0, default=0.35)
    min_punctuation_ratio: float = Field(ge=0.0, le=1.0, default=0.2)


class TranscriptValueConfig(BaseModel):
    weights: dict[str, float] = {}


class ClaimClusteringConfig(BaseModel):
    near_duplicate_threshold: int = Field(ge=50, le=100)
    batch_size: int = Field(ge=1, le=500)
    # Clusters judged per evidence_verifier call: one call over every cluster
    # of a large case (1,626 on a 13-video case) is truncated by the model.
    verify_batch_size: int = Field(ge=1, le=200)
    min_independent_families_for_verified: int = Field(ge=1)


class EmbeddingsConfig(BaseModel):
    # A gateway 5xx/429 or network error is retried (the same request is
    # idempotent); a live run lost a whole research job to one transient 500.
    max_attempts: int = Field(ge=1, le=6)
    retry_backoff_s: float = Field(ge=0.0, le=60.0)


class SourceIndependenceConfig(BaseModel):
    shared_unusual_claim_ratio: float = Field(ge=0.0, le=1.0)
    min_shared_unusual_claims: int = Field(ge=1)


class SimilarityConfig(BaseModel):
    ngram_size: int = Field(ge=3, le=20)
    max_ngram_overlap_ratio: float = Field(ge=0.0, le=1.0)
    max_longest_sequence_ratio: float = Field(ge=0.0, le=1.0)
    structure_overlap_threshold: float = Field(ge=0.0, le=1.0)


class ReviewIndependenceConfig(BaseModel):
    """A reviewer must never be the model that wrote the text it judges.

    author_roles write narration; reviewer_roles score or validate it.
    When enabled: a reviewer's primary model may not be any author's
    model (checked at load), and a reviewer's fallback chain skips every
    author model — instead of silently letting the writer grade itself
    during a rate limit. reviewer_fallbacks optionally replaces the
    generic chain for reviewer roles (alias -> [aliases])."""

    enabled: bool = False
    author_roles: list[str] = []
    reviewer_roles: list[str] = []
    # Extra, independent pipelines: each group's reviewers judge only that
    # group's authors (e.g. the spoken adaptation may be written by the
    # model that reviews the master story, but never by its own critics).
    groups: list["ReviewGroup"] = []
    reviewer_fallbacks: dict[str, list[str]] = {}

    def all_groups(self) -> list["ReviewGroup"]:
        base = ReviewGroup(name="default", authors=self.author_roles,
                           reviewers=self.reviewer_roles)
        return [base, *self.groups]

    def all_reviewers(self) -> set[str]:
        return {r for g in self.all_groups() for r in g.reviewers}

    def authors_judged_by(self, reviewer: str) -> set[str]:
        """Author roles whose text this reviewer may judge."""
        return {a for g in self.all_groups() if reviewer in g.reviewers
                for a in g.authors}

    def strict_reviewers_of(self, author: str) -> set[str]:
        """Reviewer roles of strict groups that judge this author."""
        return {r for g in self.all_groups() if g.strict and author in g.authors
                for r in g.reviewers}


class ReviewGroup(BaseModel):
    name: str = ""
    authors: list[str] = []
    reviewers: list[str] = []
    # strict: the authors' fallback chain also skips the reviewers'
    # models, so a rate-limited writer never hands its text to the model
    # that will grade it.
    strict: bool = False
    # The owner explicitly allows a reviewer on the model of the authors it
    # judges, for THIS group only; owner_decision records the decision.
    same_model_allowed: bool = False
    owner_decision: str = ""

    @model_validator(mode="after")
    def _exception_is_recorded(self):
        if self.same_model_allowed and not self.owner_decision.strip():
            raise ValueError(
                f"review group {self.name!r} allows a reviewer on an author's model "
                "but records no owner_decision"
            )
        return self


ReviewIndependenceConfig.model_rebuild()


class VoiceBlocksConfig(BaseModel):
    """How narration is cut into text-to-speech blocks.

    Blocks never split a sentence, never cross an act boundary and prefer
    paragraph ends. Durations are estimated from the per-language
    language_pipeline.words_per_minute until real audio exists."""

    min_seconds: float = Field(default=30.0, gt=0)
    target_seconds: float = Field(default=60.0, gt=0)
    max_seconds: float = Field(default=90.0, gt=0)
    # Extra cost for ending a block mid-paragraph (between sentences)
    # instead of at a paragraph end. Relative to the squared-deviation
    # size cost, so 0.35 ≈ "accept ~60% size deviation to end a paragraph".
    sentence_break_penalty: float = Field(default=0.35, ge=0)
    # Cost for a block shorter than min_seconds when the act is long
    # enough to avoid one.
    short_block_penalty: float = Field(default=4.0, ge=0)
    # Characters of neighbouring text passed as TTS context
    # (ElevenLabs previous_text / next_text) for natural continuity.
    context_chars: int = Field(default=300, ge=0, le=2000)

    @model_validator(mode="after")
    def _validate(self):
        if not (self.min_seconds <= self.target_seconds <= self.max_seconds):
            raise ValueError(
                "voice_blocks requires min_seconds <= target_seconds <= max_seconds"
            )
        return self


class VoiceStyle(BaseModel):
    """Provider voice settings for one performance style. Small variation
    beats dramatic acting: styles differ mainly in speed and stability."""

    stability: float = Field(default=0.5, ge=0.0, le=1.0)
    similarity_boost: float = Field(default=0.75, ge=0.0, le=1.0)
    style: float = Field(default=0.0, ge=0.0, le=1.0)
    use_speaker_boost: bool = True
    speed: float = Field(default=1.0, ge=0.7, le=1.2)


class VoiceLanguageConfig(BaseModel):
    voice_id: str | None = None
    model_id: str = "eleven_multilingual_v2"
    # ISO 639-1 code sent to models that support language enforcement.
    language_code: str | None = None


class ElevenLabsConfig(BaseModel):
    secret_env: str = "TRUECRIME_ELEVENLABS_API_KEY"
    base_url: str = "https://api.elevenlabs.io"
    output_format: str = "mp3_44100_128"
    request_timeout_s: float = Field(default=120.0, gt=0)
    max_retries: int = Field(default=2, ge=0, le=5)
    # The sound model of a looping cue that names none (the documentary's music beds). The audio drama names its own (audiodrama.sound.model).
    sound_loop_model: str = "eleven_text_to_sound_v2"
    # Models that reject previous_text / next_text (request stitching).
    no_context_models: list[str] = ["eleven_v4"]
    # Languages whose requests carry previous_text / next_text even for a model in no_context_models (the continuity of the intonation
    # between blocks; the text is never spoken). Checked against the real API on 2026-11-01 for eleven_v4 and Persian.
    context_languages: list[str] = []
    # Models that accept language_code (language enforcement).
    language_code_models: list[str] = ["eleven_v4", "eleven_turbo_v2_5",
                                       "eleven_flash_v2_5"]
    # Models that understand inline audio tags ([whispers], [pause] ...).
    audio_tag_models: list[str] = ["eleven_v4"]


class EdgeConfig(BaseModel):
    """How a voiced block is cut (config voice.edges, per language): by the sound itself, not by the provider's timing of its letters. The sound is what is
    louder than `floor_db`; `lead_keep_ms` / `tail_keep_ms` of silence stay around it; the cut fades in and out so that no sound begins or ends with a click."""

    floor_db: float = Field(le=-20)
    lead_keep_ms: int = Field(ge=0)
    tail_keep_ms: int = Field(ge=0)
    fade_in_ms: int = Field(ge=0)
    fade_out_ms: int = Field(ge=0)


class JoinConfig(BaseModel):
    """The silence between the last sound of a block and the first sound of the next (config voice.joins, per language): `silence_ms` by the kind of the join
    (`same_beat`: the next block goes on in the same beat of the story; or the planned kind of the pause: paragraph, breath); a kind that is not listed (music,
    sting, silence, chapter break) keeps the planned pause. `check`: what the assembly reports as a bad join."""

    silence_ms: dict[str, int]
    min_lead_ms: int = Field(ge=0)              # a block whose sound begins sooner than this after its start has a hard start
    min_tail_ms: int = Field(ge=0)
    max_silence_ms: int = Field(gt=0)           # a join of a kind in `silence_ms` with more silence than this is too long


class ReviewRequiredVoice(BaseModel):
    """The settings a block voiced again in the voice review must have (config voice.review_required); a value left out is not checked (the
    other languages keep each style's own speed: only their stability and post speed are fixed)."""

    speed: float | None = None
    stability: float
    post_speed: float


class VoiceConfig(BaseModel):
    provider: str = "elevenlabs"
    # False: nothing is listened to after the voice: no semantic review of the blocks.
    # The narration is what the voice made. Switched off by the owner's decision of 2026-11-03 until the voice process is settled.
    after_voice_review: bool = True
    elevenlabs: ElevenLabsConfig = Field(default_factory=ElevenLabsConfig)
    languages: dict[str, VoiceLanguageConfig] = {}
    # Languages whose narration the owner hears and approves before the film goes on (the picture planning and the render wait for it).
    review_languages: list[str] = []
    # Languages whose host voice has a hand review of its own (blocks.review_kind "host": the host's scenes, no assembling, no approval).
    host_review_languages: list[str] = []
    # The languages whose film opening block (hook and context text) the owner corrects by hand, text and voice, like the host's (block_review/opening_review.py).
    opening_review_languages: list[str] = []
    # The languages whose short clips (text and voice of each part) the owner corrects by hand (block_review/clip_review.py).
    clip_review_languages: list[str] = []
    # The finished narration of a language is played this much faster (pitch kept) after the provider made it: the provider's own speed stops at 1.2.
    post_speed: dict[str, float] = {}
    # Languages whose pauses between the blocks are played as much faster as their voice (the gap is its planned length divided by the post speed).
    post_speed_gaps: list[str] = []
    # Languages whose voice is given the words of every number (the voice reads digits one by one) and the largest number said as a number.
    number_words: dict[str, dict] = {}
    number_max: int = Field(default=10**15 - 1, ge=0)
    # What every block voiced again from the voice review must carry, per language: the provider's speed and stability and the post speed after it. A block
    # whose settings differ is not sent (nothing is paid): the owner's values are not left to the settings an earlier take happened to have.
    review_required: dict[str, "ReviewRequiredVoice"] = {}
    # Languages whose blocks are cut by their sound (not by the provider's timing) and the silence of their joins: a narration that flows, checked at every assembly.
    edges: dict[str, EdgeConfig] = {}
    joins: dict[str, JoinConfig] = {}
    # The pause after a paragraph or a breath of one language is this share of the planned pause (a fast voice needs shorter ones); chapter breaks and music moments keep theirs.
    breath_gap_scale: dict[str, float] = {}
    # Styles of one language that replace the same-named style of `styles` (Persian: stability 0.30 and the provider's top speed).
    language_styles: dict[str, dict[str, VoiceStyle]] = Field(default_factory=dict)

    def settings_for(self, style: str, language: str) -> dict:
        """The provider voice settings of a style in a language."""
        return (self.language_styles.get(language, {}).get(style) or self.styles[style]).model_dump()
    default_style: str = "neutral_documentary"
    styles: dict[str, VoiceStyle] = Field(
        default_factory=lambda: {"neutral_documentary": VoiceStyle()}
    )
    # Base seed; a re-take after a failed check uses seed + attempt so a
    # retry is a genuinely different performance, reproducibly.
    seed: int = Field(default=1, ge=0)
    # Silence kept around the speech the provider reports (alignment),
    # so trimming never clips a breath or a word ending.
    lead_pad_ms: int = Field(default=60, ge=0, le=1000)
    tail_pad_ms: int = Field(default=150, ge=0, le=2000)
    # App-level pauses when blocks are assembled into one narration
    # track (dramatic pauses/silence come later from the director).
    between_blocks_ms: int = Field(default=200, ge=0, le=10000)
    between_sections_ms: int = Field(default=1400, ge=0, le=10000)
    work_dir: str = "data/cases"

    @model_validator(mode="after")
    def _validate(self):
        if self.default_style not in self.styles:
            raise ValueError(
                f"voice.default_style {self.default_style!r} is not in voice.styles"
            )
        return self

    def for_language(self, language: str) -> VoiceLanguageConfig:
        cfg = self.languages.get(language)
        if not cfg or not cfg.voice_id:
            raise ValueError(
                f"No narrator voice configured for language {language!r} "
                "(config: voice.languages.<lang>.voice_id)."
            )
        return cfg


class ASRCheckConfig(BaseModel):
    """Independent speech-to-text check of every rendered voice block:
    catches skipped, repeated, invented and badly mispronounced words."""

    enabled: bool = True
    provider: str = "faster_whisper"
    model: str = "small"
    compute_type: str = "int8"
    # How many transcriptions the model really runs at the same time (CTranslate2 `num_workers`; each uses 4 CPU threads). With 1, callers in several threads queue inside
    # the model and gain nothing. Measured on the Mac Studio (M1 Ultra): 4 workers give 2.1x (model "small") and 2.9x ("large-v3-turbo") the throughput of one, with the
    # same text; more than 4 does not help. Keep it equal to `concurrency.asr`.
    workers: int = Field(default=1, ge=1, le=16)
    max_word_error_rate: float = Field(default=0.08, ge=0.0, le=1.0)
    # A run of this many consecutive missing (or extra) words fails the
    # block even when the overall error rate is low — that is a skipped
    # or invented phrase, not a transcription quirk.
    max_missing_run: int = Field(default=3, ge=1)
    max_extra_run: int = Field(default=3, ge=1)
    # Word pairs at least this similar (0–100, rapidfuzz ratio) count as
    # spelling variants, not errors — Whisper spells rare names its own
    # way ("Kadwill" -> "Cadwill"). Listed separately for review.
    spelling_variant_similarity: float = Field(default=80.0, ge=0.0, le=100.0)
    # Extra takes (different seed) when a block fails the check.
    auto_retakes: int = Field(default=1, ge=0, le=3)
    # "strict": every difference fails the block and earns a retake.
    # "warn": only differences in names and numbers are flagged, no retake.
    mode: Literal["strict", "warn"] = "strict"
    # Per-language overrides (e.g. a larger Whisper model and a more
    # lenient threshold where small Whisper models are weak, like Persian).
    languages: dict[str, "ASRLanguageOverride"] = {}

    def for_language(self, language: str | None) -> "ASRCheckConfig":
        o = self.languages.get(language or "")
        if not o:
            return self
        return self.model_copy(update=o.model_dump(exclude_none=True))


class ASRLanguageOverride(BaseModel):
    model: str | None = None
    max_word_error_rate: float | None = Field(default=None, ge=0.0, le=1.0)
    max_missing_run: int | None = Field(default=None, ge=1)
    max_extra_run: int | None = Field(default=None, ge=1)
    spelling_variant_similarity: float | None = Field(default=None, ge=0.0, le=100.0)
    mode: Literal["strict", "warn"] | None = None


ASRCheckConfig.model_rebuild()


class LoudnessConfig(BaseModel):
    narration_target_lufs: float = Field(default=-16.0, ge=-40.0, le=-5.0)
    true_peak_db: float = Field(default=-1.5, ge=-9.0, le=0.0)
    lra: float = Field(default=11.0, gt=0.0, le=50.0)
    # Flag a block whose loudness differs this much from the median.
    max_block_deviation_lu: float = Field(default=2.0, gt=0.0)
    sample_rate: int = Field(default=44100, ge=8000)


class DynamicEQBandConfig(BaseModel):
    """One harshness band: cut it only while it is brighter than this
    recording's own baseline + threshold_offset — never a static EQ."""
    name: str
    center_hz: float = Field(gt=0)
    bandwidth_hz: float = Field(gt=0)
    # Detection: band level must exceed baseline + this offset (dB)
    # before anything is reduced. The baseline is calibrated per file.
    threshold_offset_db: float = Field(default=12.0, ge=0.0, le=40.0)
    max_atten_db: float = Field(default=6.0, ge=0.0, le=24.0)
    # Share of the detected excess that is removed (0.5 = halve it).
    ratio: float = Field(default=0.5, gt=0.0, le=1.0)
    # Per-band envelope override; None uses the section defaults.
    attack_ms: float | None = Field(default=None, gt=0.0, le=500.0)
    release_ms: float | None = Field(default=None, gt=0.0, le=2000.0)
    strength: float = Field(default=1.0, ge=0.0, le=1.0)


class DeEsserConfig(BaseModel):
    """Independent dynamic de-esser for excessive sibilance."""
    enabled: bool = True
    center_hz: float = Field(default=6500.0, gt=0)
    bandwidth_hz: float = Field(default=4500.0, gt=0)
    threshold_offset_db: float = Field(default=14.0, ge=0.0, le=40.0)
    max_atten_db: float = Field(default=8.0, ge=0.0, le=24.0)
    ratio: float = Field(default=0.5, gt=0.0, le=1.0)
    attack_ms: float = Field(default=5.0, gt=0.0, le=500.0)
    release_ms: float = Field(default=60.0, gt=0.0, le=2000.0)
    strength: float = Field(default=1.0, ge=0.0, le=1.0)


class DynamicEQLanguageOverride(BaseModel):
    """Per-language nudges (deltas), not separate presets: the adaptive
    baseline already accounts for each voice and language."""
    strength: float | None = Field(default=None, ge=0.0, le=1.0)
    # Shift every harsh band's threshold (negative = more sensitive).
    threshold_offset_delta_db: float | None = Field(default=None, ge=-20, le=20)
    max_atten_delta_db: float | None = Field(default=None, ge=-24, le=24)
    deesser_strength: float | None = Field(default=None, ge=0.0, le=1.0)
    deesser_threshold_offset_delta_db: float | None = Field(
        default=None, ge=-20, le=20)


class DynamicEQConfig(BaseModel):
    """Post-TTS dynamic EQ + de-esser (app/documentary/dynamic_eq.py)."""
    enabled: bool = True
    frame_ms: float = Field(default=20.0, gt=2.0, le=100.0)
    hop_ms: float = Field(default=5.0, gt=1.0, le=50.0)
    # Frames below this reference level are silence — never measured.
    gate_dbfs: float = Field(default=-55.0, ge=-120.0, le=0.0)
    # Speech-body reference the harsh bands are compared against.
    reference_band_hz: tuple[float, float] = (300.0, 2500.0)
    # Adaptive baseline: this percentile of the band-vs-reference excess
    # over active frames is "this voice's normal".
    baseline_percentile: float = Field(default=85.0, ge=1.0, le=99.0)
    # The baseline can never drop below this excess (dB): a voice whose
    # harsh band is basically silent must not get a hair-trigger
    # threshold that treats every mild consonant as a defect.
    baseline_floor_db: float = Field(default=-20.0, ge=-120.0, le=0.0)
    # …and the adaptive threshold can never rise above this absolute
    # excess (dB): a sustained resonance severe enough to become its own
    # baseline is still treated as harsh.
    threshold_ceiling_db: float = Field(default=10.0, ge=-20.0, le=30.0)
    attack_ms: float = Field(default=10.0, gt=0.0, le=500.0)
    release_ms: float = Field(default=120.0, gt=0.0, le=2000.0)
    # Global harshness-reduction strength (UI): scales every band.
    strength: float = Field(default=1.0, ge=0.0, le=1.0)
    bands: list[DynamicEQBandConfig] = Field(default_factory=lambda: [
        DynamicEQBandConfig(name="harsh_3k", center_hz=3100, bandwidth_hz=1500),
        DynamicEQBandConfig(name="harsh_4k7", center_hz=4700, bandwidth_hz=1700,
                            threshold_offset_db=15.0),
    ])
    deesser: DeEsserConfig = Field(default_factory=DeEsserConfig)
    languages: dict[str, DynamicEQLanguageOverride] = {}

    def for_language(self, language: str) -> "DynamicEQConfig":
        """Effective config for a language: base + its delta overrides."""
        o = self.languages.get(language or "")
        if not o:
            return self
        update: dict = {}
        if o.strength is not None:
            update["strength"] = o.strength
        if o.threshold_offset_delta_db or o.max_atten_delta_db:
            update["bands"] = [
                b.model_copy(update={
                    "threshold_offset_db": max(
                        0.0, b.threshold_offset_db
                        + (o.threshold_offset_delta_db or 0.0)),
                    "max_atten_db": max(
                        0.0, min(24.0, b.max_atten_db
                                 + (o.max_atten_delta_db or 0.0))),
                })
                for b in self.bands
            ]
        if o.deesser_strength is not None or o.deesser_threshold_offset_delta_db:
            update["deesser"] = self.deesser.model_copy(update={
                "strength": (o.deesser_strength
                             if o.deesser_strength is not None
                             else self.deesser.strength),
                "threshold_offset_db": max(
                    0.0, self.deesser.threshold_offset_db
                    + (o.deesser_threshold_offset_delta_db or 0.0)),
            })
        return self.model_copy(update=update)

    def resolved(self, language: str = "") -> dict:
        """Plain dict the DSP consumes (language profile applied). The
        override table itself is dropped so an edit for one language
        cannot invalidate another language's cached result."""
        cfg = self.for_language(language)
        d = cfg.model_dump()
        d.pop("languages", None)
        d["deesser"] = cfg.deesser.model_dump()
        d["bands"] = [b.model_dump() for b in cfg.bands]
        return d


class BlueprintConfig(BaseModel):
    """Editorial blueprint checks (deterministic, after the director)."""

    # More simultaneously open questions than this overloads a listener.
    max_open_questions: int = Field(default=3, ge=1)
    # Questions raised but never answered (beyond genuine unknowns).
    max_unanswered_questions: int = Field(default=2, ge=0)
    # Consecutive high-information beats before a recovery beat is due.
    max_dense_run: int = Field(default=3, ge=1)
    # One beat = one listener moment (~90 s at documentary pace).
    max_beat_words: int = Field(default=230, ge=50)
    max_repair_iterations: int = Field(default=1, ge=0, le=3)
    # Warnings worth one improvement round by the director. The revision
    # is kept only if it is error-free and has fewer such warnings.
    revise_on_warnings: list[str] = [
        "too_many_open_questions", "beat_too_long", "hook_not_at_act_start",
        "chapter_end_not_at_act_end", "many_unanswered_questions",
        "dense_run_without_recovery",
    ]
    max_revision_iterations: int = Field(default=1, ge=0, le=3)


class NativeCorrection(BaseModel):
    """One owner correction of a spoken text: what was written, what a native speaker says instead and why (config/parameters/native_corrections.json).
    `right` empty = the sentence is cut."""

    wrong: str = Field(min_length=1)
    right: str = ""
    kind: str
    why: str = Field(min_length=1)


class NativeWriterConfig(BaseModel):
    """What the spoken reviewer knows about writing like a native speaker (config/parameters/native_writer.json): the kinds of problems a native editor names, and how many
    of the owner's corrections of a language go into a prompt (the newest first)."""

    kinds: list[str]
    corrections_in_prompt: int = Field(default=60, ge=1)


class SpokenConfig(BaseModel):
    """Spoken storytelling adaptation: the approved script rewritten the
    way a person TELLS a true story (not how a newsreader reads it),
    natively per language, facts and uncertainty unchanged."""

    languages: list[str] = ["en", "de", "ar", "es", "it", "fr", "pt", "tr"]
    # The disclosure every film begins with (the first sentence of the spoken text, in the language's own words): the film is based on a true story and some scenes and dialogues are reconstructed.
    disclosure_required: bool = True
    disclosure: dict[str, str] = {}
    # A narrative style's own block of the spoken writer's prompt (style name -> prompt file): the riddle of the Poirot structure, told aloud.
    narrative_style_blocks: dict[str, str] = {}
    # Owner decision 2026-12-05 (light flow, quality comes from the writer): the checks of a spoken text are ONE pass of ONE reviewer (role spoken_reviewer, premium) per language: facts
    # against the script, the voice, what a native speaker would not say, and the corrected text only for a beat with a problem (a beat without one is answered "ok"). Code looks
    # first, free (stiff phrases, digits, long sentences, the owner's known corrections) and hands its findings to the reviewer. 0 = all beats of the language in one call; N = N beats
    # per call (the calls share one cached prefix).
    review_beats_per_call: int = Field(default=0, ge=0)
    # Off by default, each one costs a call or output: a last call that checks the beats the final round changed (no corrections), and the literal English back-translation of every beat.
    review_verify: bool = False
    review_back_translation: bool = False
    # The reviewer's corrected beat is taken only when it changes this share of the beat's words (a beat with a fact problem may change `review_fact_fix_max_changed_share`),
    # and a short beat may always change `review_min_changed_words`; a digit or a name it touches is never taken. A beat not taken keeps its text and the version says why.
    review_max_changed_share: float = Field(default=0.4, gt=0.0, le=0.8)
    review_fact_fix_max_changed_share: float = Field(default=0.8, gt=0.0, le=1.0)
    review_min_changed_words: int = Field(default=6, ge=0)
    # Estimated speaking time of the spoken text vs. the source (per
    # language words-per-minute). Storytelling may breathe a little more.
    min_duration_ratio: float = Field(default=0.85, gt=0.0, le=1.0)
    max_duration_ratio: float = Field(default=1.3, ge=1.0, le=3.0)
    # Rounds of the reviewer after the first (each one reviews only the beats the last round corrected); 0 = the one pass.
    max_repair_iterations: int = Field(default=3, ge=0, le=20)
    # Whole redos of a language's spoken version when it fails its gates (0 = none: a failing version is mended by the repair round, which rewrites only the beats that failed, and then goes on with its findings; the global documentary.max_redos does not apply here).
    max_redos: int = Field(default=0, ge=0, le=5)
    # Who writes its spoken text first when more languages are ready than spoken_text allows: these languages in this order, then the others in the order of
    # the production languages. A language waits for a language before it in this order only while that one is running a film of the same case and has not started;
    # after `text_order_wait_s` seconds it goes on anyway.
    text_order: list[str] = []
    text_order_wait_s: int = Field(default=1800, ge=0)
    # The languages whose beats are checked for the capitalized names of their source (the others have no capital letters, or capitalize every noun).
    anchor_languages: list[str] = ["en", "es", "fr", "it", "pt", "tr"]
    # The share of a beat's source names the narration may leave out before the beat counts as not backed.
    max_missing_name_share: float = Field(default=0.25, ge=0.0, le=1.0)
    # A beat the reviewer has already corrected this many times is not corrected again (the gates still judge it).
    max_repairs_per_beat: int = Field(default=2, ge=1, le=10)
    # The problems the reviewer keeps per beat in the version's record, the worst first.
    max_style_problems: int = Field(default=2, ge=1, le=6)
    # 0 = the whole story in one writer call (best flow); N = N beats per
    # call, each continuing from the previous chunk's spoken ending.
    beats_per_call: int = Field(default=0, ge=0)
    # The same for the writer's first pass only (0 = beats_per_call): a beat is one or two paragraphs, so 1 sends the story paragraph by paragraph, each once.
    write_beats_per_call: int = Field(default=0, ge=0)
    # Share of beats the reviewer must rate "storyteller"
    # ("mixed" beats are tolerated up to the rest; "newsreader" fails).
    min_storyteller_share: float = Field(default=0.7, ge=0.0, le=1.0)
    # Ear-friendly sentences: words per sentence above which a sentence is
    # "long" for the listener, and the share of long sentences allowed.
    max_sentence_words: dict[str, int] = {"en": 24, "de": 20, "fa": 24, "ar": 22}
    max_long_sentence_share: float = Field(default=0.12, ge=0.0, le=1.0)
    # The share of beats whose facts the reviewer may still flag when the rounds are used up: a few small wording
    # differences (a relative, a place name) do not hold a whole narration back; more than this share does.
    max_meaning_changed_share: float = Field(default=0.05, ge=0.0, le=0.5)
    # The languages whose numbers are written out in words in the spoken version (the writer's prompt says how, a check sends a beat with a digit
    # back for repair, and a digit left after the repairs fails the version). Persian numbers are read by code later (spoken_numbers/fa.py).
    numbers_as_words: list[str] = []
    # The languages whose spoken text is written only in their own script (Persian, Arabic): a Latin word in it (an untranslated name) is sent back for repair.
    own_script_only: list[str] = []


class ChannelConfig(BaseModel):
    """One YouTube channel per language: its name (as the audience sees it)
    and the folder with its studio shots (data/studio/<lang>/: camera
    positions 01–06 of the design board and 07_floor_plan; manifest.json
    holds the shot list)."""

    name: str
    studio_dir: str | None = None  # repository-relative folder
    # The channel's studio profile in config/studio_registry.json
    # (default STUDIO_<LANG>). The voice stays in voice.languages — one
    # place per fact (see app/documentary/studio.channel_profile).
    studio_profile: str | None = None
    # Env var NAMES for this channel's avatar (default: the avatar section's).
    avatar_id_env: str | None = None
    avatar_key_env: str | None = None
    # The channel intro: its logo (repository-relative) and its concept
    # (app/documentary/intros.CONCEPTS); defaults per language there.
    logo: str | None = None
    intro_concept: str | None = None

    def profile_id(self, language: str) -> str:
        return self.studio_profile or f"STUDIO_{language.upper()}"


class AvatarConfig(BaseModel):
    """The on-screen host's avatar. Only the env-var NAMES live here; the
    key and the avatar id are read from .env. The id may name an avatar
    (a group of looks) or one look; a group resolves to its first look
    (HostScene.avatar_id records the look actually used)."""

    provider: str = "heygen"
    secret_env: str = "TRUECRIME_HEYGEN_API_KEY"
    avatar_id_env: str = "TRUECRIME_AVATAR_ID_HEYGEN"
    # Avatar videos cost provider credits: generated only when enabled
    # (voice and planning work without it).
    enabled: bool = False
    base_url: str = "https://api.heygen.com"
    # transparent avatar over our own studio (webm with alpha), else the
    # provider composites the studio image itself (mp4)
    output_format: str = "webm"
    resolution: str = "1080p"
    # How HeyGen fits the avatar's picture to the frame when it composites the studio itself
    # (create-video "fit": cover | contain). HeyGen has no avatar scale or position parameter:
    # the framing comes from the look's picture.
    fit: str = Field(default="contain", pattern="^(cover|contain)$")
    # HeyGen's rendering engine (create-video "engine.type"); None = the API default (avatar_iv).
    # avatar_iii takes no motion_prompt and no expressiveness (the API rejects them).
    engine: str | None = Field(default=None, pattern="^(avatar_iii|avatar_iv)$")
    request_timeout_s: float = Field(default=120.0, gt=0)
    poll_interval_s: float = Field(default=10.0, gt=0)
    max_poll_minutes: float = Field(default=20.0, gt=0)

    def configured(self) -> dict[str, bool]:
        from app.core.env import env_value

        return {"key_present": bool(env_value(self.secret_env)),
                "avatar_id_present": bool(env_value(self.avatar_id_env))}


class StudioConfig(BaseModel):
    """Channel studios: the registry (assets, safe zones, framing presets
    per channel) lives in config/studio_registry.json; the images stay in
    data/studio/<lang>/."""

    registry_path: str = "config/studio_registry.json"
    thumbs_dir: str = "data/studio_thumbs"
    thumb_width: int = Field(default=640, ge=64)
    # a framing preset that enlarges its background more than this is
    # flagged (the studio images are 1672x941; the film is 1920x1080)
    max_background_upscale: float = Field(default=1.6, ge=1.0)
    # which framing a host segment gets by where it sits in the film
    framing_by_position: dict[str, str] = Field(default_factory=lambda: {
        "opening": "HOST_MEDIUM", "mid": "HOST_CLOSE", "final": "HOST_WIDE"})


class HostRole(BaseModel):
    """One kind of host appearance: where it may stand and how many seconds it may take."""

    # opening | mid | final: where in the film the role stands.
    position: str
    base_seconds: float = Field(gt=0.0)
    min_seconds: float = Field(gt=0.0)
    max_seconds: float = Field(gt=0.0)
    # The appearance must ask the viewer something.
    requires_question: bool = False

    @model_validator(mode="after")
    def _validate(self):
        if self.position not in ("opening", "mid", "final"):
            raise ValueError("host role position must be opening, mid or final")
        if not (self.min_seconds <= self.base_seconds <= self.max_seconds):
            raise ValueError("host role seconds need min_seconds <= base_seconds <= max_seconds")
        return self


class HostLanguageRules(BaseModel):
    """What the deterministic checks hold the host's words of one language to."""

    # At least one must match: the host speaks to the viewer directly, informally.
    address_patterns: list[str]
    # None may match: the formal form of address.
    formal_patterns: list[str] = Field(default_factory=list)
    # None may match the start of an opening: greeting filler.
    greeting_patterns: list[str] = Field(default_factory=list)
    # None may match the LAST sentence of an opening: a handover line ("now let's go to the
    # story"); the opening ends with the fixed identity line instead.
    handover_patterns: list[str] = Field(default_factory=list)
    # Sentence-ending marks that make a sentence a question.
    question_marks: list[str] = Field(default_factory=lambda: ["?"])
    # How a friend speaks in this language, in concrete forms: given to the writer and to the critic alike, so that what the writer
    # produces and what the critic calls "native" and "informal" are the same register.
    register_note: str = ""
    # Stock constructions the persona avoids (case-insensitive regexes).
    stock_phrases: list[str] = Field(default_factory=list)


class HostSpokenRules(BaseModel):
    min_sentences: int = Field(ge=2)
    short_sentence_words: int = Field(ge=1)
    min_short_sentences: int = Field(ge=0)
    min_length_variation: float = Field(ge=0.0, le=2.0)


class HandMotionConfig(BaseModel):
    """The measurement of how much the host's hands move in a finished avatar video: frames every
    `every_seconds`, the difference between neighbouring frames inside the hand region (fractions
    of the frame), a window counts as moving above `threshold` (mean grey-level difference)."""

    every_seconds: float = Field(default=2.0, gt=0)
    region: list[float] = [0.33, 0.60, 0.50, 0.72]    # x0, x1, y0, y1
    threshold: float = Field(default=6.0, gt=0)
    sample_width_px: int = Field(default=480, ge=64)


class HostConfig(BaseModel):
    """The recurring on-screen host (persona_master_prompt.md): when the
    host appears, how long, and the deterministic guard-rails on what the
    host may say (memories only from the archive, nothing the viewer has not
    heard yet, no stock phrases, nothing repeated from recent episodes)."""

    enabled: bool = True
    # The avatar is required only for the FINAL version (owner decision 2026-10-22, supersedes
    # 2026-10-21's "no film is built or rendered without it"): building a script and rendering a
    # draft never need it; publishing one does (app.lifecycle.videos.publish_blockers,
    # app.autopilot.runner._publish_inputs). Turning this off removes the publish-time gate too.
    required_for_film: bool = True
    # Owner decision 2026-11-25: when no outfit is chosen for a language the app picks one at random from that
    # language's library; the Arabic clothes are worn only by the host of the languages listed here.
    arabic_outfits: list[str] = Field(default_factory=list)
    arabic_outfit_languages: list[str] = Field(default_factory=list)
    # The persona and its rules (repository-relative markdown file).
    persona_file: str = "persona_master_prompt.md"
    # How the host's time relates to the requested film length: "added" (the story keeps the
    # whole requested length, the host comes on top) or "inside_requested" (the host's reserved
    # seconds are taken off the story's length).
    time_accounting: str = "added"
    # Appearances of one film, the opening and the outro included.
    min_appearances: int = Field(default=2, ge=0)
    max_appearances: int = Field(default=5, ge=1, le=8)
    # Acts of narration between two appearances, and the story seconds between them.
    min_acts_between: int = Field(default=2, ge=0)
    min_gap_seconds: float = Field(default=240.0, ge=0.0)
    # A film whose narration is shorter than this is a short film: the share limit is a
    # warning for it (an opening alone can exceed it) and the story seconds between two
    # appearances only have to reach short_film_min_gap_seconds.
    short_film_seconds: float = Field(default=600.0, ge=0.0)
    short_film_min_gap_seconds: float = Field(default=90.0, ge=0.0)
    # A short film still gets an opening, one bridge and an outro.
    short_film_min_appearances: int = Field(default=3, ge=0)
    hand_motion: HandMotionConfig = Field(default_factory=HandMotionConfig)
    # The kinds of appearance and their seconds [base, min, max] before the film's own weights.
    roles: dict[str, HostRole]
    # The roles a mid appearance may have; empty = every mid role. With one mid appearance the owner fixes its kind and so its length.
    mid_roles: list[str] = []
    # Seconds of an appearance grow with the weight of the act before it (its share of the
    # story against an even share) and with its place in the film (later = longer).
    act_weight_gain: float = Field(default=0.5, ge=0.0, le=2.0)
    position_gain: float = Field(default=0.3, ge=-1.0, le=1.0)
    # No appearance is longer than this (real voice seconds) ...
    max_appearance_seconds: float = Field(default=120.0, gt=0.0)
    # ... nor all of them together, nor more than this share of the story.
    max_total_seconds: float = Field(default=240.0, ge=0.0)
    max_total_share: float = Field(default=0.08, ge=0.0, le=0.5)
    # Level of the host's own audio against the narration track (Part 8a).
    audio_gain_db: float = Field(default=0.0, ge=-12.0, le=6.0)
    # The outro (role position "final") is off unless this switch is on.
    final_enabled: bool = True
    # Words the host speaks per minute, per language (the host is faster than the narrator).
    words_per_minute: dict[str, float]
    # A text may differ this much from its words for the planned seconds.
    word_tolerance: float = Field(default=0.12, ge=0.0, le=0.5)
    # The real voice may differ this much from the planned seconds before the text is
    # rewritten (and voiced again).
    duration_tolerance: float = Field(default=0.10, ge=0.0, le=0.5)
    # Rewrites (and new voices) allowed to bring a measured voice onto its planned seconds.
    max_retime_attempts: int = Field(default=3, ge=0, le=6)
    # The host's voice settings (a style of voice.styles): audibly a conversation, not the
    # narration's documentary delivery.
    voice_style: str = "host_conversational"
    # An act that answers at least this many questions is a payoff: no appearance stands
    # right before it (the answer belongs to the narration).
    payoff_min_resolved_loops: int = Field(default=2, ge=1)
    # Facts of the acts before an appearance that its writer and critic get, newest first.
    max_facts: int = Field(default=80, ge=1)
    # Context sizes sent to the writer.
    archive_cases: int = Field(default=30, ge=0)
    memory_items: int = Field(default=80, ge=0)
    recent_segments: int = Field(default=16, ge=0)
    max_repair_iterations: int = Field(default=2, ge=0, le=4)
    # Rewrites of one appearance's words after the code's or the critics' findings (the plan and
    # the stage direction keep max_repair_iterations).
    max_writer_repairs: int = Field(default=3, ge=0, le=5)
    # A segment sharing more than this share of its word trigrams with a
    # recent segment repeats it.
    max_trigram_overlap: float = Field(default=0.25, ge=0.0, le=1.0)
    # The first sentence of an opening is short enough to grab.
    opening_max_first_sentence_words: int = Field(default=16, ge=3)
    # Languages whose capitalised words are names (the second layer of the reveal check also
    # treats those as specific terms); the glossary and numbers apply to every language.
    spoiler_name_case_languages: list[str] = Field(default_factory=lambda: ["en"])
    # Languages whose host words go through the fact (meaning) check before the voice.
    meaning_check_languages: list[str] = Field(default_factory=list)
    # How a word is spelled for the voice of one language, where that language's voice reads it wrongly (the host's name: "Fereydun").
    # Only what the voice is given changes; the words the avatar and the screen show stay.
    voice_respellings: dict[str, dict[str, str]] = Field(default_factory=dict)
    # Languages whose host goes only as far as the voice while the film runs: the owner listens to the voices (voice review), and the avatar videos
    # (paid) are made after the narration's voice is approved.
    avatar_after_voice_approval_languages: list[str] = Field(default_factory=list)
    # The angle of an appearance (documentary/host_angle.py) is decided and checked before it is written: how often the editor is asked again with the problems,
    # and how many words a quote of the narration has at least (a moment, not a word).
    angle_repairs: int = Field(default=2, ge=0, le=5)
    angle_min_quote_words: int = Field(default=4, ge=1)
    # An appearance of at least this many seconds needs a turn in its angle (a second thought that complicates the first).
    angle_turn_from_seconds: float = Field(default=30.0, gt=0)
    # The host never repeats the narration: this many words in a row of the dialogue that stand word for word in the narration heard so far are refused.
    narration_copy_words: int = Field(default=5, ge=3)
    # "Spoken, not written": a text of at least min_sentences sentences needs sentences of
    # varied length (coefficient of variation) and some very short ones.
    spoken: HostSpokenRules
    # Per-language rules for the deterministic checks (every channel language needs one).
    language_rules: dict[str, HostLanguageRules]
    # The agent (config/agents.json) that writes the host's words in each language.
    writer_agents: dict[str, str]

    def wpm(self, language: str) -> float:
        return self.words_per_minute[language]

    def is_short_film(self, narration_seconds: float) -> bool:
        return narration_seconds < self.short_film_seconds

    def min_appearances_for(self, narration_seconds: float) -> int:
        return (max(self.min_appearances, self.short_film_min_appearances)
                if self.is_short_film(narration_seconds) else self.min_appearances)

    def min_gap_for(self, narration_seconds: float) -> float:
        """Story seconds required between two appearances of a film of this narration length."""
        return (min(self.short_film_min_gap_seconds, self.min_gap_seconds)
                if self.is_short_film(narration_seconds) else self.min_gap_seconds)

    def story_minutes(self, requested_minutes: float) -> float:
        """The story's own length for a requested film length: all of it when the host comes on
        top, the requested length less the host's reserved seconds when it counts inside."""
        if self.time_accounting == "added":
            return float(requested_minutes)
        reserved = min(self.max_total_seconds, self.max_total_share * requested_minutes * 60)
        return float(requested_minutes) - reserved / 60

    @model_validator(mode="after")
    def _validate(self):
        if self.time_accounting not in ("added", "inside_requested"):
            raise ValueError("host.time_accounting must be added or inside_requested")
        if self.min_appearances > self.max_appearances:
            raise ValueError("host.min_appearances is above host.max_appearances")
        needed = {"opening", "outro"}
        if needed - set(self.roles):
            raise ValueError("host.roles needs an opening and an outro")
        if self.roles["opening"].position != "opening" or self.roles["outro"].position != "final":
            raise ValueError("the opening role stands at the opening, the outro at the end")
        for role, spec in self.roles.items():
            if spec.max_seconds > self.max_appearance_seconds:
                raise ValueError(f"host role {role} may take more than host.max_appearance_seconds")
        if not set(self.words_per_minute) == set(self.language_rules) == set(self.writer_agents):
            raise ValueError("host.words_per_minute, host.language_rules and host.writer_agents "
                             "need the same languages")
        return self


class AudioDirectionConfig(BaseModel):
    """Guard-rails for the audio director's plan (deterministic)."""

    # Most library tracks sent to the director with one film (spread over
    # the kinds and moods so a cap never starves one mood).
    library_max_tracks: int = Field(default=40, ge=1, le=200)
    # How far (seconds) the end of a beat's span may be from the end of its last voice block before the span is taken from the blocks instead: a narration
    # that was re-timed after it was voiced, without its beats, would put the music into the speech.
    max_beat_span_drift_seconds: float = Field(default=1.0, gt=0.0)

    # Allowed length (seconds) of each transition type after a beat.
    transitions: dict[str, list[float]] = Field(default_factory=lambda: {
        "breath": [1.0, 1.8],
        "music_bridge": [8.0, 16.0],
        "emotional_moment": [9.0, 18.0],
        "sting": [2.0, 4.0],
        "silence": [2.0, 4.0],
        "chapter_break": [12.0, 22.0],
    })
    # Pause between paragraphs inside a beat (a speaker's breath).
    paragraph_breath_ms: dict[str, int] = Field(default_factory=lambda: {
        "short": 600, "normal": 850, "long": 1150,
    })
    # Music-only moments may take at most this share of the runtime …
    max_music_only_share: float = Field(default=0.12, ge=0.0, le=0.5)
    # … and need this much narration in between (chapter breaks and the
    # moment after a reveal / chapter end are exempt).
    min_seconds_between_music_moments: float = Field(default=75.0, ge=0.0)
    # Music bed level under narration, dB relative to the narration.
    bed_levels_db: dict[str, float] = Field(default_factory=lambda: {
        "very_low": -26.0, "low": -21.0,
    })
    # Music-only moments relative to narration level.
    moment_level_db: float = Field(default=-7.0, le=0.0)
    sting_level_db: float = Field(default=-5.0, le=0.0)
    room_tone_level_db: float = Field(default=-34.0, le=0.0)
    max_repair_iterations: int = Field(default=1, ge=0, le=3)
    # A music moment starts this long before the beat's last word (fading
    # in under it) and keeps playing under the next beat's first words.
    music_lead_seconds: float = Field(default=2.0, ge=0.0, le=8.0)
    music_tail_seconds: float = Field(default=3.0, ge=0.0, le=10.0)
    # The transition music of a chapter break (the one after the cold open, before the logo) fills the break itself and lasts at most this long, in every language: no lead, no tail.
    chapter_break_music_seconds: float = Field(default=6.0, gt=0.0, le=10.0)
    # Clean narration: no music bed under the narrator's words. Music
    # lives in the gaps (between sections, before a reveal, after a strong
    # statement, at chapter turns, under silent picture sequences).
    beds_under_narration: bool = False
    # With beds off, a cue starts this long after the last word and is
    # faded out this long before the next word (no overlap with speech).
    music_start_after_word_seconds: float = Field(default=0.25, ge=0.0, le=3.0)
    music_end_before_word_seconds: float = Field(default=0.4, ge=0.0, le=3.0)
    # The emotional function of a cue (never "suspense because it is
    # true crime").
    moods: list[str] = ["suspense", "investigation", "mystery", "melancholy", "danger",
                        "discovery", "tension", "relief", "resolution", "uncertainty"]

    @model_validator(mode="after")
    def _validate(self):
        for kind, rng in self.transitions.items():
            if len(rng) != 2 or not (0 <= rng[0] <= rng[1]):
                raise ValueError(f"audio_direction.transitions.{kind} must be [min, max]")
        return self


class MusicCue(BaseModel):
    id: str
    kind: str          # bed | bridge | sting | room_tone
    mood: str          # see audio_direction.moods (+ neutral for room tone)
    seconds: float = Field(gt=0, le=30)
    loop: bool = False
    prompt: str


class MusicLibraryConfig(BaseModel):
    provider: str = "elevenlabs_sound"
    dir: str = "data/music_library"
    prompt_influence: float = Field(default=0.45, ge=0.0, le=1.0)
    # Every cue is normalized to this loudness when created, so mix
    # levels in audio_direction are predictable.
    reference_lufs: float = Field(default=-16.0)
    cues: list[MusicCue] = []
    # Variety across films: a track used in one of the last N films is
    # not chosen again while an alternative exists or can be generated.
    reuse_after_videos: int = Field(default=10, ge=0)
    max_variants_per_mood: int = Field(default=6, ge=1, le=30)
    # Where a film's music comes from. create: every film gets fresh
    # tracks while a variant can still be generated; library: only
    # tracks already in the database; create_if_missing: the database
    # first, a new track only when none exists for the (kind, mood).
    # The owner's choice (Settings) overrides this default.
    source_mode: Literal["create", "library", "create_if_missing"] = "create"
    # A new track whose kind and mood match an existing one and whose
    # situation and tags overlap at least this much is logged as a
    # near-duplicate (it is still created: the director found no fit).
    duplicate_similarity: float = Field(default=0.6, ge=0.0, le=1.0)
    # "Enough tracks" per "kind/mood" for the owner's traffic light; off
    # while both are empty. The mode never switches by itself.
    enough_target_default: int | None = Field(default=None, ge=1)
    enough_targets: dict[str, int] = Field(default_factory=dict)
    # How many of the latest films the owner's library_miss summary covers.
    overview_films: int = Field(default=10, ge=1, le=200)
    # Where in a film each kind of track is used; stored with every track
    # so agents and the owner can see in which situation to use it.
    kind_situations: dict[str, str] = Field(default_factory=lambda: {
        "bridge": "between two scenes, in the gap after a beat, to carry the listener into the next scene",
        "sting": "a short accent right after a turn, reveal or chapter end",
        "bed": "quietly under the narration (only when beds under narration are allowed)",
        "room_tone": "a deliberate silence: faint room air, no music",
    })
    # Base description per mood; a variant adds one of variant_styles.
    mood_prompts: dict[str, str] = Field(default_factory=lambda: {
        "suspense": "slow suspenseful documentary underscore, held low notes, a quiet pulse",
        "investigation": "measured investigative documentary underscore, steady soft pulse, curious",
        "mystery": "dark ambient mystery underscore, sparse notes, patient and unresolved",
        "melancholy": "melancholic documentary underscore, slow and intimate, gentle sadness",
        "danger": "ominous documentary underscore, low rumble, uneasy dissonance, restrained",
        "discovery": "documentary underscore for a discovery, rising soft swell, clarity",
        "tension": "tense documentary underscore, low pulse like a distant heartbeat",
        "relief": "warm documentary underscore, release of tension, calm resolution",
        "resolution": "documentary closing underscore, settled harmony, quiet dignity",
        "uncertainty": "uncertain documentary underscore, unresolved suspended chords, airy",
        "neutral": "quiet room tone, faint air, no music",
    })
    variant_styles: list[str] = [
        "low cello and felt piano", "warm synth pad and distant piano",
        "string quartet harmonics", "muted electric guitar swells and soft drone",
        "solo piano with long reverb", "low brass and soft timpani rolls",
        "glass harmonica textures and sub bass", "bowed vibraphone and low strings",
    ]

    def find(self, kind: str, mood: str | None = None) -> MusicCue | None:
        options = [c for c in self.cues if c.kind == kind]
        exact = [c for c in options if mood and c.mood == mood]
        return (exact or options or [None])[0]


class DocumentaryConfig(BaseModel):
    """Film-level rules shared by every stage."""

    languages: list[str] = ["en", "de", "ar", "es", "it", "fr", "pt", "tr"]
    # The order in which the language films of one job take their turn at the music (the music choice reads what the films before it used): the
    # earlier languages keep their place, a new language goes after them. Every language of `languages` must be listed.
    language_order: list[str] = ["en", "ar", "de", "es", "it", "fr", "pt", "tr"]
    # Approval gates: a result its auditor rejects is made again with the
    # reasons (and judged again) at most this many times; then it is left
    # out (a language, a host scene, a picture) or the job stops.
    max_redos: int = Field(default=2, ge=0, le=5)
    # Every finished documentary runs 45–120 minutes. Pilots are short
    # renders (pilot_seconds) of a full-length story, never short stories.
    min_film_minutes: float = Field(default=45.0, gt=0)
    max_film_minutes: float = Field(default=120.0, gt=0)
    min_film_exempt_case_ids: list[int] = []     # cases whose film may be shorter than min_film_minutes (owner, 2026-11-29: 442-445 were written before the minimum)
    pilot_seconds: float = Field(default=180.0, gt=0)
    # After the web research, a from-zero film also reads the case's YouTube
    # transcripts (extra claims, deeper evidence) unless the case already has them.
    video_research: bool = True
    # Ceiling of paid narration characters per documentary job (all languages
    # together); 0 = no ceiling. A language that would exceed it is not voiced.
    max_tts_characters_per_job: int = Field(default=0, ge=0)
    # Measured speed of the rendered narration per language (words per
    # minute), used to estimate film length before anything is rendered.
    speech_wpm: dict[str, int] = {"en": 150, "de": 128, "fa": 116, "ar": 104, "es": 142}
    storage_dir: str = "data/cases"
    dry_run: bool = False

    def wpm(self, language: str) -> int:
        return self.speech_wpm.get(language) or 140


    @model_validator(mode="after")
    def _every_language_has_its_turn(self) -> "DocumentaryConfig":
        if set(self.language_order) != set(self.languages) or len(self.language_order) != len(set(self.language_order)):
            raise ValueError("documentary.language_order must list every language of documentary.languages exactly once")
        return self

class UsgsNaipConfig(BaseModel):
    """USGS/USDA NAIP aerial imagery (The National Map image service), public domain."""

    export_url: str
    page_url: str
    # Web Mercator extent of the service (x0, y0, x1, y1): outside it no image is asked for.
    extent: list[float] = Field(min_length=4, max_length=4)
    # Ground width in metres of each aerial image made around a place, and its size in pixels.
    view_meters: list[int] = Field(min_length=1)
    size_px: int = Field(ge=256, le=4000)
    license: str
    credit: str


class NasaConfig(BaseModel):
    """NASA Image and Video Library (images-api.nasa.gov): no key; public domain unless an item
    names a third party's copyright."""

    search_url: str
    asset_url: str
    page_url: str
    # File-name markers tried in this order to choose the image file of an item.
    size_markers: list[str] = Field(min_length=1)
    license: str
    credit: str


class EuropeanaConfig(BaseModel):
    """Europeana Search API (P12): a free key is required (none of this project's own); terms
    read 2026-10-21 (docs/open_sources_terms.md)."""

    search_url: str = "https://api.europeana.eu/record/v2/search.json"
    page_url: str = "https://www.europeana.eu/item{europeana_id}"
    api_key_env: str = "TRUECRIME_EUROPEANA_API_KEY"
    credit_suffix: str = "via Europeana"


class DplaConfig(BaseModel):
    """DPLA API (P12): a free key is required (none of this project's own); terms read
    2026-10-21 (docs/open_sources_terms.md). The response shape here is read from DPLA's own
    public documentation (github.com/dpla/platform), not a live-probed call — the live API
    itself is key-gated and none was available to probe it with."""

    search_url: str = "https://api.dp.la/v2/items"
    api_key_env: str = "TRUECRIME_DPLA_API_KEY"
    credit_suffix: str = "via DPLA"


class ArchivesConfig(BaseModel):
    """Structured dossier search shared by the archive providers (open_data_archives.py):
    alias fan-out, per-entity/per-case call caps, the open-rights-first threshold and the
    era-window padding applied to each API's date filter."""

    # one query per dossier alias, at most this many per entity per incoming search request
    max_aliases_per_entity: int = Field(default=4, ge=1)
    # HTTP calls a provider may make for one entity / for the whole run (both passes count)
    max_calls_per_entity: int = Field(default=10, ge=1)
    max_calls_per_case: int = Field(default=40, ge=1)
    # below this many open-rights candidates for an entity, an all-rights pass is allowed
    open_min_candidates: int = Field(default=3, ge=0)
    # the case/event year window is widened by this many years on each side
    era_padding_before_years: int = Field(default=50, ge=0)
    era_padding_after_years: int = Field(default=50, ge=0)


class OpenDataConfig(BaseModel):
    usgs_naip: UsgsNaipConfig
    nasa: NasaConfig
    europeana: EuropeanaConfig = Field(default_factory=EuropeanaConfig)
    dpla: DplaConfig = Field(default_factory=DplaConfig)
    archives: ArchivesConfig = Field(default_factory=ArchivesConfig)


class EntityDossierConfig(BaseModel):
    """P1: list-size limits for one entity dossier (entity_dossiers table)."""

    max_aliases: int = Field(default=12, ge=1)
    max_not_this: int = Field(default=8, ge=0)
    max_likely_sources: int = Field(default=6, ge=0)
    max_expected_captions: int = Field(default=6, ge=0)
    max_negative_terms: int = Field(default=8, ge=0)
    max_fact_ids: int = Field(default=40, ge=0)
    max_description_chars: int = Field(default=600, ge=50)


class VisualSearchConfig(BaseModel):
    def open_data_settings(self) -> OpenDataConfig:
        """The open-data providers' settings (visual_search.open_data in visuals.json)."""
        if self.open_data is None:
            raise RuntimeError("visual_search.open_data is missing in config/parameters/visuals.json")
        return self.open_data

    providers: list[str] = ["source_pages", "wikimedia"]
    # P3: which providers run for a modern case (incident year >= era_boundary_year) vs a
    # historical one. Empty for an era means "use `providers` unchanged" (old behaviour kept).
    era_boundary_year: int = Field(default=1980, ge=1800)
    providers_by_era: dict[str, list[str]] = {}
    # P4: query phrasing by era (the planner picks the slice named by the entity's dossier era).
    # Empty for an era means "use `expansion_templates` unchanged".
    expansion_templates_by_era: dict[str, dict[str, list[str]]] = {}
    # Part 4b: pages of the original owners named by a video's visual leads,
    # the Brave image search for the case's own people/places/documents, and
    # Brave video search results kept as LINKS for the owner (never downloaded).
    max_lead_sources: int = Field(default=6, ge=0)
    max_lead_pages_per_lead: int = Field(default=2, ge=1)
    max_video_link_queries: int = Field(default=3, ge=0)
    # People and places (by number of facts naming them) searched for at the
    # case level, before any blueprint exists.
    case_level_entities: int = Field(default=8, ge=0)
    video_links_per_query: int = Field(default=5, ge=1, le=20)
    user_agent: str = ("TrueCrimeStudio/1.0 (local documentary research tool; "
                       "https://github.com/Ferid1088/truecrime_story_app)")
    # Seconds between requests to public APIs (Wikimedia robot policy).
    min_request_interval_s: float = Field(default=1.0, ge=0.0)
    wikimedia_api: str = "https://commons.wikimedia.org/w/api.php"
    max_queries: int = Field(default=30, ge=1)
    max_candidates_per_query: int = Field(default=5, ge=1)
    # Extra searches per entity ("{name} historical photograph" ...), by
    # entity type, so a long film finds more than the planner's own queries.
    expansion_templates: dict[str, list[str]] = {}
    max_expansions_per_entity: int = Field(default=3, ge=0)
    # Only the entities with the most need get expanded searches.
    max_expansion_entities: int = Field(default=8, ge=0)
    # Wikimedia Commons category harvesting: the files of the category
    # named like an entity (and its direct subcategories).
    wikimedia_categories: bool = False
    category_max_files: int = Field(default=60, ge=1)
    max_category_entities: int = Field(default=12, ge=0)
    # The Wikipedia articles (these language editions) whose pictures are taken for an entity.
    wikipedia_languages: list[str] = []
    wikipedia_api: str = "https://{language}.wikipedia.org/w/api.php"
    max_source_pages: int = Field(default=25, ge=0)
    open_data: OpenDataConfig | None = None
    max_assets: int = Field(default=120, ge=1)
    # P5: at most this many DOWNLOADS per entity in one research run (candidates are already
    # ranked before the download loop, so this keeps one entity from using the whole budget).
    max_downloads_per_entity: int = Field(default=5, ge=1)
    # P6: a provider whose useful share (verified + needs_review of what was actually checked)
    # stays below this after at least this many checked pictures is skipped in later runs; its
    # query slots go to the other active providers instead.
    adaptive_stop_min_sample: int = Field(default=20, ge=1)
    adaptive_stop_min_share: float = Field(default=0.1, ge=0.0, le=1.0)
    # P11: model-guided query refinement for low-yield entities, budgeted per case.
    refinement_min_sample: int = Field(default=10, ge=1)
    refinement_min_share: float = Field(default=0.15, ge=0.0, le=1.0)
    refinement_max_calls_per_case: int = Field(default=5, ge=0)
    refinement_max_eur_per_case: float = Field(default=2.0, ge=0.0)
    refinement_sample_results: int = Field(default=15, ge=1)
    min_width: int = Field(default=600, ge=64)
    max_download_mb: float = Field(default=15.0, gt=0)
    request_timeout_s: float = Field(default=25.0, gt=0)
    # Stock libraries: found there means watermarked/licensed — never used.
    blocked_domains: list[str] = [
        "gettyimages.", "shutterstock.", "alamy.", "istockphoto.",
        "dreamstime.", "depositphotos.", "123rf.", "stock.adobe.",
    ]


class VideoAuditConfig(BaseModel):
    """The video auditor watches a piece frame by frame (in order): what
    it shows, cuts inside it, text/logos or faces that appear later,
    gore — and, before render, whether it fits the words."""

    frames_per_second: float = Field(default=1.0, gt=0.0, le=4.0)
    max_frames: int = Field(default=20, ge=3, le=40)
    frame_width: int = Field(default=384, ge=160, le=1280)




class SemanticReviewConfig(BaseModel):
    """The semantic audio review (semantic_review.py): a model listens to a voiced block (and to the voice of an avatar video) and judges it
    against the source text. The languages it applies to, how often a failed block is corrected, and what the reviewer may suggest."""

    languages: list[str] = []
    max_corrections: int = Field(default=2, ge=0, le=5)
    # How often an avatar video whose own audio fails the review is made again (the host voice itself has already passed).
    avatar_max_regenerations: int = Field(default=2, ge=0, le=5)
    source_chars: int = Field(default=3000, gt=0)
    neighbour_chars: int = Field(default=400, ge=0)
    # The only audio tags the reviewer may suggest as a delivery correction.
    delivery_tags: list[str] = []
    # A review below this confidence counts as a fail even when the verdict says pass.
    min_confidence: float = Field(default=0.5, ge=0.0, le=1.0)
    # A review call that fails (the provider's hiccup) is made again this many times, with this pause, before the block counts as not reviewed.
    # True: a block that still fails after the corrections does not stop the narration being assembled; it is flagged, listed for the owner, and
    # nothing goes on until the owner has heard it and approved (the voice review). False: the film stops.
    failed_blocks_wait_for_owner: bool = False
    call_retries: int = Field(default=3, ge=0, le=10)
    retry_pause_s: float = Field(default=5.0, ge=0.0)
    # Where the records and the audio of a reviewed language are kept next to the film's voice (a new version folder: earlier voices stay).
    folder_suffix: str = "_reviewed"






class NamesConfig(BaseModel):
    """Languages whose script is not Latin: the narration writes a name in that script, so its forms are read from the text once
    (documentary.name_forms) and the planner's name rules match those forms instead of the entity's slug."""

    native_script_languages: list[str] = Field(default_factory=list)
    min_form_chars: int = Field(default=3, ge=2, le=10)


class DarkWord(BaseModel):
    """A graphic or dark word of a description: `pattern` is a regular expression (case-insensitive, matched from the start of a word), `use` the softer words the writers are told to take instead."""

    pattern: str
    use: list[str] = []


class DescriptionConfig(BaseModel):
    """The YouTube description of a film (config/parameters/description.json): the narrative of `target_words` words (hard bounds `min_words` to `max_words`) is written by the chapter writer
    in its own call from what the story's first `safe_beat_share` of beats tells; code adds the chapters, the disclosure, hashtags and the channel, within `max_chars`
    (YouTube's limit): the channel line goes first when it is too long. The writer is given only the opening beats that merely set the scene (`safe_purposes`) and never the film's central question; `hint_stems` are words that cast doubt on an account or hint at staging (a description and a chapter title avoid them), `common_noun_capitals` the languages whose nouns are capitalised (no name check there). A description holds no references (no sources, no links, no picture credits). Owner order 2026-12-10: it is short (`target_characters`, the narrative before the chapters and hashtags) and soft (`dark_words` per language are refused by code)."""

    enabled: bool = True
    target_characters: list[int]
    dark_words: dict[str, list[DarkWord]]
    min_words: int = Field(ge=10)
    max_words: int = Field(ge=20)
    target_words: list[int]
    safe_beat_share: float = Field(gt=0, le=1)
    max_chars: int = Field(ge=500, le=5000)
    repeat_word_limit: int = Field(ge=2)
    safe_purposes: list[str]
    common_noun_capitals: list[str]
    hint_stems: dict[str, list[str]]
    disclosure: dict[str, dict[str, str]]
    genre_hashtags: dict[str, str]
    note: str = ""

    @model_validator(mode="after")
    def _check(self) -> "DescriptionConfig":
        if self.min_words > self.max_words or len(self.target_words) != 2 or len(self.target_characters) != 2:
            raise ValueError("description: min_words <= max_words and target_words and target_characters are [low, high]")
        for language in self.disclosure:
            if set(self.disclosure[language]) != {"narration", "presenter"} or not self.genre_hashtags.get(language, "").startswith("#"):
                raise ValueError(f"description: incomplete texts for {language}")
        return self


class ChapterYoutubeConfig(BaseModel):
    """The YouTube chapters of a film (the description's list of times): the chapter writer already writing the cards picks `min_chapters` to `max_chapters` of the
    film's beats as chapters (about one per `beats_per_chapter` beats) and titles them natively, in the same call; code finds each beat's time in the finished
    film, drops a chapter shorter than `min_chapter_seconds` and gives a title that names an outcome (`outcome_stems`: a culprit, a confession, a verdict, a
    twist) or fails a check a neutral one of the language (`fallback_titles`: the first, a middle one with its number, the last). The extra prompt and output
    are estimated at `chars_per_token` characters a token."""

    enabled: bool = True
    min_chapters: int = Field(ge=2, le=10)
    max_chapters: int = Field(ge=3, le=20)
    beats_per_chapter: int = Field(ge=3, le=30)
    min_chapter_seconds: float = Field(ge=10.0)
    summary_chars: int = Field(ge=40, le=300)
    chars_per_token: float = Field(gt=0)
    fallback_titles: dict[str, dict[str, str]]
    outcome_stems: dict[str, list[str]]

    @model_validator(mode="after")
    def _check(self) -> "ChapterYoutubeConfig":
        if self.min_chapters > self.max_chapters:
            raise ValueError("chapters.youtube: min_chapters must not exceed max_chapters")
        for language, titles in self.fallback_titles.items():
            if set(titles) != {"first", "middle", "last"} or "{n}" not in titles["middle"]:
                raise ValueError(f"chapters.youtube.fallback_titles.{language}: first, middle (with {{n}}) and last")
        return self


class ChaptersConfig(BaseModel):
    """Chapter cards and the running case timeline (on-screen cards made
    from the story's acts and the case's dated facts). Chapters are the
    master story's acts: the gap after the last beat of an act is a
    chapter_break (the audio plan makes sure of it) and the next
    chapter's card sits at the end of that gap. After a cold open (the
    film opens on a hook beat) the film's title card follows. Timeline
    cards move to the date the story reaches and show only the dates the
    viewer already knows. Texts are written by chapter_writer and approved
    by chapter_auditor (rejected: rewritten with the reasons, at most
    documentary.max_redos times, then left out — the card shows only the
    chapter number / the date). Dates come from the facts, never from a
    model."""

    enabled: bool = True
    # the film's title card after a cold open
    title_card: bool = True
    # a card "Chapter N" with the chapter's title in the break before each chapter (owner decision 2026-10-31: off)
    chapter_cards: bool = False
    card_seconds: float = Field(default=4.5, ge=2.0, le=10.0)
    min_card_seconds: float = Field(default=3.0, ge=1.5, le=8.0)
    # the first picture of the new chapter appears this long before the
    # first word
    lead_out_seconds: float = Field(default=0.4, ge=0.0, le=2.0)
    max_title_chars: int = Field(default=48, ge=12, le=120)
    max_label_chars: int = Field(default=48, ge=12, le=120)
    # events on one timeline card (the current one and its neighbours)
    # events labelled by the writer (the ones the story tells, in order)
    max_labelled_events: int = Field(default=24, ge=1, le=80)
    # the marker slides to the new date in this time
    # The channel intro (app/documentary/intros.py): rendered once per
    # channel into intro_dir/<lang>/ and the same in every film — after
    # the cold open (in its chapter break), else before the first word.
    intro_enabled: bool = True
    intro_dir: str = "data/intros"
    # the film's sound under the intro (the intro has its own)
    intro_duck_db: float = Field(default=-18.0, le=0.0)
    # after a cold open (owner decision 2026-11-27): the film's title is on the screen while the intro's music plays (its own length), then the channel's logo
    # stays this long, silent; the break between the hook and the story is this long in all (the intro's 6 or 6.5 s + the logo + the lead-out)
    logo_hold_seconds: float = Field(default=2.0, ge=0.5, le=6.0)
    opening_break_seconds: float = Field(default=9.5, ge=4.0, le=20.0)
    youtube: ChapterYoutubeConfig


class AutopilotScheduleConfig(BaseModel):
    """Where the dry-run publish queue puts the first slot and how far apart the next ones are."""

    first_slot_hour_utc: int = Field(ge=0, le=23)
    slot_spacing_hours: int = Field(ge=1)
    film_before_shorts_hours: int = Field(ge=0)


class AutopilotConfig(BaseModel):
    """The Start button: which languages and platforms a run covers and who is recorded as the
    approver of automatic text approvals."""

    languages: list[str] = Field(min_length=1)
    platforms: list[str] = Field(min_length=1)
    automatic_approver: str = Field(min_length=1)
    english_film_hold_message: str = Field(min_length=1)       # what the owner sees while the one-time hold after the English film is on
    tick_seconds: float = Field(gt=0)
    # A paid phase call (research, texts, titles) is tried at most this often per run; after
    # that the owner decides, the autopilot does not keep paying for the same failure.
    max_attempts_per_phase: int = Field(ge=1)
    # A film in one of these languages counts as finished only after the owner approved its render. A language's own review never holds
    # another one back. English is not one of them (owner decision 2026-11-25: the rendered English film needs no owner review).
    owner_approval_languages: list[str] = []
    render_profile: Literal["preview", "publish"]
    schedule: AutopilotScheduleConfig


class DetectiveReadingConfig(BaseModel):
    """When a detective-dispatched graphic asks too much of the viewer while unrelated narration
    competes (Section F, "no dense board against different dense speech"): a card with at least
    `dense_card_words` visible words is dense; narration faster than `dense_speech_words_per_second`
    in its window is dense; narration that shares fewer than `related_overlap_min` of the card's
    content words is unrelated to it."""

    dense_card_words: int = 18
    dense_speech_words_per_second: float = 2.6
    related_overlap_min: float = 0.15


class DetectivePacingConfig(BaseModel):
    """Breathing room across a run of scenes (checklist row C3): more than
    `max_consecutive_dense_actions` text-dense actions in a row, with no human-image, location or
    hold scene between them, asks the viewer to read without a pause. A tool in `breathing_tools`
    (a real picture, a place) or a scene with no action at all (a quiet hold) is such a pause; every
    other tool asks the viewer to read."""

    max_consecutive_dense_actions: int = 3
    breathing_tools: list[str] = ["photo", "map", "floor_plan"]


class DetectiveAudioOnlyConfig(BaseModel):
    """The audio-only audit (Section F, F3): a claim a visual shows must be recoverable from the
    narration alone. At least `min_supported_fraction` of the claim's content words must appear in
    the narration spans that support it, or the claim is flagged as something only the screen says."""

    min_supported_fraction: float = 0.5


class DetectiveCardKindConfig(BaseModel):
    """What the card maker is told about one kind of card: what it is for, the shape of its data (the renderer's own
    limits) and an example."""

    purpose: str
    schema_text: str
    example: dict


class DetectiveToolkitConfig(BaseModel):
    """The Detective Toolkit makes the film's cards from its text and hands the Main Visual Planner the cards with their
    metadata (`app.documentary.detective.toolkit.stage_toolkit`, run before the planner's needs stage). `enabled` False
    makes the toolkit only build the reveal graph: the planner then fills every beat with pictures."""

    enabled: bool = True
    # the Visual Design Director reviews every dispatched card's rendered frame in production (a paid call each)
    design_review: bool = False
    # a Director call (the film reviewer's repairs) that takes longer than this (seconds) is given up
    call_timeout_s: float = Field(default=600.0, gt=0.0, le=900.0)
    # how many times a call whose output violates an invariant is sent back once more with the exact issues
    max_repair_iterations: int = Field(default=1, ge=0, le=3)
    require_buildable: bool = True
    # the share of the film's length the toolkit's cards, the board and the map must fill: it tries `attempts` times to
    # reach the minimum and never makes more cards once the maximum is reached
    min_alternative_share: float = Field(default=0.30, ge=0.0, le=1.0)
    max_alternative_share: float = Field(default=0.40, ge=0.0, le=1.0)
    attempts: int = Field(default=2, ge=1, le=5)
    # the builders of one blueprint's graph take turns (the film jobs of all languages share it); a waiting job looks again after this many seconds
    build_lock_poll_seconds: float = Field(default=2.0, gt=0.0, le=30.0)
    # every film has these kinds (the map and the board are placed by their own systems)
    required_kinds: list[str] = Field(default_factory=lambda: ["map", "detective_board", "timeline"])
    # the card pipeline: parts of the text per analyser call, card makers running at the same time, how many times the
    # inspector sends a card back to be fixed, how many fact cards a film may have at most, and how much of its words a card
    # may share with an earlier card before it counts as a repeat
    analyser_units_per_call: int = Field(default=160, ge=20)
    concurrency: int = Field(default=6, ge=1, le=20)
    inspector_rounds: int = Field(default=2, ge=0, le=5)
    max_fact_cards: int = Field(default=10, ge=0)
    repeat_overlap: float = Field(default=0.6, gt=0.0, le=1.0)
    timeline_cards: int = Field(default=3, ge=0, le=10)
    timeline_events: int = Field(default=4, ge=2, le=12)
    card_kinds: dict[str, DetectiveCardKindConfig] = Field(default_factory=dict)
    reading: DetectiveReadingConfig = Field(default_factory=DetectiveReadingConfig)
    pacing: DetectivePacingConfig = Field(default_factory=DetectivePacingConfig)
    audio_only: DetectiveAudioOnlyConfig = Field(default_factory=DetectiveAudioOnlyConfig)


class DetectiveBoardConfig(BaseModel):
    """The detective board: a growing road of short-title cards, one per
    key narrated fact, pasted onto the board as the film reaches it and
    never forgotten afterwards. Rendered by our own code from facts the
    script already contains — no paid provider call besides one writer
    call for the native-language titles."""

    enabled: bool = True
    title_max_words: int = Field(default=5, ge=2, le=10)
    # How many times the writer is asked again for the titles that are too long or not in the language's own script.
    title_repair_rounds: int = Field(default=1, ge=0, le=3)
    # The board is planned to the end of the case: at least one card lies in this last share of the
    # film's beats (never in its very last beat, which has no room left to show it).
    final_stretch_share: float = Field(default=0.25, gt=0.0, le=1.0)
    min_cards: int = Field(default=4, ge=1, le=20)
    max_cards: int = Field(default=14, ge=1, le=40)
    # beats between two selected card-beats (a turning point is not
    # followed by another one right away)
    min_beats_between_cards: int = Field(default=2, ge=0, le=20)
    # the reading hold after a new card is pasted: base seconds plus this
    # many seconds per word of the title, bounded to [min,max]
    hold_base_seconds: float = Field(default=12.0, ge=0.0, le=30.0)
    hold_per_word_seconds: float = Field(default=1.8, ge=0.0, le=6.0)
    hold_min_seconds: float = Field(default=15.0, ge=0.5, le=45.0)
    hold_max_seconds: float = Field(default=24.0, ge=0.5, le=60.0)
    # the board never carries more than this share of the film's picture
    # time (same spirit as fill_ways/coverage caps)
    max_share: float = Field(default=0.15, ge=0.0, le=1.0)
    min_card_seconds: float = Field(default=12.0, ge=0.5, le=30.0)
    # the board never appears before the channel logo sequence (its music included) has ended, and not sooner than this after it
    min_gap_after_logo_seconds: float = Field(default=2.0, ge=0.0, le=30.0)
    # cards per row on the cork board; the note's size as a fraction of W/H
    cards_per_row: int = Field(default=4, ge=2, le=12)
    card_width_fraction: float = Field(default=0.215, ge=0.05, le=0.4)
    card_height_fraction: float = Field(default=0.2, ge=0.05, le=0.4)
    # a note's drift off its grid cell (fraction of the cell) and tilt (degrees)
    jitter_fraction: float = Field(default=0.12, ge=0.0, le=0.3)
    max_tilt_degrees: float = Field(default=5.0, ge=0.0, le=15.0)
    # a note flies in, then its strings are pulled tight to the notes it
    # is really related to; several new notes follow each other
    paste_seconds: float = Field(default=1.0, ge=0.1, le=3.0)
    thread_seconds: float = Field(default=1.0, ge=0.1, le=3.0)
    stagger_seconds: float = Field(default=3.6, ge=0.0, le=10.0)
    thread_sag_fraction: float = Field(default=0.06, ge=0.0, le=0.3)
    thread_color: str = "#a3201c"
    pin_colors: list[str] = Field(default_factory=lambda: [
        "#2b5fd0", "#c9302c", "#d03fa0", "#2f9e5b"])
    kind_colors: dict[str, str] = Field(default_factory=lambda: {
        "person": "#c98a3a", "place": "#3a7fc9", "time": "#7a7a7a",
        "object": "#8a6ad6", "event": "#c92c28", "contradiction": "#d6414a",
        "open_question": "#b8aa4a",
    })
    # paper colour of a note by kind (index card, sticky note, clipping)
    paper_colors: dict[str, str] = Field(default_factory=lambda: {
        "person": "#efe6d2", "place": "#efe6d2", "time": "#f4efe4",
        "object": "#efe6d2", "event": "#f4efe4", "contradiction": "#f2c9c4",
        "open_question": "#f6e58a",
    })


class VisualVerificationConfig(BaseModel):
    # Candidates vision-checked per visual need (more checked = more
    # usable pictures = less repetition).
    per_requirement: int = Field(default=5, ge=1, le=20)
    verified_min_confidence: float = Field(default=0.7, ge=0.0, le=1.0)
    reject_below_confidence: float = Field(default=0.35, ge=0.0, le=1.0)
    # A lower bar for these kinds of subject only (never a person: identity keeps the general bar).
    verified_min_confidence_by_subject: dict[str, float] = {}
    # A context verdict (a real picture of the same kind, not the thing itself) needs at least this for
    # these subjects, where a lookalike of another kind is easy to mistake for the right kind.
    context_min_confidence_by_subject: dict[str, float] = {}
    thumbnail_px: int = Field(default=768, ge=128)
    # A picture of the right real place or thing in the wrong period (a modern photo of the
    # house) is kept, for these kinds of subject; the auditor still judges it per sentence.
    modern_view_subjects: list[str] = []
    # A picture that is not what it was found for but shows another known thing of the case
    # (for these kinds of subject) is kept for that thing instead of being rejected.
    other_entity_subjects: list[str] = []
    # Every unchecked photo found at this relevance tier or closer (1 exact case ... 5 generic) is
    # vision-checked, not only the best-ranked ones of each need.
    check_all_up_to_tier: int = Field(default=3, ge=1, le=5)
    # P7: tiered checking. The cheap tier (role visual_verifier_cheap) looks first; its verdict
    # is trusted only when decisive (verified or rejected, never needs_review/unverified), never
    # for a person (identity always goes to the strong tier) and only at this extra-safety
    # confidence margin (stricter than verified_min_confidence/reject_below_confidence, since a
    # cheaper model is less reliable) — otherwise the strong verifier (visual_verifier) decides,
    # as before.
    cheap_tier_enabled: bool = True
    cheap_tier_decisive_confidence: float = Field(default=0.85, ge=0.0, le=1.0)


class StorageBudgetConfig(BaseModel):
    """Disk use of a case's pictures and clips."""

    # Searching stops taking new files once a case holds this much (MB).
    max_case_mb: float = Field(default=3000.0, gt=0)
    # Files of a rejected picture are removed this many days after it was found; the metadata and
    # the reason stay.
    rejected_retention_days: int = Field(default=14, ge=0)


class PlannerLimits(BaseModel):
    """Queries and aliases the visual planner may keep per entity."""

    max_exact_queries: int = Field(ge=1)
    max_context_queries: int = Field(ge=0)
    max_aliases: int = Field(ge=0)


class AudioLimits(BaseModel):
    max_miss_tags: int = Field(ge=0)


class LanguagePipelineLimits(BaseModel):
    # An inspector whose answer does not validate is asked once more; a second failure fails the stage.
    inspector_attempts: int = Field(ge=1)


class ResearchJobLimits(BaseModel):
    # How often a film job looks at its research job, and how long it waits for it at most.
    poll_seconds: float = Field(gt=0)
    max_hours: float = Field(gt=0)


class DiscoveryLimits(BaseModel):
    # Earlier discovery runs the cost estimate is averaged over.
    cost_estimate_sample_size: int = Field(ge=1)
    # Tries of the candidate extraction (a model that is unavailable, cut off or answers empty is asked again) before the run fails with the reason.
    extraction_attempts: int = Field(default=3, ge=1, le=6)


class SearchLimits(BaseModel):
    max_query_words: int = Field(ge=1)


class GenerationRetryLimits(BaseModel):
    # A text-model call the gateway refuses for a moment (model unavailable 404, server error, rate limit, timeout) is asked again on the same model
    # after each pause (seconds, the last one repeats) before it is moved to a fallback or fails.
    transient_retries: int = Field(default=3, ge=0, le=10)
    transient_backoff_seconds: list[float] = Field(default_factory=lambda: [5.0, 15.0, 30.0])


class LimitsConfig(BaseModel):
    """Volume and retry limits that bound how much a run searches, checks, asks and pays for
    (config/parameters/limits.json). The EUR limits are policies.budget and visuals.supply."""

    planner: PlannerLimits
    audio: AudioLimits
    language_pipeline: LanguagePipelineLimits
    research_job: ResearchJobLimits
    discovery: DiscoveryLimits
    search: SearchLimits
    generation: GenerationRetryLimits = Field(default_factory=GenerationRetryLimits)


class MusicProviderConfig(BaseModel):
    """The generated-music provider as a swappable abstraction: callers read this, never a
    hardcoded provider name, so the provider can change without touching code. ``licence_cleared``
    is the single gate a caller must check before generating or using any track; it starts
    false and is only set true by an explicit owner decision recorded in
    docs/shorts_host_led_checklist.md."""

    name: str = "elevenlabs_music"
    api_base: str = "https://api.elevenlabs.io"
    endpoint: str = "/v1/music"
    model_id: str = "music_v2"
    tier_required: str = "unconfirmed"
    licence_cleared: bool = False
    # Owner switch: when false, no new track may ever be generated — selection and library
    # building may only reuse already-stored host_led_music_tracks rows, and must fail or skip
    # cleanly (never silently fall back to a paid call) when none fits.
    allow_generation: bool = True


class HostLedMusicLibraryConfig(BaseModel):
    """The real, once-generated host-led-reel music library per channel: one short mood family
    description per language (never an artist/band/song/film name), a handful of named moods,
    and the banned-phrase guard a prompt must pass before any paid call is made. Distinct from
    the long-form documentary's ``AIConfig.music_library`` (a different feature, different
    schema) despite the similar name."""

    channel_mood_family: dict[str, str] = {}
    moods: list[str] = []
    track_length_seconds: float = Field(default=20.0, gt=0)
    min_tracks_per_language: int = Field(default=3, ge=1)
    max_tracks_per_language: int = Field(default=4, ge=1)
    banned_prompt_phrases: list[str] = []
    plan_name: str | None = None
    no_repeat_window_reels: int = Field(default=5, ge=1)
    pinned_mood: str | None = None


class ClosingLibraryConfig(BaseModel):
    """The stored closing clips (the fixed call-to-action and identity line spoken by the host):
    how many variants a language should have, how many recent uses are avoided, and the default
    of the two owner switches (the Settings page stores the live value)."""

    target_variants: int = Field(default=6, ge=1)
    # The same variant never twice within this many recent uses of a language (at least the
    # last one, whatever the library holds).
    recent_history: int = Field(default=3, ge=1)
    # A seed makes the random choice repeatable (tests); None picks freely.
    seed: int | None = None
    default_use_stored: bool = True
    default_create_new: bool = True


class HostLedShortsConfig(BaseModel):
    """Host-led Shorts/Reels cut from the finished film: Fereidoun opens every reel, a fixed
    outro and end card close it, cover labels and outro sentences are owner-approved and never
    rewritten by an agent."""

    avatar_max_seconds: float = Field(default=14.0, gt=0)
    hook_seconds_min: float = Field(default=4.0, gt=0)
    hook_seconds_max: float = Field(default=8.0, gt=0)
    hook_max_words: int = Field(default=20, ge=1)
    outro_seconds_min: float = Field(default=5.0, gt=0)
    outro_seconds_max: float = Field(default=7.0, gt=0)
    # Owner feedback 2026-10-20: "the logo must be shown 2 seconds longer" — raised from the
    # spec's original ~2s default.
    end_card_seconds: float = Field(default=4.0, gt=0)
    # Owner feedback 2026-10-20: the hook's opening avatar shot needs a subtle camera move
    # ("not too fast but not too slowly"). A slow push-in from 1.0x to this end scale over the
    # hook's own duration — ~1.3%/second for a ~6s hook, imperceptible frame to frame but
    # visibly progressed by the end, the standard low end of a Ken Burns push-in.
    hook_camera_zoom_end: float = Field(default=1.08, ge=1.0, le=1.3)
    hard_duration_max_seconds: float = Field(default=60.0, gt=0)
    template_version: int = Field(default=1, ge=1)
    asset_store_dir: str = "data/shared_assets"
    reading_hold_min_seconds: float = Field(default=3.0, ge=0)
    reading_hold_max_seconds: float = Field(default=4.0, ge=0)
    cover_label: dict[str, str] = {}
    outro_sentence: dict[str, str] = {}
    channel_name: dict[str, str] = {}
    channel_logo: dict[str, str] = {}
    music_provider: MusicProviderConfig = Field(default_factory=MusicProviderConfig)
    music_library: HostLedMusicLibraryConfig = Field(default_factory=HostLedMusicLibraryConfig)
    music_attribution_text: dict[str, str] = {}
    # The line in front of a reel's caption that points to the full film, per language: `{channel}` is the channel's name.
    publish_cta: dict[str, str] = {}
    music_duck_db_under_speech: float = Field(default=-14.0, le=0)
    music_level_db_visual_only: float = Field(default=-8.0, le=0)
    music_duck_attack_seconds: float = Field(default=0.35, ge=0)
    music_duck_release_seconds: float = Field(default=0.6, ge=0)
    target_lufs: float = Field(default=-14.0, le=0)
    banned_hook_phrases: list[str] = []
    pose_outfit_variants_min_per_language: int = Field(default=3, ge=1)
    # The fixed identity line, spoken by the host in the viewer's informal address. The same
    # words close every short and end the host's opening of every long film; owner-approved,
    # never rewritten by an agent.
    identity_line: dict[str, str] = {}
    # Shorts closing: the outro sentence then the identity line, or the reverse.
    closing_order: Literal["cta_then_identity", "identity_then_cta"] = "cta_then_identity"
    # How fast each channel's voice speaks the closing sentences (words a minute, measured on those sentences): the
    # estimate of a closing clip's length, before any paid call, is made from it.
    closing_words_per_minute: dict[str, int] = {}
    closing_library: ClosingLibraryConfig = Field(default_factory=ClosingLibraryConfig)


class FillWaysConfig(BaseModel):
    """The ways, besides another real picture, a gap in the picture track is filled with: they use only
    what the film and the case already hold (its own pictures, words and facts)."""

    # Tried in this order for every gap that no unused real picture fills.
    order: list[Literal["reframe", "split", "text"]] = ["reframe", "split", "text"]
    # A real picture shown again as a close-up: seconds since it was last on screen, and how
    # often one picture may come back.
    reuse_gap_seconds: float = Field(default=45.0, ge=0)
    max_reuse_per_picture: int = Field(default=2, ge=0)
    max_per_film: dict[str, int] = {"reframe": 8, "split": 3, "text": 6}
    # The regions of a picture (x0, y0, x1, y1 as fractions) a later appearance may be cropped to,
    # in the order they are used; a picture never shows the same region twice.
    crop_regions: list[list[float]] = Field(min_length=1, default_factory=lambda: [
        [0.05, 0.05, 0.55, 0.55], [0.45, 0.05, 0.95, 0.55], [0.05, 0.45, 0.55, 0.95],
        [0.45, 0.45, 0.95, 0.95], [0.25, 0.25, 0.75, 0.75]])
    # A spoken sentence becomes a text scene when it holds a quotation mark or a number and has
    # a length within these limits.
    text_min_chars: int = Field(default=20, ge=1)
    text_max_chars: int = Field(default=160, ge=20)
    quote_marks: str = "\"«»“”„"


class CoverageConfig(BaseModel):
    """What the film's picture track must satisfy (checked before and after the render)."""

    max_card_stretch_seconds: float = Field(default=6.0, gt=0)
    max_card_share: float = Field(default=0.12, ge=0, le=1.0)
    max_black_seconds: float = Field(default=0.0, ge=0)
    # One still (a photo, a map) is never shown longer than this; a longer stretch gets other pictures.
    max_still_seconds: float = Field(default=20.0, gt=0)
    max_repair_rounds: int = Field(default=3, ge=1, le=10)
    # A black screen in the finished file is black for at least this long (shorter dips are the fades
    # of a card or of the film's start and end).
    black_screen_min_seconds: float = Field(default=1.0, gt=0)
    # Per gap: unused real pictures the auditor may look at, and the length of the pictures a gap is
    # cut into (the picture track's editing rhythm).
    pool_tries: int = Field(default=2, ge=0, le=6)
    fill_piece_seconds: float = Field(default=9.5, gt=0)
    fill_concurrency: int = Field(default=3, ge=1, le=8)


class RightsConfig(BaseModel):
    """FOUND does not mean USABLE. Which rights statuses each render
    profile may show; 'preview' renders are internal review copies."""

    allowed_for_render: dict[str, list[str]] = Field(default_factory=lambda: {
        "preview": ["owned", "licensed", "public_domain", "creative_commons",
                    "editorial_review_required"],
        "publish": ["owned", "licensed", "public_domain", "creative_commons"],
    })
    attribution_required: list[str] = ["creative_commons"]
    # Providers whose pictures are public domain but ask for a credit: the film shows it.
    credit_providers: list[str] = []
    # Of those, the providers whose credit is drawn on the picture itself. Anything else (a YouTube channel's clip) is
    # credited in the film's credit list only: another publisher's name and title never appear over our picture.
    on_screen_credit_providers: list[str] = []
    # False: rights are no filter. True-crime pictures and footage are taken as public material
    # (owner decision); only relevance to the case, the point in the story and the spoken words
    # decides (the verifier and the auditor). Credits for attribution_required licences stay.
    # True: the allowed_for_render lists and the editorial approval apply as before.
    enforce: bool = True


class MotionConfig(BaseModel):
    """Subtle camera moves on stills — never a visible slideshow effect."""

    push_scale: float = Field(default=1.07, ge=1.0, le=1.3)
    pan_fraction: float = Field(default=0.05, ge=0.0, le=0.3)
    emotional_slowdown: float = Field(default=0.6, gt=0.0, le=1.0)
    parallax_enabled: bool = True
    parallax_shift_fraction: float = Field(default=0.012, ge=0.0, le=0.05)
    min_hold_seconds: float = Field(default=5.0, gt=0.0)
    max_still_seconds: float = Field(default=16.0, gt=0.0)
    # One picture (with its reframes) is never on screen longer than this:
    # a longer hold becomes a sequence of earned pictures.
    max_hold_seconds: float = Field(default=20.0, gt=0.0)
    # No picture is ever on screen longer than this: what is left of a longer hold is a bare moment (the drawing covers it).
    max_picture_seconds: float = Field(default=27.0, gt=0.0)
    # A person the text names gets a photo of that person on screen: at the first mention always, at later mentions up to
    # `person_replacements` times for each person, in pieces of at least `person_min_seconds`.
    person_replacements: int = Field(default=10, ge=0)
    person_min_seconds: float = Field(default=4.0, gt=0.0)
    # A map is orientation, not a backdrop: after this many seconds the
    # story's pictures take over (zoom levels only when nothing else may
    # be shown).
    max_map_seconds: float = Field(default=12.0, gt=0.0)
    crossfade_seconds: list[float] = [0.7, 1.4]
    # The same motion is not used more than this many shots in a row.
    max_same_motion_run: int = Field(default=2, ge=1)


class MapsConfig(BaseModel):
    attribution: str = "© OpenStreetMap contributors"
    geocoder_url: str = "https://nominatim.openstreetmap.org/search"
    # A place with the same name as one of the case, but this far from it, is asked for again with the
    # geocoder preferring the area (viewbox: this many degrees around the case's place).
    near_retry_km: float = Field(default=30.0, gt=0)
    near_viewbox_degrees: float = Field(default=1.5, gt=0)
    near_limit: int = Field(default=20, ge=5, le=40)


class ZoomImagery(BaseModel):
    """One open imagery source of the zoom-in map. Every entry names its licence and the
    attribution shown on screen; an entry that is not allowed, or comes from a forbidden
    provider or host, never loads."""

    id: str
    provider: str
    kind: Literal["xyz", "wms"]
    url: str
    params: dict[str, str] = {}
    coverage: Literal["global"] | list[list[float]]
    zoom_min: int = Field(ge=0, le=22)
    zoom_max: int = Field(ge=0, le=22)
    resolution_m: float = Field(gt=0)
    # composites are black (or nearly: open water) outside their swath: pixels this dark or darker become
    # transparent and the layer below shows (0 = off)
    nodata_below: int = Field(default=0, ge=0, le=255)
    # drawn over the water of the vector map (the globe's oceans); other imagery lies under the water, so that
    # the swath edges and dark fills of composites never show in the sea
    over_water: bool = False
    licence: str
    licence_url: str
    attribution: str
    allowed: bool

    @model_validator(mode="after")
    def _validate(self):
        for field in ("licence", "licence_url", "attribution", "provider", "url"):
            if not getattr(self, field).strip():
                raise ValueError(f"imagery {self.id}: {field} is empty")
        if not self.allowed:
            raise ValueError(f"imagery {self.id}: allowed must be true (an entry that is not allowed is removed)")
        if self.zoom_max < self.zoom_min:
            raise ValueError(f"imagery {self.id}: zoom_max below zoom_min")
        if self.coverage != "global" and any(len(b) != 4 for b in self.coverage):
            raise ValueError(f"imagery {self.id}: coverage boxes are [west, south, east, north]")
        return self


class ZoomVariant(BaseModel):
    seconds: float = Field(gt=0)              # the camera move; the shot then holds on the place for hold_seconds
    hold_seconds: float = Field(default=0.0, ge=0.0)
    pitch_end: float = Field(default=0.0, ge=0.0, le=85.0)
    line_share: float = Field(default=0.7, gt=0.0, le=1.0)
    extrude: bool = False


class ZoomLabels(BaseModel):
    """Which names a map label shows per film language (first one the place has), and the right-to-left languages."""

    chains: dict[str, list[str]]
    rtl_languages: list[str]


class MvpSearchConfig(BaseModel):
    """Bounded search rounds per unmet visual requirement."""

    initial_rounds: int = Field(ge=1, le=3)
    extra_rounds_max: int = Field(ge=0, le=5)
    min_new_candidates_to_continue: int = Field(ge=0)
    # the case search downloads at most this many new pictures and videos for each unmet requirement
    max_new_assets_per_requirement: int = Field(default=5, ge=1)


class MvpShotsConfig(BaseModel):
    min_seconds: float = Field(gt=0.0)
    max_still_seconds: float = Field(gt=0.0)
    target_shots_per_minute: float = Field(gt=0.0)
    # The director is asked about a scene of this many slots at a time (it sees the names in context and the pictures already used).
    director_slots_per_call: int = Field(ge=1)


class MvpCoverageConfig(BaseModel):
    min_temporal_coverage: float = Field(gt=0.0, le=1.0)
    max_uncovered_gap_seconds: float = Field(ge=0.0)
    max_black_frame_seconds: float = Field(ge=0.0)
    evidence_requirements_need_evidence_roles: bool


class MvpVerificationConfig(BaseModel):
    escalate_conflicts_to_second_verifier: bool
    transient_failure_retries: int = Field(ge=0)
    min_confidence_exact_person: float = Field(gt=0.0, le=1.0)
    min_confidence_other: float = Field(gt=0.0, le=1.0)
    min_quality: float = Field(ge=0.0, le=1.0)
    max_candidates_per_requirement: int = Field(ge=1)
    max_requirements_per_asset: int = Field(ge=1)
    rights_profile: str
    approving_statuses: list[str] = Field(min_length=1)
    never_approving_statuses: list[str] = Field(min_length=1)

    @model_validator(mode="after")
    def _disjoint(self):
        if set(self.approving_statuses) & set(self.never_approving_statuses):
            raise ValueError("main_visual_planner.verification: a status cannot both approve and never approve")
        return self


class MvpTopupConfig(BaseModel):
    """Coverage top-up: stored pictures no requirement named are judged for the place and context needs of
    the beats the shot list left bare, before the film is directed again."""

    max_assets: int = Field(ge=0)
    passes: int = Field(ge=0, le=3)
    min_relevance: float = Field(ge=0.0)


class MvpMomentsConfig(BaseModel):
    """Moment cutting: for a moment of the film that no picture, video or graphic covers, the part of a long
    video of the case that shows what is said is found, cut by meaning, checked and offered to the planner."""

    enabled: bool
    min_clip_seconds: float = Field(gt=0.0)
    max_clip_seconds: float = Field(gt=0.0)
    # a clip is cut this much longer than the moment, so a shot never runs past its clip
    margin_seconds: float = Field(ge=0.0)
    max_moments: int = Field(ge=1)
    regions_per_moment: int = Field(ge=1)
    picks_per_call: int = Field(ge=1)
    frames_per_region: int = Field(ge=3)
    frame_width: int = Field(ge=128)
    # a video counts as the case's own when at least this many of its pieces are approved
    trusted_min_approved: int = Field(ge=1)
    accept_fit: list[str] = Field(min_length=1)
    review_fit: list[str]
    # share of a moment's words a stored moment clip must share with a bare stretch to be placed on it
    min_overlap: float = Field(gt=0.0, le=1.0)

    @model_validator(mode="after")
    def _validate(self):
        if self.max_clip_seconds <= self.min_clip_seconds:
            raise ValueError("main_visual_planner.moments: max_clip_seconds must exceed min_clip_seconds")
        if set(self.accept_fit) & set(self.review_fit):
            raise ValueError("main_visual_planner.moments: a fit level cannot be both accepted and sent to review")
        return self


class MvpTopicalConfig(BaseModel):
    """Topical fill: a moment still bare after every picture, clip and graphic may show an approved picture or video
    that is related to what is said by at least `min_score` (0-1, judged against the owner's examples)."""

    enabled: bool
    min_score: float = Field(gt=0.0, le=1.0)
    max_per_moment: int = Field(ge=1)
    moments_per_call: int = Field(ge=1)


class MvpNeighbourCoverConfig(BaseModel):
    """The owner-approved last resort for moments that are still bare. The neighbouring pictures are held longer: the
    shorter of the two takes more of the moment, so that both end up as equal as it allows. A picture is held at most
    `max_hold_seconds`; the rest is covered by a photo of its own (also when a neighbour is not a still picture). No piece
    of a photo is shorter than `min_piece_seconds`."""

    min_piece_seconds: float = Field(gt=0.0)
    max_hold_seconds: float = Field(gt=0.0)


class MvpClipEdgesConfig(BaseModel):
    """The start and the end of a clip or video: an intro or an end card (a QR code, a logo screen, credits, a
    presenter with a burned-in caption) is not footage. Frames of the first and last `edge_seconds` are looked at and
    the clip's window is narrowed to the footage."""

    enabled: bool = True
    edge_seconds: float = Field(default=15.0, gt=1.0)
    frames_per_edge: int = Field(default=6, ge=2, le=12)
    # a clip with less footage than this left is not used
    min_keep_seconds: float = Field(default=3.0, gt=0.0)


class MvpOverlaysConfig(BaseModel):
    """Other channels' and agencies' marks in the pictures and footage the film uses (a logo, a watermark, a caption
    strip, a channel name, a bar with a logo in it). Each approved picture and clip is scanned; the film shows the
    largest part of it that holds none of them (at least `min_keep_area` of the picture), and a picture or clip
    that cannot be cut free of them is not used."""

    enabled: bool
    edges: MvpClipEdgesConfig = Field(default_factory=MvpClipEdgesConfig)
    # after a cut the cut frames are inspected again; a mark that is still there is cut away and the result checked
    # once more, at most this many times, and a picture that is still not clean is not used
    verify_cut_passes: int = Field(default=2, ge=0, le=5)
    # sampled frames of a clip and their width; a photo is scanned at `photo_width`
    frames_per_video: int = Field(ge=1)
    video_frame_width: int = Field(ge=256)
    photo_width: int = Field(ge=256)
    # the least share of the picture's own area (its bars left out) that the cut must keep
    min_keep_area: float = Field(gt=0.0, le=1.0)
    # the cut's width/height stays between these; a 16:9 cut is taken when it keeps at least `frame_preference` of
    # the area the largest clean cut keeps (a cut of another shape is shown on a blurred fill of itself)
    min_aspect: float = Field(gt=0.0, le=1.0)
    max_aspect: float = Field(ge=16 / 9)
    frame_preference: float = Field(ge=0.5, le=1.0)
    # the cut must hold the centre of the picture: a mark that can only be avoided off-centre (a divider through the
    # middle of a split picture, a caption over the subject) leaves the picture unusable
    must_hold_centre: bool
    # every mark is widened by this share of the picture's width and height before the cut avoids it
    margin: float = Field(ge=0.0, lt=0.2)
    kinds: list[str] = Field(min_length=1)
    max_marks: int = Field(ge=1)
    pictures_per_call: int = Field(ge=1)
    version: int = Field(ge=1)


class MvpTimingConfig(BaseModel):
    """Story timing of the pictures and clips: each approved picture or clip is labelled with what it shows (its
    phase of the story) and the first beat in which the story has told of that; the film shows it from that beat
    on and never before (a criminal complaint is not shown while the officers still search the garage)."""

    enabled: bool
    version: int = Field(ge=1)
    assets_per_call: int = Field(ge=1)
    summary_chars: int = Field(ge=40)
    # phases that always belong to a later part of the story: never labelled "any beat"
    phases: list[str] = Field(min_length=3)
    always_ok: list[str] = Field(min_length=1)


class MvpDuplicatesConfig(BaseModel):
    """The duplicate filter after research: photos whose perceptual hashes differ in at most this many bits are
    candidates for the same picture, and are the same picture when their small grayscale versions correlate at least
    `min_similarity` (a crop or another size of one picture does, two different pictures of one scene do not)."""

    max_hash_distance: int = Field(ge=0, le=16)
    min_similarity: float = Field(gt=0.0, le=1.0)
    thumb_side: int = Field(ge=8)


class MvpOwnerNoteConfig(BaseModel):
    """The owner's note beside a picture or clip in the review (who or what it shows, how it belongs to the story)."""

    max_chars: int = Field(ge=40)


class DrawingWindowConfig(BaseModel):
    reference_width: int = Field(gt=0)
    reference_height: int = Field(gt=0)
    width: int = Field(gt=0)
    height: int = Field(gt=0)


class DrawingPencilConfig(BaseModel):
    """The tiny black-and-white pencil, in pixels on a 1280-wide frame (scaled with the film's size)."""

    length: float = Field(gt=0.0)
    thickness: float = Field(gt=0.0)
    angle_degrees: float


class DrawingColourConfig(BaseModel):
    """The colour style of the drawing: the strokes take the photo's colour (a little darker and richer, as coloured pencil is) and a soft
    colour wash fades in over the last `1 - wash_start` of the drawing time, strongest over the middle of the paper."""

    pencil_saturation: float = Field(gt=0.0)
    pencil_saturation_add: float = Field(ge=0.0)
    pencil_value: float = Field(gt=0.0, le=1.0)
    ink_mix: float = Field(ge=0.0, le=1.0)               # how much of the colour a stroke carries against a darker version of itself
    ink_floor: float = Field(ge=0.0, le=255.0)
    wash_blur: float = Field(gt=0.0)
    wash_saturation: float = Field(gt=0.0)
    wash_value: float = Field(gt=0.0, le=1.0)
    wash_lift: float = Field(ge=0.0, le=255.0)
    wash_mask_blur: float = Field(gt=0.0)
    wash_strength: float = Field(gt=0.0, le=1.0)
    wash_start: float = Field(ge=0.0, lt=1.0)


class DrawingDualConfig(BaseModel):
    """Two portraits of the same person drawn side by side at the same time (an addition: one portrait is the fallback).

    A pair is made of two photos of one person that may be drawn at all (their rights allow the render and need no credit on screen,
    which the drawing does not carry). Two photos whose `difference` (0 identical, 1 nothing in common, from a small grey look at each
    photo's drawing window, `look_width` by `look_height`) is below `min_difference` are the same picture and never a pair. Each
    portrait is paced by its own detail (how far the pencil travels in its drawing): the more detailed portrait of a pair takes the unit's whole time
    and the other finishes earlier by its own detail, by at most `pace_spread` of it (it is never held back to match)."""

    enabled: bool
    min_difference: float = Field(ge=0.0, le=1.0)
    pace_spread: float = Field(ge=0.0, lt=1.0)
    # How the detail of a photo is measured (`pairing.detail_of`): the share of edge pixels (Canny with these two thresholds after a blur of `detail_blur`).
    detail_blur: float = Field(gt=0.0)
    detail_edge_low: int = Field(ge=0)
    detail_edge_high: int = Field(gt=0)
    look_width: int = Field(gt=1)
    look_height: int = Field(gt=1)
    # The background behind the two papers is one soft blur of both (blurred at 1/`background_scale` of the size, sigma `background_blur` in pixels).
    background_scale: int = Field(ge=1)
    background_blur: float = Field(gt=0.0)
    background_lift: int = Field(ge=0)       # passes of a 3 by 3 "lightest pixel" filter on that small copy: the pencil strokes vanish, the paper's tone stays


class DrawingConfig(BaseModel):
    """The pencil drawing of a portrait (config/parameters/drawing.json): one portrait is drawn in `base_seconds` of drawing time
    at normal speed; the planner runs it between `min_speed` and `max_speed`, shows it in a corner window over the pictures
    (`window_opacity`) and over the whole screen in a gap of `gap_full_seconds` or more, where nothing else may be shown."""

    base_seconds: float = Field(gt=0.0)
    min_speed: float = Field(gt=0.0)
    max_speed: float = Field(gt=0.0)
    gap_full_seconds: float = Field(gt=0.0)
    # A person's portrait may be shown this many seconds before their name is first spoken (never before the film starts): the one spoiler rule of the
    # drawing that is relaxed; a photo that gives the story away in other ways (injury, a later part of the story) stays refused.
    portrait_lead_seconds: float = Field(ge=0.0)
    # A picture between two gaps is held at least this long (the time is taken from the two gaps), so the window does not shrink and grow
    # again around a flash of a picture; the gaps are then judged by the general rules again.
    picture_between_gaps_seconds: float = Field(gt=0.0)
    # A film run that needs portraits that are not made yet orders them and waits for them: it looks every `poll_seconds` and stops with a
    # message only when they are still not made after `creation_wait_seconds`.
    creation_wait_seconds: float = Field(gt=0.0)
    poll_seconds: float = Field(gt=0.0)
    window_opacity: float = Field(gt=0.0, le=1.0)
    full_opacity: float = Field(gt=0.0, le=1.0)
    window: DrawingWindowConfig
    finish_hold_seconds: float = Field(ge=0.0)
    # The window grows over a gap and shrinks after it in `grow_seconds`; it fades in and out over a card in `fade_seconds`.
    grow_seconds: float = Field(gt=0.0)
    fade_seconds: float = Field(gt=0.0)
    pencil: DrawingPencilConfig
    # Every portrait is drawn in coloured pencil (the photo's colours), once per photo, for the films of every language.
    colour: DrawingColourConfig
    dual: DrawingDualConfig

    @model_validator(mode="after")
    def _speeds(self):
        if self.min_speed >= self.max_speed:
            raise ValueError("drawing: min_speed must be below max_speed")
        return self


class OutroLogoConfig(BaseModel):
    height_fraction: float = Field(gt=0.0, le=1.0)
    delay_seconds: float = Field(ge=0.0)
    fade_seconds: float = Field(gt=0.0)


class OutroMusicConfig(BaseModel):
    """The closing music: one track made for it (generated once through the music library, the same for every language and film, kept out of
    the director's choices for other scenes); when it cannot be made, a track of the library of `fallback_kind` and `fallback_mood`."""

    track_code: str
    prompt: str
    seconds: float = Field(gt=0.0)
    fallback_kind: str
    fallback_mood: str


class ShortClipSegmentConfig(BaseModel):
    """One part of a short clip: its length in seconds (the words of a language that fill it follow the language's speaking rate) and whether the avatar speaks it."""

    seconds: float = Field(gt=0.0)
    avatar: bool


class ClipCaptionConfig(BaseModel):
    """The words burned into a clip: one word at a time, shown while the voice says it and gone `hold_seconds` after it (earlier when the next word starts), no punctuation; `size` of the height, centred at `center_y`, in `ink` with an outline."""

    hold_seconds: float = Field(ge=0.0, le=0.5)
    size: float = Field(gt=0.0, lt=0.2)
    center_y: float = Field(gt=0.0, lt=1.0)
    max_width: float = Field(gt=0.0, le=1.0)
    ink: str
    stroke: str
    stroke_fraction: float = Field(ge=0.0, lt=0.5)


class ClipMusicConfig(BaseModel):
    """The quiet bed under a clip: it starts when the hook ends, `volume` of full, `duck` lower while the voice speaks, faded in and out; generated once for `generated_seconds`."""

    volume: float = Field(gt=0.0, le=3.0)
    duck: float = Field(ge=0.0, lt=1.0)
    fade_in: float = Field(ge=0.0)
    fade_out: float = Field(ge=0.0)
    generated_seconds: int = Field(ge=5, le=22)
    library_target: int = Field(ge=1)           # new beds are made until the library holds this many; after that one of them is taken at random
    variations: dict[str, list[str]]            # what makes each new bed sound different: one entry of each list is added to the prompt
    prompt: str

    @model_validator(mode="after")
    def _enough_variations(self) -> "ClipMusicConfig":
        total = 1
        for options in self.variations.values():
            total *= len(options)
        if not self.variations or total < self.library_target:
            raise ValueError(f"the variations make {total} different beds, fewer than the library target {self.library_target}")
        return self


class ClipDeliveryConfig(BaseModel):
    """What the platforms ask of the file itself (Meta's Reels publishing guide: a fixed frame rate, a closed GOP of 2 to 5 seconds, AAC-LC stereo at 48 kHz and at least 128 kbps) and the
    loudness of the sound: the video is encoded at constant quality up to `maxrate`; the sound is brought to `lufs` with a true peak target of `true_peak` dB (the AAC encode adds a little), and a finished
    file may peak at `peak_ceiling` dB at most, so the platforms' own re-encode cannot clip it."""

    gop_seconds: float = Field(ge=2.0, le=5.0)
    maxrate: str
    bufsize: str
    audio_bitrate: str
    lufs: float = Field(le=-10.0, ge=-23.0)
    true_peak: float = Field(le=-1.0, ge=-9.0)
    peak_ceiling: float = Field(le=0.0, ge=-3.0)
    lra: float = Field(gt=0.0)
    cover_lead_seconds: float = Field(ge=0.0, le=3.0)       # the cover as the first picture of a delivery copy that is made with one (Facebook takes its first frame as the thumbnail); 0 = none


class ClipVideoConfig(BaseModel):
    """How a short clip is assembled (1080x1920): the avatar for the hook and the reaction, the film's pictures for the middle (each `picture_seconds` long, slowly zoomed),
    captions from the first word and the music bed. `avatar_framing` lists the looks to prefer (the film's own, closest first)."""

    width: int = Field(gt=0)
    height: int = Field(gt=0)
    fps: int = Field(gt=0)
    gap_seconds: float = Field(ge=0.0)
    tail_seconds: float = Field(ge=0.0)
    picture_seconds: list[float]
    picture_zoom: float = Field(ge=0.0, lt=0.5)
    avatar_framing: list[str]
    avatar_crop_width_fraction: float = Field(gt=0.0, le=1.0)
    caption: ClipCaptionConfig
    music: ClipMusicConfig
    pictures_max: int = Field(ge=1)
    picture_min_px: list[int]
    picture_forbidden_kinds: list[str]
    crf: int = Field(ge=0, le=51)
    preset: str
    delivery: ClipDeliveryConfig


class ShortClipsConfig(BaseModel):
    """The short clips of a film (config/parameters/short_clips.json): up to `max_clips` (at least `min_clips`), each with another one of the `angles`, a script of
    `target_seconds` in four parts (`segments`: the hook, the context, the detail the pictures show, the avatar's reaction with the invitation). A script
    the checks refuse is written again `repairs` times. `knowledge` is what a clip may tell: "before_payoff" = only what the acts before the story's answer have told."""

    target_seconds: float = Field(gt=0.0)
    segments: dict[str, ShortClipSegmentConfig]
    video: ClipVideoConfig

    @model_validator(mode="after")
    def _parts(self):
        if set(self.segments) != {"hook", "context", "detail", "reaction"}:
            raise ValueError("short_clips: the segments are hook, context, detail and reaction")
        if abs(sum(s.seconds for s in self.segments.values()) - self.target_seconds) > 0.01:
            raise ValueError("short_clips: the segments must add up to target_seconds")
        return self


class OpeningVoiceConfig(BaseModel):
    """How the opening block is voiced: the language's own settings (`style`, as the narration uses them) with the local speed made `post_speed_factor` times faster
    (never above `post_speed_max`; `post_speed_extra` adds to it for a language) and, when the stability is `stability_threshold` or more, `stability_drop` lower."""

    style: str
    post_speed_factor: float = Field(gt=0.0)
    post_speed_max: float = Field(gt=0.0)
    post_speed_extra: dict[str, float] = Field(default_factory=dict)
    # the local speed of the opening's own voice for a language, instead of the shared rule above (the short clips follow the shared rule, not this)
    opening_post_speed: dict[str, float] = Field(default_factory=dict)
    stability_threshold: float = Field(ge=0.0, le=1.0)
    stability_drop: float = Field(ge=0.0, le=1.0)


class OpeningMusicConfig(BaseModel):
    """The music of the opening block starts directly after the first statement (the hook). `volume` is its level under the voice, `duck` how much it gives way
    while the voice speaks, `tracks` how many different music tracks (one after the other) the opening has, `speed` how fast they are played, `fade_out_seconds` the end of each entry. Every case gets one stressful, mysterious thriller track (`prompt`, with a different sound
    variation each time, `generated_seconds` long) that all its languages hear; a new track is made for each case until the library holds `library_target` of them,
    after that one of them is taken at random. The whole text sent to the music provider is at most `prompt_max_chars` characters."""

    volume: float = Field(gt=0.0, le=1.0)
    duck: float = Field(ge=0.0, le=1.0)
    fade_out_seconds: float = Field(ge=0.0)
    generated_seconds: float = Field(gt=0.0)
    speed: float = Field(ge=0.5, le=2.0)            # the playing speed of the music (0.5 = half speed, same pitch)
    tracks: int = Field(ge=1)                       # how many different music tracks one opening has: each plays for an equal part of the time the voice speaks
    mood_fallback: str
    prompt_max_chars: int = Field(default=450, ge=50)
    library_target: int = Field(ge=1)
    prompt: str
    variations: dict[str, list[str]]

    @model_validator(mode="after")
    def _enough_and_short(self) -> "OpeningMusicConfig":
        total = 1
        for options in self.variations.values():
            total *= len(options)
        if not self.variations or total < self.library_target:
            raise ValueError(f"the variations make {total} different tracks, fewer than the library target {self.library_target}")
        longest = len(self.prompt) + len(" This track: ") + sum(max(len(o) for o in options) for options in self.variations.values()) + 2 * len(self.variations)
        if longest > self.prompt_max_chars:
            raise ValueError(f"the longest music prompt has {longest} characters; the provider takes {self.prompt_max_chars}")
        return self


class OpeningPicturesConfig(BaseModel):
    """The pictures of the block: `count` mystery pictures the image model paints from the director's scene descriptions (`scene_min_words` to `scene_max_words` words each,
    in the `style`), made once for the film and shown in every language, each held at least `min_hold_seconds`."""

    count: int = Field(ge=1, le=4)
    min_hold_seconds: float = Field(gt=0.0)
    style: str
    scene_min_words: int = Field(ge=1)
    scene_max_words: int = Field(ge=1)
    ledger_stage: str


class OpeningBlockConfig(BaseModel):
    """The film's first seconds (config/parameters/opening_block.json): a hook (the first statement, at most `hook_max_words`; the director weighs
    `hook_candidates` of them), `hook_pause_seconds` of pause with the music beginning, the context text, then `gap_seconds` of darkness and silence before the
    host's opening. `order` says which comes first in a film: the opening block ("hook") or the channel's logo video ("logo"); owner order 2026-12-10: ["hook", "logo"]. The text may use only what the first `knowledge_acts` acts have told; a text the checks refuse is written again `repairs` times."""

    enabled: bool
    hook_max_words: int = Field(ge=3)
    hook_candidates: int = Field(ge=1, le=8)
    context_min_words: int = Field(ge=1)
    context_max_words: int = Field(ge=1)
    knowledge_acts: int = Field(ge=0)
    repairs: int = Field(ge=0, le=5)
    hook_pause_seconds: float = Field(ge=0.0)
    order: list[Literal["hook", "logo"]]
    gap_seconds: float = Field(ge=0.0)
    voice: OpeningVoiceConfig
    music: OpeningMusicConfig
    pictures: OpeningPicturesConfig

    @model_validator(mode="after")
    def _words(self):
        if self.context_min_words > self.context_max_words:
        if sorted(self.order) != ["hook", "logo"]:
            raise ValueError("opening_block: order must name the hook and the logo once each")
            raise ValueError("opening_block: context_min_words must not exceed context_max_words")
        return self


class CoverFormatConfig(BaseModel):
    """One cover image: its size in pixels (and the size of the video it belongs to; the two are not interchangeable), the file's format, quality and size limit."""

    width: int = Field(gt=0)
    height: int = Field(gt=0)
    video_width: int = Field(gt=0)
    video_height: int = Field(gt=0)
    master_format: Literal["jpeg"]
    quality: int = Field(ge=40, le=100)
    max_bytes: int = Field(gt=0)
    note: str = ""


class CoverThemeConfig(BaseModel):
    """The look of one language's channel, kept from film to film: the `signature` (how the scene is framed), the colours, what it never shows, and the owner's one-shot `prompt`."""

    look: str
    signature: Literal["spotlight_circle", "copper_path", "octagon_frame", "file_tab", "magnifier", "doorway_arch", "clipped_photo_compass", "offset_planes", "woven_break"]
    background: str
    ink: str
    accent: str
    rim: str
    forbidden: list[str]
    prompt: str


class RequiredNamesConfig(BaseModel):
    """Which names of the case record every tag set must carry as a tag of their own (`sources`: case.people, case.aliases), and which entries are no name (`skip_markers`: a role, not a person)."""

    sources: list[Literal["case.people", "case.aliases"]]
    skip_markers: list[str]
    note: str = ""


class TagsConfig(BaseModel):
    """The YouTube tags of a film (config/parameters/tags.json): at most `max_chars` characters (YouTube's limit) of about `target_tags` tags per case and language,
    in the six `categories`, written by one model call per language (`concurrency` languages at a time) and checked in code: the deterministic checks use the
    `accusation_terms` (what no tag may say about a person unless the facts prove it) and the `real_claim_terms` (what no tag of a fictional case may claim)."""

    generator_version: int = Field(ge=1)
    # The documentary run writes the tags of every language right after the names (one small call per language on the cheap model).
    generate_in_pipeline: bool = True
    max_chars: int = Field(ge=100, le=500)
    target_tags: list[int]
    concurrency: int = Field(ge=1, le=9)
    repairs: int = Field(ge=0, le=3)
    running_timeout_seconds: int = Field(ge=30)
    categories: list[dict]
    locales: dict[str, dict[str, str]]
    accusation_terms: dict[str, list[str]]
    real_claim_terms: dict[str, list[str]]
    status_meaning: dict[str, str]
    required_names: RequiredNamesConfig
    fact_limit: int = Field(ge=10)
    claim_max_chars: int = Field(ge=60)
    note: str = ""

    @model_validator(mode="after")
    def _check(self) -> "TagsConfig":
        if len(self.target_tags) != 2 or self.target_tags[0] > self.target_tags[1]:
            raise ValueError("tags: target_tags is [min, max]")
        if len({c["key"] for c in self.categories}) != len(self.categories):
            raise ValueError("tags: the category keys must be unique")
        return self


class FaceRuleConfig(BaseModel):
    """The owner's face rule for the photograph on a cover (covers/face_rule.py): a photograph with other faces beside one woman's is cut to her face: the crop is her face box widened by each of
    `margins` in turn (the first crop that passes the rule is kept), `aspect` wide per height, and never narrower than `min_crop_width` pixels."""

    min_crop_width: int = Field(ge=50)
    margins: list[float] = Field(min_length=1)
    aspect: float = Field(gt=0.2, lt=2.0)


class TextWriterConfig(BaseModel):
    """The writer of the titles and cover texts the code checks refused (covers/text_writer.py): `story_chars` of the approved English story are what it reads; a text that fails the code checks is
    written again `attempts` times before it is reported as failed."""

    story_chars: int = Field(ge=1000)
    attempts: int = Field(ge=1, le=6)
    # The owner's own direction for one case's titles and cover texts (case id -> text): the writer follows it, the story's facts still bound every claim.
    case_directions: dict[int, str] = Field(default_factory=dict)


class CoversConfig(BaseModel):
    """The covers of a film (config/parameters/covers.json): one long cover per language and `shorts_per_episode` short covers, each made from a real picture of the
    film, the avatar of the film's outfit, the channel's logo and a localized title of at most `title.max_words` words, in the language's theme. `safe_zones`
    and the platform cover ways are marked "to_test" until a real upload has shown them."""

    shorts_per_episode: int = Field(ge=1, le=5)
    formats: dict[str, CoverFormatConfig]
    safe_zones: dict
    platforms: dict[str, dict]
    title: dict[str, int]
    scene: dict
    scene_image: dict
    avatar: dict
    description_max_characters: int = Field(ge=100)   # the longest YouTube description the owner reviews with the titles (the assembled description adds chapters, hashtags and the channel line within the platform's own limit)
    text_review_languages: list[str] = []           # languages whose titles and cover texts wait for the owner's release before any cover is made
    title_review_pinned_case_ids: list[int] = []   # cases the title review page lists besides the last five
    text_writer: TextWriterConfig
    face_rule: FaceRuleConfig
    themes: dict[str, CoverThemeConfig]
    triptych: dict

    @model_validator(mode="after")
    def _parts(self):
        if set(self.formats) != {"long", "short"}:
            raise ValueError("covers: the formats are long and short")
        if self.title["min_words"] > self.title["max_words"]:
            raise ValueError("covers: title.min_words must not exceed title.max_words")
        return self


class OutroSignoffConfig(BaseModel):
    """The narrator's spoken goodbye after the closing and before the closing music's peak: the owner's line in every language, voiced by the narrator's
    voice of that language. `gap_seconds` of silence lie between the closing and the line."""

    enabled: bool
    gap_seconds: float = Field(ge=0.0)
    texts: dict[str, str]


class OutroConfig(BaseModel):
    """The end of the film (config/parameters/outro.json): a deep, reflective music starts `lead_seconds` before the avatar's last word, quiet
    (`start_db`) and rising so that it never covers the voice (`speech_db` where the avatar ends), grows to `full_db` over `rise_seconds`
    and goes on for `after_seconds` after the avatar has finished, fading out in its last `fade_out_seconds`; the film is that much longer.
    Then the channel's logo fades in slowly on the dark ground and stays. Levels are dB below the library's reference loudness."""

    enabled: bool
    after_seconds: float = Field(gt=0.0)
    lead_seconds: float = Field(ge=0.0)
    music: OutroMusicConfig
    start_db: float
    speech_db: float
    full_db: float
    rise_seconds: float = Field(gt=0.0)
    fade_out_seconds: float = Field(ge=0.0)
    logo: OutroLogoConfig
    ground: list[int]
    signoff: OutroSignoffConfig


class LogoLapConfig(BaseModel):
    """Every `every_seconds` of the film the logo leaves its corner, goes once around the screen and returns, taking
    `seconds` (it eases out of and into its place); it is on screen for the whole lap, over any kind of shot. The
    route runs along the screen's edges inset by the logo's margin, its lower edge `bottom_clear_fraction` of the
    height above the bottom (the subtitles and the safe zone stay free; 0 = the full perimeter)."""

    every_seconds: float = Field(gt=0.0)
    seconds: float = Field(gt=0.0)
    bottom_clear_fraction: float = Field(ge=0.0, lt=0.5)


class LogoConfig(BaseModel):
    """The channel logo shown in a corner of the film (config/parameters/branding.json): over the whole film, every kind of shot
    included (a card draws no logo of its own), except the kinds listed (the channel intro is the logo already)."""

    enabled: bool
    except_kinds: list[str]
    height_fraction: float = Field(gt=0.0, le=0.3)
    margin_fraction: float = Field(ge=0.0, le=0.2)
    opacity: float = Field(gt=0.0, le=1.0)
    fade_seconds: float = Field(gt=0.0)
    # a logo file without transparency has a black background: below this brightness it becomes see-through
    black_key_below: int = Field(ge=0, le=255)
    # a faint dark plate under the logo keeps it readable on a bright picture
    plate_alpha: float = Field(ge=0.0, le=1.0)
    lap: LogoLapConfig


class WatermarkConfig(BaseModel):
    """The copyright watermark (config/parameters/branding.json): the language's logo, `size_of_logo` of the corner logo's height, always on
    screen over every frame (cards, intro and outro included) at `opacity`. It drifts slowly and without a pause along a smooth path of random
    turns inside a circle in the middle of the screen whose area is `circle_area_share` of the picture, at `speed_radii_per_minute` circle radii a
    minute (the path is drawn from `seed`, the language and the film's length: the same film always gets the same path)."""

    enabled: bool
    size_of_logo: float = Field(gt=0.0, le=1.0)
    opacity: float = Field(gt=0.0, le=1.0)
    circle_area_share: float = Field(gt=0.0, le=1.0)
    speed_radii_per_minute: float = Field(gt=0.0)
    seed: str


class BrandingConfig(BaseModel):
    logo: LogoConfig
    watermark: WatermarkConfig


class MvpReviewConfig(BaseModel):
    """The persisted owner-review workflow; the film is a candidate until APPROVED."""

    state_machine: list[str] = Field(min_length=2)
    # Full films in the other languages wait for the owner's approval of the exact English render.
    require_english_first: bool
    # Only these languages' rendered films wait for the owner's decision; another language's film that passed the checks is approved at once.
    owner_review_languages: list[str]


class MainVisualPlannerConfig(BaseModel):
    """The Main Visual Planner's limits (config/parameters/main_visual_planner.json). Its
    agents' models and sampling parameters are the mvp_* roles in config/models.json."""

    # One model call of the planner (a picture check, a query round, a beat's direction) that has not
    # answered by then counts as a transient failure and is retried, never waited for indefinitely.
    call_timeout_s: float = Field(gt=0.0)
    search: MvpSearchConfig
    shots: MvpShotsConfig
    coverage: MvpCoverageConfig
    verification: MvpVerificationConfig
    topup: MvpTopupConfig
    moments: MvpMomentsConfig
    topical: MvpTopicalConfig
    neighbour_cover: MvpNeighbourCoverConfig
    overlays: MvpOverlaysConfig
    timing: MvpTimingConfig
    owner_note: MvpOwnerNoteConfig
    duplicates: MvpDuplicatesConfig
    review: MvpReviewConfig


class StreamConfig(BaseModel):
    """How the text of a graphic is revealed: word by word, at a pace slower than reading, in silence. An alternative
    with its own page (a conflict, a quote, a recap) first shows its empty page and then streams the text in the order
    it is read; a board that continues (the timeline, the board of conflicts, a document whose quote is
    highlighted at its cue) keeps what it shows, lets the new card in and streams only the new text. At the end the whole page stays on screen for `end_hold_seconds`."""

    enabled: bool
    words_per_second: float = Field(gt=0.0)
    # one word fades in over this long
    word_fade_seconds: float = Field(gt=0.0)
    # the empty page (or the first page of a board) is shown this long before the first word
    start_seconds: float = Field(ge=0.0)
    # a new card of a continuing board fades in this long before its words; a page of its own waits this long
    appear_seconds: float = Field(ge=0.0)
    lead_seconds: float = Field(ge=0.0)
    # after the words of a step, before the next step
    pause_seconds: float = Field(ge=0.0)
    end_hold_seconds: float = Field(ge=0.0)
    # in a shorter shot than its schedule the words go faster, but not beyond this share of the schedule
    min_speed_scale: float = Field(gt=0.0, le=1.0)
    # the planner holds a graphic this much longer than its English schedule (other languages need more words)
    plan_margin: float = Field(ge=1.0)
    continued: list[str]


HEX = r"^#[0-9A-Fa-f]{6}$"


class GraphicTheme(BaseModel):
    """The look of one card kind: its own ground, card and accent colours (the names the layouts use: amber is the
    kind's primary accent, blue the secondary, red the tertiary), a frame drawn on the page and a header style."""

    ground: str = Field(pattern=HEX)
    glow: str = Field(pattern=HEX)
    card: str = Field(pattern=HEX)
    rule: str = Field(pattern=HEX)
    amber: str = Field(pattern=HEX)
    blue: str = Field(pattern=HEX)
    red: str = Field(pattern=HEX)
    frame: Literal["rail", "top_band", "corners", "inset", "tabs", "dots", "stripes", "double_rule"]
    header: Literal["stack", "rule", "band", "center"]


class GraphicsConfig(BaseModel):
    """The code-made graphics (config/parameters/graphics.json): look, fixed labels per language and the
    defaults the planner uses; the planner, not a graphic, decides use, place, length and cues."""

    canvas: dict[str, int]
    colors: dict[str, str]
    type_scale: dict[str, int]
    margin: int = Field(gt=0)
    # the strip at the bottom of every page that stays empty for the subtitles: content is shrunk to end above it
    safe_zone: dict[str, float]
    transition_seconds: float = Field(gt=0.0)
    line_draw_seconds: float = Field(gt=0.0)
    stream: StreamConfig
    # how long a card is held: at least min_seconds and at most max_seconds for the toolkit, up to extension_seconds more
    # when the planner finds that a normal reader needs longer (read_base_seconds + words / read_words_per_second)
    card_timing: dict[str, float]
    cue_fractions: dict[str, list[float]]
    timeline: dict
    document_card: dict
    conflict: dict
    themes: dict[str, GraphicTheme]
    recap: dict
    quote: dict
    headline: dict
    engines: dict
    labels: dict[str, dict[str, str]]

    @model_validator(mode="after")
    def _validate(self):
        if not {"en", "de", "fa", "ar"} <= set(self.labels):
            raise ValueError("graphics.labels needs en, de, fa and ar (and may have the optional production languages)")
        keys = set(self.labels["en"])
        for language, table in self.labels.items():
            if set(table) != keys:
                raise ValueError(f"graphics.labels.{language} differs from en: "
                                 f"{sorted(set(table) ^ keys)}")
        for kind, fractions in self.cue_fractions.items():
            if fractions != sorted(fractions) or not all(0.0 <= f < 1.0 for f in fractions):
                raise ValueError(f"graphics.cue_fractions.{kind} must rise within [0, 1)")
        return self


class ProgressPhase(BaseModel):
    """One segment of a progress bar: the pipeline stages (names without the language) that make it up."""

    key: str
    label: str
    group: str
    stages: list[str] = []
    # "stages": read from the job's stages only; otherwise the stages first, and what the case holds in the database (avatar, opening, clips, covers) when it has no such stage
    source: str = "stages"


class ProgressGate(BaseModel):
    """A place where the run waits for the owner: the words of the job's error that name it, the phase it holds, and where the owner decides."""

    match: str
    phase: str
    label: str
    href: str


class ProgressConfig(BaseModel):
    """The segments of the progress bars on the Monitoring page: the work shared by all languages and the chain of each language."""

    shared: list[ProgressPhase]
    language: list[ProgressPhase]
    clip_keys: list[str]
    cover_keys: list[str]
    gates: list[ProgressGate]
    film_review: ProgressGate | None = None


class MonitoringConfig(BaseModel):
    """What the Monitoring tab watches (config/parameters/monitoring.json): when something counts as stuck or
    unhealthy and which workspace tab belongs to each pipeline stage."""

    refresh_seconds: float = Field(gt=0.0)
    stuck_stage_minutes: float = Field(gt=0.0)
    # A stage that legitimately takes longer than the rest (by stage name, without the language) has its own limit.
    stuck_stage_minutes_by_stage: dict[str, float] = {}
    queued_wait_seconds: float = Field(gt=0.0)
    budget_warn_fraction: float = Field(gt=0.0, le=1.0)
    provider_window_minutes: float = Field(gt=0.0)
    provider_min_calls: int = Field(gt=0)
    provider_error_rate: float = Field(gt=0.0, le=1.0)
    recent_jobs: int = Field(gt=0)
    recent_days: float = Field(gt=0.0)
    recent_provider_errors: int = Field(gt=0)
    stage_tabs: dict[str, str]
    progress: ProgressConfig


class CrimeMapsConfig(BaseModel):
    """Every film of every language shows a map of each crime scene of the case, and of no other place: at least `min_per_film`
    maps, as many as the case has crime scenes. A scene the narration never names gets its map after the opening beats; a map
    that has no bare stretch to stand in is cut out of a still picture that keeps at least `carve_min_remaining_seconds`."""

    enabled: bool = True
    min_per_film: int = Field(default=1, ge=1)
    carve_min_remaining_seconds: float = Field(gt=0.0)
    opening_beats: int = Field(default=1, ge=0)
    evidence_facts: int = Field(default=120, ge=1)
    location_facts: int = Field(default=200, ge=0)       # further facts that name a place, whatever their confidence: the street address is often in a weak fact


class ZoomMapConfig(BaseModel):
    """The cinematic zoom-in map (globe -> region -> street) built from open data, offline:
    a Protomaps/OpenStreetMap extract, open imagery and a MapLibre scene rendered frame by
    frame. Nothing here calls a paid or forbidden service."""

    enabled: bool = True
    data: dict
    hosts: dict[str, list[str]]
    imagery: list[ZoomImagery]
    forbidden_providers: list[str]
    imagery_fade_levels: float = Field(gt=0)
    imagery_dim: float = Field(ge=0.0, le=1.0)
    style: dict[str, str | float]
    labels: ZoomLabels
    # The page around the zoom video: the map takes `map_share` of the frame width, a panel lists the places
    # the camera passes (country, region, town, the place); a step is current from the zoom level in step_zooms.
    panel: dict
    camera: dict
    variants: dict[str, ZoomVariant]
    # which variant a map beat gets: first mention, a move from the place shown before, a place coming back
    variant_rules: dict[str, str]
    marker: dict[str, float]
    limits: dict[str, float | int]
    crime_maps: CrimeMapsConfig
    render: dict

    @model_validator(mode="after")
    def _validate(self):
        forbidden = [f.lower() for f in self.hosts.get("forbidden", [])]
        providers = [f.lower() for f in self.forbidden_providers]
        ids = [e.id for e in self.imagery]
        if len(ids) != len(set(ids)):
            raise ValueError("zoom_map.imagery: duplicate id")
        for e in self.imagery:
            host = urlparse(e.url).netloc.lower()   # a layer name such as GoogleMapsCompatible is no provider
            bad = [x for x in providers if x in e.provider.lower() or x in host]
            bad += [x for x in forbidden if x in host]
            if bad:
                raise ValueError(f"imagery {e.id}: forbidden provider or host {bad}")
        missing = {"zoom_in", "route", "pitched_3d"} - set(self.variants)
        if missing:
            raise ValueError(f"zoom_map.variants missing {sorted(missing)}")
        if set(self.variant_rules) != {"first", "move", "return"} or set(self.variant_rules.values()) - set(self.variants):
            raise ValueError("zoom_map.variant_rules names first, move and return, each a configured variant")
        return self


class AttentionConfig(BaseModel):
    """Cognitive load: the viewer is never asked to read, look and follow
    dense narration at the same time."""

    max_overlay_words: int = Field(default=14, ge=1)
    max_read_items_per_beat: int = Field(default=1, ge=0)
    max_changes_per_minute: float = Field(default=7.0, gt=0)
    min_changes_per_minute: float = Field(default=1.0, ge=0)
    # Reveal firewall: a visual may not show evidence that a LATER beat
    # with one of these purposes discloses.
    firewall_purposes: list[str] = ["reveal", "contradiction", "evidence",
                                    "false_lead", "chapter_end"]
    # A black screen is a short dramatic pause, never a whole beat: after
    # this many seconds a picture the story has already earned takes over.
    max_black_seconds: float = Field(default=6.0, ge=0.0)
    # Pictures of the investigation (searches, police, rescue teams) are
    # not shown before the story's first incident (it would reveal it).
    investigation_terms: list[str] = [
        "search", "police", "officer", "rescue", "investigat", "helicopter",
        "sniffer", "dog handler", "firefighter", "volunteers", "missing poster",
        "cordon", "forensic"]
    # Pictures of custody or court (what the vision check saw, not the
    # article headline) are not shown before the beat that tells of the
    # arrest — the first beat whose summary contains one of arrest_terms.
    custody_terms: list[str] = [
        "inmate", "jumpsuit", "prison uniform", "jail uniform", "courtroom", "in court",
        "sentencing", "verdict", "handcuff", "mugshot", "booking photo", "defense attorney",
        "defence attorney", "witness stand", "on trial", "arraign", "gefängnis", "gerichtssaal",
        "handschellen", "angeklagte"]
    arrest_terms: list[str] = [
        "arrest", "charged with", "in custody", "indicted", "taken into custody",
        "festgenommen", "verhaftet", "festnahme", "verhaftung", "angeklagt",
        "بازداشت", "دستگیر"]
    # The same date or place card is not shown again within this time.
    repeat_overlay_seconds: float = Field(default=150.0, ge=0.0)


class RenderConfig(BaseModel):
    profile: str = "preview"
    width: int = Field(default=1920, ge=320)
    height: int = Field(default=1080, ge=240)
    fps: int = Field(default=25, ge=10, le=60)
    crf: int = Field(default=20, ge=10, le=40)
    preset: str = "veryfast"
    # The film's subtitles are drawn into the picture (every player shows them) besides the subtitle stream; the cases listed here keep a picture without them.
    burn_subtitles: bool = False
    burn_subtitles_except_cases: list[int] = []
    subtitle_max_chars: int = Field(default=42, ge=10)
    subtitle_max_seconds: float = Field(default=6.0, gt=0)
    # The language tag of the film's subtitle stream (ISO 639-2): a language missing here is stored as "und" (undetermined).
    subtitle_language_codes: dict[str, str] = {}

    def burns_subtitles(self, case_id: int) -> bool:
        return self.burn_subtitles and case_id not in self.burn_subtitles_except_cases


class DocumentaryCriticsConfig(BaseModel):
    critics: list[str] = ["automation_feel", "attention", "visual_accuracy", "production"]
    max_fix_iterations: int = Field(default=1, ge=0, le=3)
    max_asset_reuse: int = Field(default=3, ge=1)


class PerformanceConfig(BaseModel):
    """Voice direction: blueprint intents -> voice styles and pauses.

    Pause classes: micro pauses inside sentences belong to the voice
    engine; 'dramatic' and 'silence' are inserted by the app between
    blocks (silence = no narrator, no music, only room tone later)."""

    style_for_intent: dict[str, str] = Field(default_factory=lambda: {
        "neutral": "neutral_documentary",
        "factual": "factual",
        "investigative": "factual",
        "controlled_tension": "controlled_tension",
        "urgent_but_controlled": "controlled_tension",
        "reveal": "reveal",
        "reflective": "reflective",
        "emotional_restraint": "reflective",
    })
    pause_ms: dict[str, int] = Field(default_factory=lambda: {
        "none": 0, "short": 350, "dramatic": 1400, "silence": 2800,
    })
    # ± variation of long pauses so they never sound machine-identical.
    pause_jitter: float = Field(default=0.15, ge=0.0, le=0.5)
    # At most this share of beats may end in a dramatic pause/silence.
    max_long_pause_share: float = Field(default=0.2, ge=0.0, le=1.0)
    # These beat purposes keep their long pause when caps apply.
    protected_purposes: list[str] = ["reveal", "chapter_end"]

    @model_validator(mode="after")
    def _validate(self):
        missing = {"none", "short", "dramatic", "silence"} - set(self.pause_ms)
        if missing:
            raise ValueError(f"performance.pause_ms missing {sorted(missing)}")
        return self


class VoicePerformanceConfig(BaseModel):
    """Voice performance director (ElevenLabs v4 audio tags).

    Levels form the narrator's arc: 0 neutral (nothing has happened
    yet), 1 first unease, 2 dark and crime-specific, 3 breath-taking
    moments (slow, measured, plain: never whispered). Every tag must be on
    the palette of its level (levels are cumulative); everything else is
    removed by the validator."""

    enabled: bool = True
    # Owner decision 2026-12-05: false = the narration is voiced as plain text: no ElevenLabs audio tags (such as [whispering]) and no voice style per level; the director still sets the punctuation.
    audio_tags: bool = True
    sentences_per_call: int = Field(default=70, ge=10)
    # Voice style per level (names in voice.styles).
    level_styles: dict[str, str] = {
        "0": "v3_neutral", "1": "v3_unease", "2": "v3_tension", "3": "v3_climax"}
    level_tags: dict[str, list[str]] = Field(default_factory=lambda: {
        "0": ["pause", "thoughtful", "calm"],
        "1": ["slowly", "slow", "serious", "concerned"],
        "2": ["low", "somber", "measured", "deliberate"],
        "3": [],
    })
    # Never used by a documentary narrator (taste, credibility): no whispering, no
    # theatrics, no emotion played at the listener.
    forbidden_tags: list[str] = [
        "whisper", "whispers", "whispering", "hushed", "barely audible", "breathless",
        "gasps", "fearful", "softly", "quietly", "sighs", "anxious", "ominous", "tense",
        "uneasy", "distant", "hesitant", "drawn out",
        "laughs", "laughing", "giggles", "chuckles", "crying", "sobbing",
        "shouts", "shouting", "loudly", "yelling", "excited", "playful",
        "amazed", "proud", "optimistic", "mad", "aggressive", "bitter",
        "sarcastic", "stammers", "singing", "accent"]
    max_tags_per_sentence: int = Field(default=2, ge=1, le=4)
    # Share of sentences (per level) that may carry any tag.
    max_tagged_share: dict[str, float] = {"0": 0.2, "1": 0.4, "2": 0.55, "3": 0.85}
    # Share of all sentences allowed at level 3 (climaxes stay rare).
    max_climax_share: float = Field(default=0.12, ge=0.0, le=1.0)
    # Emphasis by capitals (one word per sentence, not at level 0) —
    # only where the script has letter case and it reads naturally.
    caps_languages: list[str] = ["en"]
    # Languages whose director also sets the punctuation of every sentence it directs (the voice reads it as timing), and each one's own rules for it.
    punctuation_languages: list[str] = []
    punctuation_notes: dict[str, str] = {}
    # A language whose director is given the reviewed text of another language's beats as a guide for its marks (language -> reference language),
    # and how many characters of a beat's reference are sent at most.
    punctuation_reference: dict[str, str] = {}
    reference_max_chars: int = Field(default=3000, ge=200)
    max_ellipses_per_sentence: int = Field(default=2, ge=0)
    # Breath between paragraphs grows with the level (x (1 + f*level)).
    breath_per_level: float = Field(default=0.15, ge=0.0, le=1.0)

    def allowed_tags(self, level: int) -> set[str]:
        out: set[str] = set()
        for lv in range(0, max(0, min(level, 3)) + 1):
            out |= {t.lower() for t in self.level_tags.get(str(lv), [])}
        return out

    def style_for_level(self, level: int) -> str | None:
        return self.level_styles.get(str(max(0, min(level, 3))))




RESOLUTION_STATUSES = ("SOLVED", "UNSOLVED", "UNKNOWN", "STATUS_UNDER_REVIEW")


class CaseSelectionConfig(BaseModel):
    """Which cases discovery recommends: RECENT + SOLVED + NEVER USED.

    rank = recency (exponential decay on the newest known date: latest
    development, else incident date) x status weight. UNSOLVED cases are
    only suggested when a request explicitly includes them."""

    recency_half_life_days: float = Field(default=365.0, gt=0)
    # How new the case is: weight of the incident date vs. the newest
    # development (verdict, arrest) in the recency score.
    incident_weight: float = Field(default=0.6, ge=0.0, le=1.0)
    # Cases without any known date get this recency.
    undated_recency: float = Field(default=0.15, ge=0.0, le=1.0)
    status_weights: dict[str, float] = Field(default_factory=lambda: {
        "SOLVED": 1.0, "STATUS_UNDER_REVIEW": 0.35, "UNKNOWN": 0.35, "UNSOLVED": 0.2})
    solved_min_confidence: float = Field(default=0.7, ge=0.0, le=1.0)
    # Best candidates checked by the status verifier (search + LLM).
    verify_top_n: int = Field(default=8, ge=0)
    # Time range of Brave discovery searches (day|week|month|year|"").
    discovery_time_range: str = "year"
    # Search queries per language; {year} / {last_year} are filled in.
    seed_queries: dict[str, list[str]] = Field(default_factory=lambda: {
        "en": ["murder trial verdict convicted {year}", "found guilty of murder sentenced {year}",
               "charged with murder after disappearance {year}",
               "cold case solved arrest DNA {year}", "killer sentenced life in prison {last_year}"],
        "de": ["Mordprozess Urteil lebenslange Haft {year}", "wegen Mordes verurteilt {year}",
               "Cold Case aufgeklärt Festnahme {year}", "Vermisste tot aufgefunden Täter verurteilt"],
        "fa": ["دادگاه قاتل محکوم شد {year}", "پرونده قتل حل شد دستگیری"],
        "ar": ["الحكم على قاتل في قضية {year}", "القبض على قاتل بعد اختفاء"],
    })
    # Duplicate checker thresholds (rapidfuzz 0..100).
    title_threshold: int = Field(default=88, ge=50, le=100)
    person_threshold: int = Field(default=90, ge=50, le=100)
    # A shared person counts with a place match or dates this close.
    date_window_years: int = Field(default=2, ge=0)
    # URLs on these hosts are not case-specific (search/aggregator pages).
    generic_url_hosts: list[str] = ["google.", "bing.", "duckduckgo.", "youtube.com/results",
                                    "facebook.com", "twitter.com", "x.com", "instagram.com"]


class CaseMonitorConfig(BaseModel):
    """Twice-weekly check of every UNSOLVED case for meaningful news.

    Stage 1 (fast, cheap): a few searches + deterministic signal words.
    No signal -> stop (no fetch, no LLM). Stage 2 (deep) only after a
    signal: fetch the pages, the case_status_verifier judges, and a case
    becomes SOLVED only with enough confidence AND independent or
    official sources."""

    enabled: bool = True
    # Start the in-app scheduler with the API server.
    autostart: bool = True
    interval_hours: float = Field(default=84.0, gt=0)   # ~ twice a week
    poll_minutes: float = Field(default=30.0, gt=0)
    statuses: list[str] = ["UNSOLVED", "STATUS_UNDER_REVIEW"]
    fast_queries_per_case: int = Field(default=2, ge=1, le=6)
    fast_results_per_query: int = Field(default=8, ge=1, le=30)
    # time range of the fast searches when a case was never checked
    first_check_time_range: str = "year"
    # signal -> words (casefolded substring match) per language
    signal_terms: dict[str, dict[str, list[str]]] = Field(default_factory=lambda: {
        "en": {
            "arrest": ["arrested", "arrest of", "taken into custody", "detained a"],
            "suspect_identified": ["suspect identified", "identified as the suspect",
                                   "named as a suspect", "suspect has been named"],
            "remains_identified": ["remains identified", "remains were identified",
                                   "body was identified", "identified the remains"],
            "charges": ["charged with", "charges filed", "indicted", "faces charges"],
            "confession": ["confessed", "confession", "pleaded guilty", "admitted killing"],
            "conviction": ["convicted", "found guilty", "guilty verdict", "sentenced to"],
            "official_update": ["police said", "police announced", "prosecutors said",
                                "press conference", "police statement"],
            "case_closed": ["case closed", "case solved", "solved the case", "cold case solved"],
            "forensic": ["dna match", "dna breakthrough", "genetic genealogy",
                         "forensic breakthrough", "new dna"],
            "disappearance_resolved": ["found alive", "found dead", "body found", "remains found"],
        },
        "de": {
            "arrest": ["festgenommen", "verhaftet", "festnahme", "untersuchungshaft"],
            "suspect_identified": ["tatverdächtig", "mutmaßliche täter", "mutmaßlicher täter"],
            "remains_identified": ["leiche identifiziert", "überreste identifiziert",
                                   "identität geklärt"],
            "charges": ["anklage erhoben", "angeklagt"],
            "confession": ["gestanden", "geständnis"],
            "conviction": ["verurteilt", "schuldig gesprochen", "urteil gefallen"],
            "official_update": ["polizei teilte mit", "staatsanwaltschaft teilte mit",
                                "pressekonferenz"],
            "case_closed": ["fall gelöst", "fall geklärt", "aufgeklärt"],
            "forensic": ["dna-treffer", "dna-spur", "dna-analyse"],
            "disappearance_resolved": ["tot aufgefunden", "lebend gefunden", "leiche gefunden"],
        },
        "fa": {
            "arrest": ["دستگیر شد", "بازداشت شد", "دستگیری"],
            "conviction": ["محکوم شد", "حکم صادر شد", "به اعدام محکوم"],
            "confession": ["اعتراف کرد", "اعتراف"],
            "charges": ["کیفرخواست", "متهم شد"],
            "case_closed": ["پرونده حل شد", "معما حل شد"],
            "disappearance_resolved": ["جسد پیدا شد", "پیدا شد"],
        },
        "ar": {
            "arrest": ["القبض على", "اعتقال", "توقيف"],
            "conviction": ["أدين", "حكم على", "الحكم بالإعدام"],
            "confession": ["اعترف", "اعتراف"],
            "charges": ["وجهت إليه تهمة", "اتهام"],
            "case_closed": ["حل لغز", "إغلاق القضية"],
            "disappearance_resolved": ["العثور على جثة", "العثور عليها"],
        },
    })
    deep_max_pages: int = Field(default=6, ge=1, le=20)
    deep_extra_queries: int = Field(default=2, ge=0, le=6)
    solved_min_confidence: float = Field(default=0.8, ge=0.0, le=1.0)
    min_independent_sources: int = Field(default=2, ge=1)
    # One source on an official host is enough (police/prosecutor/court).
    official_source_patterns: list[str] = [
        "polizei", "police", ".gov", "staatsanwaltschaft", "justiz", "gericht",
        "court", "prosecutor", "justice.", "bka.de", "fbi.gov"]


class VideoIdentityConfig(BaseModel):
    """Public identity of an episode: status words and the YouTube title
    shape. The channel names live in `channels` (one place per fact)."""

    # Public words for the only two statuses shown to the audience.
    status_labels: dict[str, dict[str, str]] = Field(default_factory=lambda: {
        "en": {"solved": "Solved", "unsolved": "Unsolved"},
        "de": {"solved": "Gelöst", "unsolved": "Ungelöst"},
        "fa": {"solved": "حل\u200cشده", "unsolved": "حل\u200cنشده"},
        "ar": {"solved": "محلولة", "unsolved": "غير محلولة"},
    })
    title_format: str = "{title} ({status}){channel_suffix}"
    channel_separator: str = " | "
    include_channel_suffix: bool = True
    include_episode_number: bool = False
    max_title_chars: int = Field(default=100, ge=30)


class PolisherConfig(BaseModel):
    """The second creative request (GPT-Luna): `enabled`; `max_input_chars` is the most its request may hold (a larger pack keeps the GPT-6 result and reports the capacity problem)."""

    enabled: bool
    max_input_chars: int = Field(ge=1000)


class DiscouragedWord(BaseModel):
    """A word that suppresses a title's reach or its ads: `pattern` is a regular expression (case-insensitive, matched from the start of a word), `use` the safer words the writers are told to take instead."""

    pattern: str
    use: list[str] = []


class TitleRulesConfig(BaseModel):
    """The owner's rules for the names and the words of every film title, Short title and cover text (covers/title_rules.py, docs/title_cover_playbook.md). `victim_name_in_title` lets the victim's name
    stand in those texts (the spoken texts stay anonymous); with `serial_killer_name_instead` the culprit's name replaces it when the case is a known serial killer's: an alias of the case holds one of `serial_killer_alias_markers` or its summary one of `serial_killer_summary_phrases`. A research source on one of `fame_source_domains` that names a person of the case is handed to the writers as a fame signal. `discouraged_words` (per language)
    are blocked by code in every title and cover text, with the safe words to use instead."""

    victim_name_in_title: bool
    serial_killer_name_instead: bool
    serial_killer_alias_markers: list[str] = []
    serial_killer_summary_phrases: list[str] = []
    fame_source_domains: list[str] = []
    discouraged_words: dict[str, list[DiscouragedWord]] = {}


class CreativePackConfig(BaseModel):
    """The creative pack of a case (config/parameters/identity.json): ONE GPT-6 request writes the film title and cover text and, per Short, narration, title and cover text for all `languages`,
    ONE GPT-Luna request rewrites it all; nothing else is asked. `clip_keys` are the Shorts, `target_seconds` the spoken length aimed at, `cache_dir` where finished packs are kept (a pack
    whose input is unchanged is never paid for twice) and `short_title_max_characters` the platform limit of a Short's title."""

    languages: list[str]
    source_language: str                                # the language the owner reviews first and the others are made from (English)
    clip_keys: list[str]
    target_seconds: list[int]
    cache_dir: str
    polisher: PolisherConfig
    short_title_max_characters: int = Field(ge=20)
    min_words: int = Field(ge=1)                  # the fewest words of a title or cover text
    max_words: int = Field(ge=1)
    situation_count: int = Field(ge=1)                  # the important situations GPT-6 returns
    forbidden_words: list[str] = []                     # words the situations, picks and speculations never use (no talk of courts and verdicts)
    speculation_count: int = Field(ge=1)                # the speculative what-ifs GPT-Luna invents (kept apart from the facts, never used in a text)
    pick_count: int = Field(ge=1)                       # the anonymous picks GPT-Luna chooses from them
    max_stray_closers: int = Field(ge=0)               # how many surplus closing brackets of a model's JSON answer may be dropped (a long answer sometimes closes an object twice)
    theme_count: int = Field(ge=1)                      # the themes of the prompts (a situation names one of them)
    voice_run_slack: int = Field(ge=0)                  # words a voice text may run beyond the language's longest sentence before a missing mark is suspected
    max_seconds: float = Field(ge=1)                    # a Short is accepted up to this many estimated spoken seconds (the target is what the models aim at)
    avatar_invitation: dict[str, str] = {}              # the closing invitation the code adds to every avatar line, per language
    duration_tolerance_seconds: float = Field(ge=0)     # how far the estimated spoken length may be outside target_seconds
    title_rules: TitleRulesConfig
    name_check_languages: list[str] = []          # languages whose narration is checked for a capitalized name the original does not hold (not German: it capitalizes every noun)


class CaseNamingConfig(BaseModel):
    """Title naming: counts, length and collision thresholds. Collision
    checks read stored data only — no search backend is ever called."""

    candidates_per_language: int = Field(default=7, ge=1)
    # how long the queued title-generation job may run (all languages, several model rounds) before it is marked failed
    job_timeout_seconds: int = Field(default=600, ge=30)
    # How the film's cover takes part in the choice of the title: the title the cover planner pairs with its scene wins only when its rank is within `pair_margin` of
    # the best (else the best wins); a cover title may repeat at most `cover_max_repeat` of its words from the YouTube title; the options shown are the best titles
    # that differ from each other (two options share at most `option_max_overlap` of their words).
    pair_margin: float = Field(default=0.1, ge=0, le=1)
    option_max_overlap: float = Field(default=0.5, ge=0, le=1)
    # each further option is the one with the best rank minus `option_diversity` times its overlap with the options already chosen
    option_diversity: float = Field(default=0.5, ge=0, le=2)
    cover_max_repeat: float = Field(default=0.5, ge=0, le=1)
    # the documentary job drafts the title candidates (an editor approves one;
    # a film cannot be marked published without an approved title)
    generate_in_pipeline: bool = True
    max_rounds: int = Field(default=4, ge=1)
    # A title says what happened, so it needs room: `min_words` to `max_words` words, the preferred band for the brevity score, and at most `max_chars`
    # characters or what is left of YouTube's 100 once the status and the channel are added (never shortened afterwards).
    min_words: int = Field(default=1, ge=1)
    max_words: int = Field(default=16, ge=4)
    preferred_words: tuple[int, int] = (6, 14)
    # lexical (rapidfuzz 0-100) — a candidate this close to a stored title is rejected
    near_token_threshold: float = Field(default=88.0, ge=0, le=100)
    near_char_threshold: float = Field(default=90.0, ge=0, le=100)
    # embedding-model cosine against other cases' titles; calibrate on real data
    semantic_threshold: float = Field(default=0.82, ge=0, le=1)
    semantic_enabled: bool = True
    semantic_max_entries: int = Field(default=3000, ge=1)
    # corpus kinds the semantic check compares against
    semantic_kinds: list[str] = ["case_title", "episode_title", "video_title", "candidate",
                                 "discovery_title"]
    extra_per_round: int = Field(default=4, ge=0)
    max_chars: int = Field(default=60, ge=10)
    # English words of the withheld facts that give nothing away by themselves (house, night, dead ...): they are not forbidden in a title, only the distinctive ones are
    neutral_words: list[str] = []
    # a title that is only a question (no statement before it) is false-question clickbait; a statement followed by a question is fine
    reject_bare_questions: bool = True
    # the critic's `clarity`: would someone who never heard of the case understand what happened? (poetic or abstract titles score low)
    min_clarity: float = Field(default=0.6, ge=0, le=1)
    # critic gates (scores 0-1; risks: lower is better)
    min_native_quality: float = Field(default=0.7, ge=0, le=1)
    min_specificity: float = Field(default=0.4, ge=0, le=1)
    max_epistemic_risk: float = Field(default=0.4, ge=0, le=1)
    max_sensationalism_risk: float = Field(default=0.5, ge=0, le=1)
    # ranking weights
    weights: dict[str, float] = {"clarity": 0.28, "curiosity": 0.22, "specificity": 0.18, "safety": 0.15, "memorability": 0.07,
                                 "documentary_tone": 0.07, "brevity": 0.03}
    generic_phrases: dict[str, list[str]] = {
        "en": ["the dark secret", "the final night", "hidden truth", "the hidden truth",
               "vanished without trace", "vanished without a trace", "the mystery",
               "the last day", "the last night", "the missing", "dark secrets", "cold case",
               "unsolved mystery", "the disappearance", "the murder", "a mother s fear"],
        "de": ["das dunkle geheimnis", "die letzte nacht", "die wahrheit", "die verborgene wahrheit",
               "spurlos verschwunden", "das ratsel", "der letzte tag", "dunkle geheimnisse",
               "ungeloster fall", "der fall", "das verschwinden"],
        "fa": ["راز تاریک", "شب آخر", "حقیقت پنهان", "بدون ردپا", "معما", "روز آخر",
               "ناپدید شدن", "پرونده مرموز", "راز پنهان"],
        "ar": ["السر المظلم", "الليلة الاخيرة", "الحقيقة الخفية", "اختفاء بلا اثر", "اللغز",
               "اليوم الاخير", "اختفاء غامض", "سر دفين"],
    }
    # stems (compared as token prefixes; a stem ending in "=" is a whole word) that state guilt or killing as fact
    accusation_terms: dict[str, list[str]] = {
        "en": ["kill", "murder", "slain", "slay", "guilty", "culprit", "butcher", "strangl",
               "monster", "psychopath", "executioner"],
        "de": ["morder", "mord", "getotet", "ermordet", "tater", "schuldig", "killer",
               "monster", "henker"],
        "fa": ["قاتل", "کشت", "جنایتکار", "مقصر", "گناهکار", "مجرم", "هیولا"],
        "ar": ["قاتل", "قتل", "قتلة", "مجرم", "جاني", "مذنب", "وحش="],
    }


class ThumbnailConfig(BaseModel):
    """Channel thumbnails: one recognisable host, one real case picture, a
    small localized status badge. Composed deterministically (no image
    model), so text and badge are always exact."""

    width: int = 1280
    height: int = 720
    max_file_bytes: int = 2_000_000          # YouTube limit
    default_outfit_id: str | None = None
    # images: 1 primary, an optional secondary; more is rejected
    max_case_images: int = Field(default=2, ge=1, le=3)
    max_text_words: int = Field(default=4, ge=0)
    min_image_px: tuple[int, int] = (480, 320)
    min_verification_confidence: float = Field(default=0.6, ge=0, le=1)
    # rights: found is not usable — assets whose rights are not in the
    # publish list need `human_override` (editorial approval) when enabled
    rights_profile: str = "publish"
    allow_editorial_override: bool = True
    # layout (fractions of the canvas)
    host_height: float = 0.94
    host_height_xl: float = 1.0
    image_width: float = 0.46
    margin: float = 0.045
    badge_height: float = 0.075
    badge_max_area: float = 0.06
    badge_min_height_px: int = 40
    # per-language accent (badge + frame); the room stays dark and neutral
    accent: dict[str, str] = {"en": "#d9a441", "de": "#6fa8dc", "fa": "#d9694f", "ar": "#58a582"}
    background: str = "#101114"
    style: str = "minimal_documentary"
    forbidden: list[str] = ["red_arrows", "circles", "fake_blood", "flames", "crowded_collage",
                            "invented_crime_scene", "misleading_relationship", "spoiler_asset",
                            "extreme_glow", "multiple_fonts"]
    # image ranking by what it shows (lower = preferred)
    subject_priority: dict[str, int] = {"victim": 0, "person": 1, "suspect": 2, "object": 3,
                                        "vehicle": 3, "place": 4, "building": 4, "landscape": 4,
                                        "document": 5}
    # critic gates
    min_host_height: float = Field(default=0.8, ge=0, le=1)
    min_host_width: float = Field(default=0.15, ge=0, le=1)
    max_elements: int = Field(default=5, ge=1)
    min_contrast: float = Field(default=4.5, ge=1)
    max_automation_feel: float = Field(default=0.5, ge=0, le=1)
    max_spoiler_risk: float = Field(default=0.4, ge=0, le=1)
    max_misleading_risk: float = Field(default=0.4, ge=0, le=1)
    min_scores: dict[str, float] = {"host_visibility": 0.6, "case_visual_clarity": 0.6,
                                    "brand_consistency": 0.6, "cleanliness": 0.6,
                                    "authenticity": 0.5, "readability": 0.6}
    storage_dir: str = "data/thumbnails"
    # a picture whose vision description contains these is never used
    graphic_terms: list[str] = ["blood", "corpse", "dead body", "body bag", "crime scene tape",
                                "gore", "wound", "mutilat", "autopsy", "naked", "nude"]
    opening_beats: int = Field(default=2, ge=0)


class YouTubeMetadataConfig(BaseModel):
    """Update-video title templates (the public title shape of originals
    lives in `video_identity`)."""

    titles: dict[str, dict[str, str]] = Field(default_factory=lambda: {
        "en": {"follow_up": "The {name} Case — What Happened After Our Original Video"},
        "de": {"follow_up": "Der Fall {name} – was nach unserem ersten Video geschah"},
        "fa": {"follow_up": "پرونده‌ی {name} — بعد از ویدیوی قبلی ما چه شد"},
        "ar": {"follow_up": "قضية {name} — ماذا حدث بعد حلقتنا الأولى"},
    })
    # On-screen status card (unsolved films, follow-ups).
    status_labels: dict[str, dict[str, str]] = Field(default_factory=lambda: {
        "en": {"UNSOLVED": "UNSOLVED CASE", "follow_up": "CASE NOW SOLVED"},
        "de": {"UNSOLVED": "UNGEKLÄRTER FALL", "follow_up": "FALL INZWISCHEN GELÖST"},
        "fa": {"UNSOLVED": "پرونده‌ی حل‌نشده", "follow_up": "این پرونده حل شده است"},
        "ar": {"UNSOLVED": "قضية لم تُحل", "follow_up": "القضية حُلّت"},
    })
    status_card_seconds: list[float] = [1.5, 7.5]
    # Seconds before the end where the status card returns.
    status_card_end_seconds: float = Field(default=12.0, ge=0.0)
    # Opening of every follow-up film (master language; the spoken
    # versions carry it into every language).
    follow_up_intro: str = (
        "We first told this story{episode}, \"{original_title}\"{published}, when the "
        "investigation was still unresolved. The case has now been solved. Today we return "
        "to it to explain what happened.")


class OpeningConfig(BaseModel):
    """Openings vary with the case: the story director chooses one and
    avoids the ones used by the most recent films."""

    strategies: dict[str, str] = Field(default_factory=lambda: {
        "critical_moment": "start inside the decisive moment of the case, then step back",
        "mysterious_statement": "start with a documented statement that does not add up, without telling what it later proved to be",
        "victim_introduction": "start with the person at the centre, their life just before",
        "evidence_discovery": "start with the moment a piece of evidence was found",
        "emergency_call": "start with the call or report that set everything in motion",
        "important_location": "start at the place that holds the story",
        "contradiction": "start with two facts that cannot both be true, neither of which names the culprit or the outcome",
        "last_sighting": "start with the last time the person was seen",
        "unanswered_question": "start with the question the case still leaves open",
        "timeline_anomaly": "start with a gap or impossibility in the timeline",
    })
    # Follow-up films always open with the earlier coverage.
    follow_up_strategy: str = "previous_coverage"
    avoid_recent: int = Field(default=3, ge=0)


class VisualDirectionConfig(BaseModel):
    """The Visual Director: what the viewer sees while each sentence is
    spoken — case material first, low repetition, maps by geography."""

    # Relevance tiers 1 (exact case evidence) .. 5 (generic atmosphere).
    tier_weights: dict[str, float] = Field(default_factory=lambda: {
        "1": 1.0, "2": 0.92, "3": 0.78, "4": 0.55, "5": 0.3})
    # Appearances per film: every picture is shown ONCE (holding it on
    # screen, with its camera move, is one appearance — never a return).
    max_generic_appearances: int = Field(default=2, ge=1)
    max_context_appearances: int = Field(default=2, ge=1)
    max_person_appearances: int = Field(default=2, ge=1)
    max_evidence_appearances: int = Field(default=3, ge=1)
    # Part 4 coverage metric: a beat whose share of case-specific picture
    # time is below this is listed as a gap.
    min_beat_coverage: float = Field(default=0.5, ge=0.0, le=1.0)
    min_repeat_gap_seconds: float = Field(default=45.0, ge=0.0)
    # A verified clip of the same need outranks a photo by this factor
    # (and within a tier a fill takes a clip before a photo).
    video_bonus: float = Field(default=1.15, ge=1.0, le=2.0)
    # Picture changes (seconds) — snapped to sentence starts.
    cut_pattern: list[float] = [7.0, 9.0, 6.0, 8.5, 5.5, 8.0]
    min_cut_seconds: float = Field(default=4.0, gt=0)
    # A beat gets up to beat_seconds / seconds_per_shot shots.
    seconds_per_shot: float = Field(default=7.0, gt=0)
    max_shots_per_beat: int = Field(default=14, ge=2)
    # Maps: never the very first picture (unless the opening is about the
    # place), one map per place and film.
    first_map_not_before_seconds: float = Field(default=20.0, ge=0.0)
    # Production-time search when the visuals of a sentence are weak.
    production_search: bool = True
    max_search_requests: int = Field(default=12, ge=0)
    queries_per_request: int = Field(default=3, ge=1, le=6)
    # A sentence is weak when its best candidate is above this tier.
    weak_tier: int = Field(default=3, ge=1, le=5)
    # Best-ranked candidates the director is offered per requirement of a beat.
    candidates_per_requirement: int = Field(default=12, ge=1)
    # A verified picture whose match score reaches this is offered as a fill for a beat (related
    # tier 3 and context tier 4 pictures count, before anything else is used).
    fill_min_score: float = Field(default=0.35, ge=0.0, le=1.0)


class FootageConfig(BaseModel):
    """Real moving pictures of the case/places — always muted."""

    enabled: bool = True
    providers: list[str] = ["wikimedia_video", "internet_archive"]
    internet_archive_api: str = "https://archive.org/advancedsearch.php"
    # Words in a video's title, caption or credit that mean fiction or a stage show.
    fiction_markers: list[str] = []
    # Words of a search that say what kind of footage is wanted, not what it shows.
    generic_query_words: list[str] = []
    max_queries: int = Field(default=8, ge=0)
    max_clips_per_case: int = Field(default=12, ge=0)
    max_candidates_per_query: int = Field(default=3, ge=1)
    max_download_mb: float = Field(default=250.0, gt=0)
    # Longer sources are not downloaded (feature films, full broadcasts).
    max_source_seconds: float = Field(default=1800.0, gt=0)
    # Stored window of a clip and its quality floor.
    clip_seconds: float = Field(default=24.0, gt=1)
    min_height: int = Field(default=360, ge=120)
    # An uploaded video keeps up to this many seconds (from its start or
    # the chosen start) — muted like every clip.
    upload_max_seconds: float = Field(default=600.0, gt=1)
    # Video pieces: a video is kept whole (muted, at most max_keep_seconds,
    # at most proxy_height lines) and cut at its scene changes into pieces
    # of piece_min..piece_max seconds — a long scene is split into pieces
    # that overlap by piece_overlap_seconds so each stays meaningful.
    pieces: bool = True
    max_keep_seconds: float = Field(default=600.0, gt=1)
    proxy_height: int = Field(default=720, ge=240)
    piece_min_seconds: float = Field(default=3.0, gt=0.5)
    piece_max_seconds: float = Field(default=20.0, gt=2)
    piece_overlap_seconds: float = Field(default=2.0, ge=0.0)
    max_pieces_per_source: int = Field(default=30, ge=1, le=60)
    # Footage from other people (the providers below): no clip plays longer than this, and
    # all of it together fills at most this share of the film; our own and licensed
    # pictures carry the story.
    max_third_party_clip_seconds: float = Field(default=24.0, gt=1)
    max_third_party_share: float = Field(default=0.30, ge=0.0, le=1.0)
    third_party_providers: list[str] = ["wikimedia_video", "internet_archive", "film_candidate", "youtube_clip"]
    # ffmpeg scene-change score above which a cut is detected (0..1)
    scene_threshold: float = Field(default=0.32, gt=0.0, lt=1.0)
    # The segmenter watches the video in windows of this many seconds
    # (frames at segment_fps, segment_frame_width wide) and cuts by meaning;
    # its cut points snap to a detected scene change within snap_seconds.
    segment_window_seconds: float = Field(default=90.0, gt=10)
    segment_fps: float = Field(default=0.5, gt=0.0, le=2.0)
    segment_frame_width: int = Field(default=256, ge=128, le=768)
    snap_seconds: float = Field(default=0.6, ge=0.0, le=3.0)


class ThrottleConfig(BaseModel):
    """What a provider's "too many requests" does to its limit: the limit shrinks to `shrink_factor` of itself (never below `min_limit`)
    at once, and grows back one slot per `recovery_seconds` after `cooldown_seconds` without another report."""

    shrink_factor: float = Field(gt=0.0, lt=1.0)
    min_limit: int = Field(ge=1)
    cooldown_seconds: float = Field(ge=0.0)
    recovery_seconds: float = Field(gt=0.0)


class HostLimitsConfig(BaseModel):
    """What the own machine may be asked for. A new film is admitted only while the memory that stays free after it (its
    `job_memory_gb` counted in advance) is at least `min_free_memory_gb` and the one-minute load per core is at most `max_load_per_core`."""

    min_free_memory_gb: float = Field(gt=0.0)
    job_memory_gb: float = Field(gt=0.0)
    max_load_per_core: float = Field(gt=0.0)


class OrchestratorConfig(BaseModel):
    """The orchestrator that admits film jobs to run (app/orchestration): the own machine's limits, the provider throttling policy and how
    long a started film's expected memory is held back from the free memory (until its own memory shows)."""

    settle_seconds: float = Field(ge=0.0)
    host: HostLimitsConfig
    throttle: ThrottleConfig
    throttle_overrides: dict[str, ThrottleConfig] = {}
    event_log_size: int = Field(default=50, ge=1)


class ConcurrencyConfig(BaseModel):
    """How much runs at the same time (per process). Two levels:
    inside one documentary (languages, critics, image checks and voice
    blocks in parallel) and several documentaries at once (jobs)."""

    llm: int = Field(default=10, ge=1, le=64)
    vision: int = Field(default=4, ge=1, le=32)
    # ElevenLabs allows 5 concurrent requests on this plan; keep one free.
    elevenlabs_tts: int = Field(default=4, ge=1, le=32)
    elevenlabs_sound: int = Field(default=2, ge=1, le=16)
    # Image generation through the gateway (covers, the opening block's pictures, host looks). The gateway's image quota is not published: a conservative default that shrinks
    # when the gateway says "too many requests" and honours its Retry-After.
    image: int = Field(default=2, ge=1, le=16)
    asr: int = Field(default=1, ge=1, le=8)
    # The ffmpeg music mix under a narration (mix, loudness normalisation, mp3): single-threaded streaming filters. Measured on the Mac Studio with 30 minutes of narration:
    # 78.8 s alone, 81.3 s with 3 at once, 84.0 s with 9 at once, 73 MB per process: one per language costs nothing.
    mix: int = Field(default=1, ge=1, le=16)
    # Voice stages (the whole narration of one language: speech, listening checks, mix) running at the same time in this process. Several languages are voiced side by
    # side; the provider's own limits still hold them back (elevenlabs_tts, asr and mix below). The host's memory and load are checked by the orchestrator before a job
    # starts (config orchestrator.host).
    voice_stage: int = Field(default=1, ge=1, le=16)
    render: int = Field(default=2, ge=1, le=8)
    downloads: int = Field(default=4, ge=1, le=32)
    # Documentary jobs running at the same time at most, worker-wide — including the
    # autopilot's one-job-per-language films (one English plus eight other languages).
    # How many really run is decided by the orchestrator (app/orchestration): a job is
    # admitted only while the machine's free memory and load and the providers' limits
    # (the per-provider semaphores below, which shrink when a provider throttles) have room.
    # More jobs than that wait in "queued", with the reason.
    jobs: int = Field(default=4, ge=1, le=16)
    # Languages whose spoken text is being written at the same time (the writer's calls of one language run together; see spoken.text_order for who starts first).
    spoken_text: int = Field(default=2, ge=1, le=16)


class AgentDef(BaseModel):
    """One agent: which model role it uses, which prompt file it loads and
    what it returns. No model name, no prompt text."""

    role: str
    prompt: str | None = None      # prompts/<prompt>.md; None = the stage builds the prompt
    output: Literal["json", "text"] = "json"
    description: str = ""
    used_by: str = ""


class ShortFormPlatformConfig(BaseModel):
    enabled: bool = True
    count: int = Field(ge=0, le=20)
    min_seconds: int = Field(ge=1, le=60)
    target_seconds: int = Field(ge=1, le=60)
    max_seconds: int = Field(ge=1, le=60)

    @model_validator(mode="after")
    def _validate(self):
        if not (self.min_seconds <= self.target_seconds <= self.max_seconds):
            raise ValueError(
                "short_form platform length requires "
                "min_seconds <= target_seconds <= max_seconds"
            )
        return self


class ShortFormDynamicCountConfig(BaseModel):
    weak: tuple[int, int] = (4, 5)
    normal: tuple[int, int] = (6, 8)
    strong: tuple[int, int] = (9, 12)

    @model_validator(mode="after")
    def _validate(self):
        for label, bounds in self.model_dump().items():
            lo, hi = bounds
            if lo < 0 or hi < lo:
                raise ValueError(f"short_form.dynamic_count.{label} is invalid")
        return self


class CaptionFont(BaseModel):
    file: str
    family: str


class ShortFormProductionConfig(BaseModel):
    """Per-finished-film production defaults; publishing is configured separately."""

    min_count: int = Field(default=3, ge=1, le=20)
    max_count: int = Field(default=5, ge=1, le=20)
    target_count: int = Field(default=5, ge=1, le=20)
    min_seconds: int = Field(default=20, ge=1, le=60)
    max_seconds: int = Field(default=60, ge=1, le=60)
    target_seconds: int = Field(default=35, ge=1, le=60)
    # Owner decision 2026-11-26: the voice of a Short of these languages is approved by the owner before the Short is filmed.
    voice_approval_languages: list[str] = Field(default_factory=list)
    width: int = Field(default=1080, ge=1)
    height: int = Field(default=1920, ge=1)
    captions_burned_in: bool = True
    # Burned-in captions, in pixels of the 1080x1920 frame (libass is told the frame size, so
    # the numbers mean pixels): letter height, side margins and distance from the bottom edge.
    caption_font_px: int = Field(default=72, ge=20, le=200)
    caption_side_margin_px: int = Field(default=90, ge=0, le=400)
    caption_bottom_margin_px: int = Field(default=340, ge=0, le=900)
    default_visibility: Literal["private", "draft"] = "private"
    languages: list[str] = ["en", "de", "ar", "es", "it", "fr", "pt", "tr"]
    max_redos: int = Field(default=2, ge=0, le=2)
    max_cost_usd_per_case: float = Field(default=2.0, gt=0.0)
    # The ffmpeg/ffprobe builds to use, the first that exists (a Mac's keg-only ffmpeg-full has libass);
    # none of them there: the tool on PATH. FFMPEG_BIN / FFPROBE_BIN in the environment win over both.
    ffmpeg_candidates: list[str] = []
    ffprobe_candidates: list[str] = []
    # Font of the burned-in captions per language: the first file that exists (absolute, or relative to the
    # repository), with the family name libass asks for. The last entry of every language is a font that ships
    # with the repository, so a machine without the system fonts (CI, Linux) still has Persian/Arabic glyphs.
    caption_fonts: dict[str, list[CaptionFont]] = {}

    @model_validator(mode="after")
    def _validate(self):
        missing = [lang for lang in self.languages if not self.caption_fonts.get(lang)]
        if missing:
            raise ValueError(f"short_form.production.caption_fonts has no font for {missing}")
        if self.min_count > self.target_count or self.target_count > self.max_count:
            raise ValueError("short_form.production requires min_count <= target_count <= max_count")
        if self.min_seconds > self.target_seconds or self.target_seconds > self.max_seconds:
            raise ValueError("short_form.production requires min_seconds <= target_seconds <= max_seconds")
        if self.width != 1080 or self.height != 1920:
            raise ValueError("short_form.production is a vertical 1080x1920 profile")
        return self


class ShortFormTurnsConfig(BaseModel):
    """The two Shorts of a film: cut from the film's own takes (the narrator and the first-person turns of the people), closed by the narrator's line to the full film and the channel."""

    count: int = Field(default=2, ge=1, le=2)
    pool: int = Field(default=60, ge=2)                              # best-scored candidate sequences the pair is searched in
    narrator_turn_seconds: float = Field(default=3.0, gt=0)          # a narrator turn ends at the first sentence end after this many seconds
    narrator_gap_seconds: float = Field(default=0.8, gt=0)           # or at a pause this long between two subtitle cues
    min_gap_seconds: float = Field(default=90.0, ge=0)               # the two Shorts lie at least this far apart in the film
    max_word_overlap: float = Field(default=0.2, ge=0, le=1)         # shared share of the words of the two Shorts (Jaccard) above which they are the same moment
    opening_words: int = Field(default=4, ge=1)                      # the first words of the two Shorts must differ
    closing_gap_seconds: float = Field(default=0.35, ge=0)           # silence between the film's last take and the narrator's closing line
    closing: dict[str, str] = Field(default_factory=dict)            # the closing line per language ("{brand}" is the language's channel name)

    @model_validator(mode="after")
    def _closing(self):
        bad = [lang for lang, text in self.closing.items() if text.count("{brand}") != 1]
        if bad:
            raise ValueError(f"short_form.turns.closing must name the channel once ({{brand}}) in {bad}")
        return self


class ShortFormVoicedConfig(BaseModel):
    """What a Short shows: approved photographs with a woman's face, slowly pushed in, over the sound of the film's own takes."""

    picture_min_count: int = Field(default=3, ge=2, le=10)                   # fewest distinct pictures a Short needs; with fewer than the length asks for, each stays longer
    picture_seconds: float = Field(default=3.2, gt=0.5, le=10)               # how long one approved picture stays on screen
    zoom: float = Field(default=0.12, ge=0, le=0.5)                          # the slow push-in on each picture (share of its size over its time on screen)
    dim: float = Field(default=0.14, ge=0, le=0.6)                           # the pictures are a little darker, as in the film's opening
    picture_min_px: list[int] = [240, 240]                                   # the smallest approved photograph a Short may show (width, height)
    picture_skip_kinds: list[str] = ["document", "composite"]               # kinds of picture a Short does not show
    other_photo_case_ids: list[int] = Field(default_factory=list)            # cases whose Shorts may fill up with approved photographs without a woman's face when too few have one (owner, 2026-11-29: case 446)
    sharp_px: int = Field(default=1100, ge=100)                              # a photograph whose cut (around the face) is at least this tall fills the frame; a smaller one is shown whole over a blurred copy of itself
    blur: int = Field(default=38, ge=0, le=200)
    face_checks_max: int = Field(default=60, ge=1, le=300)                   # most photographs of a case looked at (vision check) to find the ones with a woman's face

class ShortFormConfig(BaseModel):
    production: ShortFormProductionConfig = Field(default_factory=ShortFormProductionConfig)
    voiced: ShortFormVoicedConfig = Field(default_factory=ShortFormVoicedConfig)
    turns: ShortFormTurnsConfig = Field(default_factory=ShortFormTurnsConfig)
    candidate_multiplier: float = Field(default=1.75, gt=0.0, le=10.0)
    publish_target: int = Field(default=8, ge=0, le=20)
    distribution: dict[str, ShortFormPlatformConfig] = Field(default_factory=lambda: {
        "youtube_short": ShortFormPlatformConfig(
            enabled=True, count=5, min_seconds=20, target_seconds=35, max_seconds=60
        ),
        "instagram_reel": ShortFormPlatformConfig(
            enabled=True, count=6, min_seconds=20, target_seconds=30, max_seconds=45
        ),
        "facebook_reel": ShortFormPlatformConfig(
            enabled=True, count=5, min_seconds=25, target_seconds=35, max_seconds=60
        ),
        "tiktok_video": ShortFormPlatformConfig(
            enabled=True, count=8, min_seconds=15, target_seconds=28, max_seconds=45
        ),
    })
    hard_max_seconds: int = Field(default=60, ge=1, le=60)
    dynamic_count: ShortFormDynamicCountConfig = Field(
        default_factory=ShortFormDynamicCountConfig
    )
    release_window_days: tuple[int, int] = (10, 14)
    learning_min_published_shorts: int = Field(default=30, ge=1)
    learning_min_episodes: int = Field(default=5, ge=1)

    @model_validator(mode="after")
    def _validate(self):
        enabled = [p for p in self.distribution.values() if p.enabled]
        if not enabled:
            raise ValueError("short_form requires at least one enabled platform")
        for name, platform in self.distribution.items():
            if platform.max_seconds > self.hard_max_seconds:
                raise ValueError(
                    f"short_form.distribution.{name}.max_seconds exceeds hard_max_seconds"
                )
        lo, hi = self.release_window_days
        if lo <= 0 or hi < lo:
            raise ValueError("short_form.release_window_days must be positive ascending bounds")
        missing = [lang for lang in self.production.languages if lang not in self.turns.closing]
        if missing:
            raise ValueError(f"short_form.turns.closing has no text for {missing}")
        if self.turns.count != self.production.target_count:
            raise ValueError("short_form.turns.count must equal short_form.production.target_count")
        return self

    def candidate_count(self) -> int:
        max_count = max(
            p.count for p in self.distribution.values() if p.enabled
        )
        return round(max_count * self.candidate_multiplier)


class ArtifactsConfig(BaseModel):
    shadow_mode: bool = False


class AIConfig(BaseModel):
    production_policies: ProductionPolicies
    providers: ProviderSelection
    generation_failover: GenerationFailoverConfig | None = None
    research_providers: dict[str, ResearchProviderSection]
    generation_providers: dict[str, GenerationProviderSection]
    generation: dict[str, GenerationSettings]
    agents: dict[str, AgentDef] = Field(default_factory=dict)
    story: StoryConfig
    story_quality: StoryQualityConfig = Field(default_factory=lambda: StoryQualityConfig(
        minimum_grounding_score=0.85,
        max_unsupported_claims=2,
        max_grounding_repair_iterations=1,
        consistency_max_high_severity=0,
        disputed_confidence_threshold=0.7,
    ))
    language_quality: dict[str, LanguageQualityConfig] = {}
    multilingual: MultilingualConfig = Field(default_factory=MultilingualConfig)
    language_pipeline: LanguagePipelineConfig
    video_rights: VideoRightsConfig
    youtube_clips: YouTubeClipsConfig = Field(default_factory=YouTubeClipsConfig)
    youtube_frames: YouTubeFramesConfig = Field(default_factory=YouTubeFramesConfig)
    cost_control: CostControlConfig
    budget: BudgetConfig = Field(default_factory=BudgetConfig)
    discovery: DiscoveryPolicies = Field(default_factory=DiscoveryPolicies)
    research_depth: ResearchDepthConfig
    source_chunking: SourceChunkingConfig
    evidence_strength: EvidenceStrengthConfig
    follow_up_research: FollowUpResearchConfig
    research: ResearchConfig
    search_engine: SearchEngineConfig
    youtube_research: YouTubeResearchConfig
    youtube_data_api: YouTubeDataAPIConfig = Field(default_factory=YouTubeDataAPIConfig)
    official_sources: OfficialSourcesConfig = Field(default_factory=OfficialSourcesConfig)
    evidence_selection: EvidenceSelectionConfig
    transcript_ingestion: TranscriptIngestionConfig
    transcript_chunking: TranscriptChunkingConfig
    transcript_quality: TranscriptQualityConfig
    transcript_value: TranscriptValueConfig
    claim_clustering: ClaimClusteringConfig
    story_plan: StoryPlanConfig
    stage_direction: StageDirectionConfig
    host_looks: HostLooksConfig
    writer_metrics: WriterMetricsConfig
    embeddings: EmbeddingsConfig
    source_independence: SourceIndependenceConfig
    similarity: SimilarityConfig
    review_independence: ReviewIndependenceConfig = Field(
        default_factory=ReviewIndependenceConfig
    )
    voice_blocks: VoiceBlocksConfig = Field(default_factory=VoiceBlocksConfig)
    voice: VoiceConfig = Field(default_factory=VoiceConfig)
    asr_check: ASRCheckConfig = Field(default_factory=ASRCheckConfig)
    loudness: LoudnessConfig = Field(default_factory=LoudnessConfig)
    dynamic_eq: DynamicEQConfig = Field(default_factory=DynamicEQConfig)
    blueprint: BlueprintConfig = Field(default_factory=BlueprintConfig)
    performance: PerformanceConfig = Field(default_factory=PerformanceConfig)
    spoken: SpokenConfig = Field(default_factory=SpokenConfig)
    native_writer: NativeWriterConfig | None = None
    native_corrections: dict[str, list[NativeCorrection]] = {}
    audio_direction: AudioDirectionConfig = Field(default_factory=AudioDirectionConfig)
    host: HostConfig
    channels: dict[str, ChannelConfig] = {}
    avatar: AvatarConfig = Field(default_factory=AvatarConfig)
    studio: StudioConfig = Field(default_factory=StudioConfig)
    music_library: MusicLibraryConfig = Field(default_factory=MusicLibraryConfig)
    documentary: DocumentaryConfig = Field(default_factory=DocumentaryConfig)
    visual_search: VisualSearchConfig = Field(default_factory=VisualSearchConfig)
    entity_dossier: EntityDossierConfig = Field(default_factory=EntityDossierConfig)
    coverage: CoverageConfig = Field(default_factory=CoverageConfig)
    storage_budget: StorageBudgetConfig = Field(default_factory=StorageBudgetConfig)
    limits: LimitsConfig | None = None
    zoom_map: ZoomMapConfig | None = None
    graphics: GraphicsConfig | None = None
    branding: BrandingConfig | None = None
    engagement: EngagementConfig | None = None
    drawing: DrawingConfig | None = None
    opening_block: OpeningBlockConfig | None = None
    covers: CoversConfig | None = None
    tags: TagsConfig | None = None
    description: DescriptionConfig | None = None
    short_clips: ShortClipsConfig | None = None
    outro: OutroConfig | None = None
    audiodrama: AudioDramaConfig | None = None
    monitoring: MonitoringConfig | None = None
    main_visual_planner: MainVisualPlannerConfig | None = None
    fill_ways: FillWaysConfig = Field(default_factory=FillWaysConfig)
    shorts_host_led: HostLedShortsConfig = Field(default_factory=HostLedShortsConfig)
    visual_verification: VisualVerificationConfig = Field(
        default_factory=VisualVerificationConfig)
    video_audit: VideoAuditConfig = Field(default_factory=VideoAuditConfig)
    names: NamesConfig = Field(default_factory=NamesConfig)
    semantic_review: SemanticReviewConfig = Field(default_factory=SemanticReviewConfig)
    chapters: ChaptersConfig = Field(default_factory=ChaptersConfig)
    detective_board: DetectiveBoardConfig = Field(default_factory=DetectiveBoardConfig)
    detective_toolkit: DetectiveToolkitConfig = Field(default_factory=DetectiveToolkitConfig)
    autopilot: AutopilotConfig | None = None
    orchestrator: OrchestratorConfig | None = None
    rights: RightsConfig = Field(default_factory=RightsConfig)
    motion: MotionConfig = Field(default_factory=MotionConfig)
    maps: MapsConfig = Field(default_factory=MapsConfig)
    attention: AttentionConfig = Field(default_factory=AttentionConfig)
    render: RenderConfig = Field(default_factory=RenderConfig)
    voice_performance: VoicePerformanceConfig = Field(default_factory=VoicePerformanceConfig)
    concurrency: ConcurrencyConfig = Field(default_factory=ConcurrencyConfig)
    short_form: ShortFormConfig = Field(default_factory=ShortFormConfig)
    documentary_critics: DocumentaryCriticsConfig = Field(
        default_factory=DocumentaryCriticsConfig)
    case_selection: CaseSelectionConfig = Field(default_factory=CaseSelectionConfig)
    case_monitor: CaseMonitorConfig = Field(default_factory=CaseMonitorConfig)
    youtube_metadata: YouTubeMetadataConfig = Field(default_factory=YouTubeMetadataConfig)
    video_identity: VideoIdentityConfig = Field(default_factory=VideoIdentityConfig)
    case_naming: CaseNamingConfig = Field(default_factory=CaseNamingConfig)
    creative_pack: CreativePackConfig
    thumbnail: ThumbnailConfig = Field(default_factory=ThumbnailConfig)
    opening: OpeningConfig = Field(default_factory=OpeningConfig)
    visual_direction: VisualDirectionConfig = Field(default_factory=VisualDirectionConfig)
    footage: FootageConfig = Field(default_factory=FootageConfig)
    artifacts: ArtifactsConfig = Field(default_factory=ArtifactsConfig)

    @model_validator(mode="after")
    def _validate(self):
        if self.providers.research not in self.research_providers:
            raise ValueError(
                f"providers.research={self.providers.research!r} has no entry "
                "in research_providers"
            )
        if self.providers.generation not in self.generation_providers:
            raise ValueError(
                f"providers.generation={self.providers.generation!r} has no entry "
                "in generation_providers"
            )
        if self.research.provider != self.providers.research:
            raise ValueError(
                f"research.provider={self.research.provider!r} does not match "
                f"providers.research={self.providers.research!r}"
            )
        missing = REQUIRED_ROLES - set(self.generation)
        if missing:
            raise ValueError(f"generation settings missing roles: {sorted(missing)}")
        unknown = set(self.generation) - REQUIRED_ROLES
        if unknown:
            raise ValueError(f"generation settings define unknown roles: {sorted(unknown)}")
        rp = self.research_provider()
        if rp.type == "llm":
            # Capability-vs-routing check (Part 20): roles that must
            # search or fetch the web need the capability on the routed
            # RESEARCH model or one of its configured fallbacks.
            for role in _WEB_SEARCH_ROLES:
                self._require_capability(rp, role, "web_search")
            for role in _WEB_FETCH_ROLES:
                self._require_capability(rp, role, "web_fetch")
        self._validate_review_independence()
        self._validate_native_writer()
        self._validate_language_agents()
        self._validate_host_voice_style()
        gp = self.generation_provider()
        for role in VISION_ROLES:
            model = gp.models[gp.routing[role]]
            if not gp.capabilities.get(model, ModelCapabilities()).vision:
                raise ValueError(
                    f"role {role!r} sends images but its model {model!r} has "
                    "no vision capability"
                )
        unknown_styles = set(self.performance.style_for_intent.values()) - set(self.voice.styles)
        if unknown_styles:
            raise ValueError(
                f"performance.style_for_intent uses unknown voice styles: {sorted(unknown_styles)}"
            )
        return self

    def _validate_host_voice_style(self) -> None:
        if self.host.voice_style not in self.voice.styles:
            raise ValueError(f"host.voice_style {self.host.voice_style!r} is not in voice.styles")

    def _validate_language_agents(self) -> None:
        lp = self.language_pipeline
        named = {a for entry in lp.language_agents.values()
                 for a in (entry.rewrite, entry.inspect, entry.final, entry.length_correction, entry.fidelity)
                 if a}
        unknown = named - set(self.agents)
        if unknown:
            raise ValueError(f"language_pipeline names agents that are not defined: {sorted(unknown)}")
        styled = {a for table in lp.narrative_styles.values() for pair in table.items() for a in pair}
        if styled - set(self.agents):
            raise ValueError(f"language_pipeline.narrative_styles names agents that are not defined: {sorted(styled - set(self.agents))}")
        if lp.default_narrative_style not in lp.narrative_styles:
            raise ValueError(f"language_pipeline.default_narrative_style {lp.default_narrative_style!r} is not in narrative_styles")
        languages = set(self.multilingual.producible_languages)
        for table in ("language_agents", "language_stages"):
            entries = set(getattr(lp, table))
            if entries != languages:
                raise ValueError(
                    f"language_pipeline.{table} must have exactly one entry per producible language "
                    f"{sorted(languages)}; missing {sorted(languages - entries)}, "
                    f"unknown {sorted(entries - languages)}")
        for language, stage in lp.language_stages.items():
            if (stage.source == "draft") != (language == lp.draft_language):
                raise ValueError(
                    f"language_pipeline.language_stages.{language}.source must be 'draft' for the draft "
                    f"language ({lp.draft_language}) and 'english_final' for every other language")
            if stage.check == "fidelity" and not lp.language_agents[language].fidelity:
                raise ValueError(f"language_pipeline.language_agents.{language} needs a fidelity agent")

    def _validate_native_writer(self) -> None:
        nw = self.native_writer
        if nw is None:
            raise RuntimeError("config/parameters/native_writer.json is missing")
        for language, rows in self.native_corrections.items():
            if language not in self.spoken.languages:
                raise ValueError(f"native_corrections has an unknown language {language!r}")
            bad = sorted({r.kind for r in rows} - set(nw.kinds))
            if bad:
                raise ValueError(f"native_corrections.{language} uses unknown kinds {bad}; native_writer.kinds are {nw.kinds}")

    def _validate_review_independence(self) -> None:
        ri = self.review_independence
        if not ri.enabled:
            return
        gp = self.generation_provider()
        groups = ri.all_groups()
        listed = {r for g in groups for r in [*g.authors, *g.reviewers]}
        unknown = listed - set(gp.routing)
        if unknown:
            raise ValueError(
                f"review_independence lists unknown roles: {sorted(unknown)}"
            )
        all_authors = {a for g in groups for a in g.authors}
        both = all_authors & ri.all_reviewers()
        if both:
            raise ValueError(
                f"roles cannot be both author and reviewer: {sorted(both)}"
            )
        for alias, chain in ri.reviewer_fallbacks.items():
            for a in [alias, *chain]:
                if a not in gp.models:
                    raise ValueError(
                        f"review_independence.reviewer_fallbacks uses unknown "
                        f"alias {a!r}"
                    )
        for g in groups:
            if g.same_model_allowed:
                continue
            author_models = {gp.models[gp.routing[r]] for r in g.authors}
            for role in g.reviewers:
                model = gp.models[gp.routing[role]]
                if model in author_models:
                    raise ValueError(
                        f"reviewer role {role!r} routes to {model!r}, which also "
                        "writes the narration it would judge"
                    )

    @staticmethod
    def _require_capability(
        provider: "ResearchProviderSection", role: str, cap: str
    ) -> None:
        alias = provider.routing[role]
        chain = [alias] + provider.fallbacks.get(alias, [])
        if not any(
            getattr(
                provider.capabilities.get(
                    provider.models[a], ModelCapabilities()
                ),
                cap,
            )
            != "none"
            for a in chain
        ):
            raise ValueError(
                f"role {role!r} requires {cap} capability but neither "
                f"its model nor its fallbacks support it (chain: {chain})"
            )

    # ------------------------------------------------------------------
    # Provider lookups
    # ------------------------------------------------------------------

    def research_provider(self) -> ResearchProviderSection:
        return self.research_providers[self.providers.research]

    def generation_provider(self) -> GenerationProviderSection:
        return self.generation_providers[self.providers.generation]

    # ------------------------------------------------------------------
    # Role-based lookups used by agents — provider-aware (Part 3):
    # web-retrieval roles resolve through the research provider, all
    # other roles through the generation provider. Agents never choose.
    # ------------------------------------------------------------------

    @staticmethod
    def provider_for_role(role: str) -> str:
        """Which provider family owns a role: 'research' or 'generation'."""
        return "research" if role in RESEARCH_ROLES else "generation"

    def _section_for_role(self, role: str):
        """The provider section (research or generation) owning a role."""
        if self.provider_for_role(role) == "research":
            return self.research_provider()
        return self.generation_provider()

    def alias_for(self, role: str) -> str:
        section = self._section_for_role(role)
        try:
            return section.routing[role]
        except KeyError:
            raise KeyError(
                f"Unknown {self.provider_for_role(role)} role: {role!r}"
            ) from None

    def prompt_of(self, agent: str) -> str:
        """The prompt file of an agent that has one (agents that only call a model have none)."""
        name = self.agents[agent].prompt
        if not name:
            raise KeyError(f"agent {agent} has no prompt")
        return name

    def mvp(self) -> MainVisualPlannerConfig:
        """The Main Visual Planner's settings (config/parameters/main_visual_planner.json)."""
        if self.main_visual_planner is None:
            raise RuntimeError("config/parameters/main_visual_planner.json is missing")
        return self.main_visual_planner

    def native_writer_settings(self) -> NativeWriterConfig:
        """The native editor (config/parameters/native_writer.json)."""
        if self.native_writer is None:
            raise RuntimeError("config/parameters/native_writer.json is missing")
        return self.native_writer

    def audiodrama_settings(self) -> AudioDramaConfig:
        """The audio drama (config/parameters/audiodrama.json)."""
        if self.audiodrama is None:
            raise RuntimeError("config/parameters/audiodrama.json is missing")
        return self.audiodrama

    def outro_settings(self) -> OutroConfig:
        """The film's ending (config/parameters/outro.json)."""
        if self.outro is None:
            raise RuntimeError("config/parameters/outro.json is missing")
        return self.outro

    def short_clips_settings(self) -> ShortClipsConfig:
        """The short clips of a film (config/parameters/short_clips.json)."""
        if self.short_clips is None:
            raise RuntimeError("config/parameters/short_clips.json is missing")
        return self.short_clips

    def description_settings(self) -> DescriptionConfig:
        """The YouTube description of a film (config/parameters/description.json)."""
        if self.description is None:
            raise RuntimeError("config/parameters/description.json is missing")
        return self.description

    def tags_settings(self) -> TagsConfig:
        """The YouTube tags of a film (config/parameters/tags.json)."""
        if self.tags is None:
            raise RuntimeError("config/parameters/tags.json is missing")
        return self.tags

    def covers_settings(self) -> CoversConfig:
        """The covers of a film (config/parameters/covers.json)."""
        if self.covers is None:
            raise RuntimeError("config/parameters/covers.json is missing")
        return self.covers

    def opening_block_settings(self) -> OpeningBlockConfig:
        """The film's opening block (config/parameters/opening_block.json)."""
        if self.opening_block is None:
            raise RuntimeError("config/parameters/opening_block.json is missing")
        return self.opening_block

    def drawing_settings(self) -> DrawingConfig:
        """The pencil drawing's settings (config/parameters/drawing.json)."""
        if self.drawing is None:
            raise RuntimeError("config/parameters/drawing.json is missing")
        return self.drawing

    def engagement_settings(self) -> EngagementConfig:
        """The fixed subscribe call-to-action of every film (config/parameters/engagement.json)."""
        if self.engagement is None:
            raise RuntimeError("config/parameters/engagement.json is missing")
        return self.engagement

    def branding_settings(self) -> BrandingConfig:
        """The channel logo's settings (config/parameters/branding.json)."""
        if self.branding is None:
            raise RuntimeError("config/parameters/branding.json is missing")
        return self.branding

    def monitoring_settings(self) -> MonitoringConfig:
        """What the Monitoring tab watches (config/parameters/monitoring.json)."""
        if self.monitoring is None:
            raise RuntimeError("config/parameters/monitoring.json is missing")
        return self.monitoring

    def graphics_settings(self) -> GraphicsConfig:
        """The code-made graphics' settings (config/parameters/graphics.json)."""
        if self.graphics is None:
            raise RuntimeError("config/parameters/graphics.json is missing")
        return self.graphics

    def zoom(self) -> ZoomMapConfig:
        """The zoom-in map's settings (config/parameters/zoom_map.json)."""
        if self.zoom_map is None:
            raise RuntimeError("config/parameters/zoom_map.json is missing")
        return self.zoom_map

    def limits_settings(self) -> LimitsConfig:
        """The volume and retry limits (config/parameters/limits.json)."""
        if self.limits is None:
            raise RuntimeError("config/parameters/limits.json is missing")
        return self.limits

    def orchestrator_settings(self) -> OrchestratorConfig:
        """The orchestrator's limits (config/parameters/orchestrator.json)."""
        if self.orchestrator is None:
            raise RuntimeError("config/parameters/orchestrator.json is missing")
        return self.orchestrator

    def autopilot_settings(self) -> AutopilotConfig:
        """The Start button's settings (config/parameters/autopilot.json)."""
        if self.autopilot is None:
            raise RuntimeError("config/parameters/autopilot.json is missing")
        return self.autopilot

    def listens_after_voice(self, language: str) -> bool:
        """Whether a voiced block of this language is checked by speech-to-text afterwards (with retakes). A semantically reviewed language is judged
        by a model that listens to the audio itself: the speech-to-text check does not apply to it."""
        return language not in self.semantic_review.languages

    def model_for(self, role: str) -> str:
        """The concrete model ID assigned to a logical role, resolved
        on the provider that owns the role."""
        section = self._section_for_role(role)
        return section.models[self.alias_for(role)]

    def fallback_models_for(self, role: str) -> list[str]:
        """Ordered fallback model IDs within the OWNING provider only —
        there is deliberately no cross-provider fallback (Part 13/14)."""
        section = self._section_for_role(role)
        alias = self.alias_for(role)
        chain = section.fallbacks.get(alias) or []
        ri = self.review_independence
        if ri.enabled and role in ri.all_reviewers():
            # A reviewer never falls back to a model that writes the
            # narration it judges — a rate limit must not turn a critic
            # into the author grading its own text.
            chain = ri.reviewer_fallbacks.get(alias, chain)
            gp = self.generation_provider()
            authors = {gp.models[gp.routing[r]] for r in ri.authors_judged_by(role)}
            primary = section.models[alias]
            out: list[str] = []
            for a in chain:
                m = section.models[a]
                if a != alias and m != primary and m not in authors and m not in out:
                    out.append(m)
            return out
        if ri.enabled and ri.strict_reviewers_of(role):
            gp = self.generation_provider()
            critics = {gp.models[gp.routing[r]]
                       for r in ri.strict_reviewers_of(role)}
            return [section.models[a] for a in chain
                    if a != alias and section.models[a] not in critics]
        return [section.models[a] for a in chain if a != alias]

    def generation_for(self, role: str) -> GenerationSettings:
        try:
            return self.generation[role]
        except KeyError:
            raise KeyError(f"No generation settings for role: {role!r}") from None

    def capabilities_of(
        self, model: str, *, role: str | None = None
    ) -> ModelCapabilities:
        """Declared capabilities for a concrete model ID, resolved on the
        provider that owns it — the same model ID may exist on both
        providers with different declared capabilities."""
        if role is not None:
            section = self._section_for_role(role)
        else:
            section = (
                self.research_provider()
                if model in set(self.research_provider().capabilities)
                else self.generation_provider()
            )
        return section.capabilities.get(model) or ModelCapabilities()

    def language_quality_for(self, language: str) -> LanguageQualityConfig | None:
        return self.language_quality.get(language)

    def words_per_minute_for(self, language: str) -> int:
        """Per-language narration rate."""
        return self.language_pipeline.words_per_minute_for(language)


def config_files(config_dir: Path = CONFIG_DIR) -> list[Path]:
    return [config_dir / f for f in CONFIG_FILES] + sorted((config_dir / PARAMETER_DIR).glob("*.json"))


def _merge(into: dict, add: dict, where: str, source: Path) -> None:
    for key, value in add.items():
        if key not in into:
            into[key] = value
        elif isinstance(into[key], dict) and isinstance(value, dict):
            _merge(into[key], value, f"{where}{key}.", source)
        else:
            raise RuntimeError(f"config key {where}{key} is defined twice (again in {source.name})")


def load_raw_config(config_dir: Path = CONFIG_DIR) -> dict:
    """All layers merged into one dict. A key may be split over files only
    at dict level; defining the same value twice is an error."""
    raw: dict = {}
    for f in config_files(config_dir):
        try:
            part = json.loads(f.read_text(encoding="utf-8"))
        except FileNotFoundError:
            raise RuntimeError(f"AI config file not found: {f}") from None
        except json.JSONDecodeError as e:
            raise RuntimeError(f"AI config file {f.name} is not valid JSON: {e}") from e
        _merge(raw, part, "", f)
    return raw


def load_ai_config(config_dir: Path = CONFIG_DIR) -> AIConfig:
    return AIConfig.model_validate(load_raw_config(config_dir))


ai_config = load_ai_config()


def _schema_node(schema: dict, root: dict) -> dict:
    ref = schema.get("$ref")
    if not ref:
        return schema
    return root.get("$defs", {}).get(ref.rsplit("/", 1)[-1], {})


def _unknown_keys(value: object, schema: dict, root: dict, path: str) -> list[str]:
    """Return JSON keys not represented by the typed configuration schema.

    Maps such as agents, channels and model aliases intentionally have dynamic
    keys; their values are checked against the declared value schema instead.
    """
    if not isinstance(value, dict):
        return []
    schema = _schema_node(schema, root)
    properties = schema.get("properties")
    if isinstance(properties, dict):
        out: list[str] = []
        for key, child in value.items():
            child_path = f"{path}.{key}" if path else key
            if key not in properties:
                out.append(child_path)
            else:
                out.extend(_unknown_keys(child, properties[key], root, child_path))
        return out
    additional = schema.get("additionalProperties")
    if isinstance(additional, dict):
        out = []
        for key, child in value.items():
            child_path = f"{path}.{key}" if path else key
            out.extend(_unknown_keys(child, additional, root, child_path))
        return out
    return []


def unknown_config_keys(config_dir: Path = CONFIG_DIR) -> list[str]:
    """List unknown JSON keys without making startup fail."""
    schema = AIConfig.model_json_schema()
    out: list[str] = []
    for source in config_files(config_dir):
        data = json.loads(source.read_text(encoding="utf-8"))
        for key in _unknown_keys(data, schema, schema, ""):
            out.append(f"{source.name}:{key}")
    return sorted(out)


def unknown_truecrime_env_vars(raw: dict | None = None) -> list[str]:
    """List configured-prefix environment variables with no known consumer."""
    from app.core.env import known_environment_names

    raw = raw or load_raw_config()
    known = {name.upper() for name in known_environment_names()}

    def walk(value: object, key: str = "") -> None:
        if isinstance(value, dict):
            for child_key, child in value.items():
                walk(child, child_key)
        elif isinstance(value, str) and key.endswith("_env"):
            known.add(value.upper())

    walk(raw)
    return sorted(
        name for name in os.environ
        if name.upper().startswith("TRUECRIME_") and name.upper() not in known
    )


def warn_unknown_configuration() -> None:
    """Log configuration drift while retaining permissive startup behavior."""
    log = logging.getLogger(__name__)
    unknown_json = unknown_config_keys()
    unknown_env = unknown_truecrime_env_vars()
    if unknown_json:
        log.warning("Unknown AI config keys (ignored): %s", ", ".join(unknown_json))
    if unknown_env:
        for name in unknown_env:
            log.warning("Environment variable %s is unused, remove it.", name)


warn_unknown_configuration()


def save_dynamic_eq(cfg: DynamicEQConfig) -> DynamicEQConfig:
    """Persist the dynamic_eq section into the layer file that holds it and
    make it effective immediately (the running process keeps its other
    sections). Atomic: a crash mid-write can never corrupt the file."""
    for f in config_files(CONFIG_DIR):
        raw = json.loads(f.read_text(encoding="utf-8"))
        if "dynamic_eq" in raw:
            raw["dynamic_eq"] = cfg.model_dump(mode="json")
            tmp = f.with_suffix(".tmp")
            tmp.write_text(json.dumps(raw, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            tmp.replace(f)
            break
    else:
        raise RuntimeError("no config file holds the dynamic_eq section")
    ai_config.dynamic_eq = cfg
    return cfg
