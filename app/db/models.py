import json
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Float,
    ForeignKey,
    Index,
    Integer,
    Sequence,
    String,
    Text,
    UniqueConstraint,
    event,
    false,
    select,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship, validates
from sqlalchemy.sql import expression

from app.db.base import Base
from app.db.types import UTCDateTime
from app.utils import new_case_uid, utc_now


def _default_narrative_style() -> str:
    from app.core.ai_config import ai_config

    return ai_config.language_pipeline.default_narrative_style


class Case(Base):
    __tablename__ = "cases"
    # One public identity per case (was created ad hoc at runtime by identity/titles.py).
    __table_args__ = (Index("ux_cases_case_uid", "case_uid", unique=True),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    canonical_title: Mapped[str] = mapped_column(String(500), index=True)
    slug: Mapped[str] = mapped_column(String(500), unique=True, index=True)
    # Stable technical identity, independent of any public title.
    case_uid: Mapped[str | None] = mapped_column(String(20), nullable=True, index=True)
    status: Mapped[str] = mapped_column(String(50), default="new")
    language: Mapped[str] = mapped_column(String(20), default="fa")
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)
    # How the case's English story is told (config language_pipeline.narrative_styles); a case made before styles existed is "documentary".
    narrative_style: Mapped[str] = mapped_column(String(30), default=lambda: _default_narrative_style(), server_default="documentary")
    # Whether the real-world case is solved — first-class, never only
    # text in research notes: SOLVED | UNSOLVED | UNKNOWN | STATUS_UNDER_REVIEW.
    # History of every change: CaseStatusHistory.
    resolution_status: Mapped[str] = mapped_column(String(30), default="UNKNOWN", index=True)
    resolution_confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    resolution_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    resolution_checked_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    # Identity of the real-world incident (duplicate detection).
    aliases_json: Mapped[str] = mapped_column(Text, default="[]")
    people_json: Mapped[str] = mapped_column(Text, default="[]")
    location: Mapped[str | None] = mapped_column(String(300), nullable=True)
    country: Mapped[str | None] = mapped_column(String(80), nullable=True)
    incident_date: Mapped[str | None] = mapped_column(String(40), nullable=True)
    latest_development_date: Mapped[str | None] = mapped_column(String(40), nullable=True)
    identifiers_json: Mapped[str] = mapped_column(Text, default="[]")
    # discovery | manual | follow_up
    origin: Mapped[str | None] = mapped_column(String(30), nullable=True)
    # Null means "use the configured default" (ai_config.budget.total_cap_eur,
    # read live at check-time by app.services.budget._cap) — never a hardcoded
    # value baked in at creation, or raising the configured default later
    # would silently not apply to any case created before that change.
    total_cost_cap_eur: Mapped[float | None] = mapped_column(Float, nullable=True, default=None)
    # Null means the configured film-length limit (documentary.max_film_minutes); a number is this case's own ceiling
    # (the owner's order for a story that needs more than the default): `app.documentary.film_length.max_minutes`.
    film_max_minutes: Mapped[float | None] = mapped_column(Float, nullable=True, default=None)
    # "with_opening" is the film with the opening block (hook) and the logo at its start; "story_only" starts with the story (`app.documentary.film_variant`).
    film_variant: Mapped[str] = mapped_column(String(20), nullable=False, default="with_opening", server_default="with_opening")
    # Ledger spend already behind the owner's last "reset to 0": the ledger rows stay as
    # history, and the cap is measured against spend recorded after this amount.
    budget_spend_baseline_eur: Mapped[float] = mapped_column(Float, nullable=False, default=0.0,
                                                             server_default="0")
    budget_stop_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Set when the owner archives the case; a case whose shorts are all published is archived
    # without it (app.lifecycle.case_archive).
    archived_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    # Case controls: None/"running" | "pausing" | "paused" | "stopped" | "trashed". Workers
    # read this at every claim and stage boundary — persisted here so a pause survives a
    # restart (app/services/case_control.py).
    control_state: Mapped[str | None] = mapped_column(String(20), nullable=True, index=True)
    paused_languages_json: Mapped[str] = mapped_column(Text, default="[]")
    # Soft-delete ("stop and delete"): the case sits in the trash until purge_after, then the
    # cleanup pass removes rows and media (case_control.purge_expired_trash).
    trashed_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    purge_after: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)

    sources = relationship("Source", back_populates="case", cascade="all, delete-orphan")
    facts = relationship("Fact", back_populates="case", cascade="all, delete-orphan")
    contradictions = relationship("Contradiction", back_populates="case", cascade="all, delete-orphan")
    stories = relationship("StoryVersion", back_populates="case", cascade="all, delete-orphan")
    original_media_segments = relationship(
        "OriginalMediaSegment", back_populates="case", cascade="all, delete-orphan"
    )
    reveal_graphs = relationship(
        "RevealGraph", back_populates="case", cascade="all, delete-orphan"
    )
    epistemic_contract_sets = relationship(
        "EpistemicContractSet", back_populates="case", cascade="all, delete-orphan"
    )


@event.listens_for(Case, "before_insert")
def _assign_case_uid(_mapper, connection, case) -> None:
    """Every new case gets a case_uid that no other case has (retry on the
    rare collision of the 6-hex id)."""
    uid = case.case_uid or new_case_uid()
    for _ in range(50):
        taken = connection.execute(select(Case.id).where(Case.case_uid == uid)).first()
        if not taken:
            break
        uid = new_case_uid()
    case.case_uid = uid


class Source(Base):
    __tablename__ = "sources"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id"), index=True)

    title: Mapped[str] = mapped_column(String(1000))
    url: Mapped[str] = mapped_column(Text)
    source_type: Mapped[str] = mapped_column(String(100))
    language: Mapped[str] = mapped_column(String(20), default="unknown")
    publisher: Mapped[str | None] = mapped_column(String(500), nullable=True)

    raw_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    reliability_score: Mapped[float] = mapped_column(Float, default=0.5)
    is_authorized_text: Mapped[bool] = mapped_column(Boolean, default=False)

    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    summary_en: Mapped[str | None] = mapped_column(Text, nullable=True)
    content_status: Mapped[str] = mapped_column(String(30), default="summary_only")
    value_flags: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_family: Mapped[str | None] = mapped_column(String(300), nullable=True)
    retrieval_method: Mapped[str | None] = mapped_column(String(50), nullable=True)
    retrieval_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    published_at: Mapped[str | None] = mapped_column(String(80), nullable=True)
    retrieved_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    research_provider: Mapped[str | None] = mapped_column(String(50), nullable=True)
    external_reference: Mapped[str | None] = mapped_column(String(500), nullable=True)
    # Language is measured, not trusted: declared = model-reported,
    # detected = deterministic detector output; `language` stays the
    # effective value used for normalization routing.
    declared_language: Mapped[str | None] = mapped_column(String(20), nullable=True)
    detected_language: Mapped[str | None] = mapped_column(String(20), nullable=True)
    language_confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    language_detection_method: Mapped[str | None] = mapped_column(String(40), nullable=True)
    status: Mapped[str] = mapped_column(String(50), default="active")
    # Part 2(e) item 1: why fact extraction skipped this source (no
    # case-specific content, a near-duplicate/syndicated copy of another
    # source, or ranked below the per-case extraction limit). Null means
    # it was (or will be) sent to the extractor.
    extraction_skip_reason: Mapped[str | None] = mapped_column(Text, nullable=True)

    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)
    case = relationship("Case", back_populates="sources")
    chunks = relationship(
        "SourceChunk", back_populates="source", cascade="all, delete-orphan"
    )


class SourceChunk(Base):
    __tablename__ = "source_chunks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source_id: Mapped[int] = mapped_column(ForeignKey("sources.id"), index=True)
    chunk_index: Mapped[int] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(Text)
    token_count: Mapped[int] = mapped_column(Integer, default=0)
    section_title: Mapped[str | None] = mapped_column(String(500), nullable=True)
    page_or_location: Mapped[str | None] = mapped_column(String(200), nullable=True)
    content_hash: Mapped[str] = mapped_column(String(64), index=True)
    language: Mapped[str] = mapped_column(String(20), default="unknown")

    source = relationship("Source", back_populates="chunks")


class Fact(Base):
    __tablename__ = "facts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id"), index=True)

    claim: Mapped[str] = mapped_column(Text)  # canonical English representation
    original_claim: Mapped[str | None] = mapped_column(Text, nullable=True)
    original_language: Mapped[str] = mapped_column(String(20), default="en")
    category: Mapped[str] = mapped_column(String(100), default="general")
    confidence: Mapped[float] = mapped_column(Float, default=0.5)
    source_ids_json: Mapped[str] = mapped_column(Text, default="[]")
    disputed: Mapped[bool] = mapped_column(Boolean, default=False)
    event_date: Mapped[str | None] = mapped_column(String(40), nullable=True)
    narrative_value: Mapped[str | None] = mapped_column(String(40), nullable=True)
    evidence_strength: Mapped[str | None] = mapped_column(String(40), nullable=True)
    supporting_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    chunk_ids_json: Mapped[str] = mapped_column(Text, default="[]")
    transcript_claim_ids_json: Mapped[str] = mapped_column(Text, default="[]")
    quote_status: Mapped[str | None] = mapped_column(String(40), nullable=True)
    speaker: Mapped[str | None] = mapped_column(String(300), nullable=True)
    people_json: Mapped[str] = mapped_column(Text, default="[]")
    locations_json: Mapped[str] = mapped_column(Text, default="[]")
    # Deterministic check (app.core.quote_check), never a model call: does
    # supporting_text actually occur in the source(s) this fact cites? True
    # = confirmed, False = not found (deserves scrutiny), None = nothing to
    # check (no supporting_text, or no source text available for it).
    quote_verified: Mapped[bool | None] = mapped_column(Boolean, nullable=True)

    case = relationship("Case", back_populates="facts")


class Contradiction(Base):
    __tablename__ = "contradictions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id"), index=True)

    topic: Mapped[str] = mapped_column(String(500))
    description: Mapped[str] = mapped_column(Text)
    source_ids_json: Mapped[str] = mapped_column(Text, default="[]")
    severity: Mapped[str] = mapped_column(String(50), default="medium")

    case = relationship("Case", back_populates="contradictions")


class StoryVersion(Base):
    __tablename__ = "story_versions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id"), index=True)

    version: Mapped[int] = mapped_column(Integer)
    # "master" = canonical-language story; "localized" = derived narration;
    # "direct" = legacy single-language generation.
    kind: Mapped[str] = mapped_column(String(20), default="direct")
    master_version_id: Mapped[int | None] = mapped_column(
        ForeignKey("story_versions.id"), nullable=True
    )
    derived_from_master_version: Mapped[int | None] = mapped_column(
        Integer, nullable=True
    )
    narrative_angle: Mapped[str] = mapped_column(Text)
    language: Mapped[str] = mapped_column(String(20), default="fa")
    native_quality_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    semantic_consistency_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    factual_consistency_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    story_text: Mapped[str] = mapped_column(Text)
    engagement_score: Mapped[float] = mapped_column(Float, default=0.0)
    similarity_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    similarity_status: Mapped[str] = mapped_column(String(30), default="not_evaluated")
    status: Mapped[str] = mapped_column(String(20), default="draft", index=True)
    is_best: Mapped[bool] = mapped_column(Boolean, default=False)
    text_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    narrative_structure: Mapped[str | None] = mapped_column(Text, nullable=True)
    # The approved story plan this version was written to (Part 5a).
    story_plan_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    # The writer prompt file (prompts/<name>.md) and its sha256 that wrote this text.
    writer_prompt_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    writer_prompt_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    critic_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    generation_provider: Mapped[str | None] = mapped_column(String(50), nullable=True)
    generation_model: Mapped[str | None] = mapped_column(String(200), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)
    # A human explicitly approved this version "as is" over its own critics'
    # objections (control-at-every-stage: continue / redo / edit). Set only
    # by POST .../stories/{id}/approve — never by the automated gate.
    approved_by: Mapped[str | None] = mapped_column(String(200), nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    # Language pipeline: the shared draft this stage output derives from, the
    # reasoning effort the stage ran with, the narration minutes of its text and
    # the actual EUR its calls cost.
    draft_version_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    reasoning_effort: Mapped[str | None] = mapped_column(String(20), nullable=True)
    minutes: Mapped[float | None] = mapped_column(Float, nullable=True)
    cost_eur: Mapped[float | None] = mapped_column(Float, nullable=True)

    case = relationship("Case", back_populates="stories")


class DiscoveryCandidate(Base):
    __tablename__ = "discovery_candidates"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    title: Mapped[str] = mapped_column(String(500), index=True)
    query: Mapped[str] = mapped_column(String(500))
    rationale: Mapped[str] = mapped_column(Text)
    fingerprint: Mapped[str] = mapped_column(String(200), index=True)
    rejected: Mapped[bool] = mapped_column(Boolean, default=False)
    selected: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)
    # --- the suggestion record (CaseSuggestion) -----------------------
    case_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    # suggested | accepted | ignored | duplicate | filtered | archived | deleted
    state: Mapped[str] = mapped_column(String(20), default="suggested", index=True)
    resolution_status: Mapped[str] = mapped_column(String(30), default="UNKNOWN")
    resolution_confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    resolution_evidence: Mapped[str | None] = mapped_column(Text, nullable=True)
    incident_date: Mapped[str | None] = mapped_column(String(40), nullable=True)
    latest_development_date: Mapped[str | None] = mapped_column(String(40), nullable=True)
    location: Mapped[str | None] = mapped_column(String(300), nullable=True)
    aliases_json: Mapped[str] = mapped_column(Text, default="[]")
    people_json: Mapped[str] = mapped_column(Text, default="[]")
    source_urls_json: Mapped[str] = mapped_column(Text, default="[]")
    recency_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    rank_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    legal_risk: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    legal_risk_reasons_json: Mapped[str] = mapped_column(Text, default="[]")
    suggestion_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    duplicate_of_case_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    duplicate_of_candidate_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    duplicate_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    discovery_job_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # D4: archive is permanent (fingerprint-matched, never suggested again);
    # delete is a soft delete, restorable until deleted_at + the configured
    # window (config/parameters/policies.json's discovery.soft_delete_restore_days).
    archived_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    deleted_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)


class AgentRun(Base):
    __tablename__ = "agent_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    case_id: Mapped[int | None] = mapped_column(ForeignKey("cases.id"), nullable=True, index=True)
    # Documentary attribution. A shared stage has language=None and is
    # counted once for the job; language branches are attributed to the
    # corresponding film output after it is rendered.
    documentary_job_id: Mapped[int | None] = mapped_column(
        ForeignKey("documentary_jobs.id"), nullable=True, index=True
    )
    language: Mapped[str | None] = mapped_column(String(20), nullable=True, index=True)
    pipeline_stage: Mapped[str | None] = mapped_column(String(80), nullable=True, index=True)

    agent_name: Mapped[str] = mapped_column(String(200), index=True)
    status: Mapped[str] = mapped_column(String(50), default="running", index=True)
    started_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)
    completed_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    input_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    output_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    provider: Mapped[str | None] = mapped_column(String(50), nullable=True)
    model: Mapped[str | None] = mapped_column(String(200), nullable=True)
    role: Mapped[str | None] = mapped_column(String(50), nullable=True)
    temperature: Mapped[float | None] = mapped_column(Float, nullable=True)
    fallback_used: Mapped[bool] = mapped_column(Boolean, default=False)
    input_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    output_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    total_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    estimated_cost_usd: Mapped[float | None] = mapped_column(Float, nullable=True)
    generation_id: Mapped[str | None] = mapped_column(String(200), nullable=True)
    text_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # Prompt-cache and reasoning use of this run (None = provider reported none)
    # and the reasoning effort that was sent with the request.
    cached_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    reasoning_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    reasoning_effort: Mapped[str | None] = mapped_column(String(20), nullable=True)
    # Tokens written to the prompt cache (None = not reported), the hash of the reusable start of the
    # prompt as sent, and the gateway's request id for this call.
    cache_write_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    prompt_prefix_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    gateway_request_id: Mapped[str | None] = mapped_column(String(64), nullable=True)

    case = relationship("Case")


class VideoSource(Base):
    """A YouTube (or other platform) video treated as a research source.

    Linked 1:1 to a Source row (source_type="youtube_video") so videos join
    the canonical source/evidence layer; video-specific metadata lives here.
    Transcript text itself is NOT stored here — it lives in
    TranscriptSegment rows with timestamps preserved.
    """
    __tablename__ = "video_sources"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id"), index=True)
    source_id: Mapped[int | None] = mapped_column(
        ForeignKey("sources.id"), nullable=True, index=True
    )

    platform: Mapped[str] = mapped_column(String(50), default="youtube")
    video_id: Mapped[str] = mapped_column(String(100), index=True)
    url: Mapped[str] = mapped_column(Text)
    title: Mapped[str] = mapped_column(String(1000))
    channel_name: Mapped[str | None] = mapped_column(String(500), nullable=True)
    channel_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    language: Mapped[str] = mapped_column(String(20), default="unknown")
    published_at: Mapped[str | None] = mapped_column(String(80), nullable=True)
    duration_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    view_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    discovery_query: Mapped[str | None] = mapped_column(String(500), nullable=True)
    research_language: Mapped[str | None] = mapped_column(String(20), nullable=True)

    transcript_status: Mapped[str] = mapped_column(
        String(40), default="discovered", index=True
    )  # discovered|pending|available|unavailable|processed|failed
    transcript_type: Mapped[str | None] = mapped_column(String(40), nullable=True)
    # manual|auto_caption|creator_supplied|external_authorized|user_supplied

    classification: Mapped[str] = mapped_column(String(60), default="unknown")
    # documentary|news|creator_narration|interview|official|archive|analysis
    source_independence: Mapped[str] = mapped_column(String(40), default="unknown")
    # primary|independent_secondary|likely_derivative|unknown
    likely_derivative_of: Mapped[int | None] = mapped_column(Integer, nullable=True)
    creator_source_family: Mapped[str | None] = mapped_column(String(300), nullable=True)
    duplicate_group: Mapped[str | None] = mapped_column(String(200), nullable=True)

    relevance_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    novel_information_ratio: Mapped[float | None] = mapped_column(Float, nullable=True)
    value_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    extraction_cache_key: Mapped[str | None] = mapped_column(String(80), nullable=True, index=True)
    # Part 3(e) item 4: why a discovered video was not transcribed
    # (transcript_status == "skipped"); None for every processed video.
    skip_reason: Mapped[str | None] = mapped_column(String(80), nullable=True)

    # Part 3(e) item 3: set once, at transcript storage time, for
    # auto-caption transcripts only (app.services.transcript_quality);
    # manual captions are trusted by type and leave these null.
    transcript_quality_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    transcript_quality_verdict: Mapped[str | None] = mapped_column(String(20), nullable=True)
    # good|degraded|poor

    processed_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)
    # Two kinds of video: research_only (its transcript is read, it is never shown or
    # downloaded) or film_candidate (open license / public domain, with stored evidence).
    use: Mapped[str] = mapped_column(String(20), default="research_only", index=True)
    use_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    rights_status: Mapped[str] = mapped_column(String(40), default="unknown")
    license_evidence_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    license_checked_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    attribution_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Which allowed source class a film candidate belongs to (official_body, news_raw,
    # witness_family, creative_commons, open_archive ...) and the evidence that put it there.
    source_class: Mapped[str | None] = mapped_column(String(30), nullable=True)
    class_evidence: Mapped[str | None] = mapped_column(Text, nullable=True)
    # P15b: the raw YouTube Data API status.license value ("youtube"|"creativeCommon"),
    # fetched from a real videos.list call — the existing classifier already checks it.
    youtube_license: Mapped[str | None] = mapped_column(String(30), nullable=True)
    # P2: when the channel was automatically proven an official body, the stored proof
    # (status, score, checks, links); shown in the clip's source record.
    channel_proof_json: Mapped[str | None] = mapped_column(Text, nullable=True)

    case = relationship("Case")
    source = relationship("Source")
    segments = relationship(
        "TranscriptSegment", back_populates="video_source",
        cascade="all, delete-orphan",
    )
    claims = relationship(
        "TranscriptClaim", back_populates="video_source",
        cascade="all, delete-orphan",
    )


class TranscriptSegment(Base):
    """One timed caption segment. Timestamps and original language text are
    never discarded — canonical English is added alongside, not instead."""
    __tablename__ = "transcript_segments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    video_source_id: Mapped[int] = mapped_column(
        ForeignKey("video_sources.id"), index=True
    )

    start_seconds: Mapped[float] = mapped_column(Float)
    end_seconds: Mapped[float] = mapped_column(Float)
    segment_index: Mapped[int] = mapped_column(Integer)

    text_original: Mapped[str] = mapped_column(Text)
    language: Mapped[str] = mapped_column(String(20), default="unknown")
    canonical_text_en: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Part 3(e) item 3: auto-caption noise detected deterministically at
    # storage time (app.services.transcript_quality) — a garbled segment is
    # excluded from extraction chunks, never quoted.
    is_garbled: Mapped[bool] = mapped_column(Boolean, default=False)

    content_hash: Mapped[str] = mapped_column(String(64), index=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)

    video_source = relationship("VideoSource", back_populates="segments")


class TranscriptClaim(Base):
    """A factual claim extracted from a transcript, with full provenance:
    which video, which segments, which timestamps, which language."""
    __tablename__ = "transcript_claims"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id"), index=True)
    video_source_id: Mapped[int] = mapped_column(
        ForeignKey("video_sources.id"), index=True
    )
    segment_ids_json: Mapped[str] = mapped_column(Text, default="[]")

    original_language: Mapped[str] = mapped_column(String(20), default="en")
    original_claim: Mapped[str | None] = mapped_column(Text, nullable=True)
    canonical_claim_en: Mapped[str] = mapped_column(Text)
    claim_type: Mapped[str] = mapped_column(String(60), default="fact")
    # fact|timeline_event|human_detail|scene_detail|investigation_detail|
    # physical_evidence|legal|location|person|relationship|quote|
    # reported_statement|theory|disputed|unverified|question|contradiction|
    # historical_context
    confidence: Mapped[float] = mapped_column(Float, default=0.5)
    certainty: Mapped[str] = mapped_column(String(40), default="unverified")
    speaker: Mapped[str | None] = mapped_column(String(300), nullable=True)
    quote_classification: Mapped[str | None] = mapped_column(String(40), nullable=True)
    # source_document_quote|interview_quote|reported_quote|creator_narration|uncertain

    # Part 3(e) item 1: this video's own entities — feeds the case's
    # cross-source entity list once promoted onto a Fact (app.services.
    # claims.promote_clusters), which is how video-first research sharpens
    # the web query plan.
    people_json: Mapped[str] = mapped_column(Text, default="[]")
    locations_json: Mapped[str] = mapped_column(Text, default="[]")

    # Part 3(e) item 3: True only for a quote-classified claim whose text
    # is deterministically confirmed present in the real (non-garbled)
    # segment text it cites, AND whose video has a manual (not
    # auto-generated) caption — never a model's own say-so. None for a
    # non-quote claim type (nothing to check, same convention as
    # Fact.quote_verified).
    quote_verified: Mapped[bool | None] = mapped_column(Boolean, nullable=True)

    timestamp_start: Mapped[float | None] = mapped_column(Float, nullable=True)
    timestamp_end: Mapped[float | None] = mapped_column(Float, nullable=True)

    verification_status: Mapped[str] = mapped_column(
        String(40), default="unverified", index=True
    )
    # unverified|supported|strongly_supported|contradicted|disputed|
    # false_or_unreliable|unknown
    supporting_source_ids_json: Mapped[str] = mapped_column(Text, default="[]")

    cluster_id: Mapped[int | None] = mapped_column(
        ForeignKey("claim_clusters.id"), nullable=True, index=True
    )
    # SET NULL, not the implicit NO ACTION default: a fresh research
    # extraction deletes and re-inserts every Fact for the case (never an
    # in-place update), and that must never be blocked by a stale
    # "promoted to fact #N" pointer from an earlier run.
    promoted_fact_id: Mapped[int | None] = mapped_column(
        ForeignKey("facts.id", ondelete="SET NULL"), nullable=True
    )

    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)

    video_source = relationship("VideoSource", back_populates="claims")


class ClaimCluster(Base):
    """Semantic deduplication: many transcript claims (across videos and
    languages) that assert the same underlying fact collapse into one
    cluster. Independent-family count — not member count — drives trust."""
    __tablename__ = "claim_clusters"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id"), index=True)

    canonical_claim_en: Mapped[str] = mapped_column(Text)
    member_claim_ids_json: Mapped[str] = mapped_column(Text, default="[]")
    independent_source_family_count: Mapped[int] = mapped_column(Integer, default=1)
    languages_json: Mapped[str] = mapped_column(Text, default="[]")

    claim_type: Mapped[str] = mapped_column(String(60), default="fact")
    narrative_value: Mapped[str | None] = mapped_column(String(40), nullable=True)
    support_status: Mapped[str] = mapped_column(String(40), default="unverified")
    confidence: Mapped[float] = mapped_column(Float, default=0.5)

    # SET NULL, not the implicit NO ACTION default: see TranscriptClaim's
    # promoted_fact_id for why a stale pointer must never block a fresh
    # research extraction's delete-and-reinsert of every Fact for the case.
    promoted_fact_id: Mapped[int | None] = mapped_column(
        ForeignKey("facts.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)

    case = relationship("Case")


class EntityGlossaryEntry(Base):
    """How one named entity of a case's evidence (a person or a place) is spelled in one language.
    Proposed from the evidence, approved by the owner; the cross-language facts check accepts
    only these spellings."""
    __tablename__ = "entity_glossary"
    __table_args__ = (UniqueConstraint("case_id", "entity", "language", name="uq_entity_glossary"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id"), index=True)
    entity: Mapped[str] = mapped_column(String(300))
    kind: Mapped[str] = mapped_column(String(20))
    # people | locations
    language: Mapped[str] = mapped_column(String(10))
    spellings: Mapped[str] = mapped_column(Text, default="[]")
    evidence_ids: Mapped[str] = mapped_column(Text, default="[]")
    status: Mapped[str] = mapped_column(String(20), default="proposed")
    # proposed | approved
    origin: Mapped[str] = mapped_column(String(20), default="evidence")
    # evidence | agent | owner
    approved_by: Mapped[str | None] = mapped_column(String(120), nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)


class StoryPlan(Base):
    """The stored, validated plan a master is written from (Part 5a): the
    story director's beats (acts) in order with purpose, reveals, evidence ids,
    target length and people introductions, plus the host slots. The writer
    does not run without an approved plan; the editorial blueprint is derived
    from the story written to it."""
    __tablename__ = "story_plans"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id"), index=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    language: Mapped[str] = mapped_column(String(10))
    target_minutes: Mapped[float] = mapped_column(Float)
    status: Mapped[str] = mapped_column(String(20), default="draft", index=True)
    # draft | approved | superseded
    plan_json: Mapped[str] = mapped_column(Text, default="{}")
    validation_json: Mapped[str] = mapped_column(Text, default="{}")
    evidence_fingerprint: Mapped[str | None] = mapped_column(String(64), nullable=True)
    instruction: Mapped[str | None] = mapped_column(Text, nullable=True)
    origin: Mapped[str] = mapped_column(String(20), default="director")
    # director | redo | edit
    supersedes_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    approved_by: Mapped[str | None] = mapped_column(String(120), nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    generation_model: Mapped[str | None] = mapped_column(String(200), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)

    case = relationship("Case")


class MediaLink(Base):
    """A video found by Brave video search for a case: a LINK for the owner,
    never downloaded and never put into a film (Part 4b)."""
    __tablename__ = "media_links"
    __table_args__ = (UniqueConstraint("case_id", "url", name="uq_media_links_case_url"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id"), index=True)
    kind: Mapped[str] = mapped_column(String(20), default="video")
    url: Mapped[str] = mapped_column(String(1000))
    title: Mapped[str | None] = mapped_column(String(500), nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    creator: Mapped[str | None] = mapped_column(String(300), nullable=True)
    platform: Mapped[str | None] = mapped_column(String(200), nullable=True)
    duration: Mapped[str | None] = mapped_column(String(20), nullable=True)
    found_for: Mapped[str | None] = mapped_column(String(500), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="new")  # new | dismissed
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)

    case = relationship("Case")


class VisualLead(Base):
    """Part 3(d): what real footage or photos a video shows (court, police,
    bodycam, news clip, document...), at which timestamp, and the original
    owner if the video names one. A lead for Part 4's media research, never
    a downloaded asset and never evidence."""
    __tablename__ = "visual_leads"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id"), index=True)
    video_source_id: Mapped[int] = mapped_column(
        ForeignKey("video_sources.id"), index=True
    )

    # court_footage|police_footage|bodycam|news_clip|document|photo|other
    lead_type: Mapped[str] = mapped_column(String(40), default="other")
    description_en: Mapped[str] = mapped_column(Text)
    original_owner: Mapped[str | None] = mapped_column(String(300), nullable=True)
    segment_ids_json: Mapped[str] = mapped_column(Text, default="[]")
    timestamp_start: Mapped[float | None] = mapped_column(Float, nullable=True)
    timestamp_end: Mapped[float | None] = mapped_column(Float, nullable=True)

    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)

    case = relationship("Case")


class NarrativeInsight(Base):
    """Narrative intelligence mined from transcripts — questions, framing,
    emphasized details. NOT factual evidence; never promoted into the Fact
    layer. Stored separately so writers can see *what creators found
    interesting* without inheriting their structure or wording."""
    __tablename__ = "narrative_insights"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id"), index=True)
    video_source_id: Mapped[int | None] = mapped_column(
        ForeignKey("video_sources.id"), nullable=True, index=True
    )

    insight_type: Mapped[str] = mapped_column(String(60), default="important_question")
    # important_question|mystery_element|emotional_context|turning_point|
    # reveal_candidate|frequently_emphasized_detail|commonly_omitted_detail|
    # viewer_context|narrative_transition_topic
    text_original: Mapped[str | None] = mapped_column(Text, nullable=True)
    canonical_text_en: Mapped[str] = mapped_column(Text)
    segment_ids_json: Mapped[str] = mapped_column(Text, default="[]")
    language: Mapped[str] = mapped_column(String(20), default="unknown")

    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)

    case = relationship("Case")


class ResearchJob(Base):
    __tablename__ = "research_jobs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    case_id: Mapped[int | None] = mapped_column(ForeignKey("cases.id"), nullable=True, index=True)

    provider: Mapped[str] = mapped_column(String(50), default="truecrime")
    external_job_id: Mapped[str | None] = mapped_column(String(200), nullable=True)
    job_type: Mapped[str] = mapped_column(String(50), default="research", index=True)
    status: Mapped[str] = mapped_column(String(50), default="queued", index=True)
    # Stage is live-updated from provider progress — planning /
    # searching:en / fetching:de / normalizing / extracting / completed …
    current_stage: Mapped[str | None] = mapped_column(String(60), nullable=True)
    model: Mapped[str | None] = mapped_column(String(200), nullable=True)
    profile: Mapped[str | None] = mapped_column(String(60), nullable=True)
    input_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    result_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    result_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(50), nullable=True)
    # First-class telemetry (promoted from result_json._telemetry).
    search_calls: Mapped[int | None] = mapped_column(Integer, nullable=True)
    fetch_calls: Mapped[int | None] = mapped_column(Integer, nullable=True)
    input_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    output_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    total_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    model_cost_usd: Mapped[float | None] = mapped_column(Float, nullable=True)
    search_cost_usd: Mapped[float | None] = mapped_column(Float, nullable=True)
    fetch_cost_usd: Mapped[float | None] = mapped_column(Float, nullable=True)
    total_cost_usd: Mapped[float | None] = mapped_column(Float, nullable=True)
    sources_discovered: Mapped[int | None] = mapped_column(Integer, nullable=True)
    sources_accepted: Mapped[int | None] = mapped_column(Integer, nullable=True)
    sources_rejected: Mapped[int | None] = mapped_column(Integer, nullable=True)
    languages_completed: Mapped[str | None] = mapped_column(Text, nullable=True)
    # The user's override of the deterministic generated name (D2); null
    # means "use the generated name computed from input_json".
    display_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    # A Search the owner deleted from the Searches list: hidden, restorable; its cost and its suggestions stay on record.
    deleted_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)
    started_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)

    case = relationship("Case")
    queries = relationship(
        "ResearchQuery", back_populates="job", cascade="all, delete-orphan"
    )


class BackgroundJob(Base):
    """Durable state for API-triggered work that may outlive a request."""

    __tablename__ = "background_jobs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    case_id: Mapped[int | None] = mapped_column(ForeignKey("cases.id"), nullable=True, index=True)
    kind: Mapped[str] = mapped_column(String(60), index=True)
    status: Mapped[str] = mapped_column(String(20), default="queued", index=True)
    input_json: Mapped[str] = mapped_column(Text, default="{}")
    result_json: Mapped[str] = mapped_column(Text, default="{}")
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    timeout_seconds: Mapped[int] = mapped_column(Integer, default=120)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)
    started_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, onupdate=utc_now)
    completed_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)

    case = relationship("Case")


class ResearchQuery(Base):
    """One executed search query — relational research provenance (Part 5)."""

    __tablename__ = "research_queries"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    research_job_id: Mapped[int] = mapped_column(
        ForeignKey("research_jobs.id"), index=True
    )
    language: Mapped[str] = mapped_column(String(20))
    query_text: Mapped[str] = mapped_column(Text)
    purpose: Mapped[str | None] = mapped_column(String(60), nullable=True)
    priority: Mapped[str | None] = mapped_column(String(20), nullable=True)
    round: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)

    job = relationship("ResearchJob", back_populates="queries")
    results = relationship(
        "ResearchResult", back_populates="query", cascade="all, delete-orphan"
    )


class ResearchResult(Base):
    """One raw search result — discovery metadata only, never a copy of
    Source content (Part 6). Acceptance/rejection is recorded here."""

    __tablename__ = "research_results"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    research_query_id: Mapped[int | None] = mapped_column(
        ForeignKey("research_queries.id"), index=True, nullable=True
    )
    url: Mapped[str] = mapped_column(Text)
    canonical_url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    final_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    title: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    snippet: Mapped[str | None] = mapped_column(Text, nullable=True)
    rank: Mapped[int | None] = mapped_column(Integer, nullable=True)
    provider: Mapped[str] = mapped_column(String(50), default="truecrime")
    model: Mapped[str | None] = mapped_column(String(200), nullable=True)
    result_language: Mapped[str | None] = mapped_column(String(20), nullable=True)
    relevance_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    credibility_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    novelty_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    fetch_status: Mapped[str | None] = mapped_column(String(30), nullable=True)
    accepted: Mapped[bool] = mapped_column(Boolean, default=False)
    rejection_reason: Mapped[str | None] = mapped_column(String(60), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)

    query = relationship("ResearchQuery", back_populates="results")
    source_links = relationship(
        "ResearchSourceLink", back_populates="result",
        cascade="all, delete-orphan",
    )


class ResearchSourceLink(Base):
    """Many-to-one: every discovery path to a canonical Source is kept —
    a Source may be found by several queries/languages (Part 7)."""

    __tablename__ = "research_source_links"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    research_result_id: Mapped[int] = mapped_column(
        ForeignKey("research_results.id"), index=True
    )
    source_id: Mapped[int] = mapped_column(ForeignKey("sources.id"), index=True)
    # Column keeps the name "relationship"; the attribute is link_type so
    # it doesn't shadow sqlalchemy.relationship in class scope.
    link_type: Mapped[str] = mapped_column("relationship", String(40))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)

    result = relationship("ResearchResult", back_populates="source_links")

class EditorialBlueprint(Base):
    """Language-independent documentary strategy for one story version:
    beats (which paragraphs, what they reveal, which questions they open
    or answer, how they should feel, sound and look). Every later stage —
    voice performance, visuals, music, the reveal firewall — reads this.
    The narration text itself stays in StoryVersion."""

    __tablename__ = "editorial_blueprints"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id"), index=True)
    story_version_id: Mapped[int] = mapped_column(
        ForeignKey("story_versions.id"), index=True
    )
    version: Mapped[int] = mapped_column(Integer, default=1)
    # valid | needs_review (warnings) | invalid (structural errors)
    status: Mapped[str] = mapped_column(String(20), default="invalid", index=True)
    evidence_fingerprint: Mapped[str | None] = mapped_column(String(32), nullable=True)
    # The story plan this blueprint is derived from (Part 5a).
    story_plan_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    story_text_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    central_question: Mapped[str | None] = mapped_column(Text, nullable=True)
    editorial_thesis: Mapped[str | None] = mapped_column(Text, nullable=True)
    human_thread: Mapped[str | None] = mapped_column(Text, nullable=True)
    blueprint_json: Mapped[str] = mapped_column(Text, default="{}")
    validation_json: Mapped[str] = mapped_column(Text, default="{}")
    generation_provider: Mapped[str | None] = mapped_column(String(50), nullable=True)
    generation_model: Mapped[str | None] = mapped_column(String(200), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)


class OriginalMediaSegment(Base):
    """A selected time window from a case's original media asset.

    This maps the pre-existing table exactly. It is intentionally separate
    from VisualAsset: one asset may have multiple transcript/story windows.
    """

    __tablename__ = "original_media_segments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id"), index=True)
    asset_id: Mapped[int] = mapped_column(ForeignKey("visual_assets.id"), index=True)
    beat_id: Mapped[str | None] = mapped_column(String(20), nullable=True)
    source_start: Mapped[float] = mapped_column(Float)
    source_end: Mapped[float] = mapped_column(Float)
    language: Mapped[str | None] = mapped_column(String(10), nullable=True)
    transcript: Mapped[str | None] = mapped_column(Text, nullable=True)
    story_use: Mapped[str | None] = mapped_column(Text, nullable=True)
    translation_strategy_json: Mapped[str] = mapped_column(Text)
    selected: Mapped[bool] = mapped_column(Boolean)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime)

    case = relationship("Case", back_populates="original_media_segments")
    asset = relationship("VisualAsset", back_populates="original_media_segments")


class RevealGraph(Base):
    """One persisted reveal dependency graph for an EditorialBlueprint."""

    __tablename__ = "reveal_graphs"
    __table_args__ = (
        UniqueConstraint("case_id", "blueprint_id", "version", name="uq_reveal_graph_version"),
        CheckConstraint("status IN ('draft', 'validated', 'invalid')", name="ck_reveal_graph_status"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id"), index=True)
    blueprint_id: Mapped[int] = mapped_column(ForeignKey("editorial_blueprints.id"), index=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(20), default="draft", index=True)
    validation_json: Mapped[str] = mapped_column(Text, default="{}")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, onupdate=utc_now)

    case = relationship("Case", back_populates="reveal_graphs")
    blueprint = relationship("EditorialBlueprint")
    nodes = relationship("RevealNode", back_populates="graph", cascade="all, delete-orphan")
    edges = relationship("RevealEdge", back_populates="graph", cascade="all, delete-orphan")
    exposures = relationship("RevealExposure", back_populates="graph", cascade="all, delete-orphan")
    asset_links = relationship("RevealAssetLink", back_populates="graph", cascade="all, delete-orphan")


class RevealNode(Base):
    """A stable, queryable reveal in a graph."""

    __tablename__ = "reveal_nodes"
    __table_args__ = (UniqueConstraint("graph_id", "node_key", name="uq_reveal_node_key"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    graph_id: Mapped[int] = mapped_column(ForeignKey("reveal_graphs.id"), index=True)
    node_key: Mapped[str] = mapped_column(String(120))
    label: Mapped[str] = mapped_column(String(500))
    category: Mapped[str] = mapped_column(String(60), index=True)
    first_revealed_beat_id: Mapped[str] = mapped_column(String(20))
    first_revealed_order: Mapped[int] = mapped_column(Integer)
    first_revealed_at_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    metadata_json: Mapped[str] = mapped_column(Text, default="{}")
    aliases_json: Mapped[str] = mapped_column(Text, default="[]")

    graph = relationship("RevealGraph", back_populates="nodes")
    prerequisite_edges = relationship(
        "RevealEdge", foreign_keys="RevealEdge.dependent_node_id",
        back_populates="dependent_node", cascade="all, delete-orphan"
    )
    dependent_edges = relationship(
        "RevealEdge", foreign_keys="RevealEdge.prerequisite_node_id",
        back_populates="prerequisite_node", cascade="all, delete-orphan"
    )
    exposures = relationship("RevealExposure", back_populates="node", cascade="all, delete-orphan")
    asset_links = relationship("RevealAssetLink", back_populates="node", cascade="all, delete-orphan")


class RevealEdge(Base):
    """A directed prerequisite -> dependent relationship."""

    __tablename__ = "reveal_edges"
    __table_args__ = (
        UniqueConstraint("graph_id", "prerequisite_node_id", "dependent_node_id",
                         name="uq_reveal_edge"),
        CheckConstraint("prerequisite_node_id != dependent_node_id", name="ck_reveal_no_self_edge"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    graph_id: Mapped[int] = mapped_column(ForeignKey("reveal_graphs.id"), index=True)
    prerequisite_node_id: Mapped[int] = mapped_column(ForeignKey("reveal_nodes.id"), index=True)
    dependent_node_id: Mapped[int] = mapped_column(ForeignKey("reveal_nodes.id"), index=True)

    graph = relationship("RevealGraph", back_populates="edges")
    prerequisite_node = relationship(
        "RevealNode", foreign_keys=[prerequisite_node_id], back_populates="dependent_edges"
    )
    dependent_node = relationship(
        "RevealNode", foreign_keys=[dependent_node_id], back_populates="prerequisite_edges"
    )


class RevealExposure(Base):
    """A node's exposure or deliberate withholding in one blueprint beat."""

    __tablename__ = "reveal_exposures"
    __table_args__ = (
        UniqueConstraint("graph_id", "beat_id", "node_id", name="uq_reveal_exposure"),
        CheckConstraint("exposure_type IN ('exposed', 'withheld')", name="ck_reveal_exposure_type"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    graph_id: Mapped[int] = mapped_column(ForeignKey("reveal_graphs.id"), index=True)
    beat_id: Mapped[str] = mapped_column(String(20), index=True)
    node_id: Mapped[int] = mapped_column(ForeignKey("reveal_nodes.id"), index=True)
    exposure_type: Mapped[str] = mapped_column(String(20))
    source_field: Mapped[str] = mapped_column(String(30), default="manual")

    graph = relationship("RevealGraph", back_populates="exposures")
    node = relationship("RevealNode", back_populates="exposures")


class RevealAssetLink(Base):
    """A visual or original-media artifact that can expose a reveal."""

    __tablename__ = "reveal_asset_links"
    __table_args__ = (
        CheckConstraint(
            "visual_asset_id IS NOT NULL OR original_media_segment_id IS NOT NULL",
            name="ck_reveal_asset_target",
        ),
        CheckConstraint("asset_kind IN ('visual', 'audio')", name="ck_reveal_asset_kind"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    graph_id: Mapped[int] = mapped_column(ForeignKey("reveal_graphs.id"), index=True)
    node_id: Mapped[int] = mapped_column(ForeignKey("reveal_nodes.id"), index=True)
    visual_asset_id: Mapped[int | None] = mapped_column(
        ForeignKey("visual_assets.id"), nullable=True, index=True
    )
    original_media_segment_id: Mapped[int | None] = mapped_column(
        ForeignKey("original_media_segments.id"), nullable=True, index=True
    )
    asset_kind: Mapped[str] = mapped_column(String(20), default="visual")
    note: Mapped[str | None] = mapped_column(Text, nullable=True)

    graph = relationship("RevealGraph", back_populates="asset_links")
    node = relationship("RevealNode", back_populates="asset_links")
    visual_asset = relationship("VisualAsset")
    original_media_segment = relationship("OriginalMediaSegment")


class NarrationUnit(Base):
    """One stable, addressable narration span (typically a sentence) within a graph's text
    version. Several claims/relations/events reference the same span by `unit_key` instead of
    each carrying its own copy of the text."""

    __tablename__ = "narration_units"
    __table_args__ = (UniqueConstraint("graph_id", "unit_key", name="uq_narration_unit_key"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    graph_id: Mapped[int] = mapped_column(ForeignKey("reveal_graphs.id"), index=True)
    unit_key: Mapped[str] = mapped_column(String(80))
    beat_id: Mapped[str] = mapped_column(String(20), index=True)
    story_order: Mapped[int] = mapped_column(Integer)
    language: Mapped[str] = mapped_column(String(5))
    text: Mapped[str] = mapped_column(Text)

    graph = relationship("RevealGraph")
    release_anchors = relationship(
        "ReleaseAnchor", back_populates="narration_unit", cascade="all, delete-orphan"
    )


class ReleaseAnchor(Base):
    """The exact words, within one narration unit, that establish a meaning. The application
    creates these; agents only ever reference an `anchor_key`, never invent timing.
    `resolved_start_seconds`/`resolved_end_seconds` stay null until Section F binds real audio."""

    __tablename__ = "release_anchors"
    __table_args__ = (UniqueConstraint("graph_id", "anchor_key", name="uq_release_anchor_key"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    graph_id: Mapped[int] = mapped_column(ForeignKey("reveal_graphs.id"), index=True)
    anchor_key: Mapped[str] = mapped_column(String(80))
    narration_unit_id: Mapped[int] = mapped_column(ForeignKey("narration_units.id"), index=True)
    char_start: Mapped[int] = mapped_column(Integer)
    char_end: Mapped[int] = mapped_column(Integer)
    resolved_start_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)
    resolved_end_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)
    # True = resolved_start/end came from a real voice take's word-level character alignment;
    # False = a sentence/beat-level proportional fallback; None = not yet resolved.
    timing_exact: Mapped[bool | None] = mapped_column(Boolean, nullable=True)

    graph = relationship("RevealGraph")
    narration_unit = relationship("NarrationUnit", back_populates="release_anchors")


class DetectiveClaim(Base):
    """One attribute-level, text-grounded claim about an entity. Never requires a pre-existing
    `Fact`/`Contradiction` row; `evidence_fact_ids_json` links one in only when it exists."""

    __tablename__ = "detective_claims"
    __table_args__ = (
        UniqueConstraint("graph_id", "claim_key", name="uq_detective_claim_key"),
        CheckConstraint(
            "basis IN ('established_in_text', 'attributed', 'disputed', 'inference', "
            "'explicit_unknown')",
            name="ck_detective_claim_basis",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    graph_id: Mapped[int] = mapped_column(ForeignKey("reveal_graphs.id"), index=True)
    claim_key: Mapped[str] = mapped_column(String(80))
    entity_node_key: Mapped[str] = mapped_column(String(120), index=True)
    attribute: Mapped[str] = mapped_column(String(120))
    text: Mapped[str] = mapped_column(Text)
    basis: Mapped[str] = mapped_column(String(30), index=True)
    attribution: Mapped[str | None] = mapped_column(String(300), nullable=True)
    supporting_unit_keys_json: Mapped[str] = mapped_column(Text, default="[]")
    release_anchor_id: Mapped[int | None] = mapped_column(
        ForeignKey("release_anchors.id"), nullable=True
    )
    evidence_fact_ids_json: Mapped[str] = mapped_column(Text, default="[]")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)

    graph = relationship("RevealGraph")
    release_anchor = relationship("ReleaseAnchor")


class DetectiveQuestion(Base):
    """A question raised about one or more entities. `kind` is fixed at creation and is distinct
    from its current *state*, which lives only in `DetectiveKnowledgeEvent` rows so "not yet
    explained" is never collapsed into "explicitly unresolved" or vice versa."""

    __tablename__ = "detective_questions"
    __table_args__ = (
        UniqueConstraint("graph_id", "question_key", name="uq_detective_question_key"),
        CheckConstraint(
            "kind IN ('not_yet_explained', 'explicit_unresolved', 'interpretive_question')",
            name="ck_detective_question_kind",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    graph_id: Mapped[int] = mapped_column(ForeignKey("reveal_graphs.id"), index=True)
    question_key: Mapped[str] = mapped_column(String(80))
    entity_node_keys_json: Mapped[str] = mapped_column(Text, default="[]")
    text: Mapped[str] = mapped_column(Text)
    kind: Mapped[str] = mapped_column(String(30), index=True)
    opening_anchor_id: Mapped[int | None] = mapped_column(
        ForeignKey("release_anchors.id"), nullable=True
    )
    supporting_claim_keys_json: Mapped[str] = mapped_column(Text, default="[]")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)

    graph = relationship("RevealGraph")
    opening_anchor = relationship("ReleaseAnchor")


class DetectiveRelation(Base):
    """A typed, labeled connection between two entities (chronology, same_object,
    attributed_statement, explicit_conflict, supporting_detail, answer_to_question, ...).
    Distinct from `RevealEdge`, which stays a pure reveal-order dependency DAG edge."""

    __tablename__ = "detective_relations"
    __table_args__ = (UniqueConstraint("graph_id", "relation_key", name="uq_detective_relation_key"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    graph_id: Mapped[int] = mapped_column(ForeignKey("reveal_graphs.id"), index=True)
    relation_key: Mapped[str] = mapped_column(String(80))
    from_node_key: Mapped[str] = mapped_column(String(120), index=True)
    to_node_key: Mapped[str] = mapped_column(String(120), index=True)
    relation_type: Mapped[str] = mapped_column(String(40))
    label: Mapped[str] = mapped_column(String(300))
    supporting_unit_keys_json: Mapped[str] = mapped_column(Text, default="[]")
    release_anchor_id: Mapped[int | None] = mapped_column(
        ForeignKey("release_anchors.id"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)

    graph = relationship("RevealGraph")
    release_anchor = relationship("ReleaseAnchor")


class DetectiveKnowledgeEvent(Base):
    """The single, ordered event log for every state change to an entity attribute, claim,
    question or relation. Replaying rows up to a given `order_seq` reconstructs exactly what the
    audience knows at that point in the story, without resending an ever-growing full state."""

    __tablename__ = "detective_knowledge_events"
    __table_args__ = (
        UniqueConstraint("graph_id", "order_seq", name="uq_detective_knowledge_event_order"),
        CheckConstraint(
            "subject_type IN ('entity', 'claim', 'question', 'relation')",
            name="ck_detective_knowledge_event_subject_type",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    graph_id: Mapped[int] = mapped_column(ForeignKey("reveal_graphs.id"), index=True)
    order_seq: Mapped[int] = mapped_column(Integer, index=True)
    anchor_id: Mapped[int | None] = mapped_column(ForeignKey("release_anchors.id"), nullable=True)
    subject_type: Mapped[str] = mapped_column(String(20), index=True)
    subject_key: Mapped[str] = mapped_column(String(80), index=True)
    operation: Mapped[str] = mapped_column(String(40))
    prior_state_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    new_state_json: Mapped[str] = mapped_column(Text)
    supporting_claim_keys_json: Mapped[str] = mapped_column(Text, default="[]")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)

    graph = relationship("RevealGraph")
    anchor = relationship("ReleaseAnchor")


class DetectiveScene(Base):
    """One Detective Director scene decision (Section C): the investigative aim for a span of
    narration, the audience-knowledge change it delivers, and why the chosen tool sequence was
    selected over the alternatives considered. Its ordered `DetectiveToolAction` rows are the
    actual renderer instructions."""

    __tablename__ = "detective_scenes"
    __table_args__ = (UniqueConstraint("graph_id", "scene_key", name="uq_detective_scene_key"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    graph_id: Mapped[int] = mapped_column(ForeignKey("reveal_graphs.id"), index=True)
    scene_key: Mapped[str] = mapped_column(String(80))
    scene_order: Mapped[int] = mapped_column(Integer)
    agent_run_id: Mapped[int | None] = mapped_column(ForeignKey("agent_runs.id"), nullable=True)
    mode: Mapped[str] = mapped_column(String(20))
    covered_unit_keys_json: Mapped[str] = mapped_column(Text, default="[]")
    aim: Mapped[str] = mapped_column(Text)
    active_question_keys_json: Mapped[str] = mapped_column(Text, default="[]")
    active_entity_keys_json: Mapped[str] = mapped_column(Text, default="[]")
    state_before_order_seq: Mapped[int | None] = mapped_column(Integer, nullable=True)
    state_after_order_seq: Mapped[int | None] = mapped_column(Integer, nullable=True)
    change_in_understanding: Mapped[str] = mapped_column(Text)
    alternatives_considered_json: Mapped[str] = mapped_column(Text, default="[]")
    why_selected: Mapped[str] = mapped_column(Text)
    expected_audience_gain: Mapped[str] = mapped_column(Text)
    audio_clarity_findings_json: Mapped[str] = mapped_column(Text, default="[]")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)
    # Section I: set when an upstream correction (an edited claim/entity this scene's actions bind
    # to) may have invalidated this scene's content. A stale scene is still shown to the owner (its
    # history is never discarded) but is flagged for re-direction rather than trusted as current.
    stale: Mapped[bool] = mapped_column(Boolean, default=False)
    stale_reason: Mapped[str | None] = mapped_column(Text, nullable=True)

    graph = relationship("RevealGraph")
    agent_run = relationship("AgentRun")
    actions = relationship(
        "DetectiveToolAction", back_populates="scene", cascade="all, delete-orphan",
        order_by="DetectiveToolAction.order_index",
    )


class DetectiveToolAction(Base):
    """One ordered tool instruction within a `DetectiveScene`: which tool, what it shows, which
    claims/spans justify every visible statement, and how it relates to its neighbours. This is
    deliberately generic over the tool catalog — Section D gives each `tool_id` its real adapter;
    this table only records what the Detective Director decided to do with it."""

    __tablename__ = "detective_tool_actions"
    __table_args__ = (
        UniqueConstraint("scene_id", "action_key", name="uq_detective_action_key"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    scene_id: Mapped[int] = mapped_column(ForeignKey("detective_scenes.id"), index=True)
    action_key: Mapped[str] = mapped_column(String(80))
    order_index: Mapped[int] = mapped_column(Integer)
    tool_id: Mapped[str] = mapped_column(String(60), index=True)
    purpose: Mapped[str] = mapped_column(Text)
    payload_json: Mapped[str] = mapped_column(Text, default="{}")
    content_bindings_json: Mapped[str] = mapped_column(Text, default="[]")
    continuity_refs_json: Mapped[str] = mapped_column(Text, default="[]")
    board_operations_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    reading_requirements_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    relationship_to_neighbors: Mapped[str | None] = mapped_column(Text, nullable=True)
    fallback_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    reuse_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    # The Main Visual Planner's recorded decision on this action (architecture rule, 2026-10-28):
    # null until app.documentary.mvp.needs processes it. 'accepted' = used as the beat's
    # requirement; 'combined' = merged with another source's requirement at the same beat;
    # 'deferred' = no resolvable narration anchor yet, left for a later pass; 'rejected' = resolved
    # but dropped by requirement validation.
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)

    scene = relationship("DetectiveScene", back_populates="actions")


class DetectiveFinding(Base):
    """One Film Experience Reviewer finding (Section J): a stable, routable problem report, open
    until a repair is applied AND rechecked. Never closed by the same call that opened it — a
    repair's own re-review creates a new finding row (status='verified_repair', linked via
    `repairs_finding_id`) rather than mutating history, so a regression introduced by that repair
    opens a fresh, independently-tracked finding instead of silently erasing the old one."""

    __tablename__ = "detective_findings"
    __table_args__ = (
        UniqueConstraint("graph_id", "finding_key", name="uq_detective_finding_key"),
        CheckConstraint(
            "repair_owner IN ('detective_director', 'visual_design_director', "
            "'scheduler_renderer', 'narration_workflow')",
            name="ck_detective_finding_repair_owner",
        ),
        CheckConstraint("severity IN ('blocking', 'major', 'minor')",
                        name="ck_detective_finding_severity"),
        CheckConstraint(
            "status IN ('open', 'repair_in_progress', 'closed', 'incomplete')",
            name="ck_detective_finding_status",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    graph_id: Mapped[int] = mapped_column(ForeignKey("reveal_graphs.id"), index=True)
    finding_key: Mapped[str] = mapped_column(String(80))
    agent_run_id: Mapped[int | None] = mapped_column(ForeignKey("agent_runs.id"), nullable=True)
    mode: Mapped[str] = mapped_column(String(20))               # plan_audit | rendered_review | repair_check
    severity: Mapped[str] = mapped_column(String(20))
    repair_owner: Mapped[str] = mapped_column(String(30), index=True)
    observed_problem: Mapped[str] = mapped_column(Text)
    scene_key: Mapped[str | None] = mapped_column(String(80), nullable=True)
    action_key: Mapped[str | None] = mapped_column(String(80), nullable=True)
    anchor_key: Mapped[str | None] = mapped_column(String(80), nullable=True)
    recommended_repair: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="open", index=True)
    repairs_finding_id: Mapped[int | None] = mapped_column(ForeignKey("detective_findings.id"),
                                                            nullable=True)
    repair_result_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, onupdate=utc_now)


class EpistemicContractSet(Base):
    """A versioned, reviewable claim ledger for one long-form script."""

    __tablename__ = "epistemic_contract_sets"
    __table_args__ = (
        UniqueConstraint("case_id", "story_version_id", "version", name="uq_epistemic_contract_set"),
        CheckConstraint("status IN ('draft', 'in_review', 'approved', 'invalid')",
                        name="ck_epistemic_contract_set_status"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id"), index=True)
    blueprint_id: Mapped[int] = mapped_column(ForeignKey("editorial_blueprints.id"), index=True)
    story_version_id: Mapped[int] = mapped_column(ForeignKey("story_versions.id"), index=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(20), default="draft", index=True)
    coverage_json: Mapped[str] = mapped_column(Text, default="{}")
    validation_json: Mapped[str] = mapped_column(Text, default="{}")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, onupdate=utc_now)

    case = relationship("Case", back_populates="epistemic_contract_sets")
    blueprint = relationship("EditorialBlueprint")
    story_version = relationship("StoryVersion")
    claims = relationship("EpistemicClaim", back_populates="contract_set", cascade="all, delete-orphan")


class EpistemicClaim(Base):
    """One factual script assertion and its editorial modality contract."""

    __tablename__ = "epistemic_claims"
    __table_args__ = (
        UniqueConstraint("contract_set_id", "claim_key", name="uq_epistemic_claim_key"),
        CheckConstraint(
            "modality IN ('ESTABLISHED', 'BELIEVED_BY_INVESTIGATORS', 'ALLEGED', "
            "'ABSENCE_OF_EVIDENCE', 'DISPUTED')",
            name="ck_epistemic_claim_modality",
        ),
        CheckConstraint(
            "review_status IN ('proposed', 'approved', 'rejected')",
            name="ck_epistemic_claim_review_status",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    contract_set_id: Mapped[int] = mapped_column(ForeignKey("epistemic_contract_sets.id"), index=True)
    claim_key: Mapped[str] = mapped_column(String(120))
    claim_text: Mapped[str] = mapped_column(Text)
    source_sentence_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    span_start: Mapped[int | None] = mapped_column(Integer, nullable=True)
    span_end: Mapped[int | None] = mapped_column(Integer, nullable=True)
    beat_id: Mapped[str] = mapped_column(String(20), index=True)
    modality: Mapped[str] = mapped_column(String(40), index=True)
    assertion_role: Mapped[str] = mapped_column(String(40), default="NARRATOR_ASSERTION", index=True)
    speaker: Mapped[str | None] = mapped_column(String(300), nullable=True)
    parent_claim_key: Mapped[str | None] = mapped_column(String(120), nullable=True, index=True)
    source_refs_json: Mapped[str] = mapped_column(Text, default="[]")
    evidence_refs_json: Mapped[str] = mapped_column(Text, default="[]")
    review_status: Mapped[str] = mapped_column(String(20), default="proposed", index=True)
    reviewer_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    origin: Mapped[str] = mapped_column(String(40), default="extracted")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, onupdate=utc_now)

    contract_set = relationship("EpistemicContractSet", back_populates="claims")


class ChapterPlan(Base):
    """On-screen cards of one blueprint, for all its languages: the film
    title, a title per chapter (= act of the master story) and a short
    label per dated event the story tells (the running timeline). Every
    text was approved by the chapter auditor; texts it still rejected
    after the redos are left out (listed in audit_json)."""

    __tablename__ = "chapter_plans"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id"), index=True)
    blueprint_id: Mapped[int] = mapped_column(
        ForeignKey("editorial_blueprints.id"), index=True
    )
    version: Mapped[int] = mapped_column(Integer, default=1)
    # approved | partial (some texts left out) | no_texts (writer failed)
    status: Mapped[str] = mapped_column(String(20), default="approved", index=True)
    languages_json: Mapped[str] = mapped_column(Text, default="[]")
    plan_json: Mapped[str] = mapped_column(Text, default="{}")
    audit_json: Mapped[str] = mapped_column(Text, default="{}")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)


class BoardPlan(Base):
    """The detective board's cards for one blueprint, for all its
    languages: an append-only, ordered list of short-title cards, one per
    key narrated fact, each tied to the beat that speaks it. Titles are
    written natively per language by the board writer; the selection
    itself (which facts become cards, their kind and links) is the same
    for every language. A later version only appends cards (never removes
    or reorders an earlier one) so a film re-composed after new content
    still pastes every earlier card in the same order first."""

    __tablename__ = "board_plans"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id"), index=True)
    blueprint_id: Mapped[int] = mapped_column(
        ForeignKey("editorial_blueprints.id"), index=True
    )
    version: Mapped[int] = mapped_column(Integer, default=1)
    # approved | partial (some titles left out) | no_texts (writer failed)
    status: Mapped[str] = mapped_column(String(20), default="approved", index=True)
    languages_json: Mapped[str] = mapped_column(Text, default="[]")
    plan_json: Mapped[str] = mapped_column(Text, default="{}")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)


class AudioPlan(Base):
    """The audio director's plan for one blueprint — language-independent:
    per beat the breath between paragraphs, a music bed (or none) and the
    transition after it (breath, music bridge, emotional moment, sting,
    silence, chapter break). Exact times are computed per language from
    the real narration audio."""

    __tablename__ = "audio_plans"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id"), index=True)
    blueprint_id: Mapped[int] = mapped_column(
        ForeignKey("editorial_blueprints.id"), index=True
    )
    version: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(20), default="invalid", index=True)
    plan_json: Mapped[str] = mapped_column(Text, default="{}")
    validation_json: Mapped[str] = mapped_column(Text, default="{}")
    generation_provider: Mapped[str | None] = mapped_column(String(50), nullable=True)
    generation_model: Mapped[str | None] = mapped_column(String(200), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)


ASSET_CODE_SEQUENCE = Sequence("visual_asset_code_seq", metadata=Base.metadata)
"""One database counter for every visual asset code: a code is taken atomically before a long render, so no two jobs ever get the same one."""


class VisualAsset(Base):
    """One visual in the case library: a real photo/document/footage
    found by visual research, a user upload, or a generated card/map.

    Semantic meaning lives here, never in the filename (Part 19).
    asset_role: evidence (real case material) | context (real place or
    period, not evidence) | illustration (atmospheric, generic).
    rights_status: owned | licensed | public_domain | creative_commons |
    editorial_review_required | permission_required | unknown | do_not_use.
    verification_status: unverified | verified | needs_review | rejected."""

    __tablename__ = "visual_assets"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id"), index=True)
    asset_code: Mapped[str] = mapped_column(String(20), index=True)
    asset_type: Mapped[str] = mapped_column(String(20), default="photo", index=True)
    subject_type: Mapped[str | None] = mapped_column(String(20), nullable=True)
    title: Mapped[str | None] = mapped_column(String(500), nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    entities_json: Mapped[str] = mapped_column(Text, default="[]")
    date_start: Mapped[str | None] = mapped_column(String(20), nullable=True)
    date_end: Mapped[str | None] = mapped_column(String(20), nullable=True)
    location: Mapped[str | None] = mapped_column(String(300), nullable=True)
    asset_role: Mapped[str] = mapped_column(String(20), default="illustration", index=True)
    story_functions_json: Mapped[str] = mapped_column(Text, default="[]")
    provider: Mapped[str] = mapped_column(String(30), default="upload")
    source_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    page_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_name: Mapped[str | None] = mapped_column(String(300), nullable=True)
    found_for: Mapped[str | None] = mapped_column(String(300), nullable=True)
    caption: Mapped[str | None] = mapped_column(Text, nullable=True)
    license: Mapped[str | None] = mapped_column(String(200), nullable=True)
    credit: Mapped[str | None] = mapped_column(String(500), nullable=True)
    rights_status: Mapped[str] = mapped_column(String(40), default="unknown", index=True)
    rights_reason: Mapped[str | None] = mapped_column(String(300), nullable=True)
    verification_status: Mapped[str] = mapped_column(String(20), default="unverified", index=True)
    verification_confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    verification_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    quality_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    historical_accuracy_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    # Evidence ids this visual would reveal: never shown before the beat
    # that reveals them (reveal firewall).
    reveals_json: Mapped[str] = mapped_column(Text, default="[]")
    local_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    thumbnail_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    width: Mapped[int | None] = mapped_column(Integer, nullable=True)
    height: Mapped[int | None] = mapped_column(Integer, nullable=True)
    phash: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    sha256: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    duration_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)
    has_original_audio: Mapped[bool] = mapped_column(Boolean, default=False)
    original_audio_language: Mapped[str | None] = mapped_column(String(10), nullable=True)
    # Generated assets (maps, document/date/quote cards) keep their spec.
    spec_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    human_override: Mapped[bool] = mapped_column(Boolean, default=False)
    # Part 4: an editorial_review_required picture (news photo, case-source
    # image) is usable in a film only with this recorded human approval.
    editorial_approved_by: Mapped[str | None] = mapped_column(String(120), nullable=True)
    editorial_approved_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)
    # Set when the files of a rejected picture were removed after the retention period; its metadata
    # and the reason it was rejected stay.
    file_removed_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    # Media library: how directly the asset belongs to the case.
    # 1 exact case evidence/footage, 2 exact person/place/object,
    # 3 exact city/building/area, 4 contextual licensed, 5 generic.
    relevance_tier: Mapped[int | None] = mapped_column(Integer, nullable=True)
    case_relevance: Mapped[str | None] = mapped_column(String(30), nullable=True)
    entity_key: Mapped[str | None] = mapped_column(String(120), nullable=True, index=True)
    entity_type: Mapped[str | None] = mapped_column(String(30), nullable=True)
    # research | production_search | upload | generated
    found_during: Mapped[str | None] = mapped_column(String(30), nullable=True)
    # Footage: the usable window of the (muted) clip, seconds.
    clip_start: Mapped[float | None] = mapped_column(Float, nullable=True)
    clip_end: Mapped[float | None] = mapped_column(Float, nullable=True)
    # What the owner wrote about this picture or clip (who or what it shows and how it belongs to the story): the
    # planner takes it as true and places the picture accordingly.
    owner_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    # the owner's selection in the review: a checked picture or clip must be used 100 % in the film; a photo with a draw
    # priority (1 to 10) is drawn by the pencil, the first priority first
    must_use: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false(), nullable=False)
    draw_priority: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cover_photo: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false(), nullable=False)          # the owner chose this photo of a person for the covers
    original_media_segments = relationship(
        "OriginalMediaSegment", back_populates="asset", cascade="all, delete-orphan"
    )

    @validates("title", "location", "source_name", "found_for", "license", "credit", "rights_reason")
    def _fit_the_column(self, key: str, value: str | None) -> str | None:
        """A provider's title or credit can be longer than its column: it is cut to fit rather than failing the save
        of a picture the research found."""
        return value[: self.__table__.c[key].type.length] if isinstance(value, str) else value

class VisualSearchLog(Base):
    """One search a provider ran for a case: the ledger that keeps the same query from being run
    twice on the same provider and tells the funnel report how many queries each provider took."""

    __tablename__ = "visual_search_log"
    __table_args__ = (UniqueConstraint("case_id", "provider", "query_key", name="uq_visual_search_log"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id"), index=True)
    provider: Mapped[str] = mapped_column(String(30))
    query_key: Mapped[str] = mapped_column(String(300))
    query: Mapped[str] = mapped_column(Text)
    kind: Mapped[str] = mapped_column(String(10), default="exact")
    found_during: Mapped[str | None] = mapped_column(String(30), nullable=True)
    entity_key: Mapped[str | None] = mapped_column(String(120), nullable=True)
    candidates: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)


class OfficialBody(Base):
    """P2: one official body of a case (police department, sheriff, prosecutor, court,
    state police, FBI ...) derived automatically from the case facts/dossiers with the
    evidence where the name came from — and, when found, the proven official YouTube
    channel with its proof. The owner never approves a channel: proof is automatic and
    recorded; anything unproven is skipped with the reason stored."""

    __tablename__ = "official_bodies"
    __table_args__ = (UniqueConstraint("case_id", "name_key", name="uq_official_bodies_case_name"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id"), index=True)
    name: Mapped[str] = mapped_column(String(300))
    name_key: Mapped[str] = mapped_column(String(320))          # normalized, for dedupe
    body_type: Mapped[str | None] = mapped_column(String(40), nullable=True)
    # Where the name came from: {"fact_ids": [...], "claims": [...], "dossier_keys": [...]}.
    evidence_json: Mapped[str] = mapped_column(Text, default="{}")
    # P2b channel proof: found -> proven | skipped.
    status: Mapped[str] = mapped_column(String(20), default="found")
    skip_reason: Mapped[str | None] = mapped_column(String(200), nullable=True)
    channel_id: Mapped[str | None] = mapped_column(String(60), nullable=True)
    channel_title: Mapped[str | None] = mapped_column(String(300), nullable=True)
    channel_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    uploads_playlist_id: Mapped[str | None] = mapped_column(String(60), nullable=True)
    proof_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    proved_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)


class EntityDossier(Base):
    """One dossier per important element of a case (P1): canonical name, aliases (including
    local-language spellings), era, a plain visual description, a "NOT this" list of
    name-collisions and look-alikes, identifiers fetched from official APIs (Wikidata, Commons),
    where pictures of it are likely to appear, expected caption phrases, negative search terms
    and the fact ids it supports. Written once by a model from the case facts; read-only
    afterwards (regenerated only by re-running the dossier stage)."""

    __tablename__ = "entity_dossiers"
    __table_args__ = (UniqueConstraint("case_id", "entity_key", name="uq_entity_dossiers_case_entity"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id"), index=True)
    entity_key: Mapped[str] = mapped_column(String(60))
    canonical_name: Mapped[str] = mapped_column(String(200))
    entity_type: Mapped[str] = mapped_column(String(20))
    era: Mapped[str] = mapped_column(String(20), default="modern")
    aliases_json: Mapped[str] = mapped_column(Text, default="[]")
    visual_description: Mapped[str | None] = mapped_column(Text, nullable=True)
    not_this_json: Mapped[str] = mapped_column(Text, default="[]")
    wikidata_id: Mapped[str | None] = mapped_column(String(20), nullable=True)
    commons_category: Mapped[str | None] = mapped_column(String(200), nullable=True)
    likely_sources_json: Mapped[str] = mapped_column(Text, default="[]")
    expected_captions_json: Mapped[str] = mapped_column(Text, default="[]")
    negative_terms_json: Mapped[str] = mapped_column(Text, default="[]")
    supports_fact_ids_json: Mapped[str] = mapped_column(Text, default="[]")
    generation_model: Mapped[str | None] = mapped_column(String(60), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, onupdate=utc_now)


class YoutubeQuotaLedger(Base):
    """One YouTube Data API call (P15d): time, endpoint, units, stage and case, so the
    discovery stage can show remaining units against its reserved share and the Pacific-day
    reset time. `query_key`/`result_json`/`expires_at` let a call also serve as a cache entry
    (P15a: never repeat a query), independent of its role in the quota count."""

    __tablename__ = "youtube_quota_ledger"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    case_id: Mapped[int | None] = mapped_column(ForeignKey("cases.id"), nullable=True, index=True)
    endpoint: Mapped[str] = mapped_column(String(40))
    units: Mapped[int] = mapped_column(Integer)
    stage: Mapped[str] = mapped_column(String(30))
    query_key: Mapped[str | None] = mapped_column(String(300), nullable=True, index=True)
    result_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, index=True)


class VisualPlan(Base):
    """Language-independent visual direction for one blueprint: per beat
    the visual requirements and the shots (command, asset, share of the
    beat, motion, overlay). Exact times are computed per language."""

    __tablename__ = "visual_plans"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id"), index=True)
    blueprint_id: Mapped[int] = mapped_column(
        ForeignKey("editorial_blueprints.id"), index=True
    )
    version: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(20), default="draft", index=True)
    requirements_json: Mapped[str] = mapped_column(Text, default="{}")
    plan_json: Mapped[str] = mapped_column(Text, default="{}")
    validation_json: Mapped[str] = mapped_column(Text, default="{}")
    generation_model: Mapped[str | None] = mapped_column(String(200), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)


class ProductionScript(Base):
    """Render-ready timeline for ONE language: voice, silences, visuals,
    overlays, music, subtitles — from the real narration audio."""

    __tablename__ = "production_scripts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id"), index=True)
    story_version_id: Mapped[int] = mapped_column(
        ForeignKey("story_versions.id"), index=True
    )
    language: Mapped[str] = mapped_column(String(10), index=True)
    blueprint_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    visual_plan_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    mode: Mapped[str] = mapped_column(String(10), default="pilot")
    status: Mapped[str] = mapped_column(String(20), default="draft", index=True)
    duration_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)
    script_json: Mapped[str] = mapped_column(Text, default="{}")
    critique_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    # the visual auditor's report: every picture/clip on screen approved
    # for the words spoken over it (what was replaced or left out, and why)
    audit_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    render_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)


class Artifact(Base):
    """One addressable documentary output used by the shadow graph."""

    __tablename__ = "artifacts"
    __table_args__ = (
        Index("ix_artifacts_case_type", "case_id", "type"),
        Index("ix_artifacts_scope", "case_id", "language", "status"),
    )

    id: Mapped[str] = mapped_column(String(180), primary_key=True)
    case_id: Mapped[int | None] = mapped_column(ForeignKey("cases.id"), nullable=True, index=True)
    production_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    language: Mapped[str | None] = mapped_column(String(20), nullable=True, index=True)
    type: Mapped[str] = mapped_column(String(80), index=True)
    scope_json: Mapped[str] = mapped_column(Text, default="{}")
    input_hash: Mapped[str] = mapped_column(String(64), default="")
    output_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    output_ref: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="fresh", index=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_by: Mapped[str | None] = mapped_column(String(120), nullable=True)
    edit_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    stage_job_id: Mapped[int | None] = mapped_column(
        ForeignKey("documentary_jobs.id"), nullable=True, index=True
    )
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, onupdate=utc_now)


class ArtifactDep(Base):
    """A directed dependency edge: artifact_id depends on depends_on_id."""

    __tablename__ = "artifact_deps"
    __table_args__ = (
        UniqueConstraint("artifact_id", "depends_on_id", name="uq_artifact_deps_edge"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    artifact_id: Mapped[str] = mapped_column(ForeignKey("artifacts.id"), index=True)
    depends_on_id: Mapped[str] = mapped_column(ForeignKey("artifacts.id"), index=True)


class EditLog(Base):
    """Edit-by-prompt record; behaviour is intentionally added in a later task."""

    __tablename__ = "edit_log"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, index=True)
    actor: Mapped[str | None] = mapped_column(String(200), nullable=True)
    scope_type: Mapped[str | None] = mapped_column(String(80), nullable=True, index=True)
    scope_id: Mapped[str | None] = mapped_column(String(180), nullable=True, index=True)
    instruction_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    intent_json: Mapped[str] = mapped_column(Text, default="{}")
    scope_preview_json: Mapped[str] = mapped_column(Text, default="{}")
    status: Mapped[str] = mapped_column(String(20), default="previewed", index=True)
    result_json: Mapped[str] = mapped_column(Text, default="{}")
    parent_edit_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)


class VisualAudit(Base):
    """One verdict of the visual auditor: may this picture/clip be shown
    while these words are spoken? Keyed by the asset (code + file hash)
    and the exact English sentences, so every language reuses it and a
    changed picture or changed words are audited again."""

    __tablename__ = "visual_audits"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    case_id: Mapped[int] = mapped_column(Integer, index=True)
    asset_code: Mapped[str] = mapped_column(String(20), index=True)
    key: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    sentences_json: Mapped[str] = mapped_column(Text, default="[]")
    verdict: Mapped[str] = mapped_column(String(20))            # approved | rejected
    shown_as: Mapped[str | None] = mapped_column(String(20), nullable=True)  # evidence|context|symbolic
    reasons_json: Mapped[str] = mapped_column(Text, default="[]")
    detail_json: Mapped[str] = mapped_column(Text, default="{}")
    model: Mapped[str | None] = mapped_column(String(200), nullable=True)


class ShortFormConcept(Base):
    """A candidate short-form concept derived from real documentary beats.

    Gate outputs are stored here as data, not as prose hidden in a prompt:
    hard gates must be deterministic and reviewable before any platform
    variant or render can move forward.
    """

    __tablename__ = "short_form_concepts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id"), index=True)
    episode_identity_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    concept_type: Mapped[str] = mapped_column(String(60), index=True)
    source_beat_ids_json: Mapped[str] = mapped_column(Text, default="[]")
    evidence_ids_json: Mapped[str] = mapped_column(Text, default="[]")
    asset_ids_json: Mapped[str] = mapped_column(Text, default="[]")
    allowed_reveals_json: Mapped[str] = mapped_column(Text, default="[]")
    forbidden_reveals_json: Mapped[str] = mapped_column(Text, default="[]")
    claims_json: Mapped[str] = mapped_column(Text, default="[]")
    gate_results_json: Mapped[str] = mapped_column(Text, default="{}")
    soft_scores_json: Mapped[str] = mapped_column(Text, default="{}")
    status: Mapped[str] = mapped_column(String(30), default="draft", index=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)


class ShortCandidate(Base):
    """A rights- and reveal-gated moment selected from one finished film.

    Selection is shared across languages.  Language-specific script, caption,
    render and approval state live on :class:`RenderedShort` (and its script
    row), so a failed German short cannot mutate the English branch.
    """

    __tablename__ = "short_candidates"
    __table_args__ = (
        UniqueConstraint("film_job_id", "stable_key", name="uq_short_candidate_film_key"),
        Index("ix_short_candidates_case_status", "case_id", "status"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id"), index=True)
    film_job_id: Mapped[int] = mapped_column(ForeignKey("documentary_jobs.id"), index=True)
    film_version_id: Mapped[int | None] = mapped_column(ForeignKey("videos.id"), nullable=True, index=True)
    stable_key: Mapped[str] = mapped_column(String(120), index=True)
    concept_type: Mapped[str] = mapped_column(String(60), default="MYSTERY_HOOK")
    source_beat_ids_json: Mapped[str] = mapped_column(Text, default="[]")
    source_chapter_ids_json: Mapped[str] = mapped_column(Text, default="[]")
    source_start_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)
    source_end_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)
    hook: Mapped[str] = mapped_column(Text, default="")
    cta: Mapped[str] = mapped_column(Text, default="")
    gate_results_json: Mapped[str] = mapped_column(Text, default="{}")
    claims_json: Mapped[str] = mapped_column(Text, default="[]")
    selection_json: Mapped[str] = mapped_column(Text, default="{}")
    status: Mapped[str] = mapped_column(String(30), default="generated", index=True)
    approval_state: Mapped[str] = mapped_column(String(30), default="pending", index=True)
    rejection_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    content_hash: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, onupdate=utc_now)


class ShortFormScript(Base):
    __tablename__ = "short_form_scripts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    concept_id: Mapped[int] = mapped_column(ForeignKey("short_form_concepts.id"), index=True)
    candidate_id: Mapped[int | None] = mapped_column(ForeignKey("short_candidates.id"), nullable=True, index=True)
    language: Mapped[str] = mapped_column(String(10), index=True)
    hook: Mapped[str] = mapped_column(Text)
    body: Mapped[str] = mapped_column(Text)
    cta: Mapped[str] = mapped_column(Text)
    target_duration: Mapped[float] = mapped_column(Float)
    visual_requirements_json: Mapped[str] = mapped_column(Text, default="[]")
    original_audio_opportunity_json: Mapped[str] = mapped_column(Text, default="{}")
    caption_text: Mapped[str] = mapped_column(Text, default="")
    captions_json: Mapped[str] = mapped_column(Text, default="[]")
    content_hash: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    audit_json: Mapped[str] = mapped_column(Text, default="{}")
    approval_state: Mapped[str] = mapped_column(String(30), default="pending", index=True)
    status: Mapped[str] = mapped_column(String(30), default="draft", index=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)


class RenderedShort(Base):
    """One language-specific short render and its review state."""

    __tablename__ = "rendered_shorts"
    __table_args__ = (
        UniqueConstraint("candidate_id", "language", name="uq_rendered_short_candidate_language"),
        Index("ix_rendered_shorts_case_language", "case_id", "language"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id"), index=True)
    candidate_id: Mapped[int] = mapped_column(ForeignKey("short_candidates.id"), index=True)
    film_job_id: Mapped[int] = mapped_column(ForeignKey("documentary_jobs.id"), index=True)
    film_version_id: Mapped[int | None] = mapped_column(ForeignKey("videos.id"), nullable=True, index=True)
    script_id: Mapped[int | None] = mapped_column(ForeignKey("short_form_scripts.id"), nullable=True, index=True)
    language: Mapped[str] = mapped_column(String(10), index=True)
    status: Mapped[str] = mapped_column(String(30), default="queued", index=True)
    approval_state: Mapped[str] = mapped_column(String(30), default="pending", index=True)
    caption_text: Mapped[str] = mapped_column(Text, default="")
    cta: Mapped[str] = mapped_column(Text, default="")
    captions_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    video_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    cover_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    manifest_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    files_json: Mapped[str] = mapped_column(Text, default="{}")
    content_hash: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    gate_results_json: Mapped[str] = mapped_column(Text, default="{}")
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    retry_count: Mapped[int] = mapped_column(Integer, default=0)
    # Set by the owner when this short is out on its platform.
    published_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, onupdate=utc_now)


class ShortProductionJob(Base):
    """Durable queue item for one Shorts selection or language render.

    Queue state is separate from the long-film job.  A worker may lose a
    lease at any point; the unique key and content hash make retrying safe.
    """

    __tablename__ = "short_production_jobs"
    __table_args__ = (
        UniqueConstraint("unique_key", name="uq_short_production_job_key"),
        Index("ix_short_production_jobs_queue", "status", "lease_until"),
        Index("ix_short_production_jobs_film_language", "film_job_id", "language"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    unique_key: Mapped[str] = mapped_column(String(180), nullable=False)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id"), index=True)
    film_job_id: Mapped[int] = mapped_column(ForeignKey("documentary_jobs.id"), index=True)
    candidate_id: Mapped[int | None] = mapped_column(
        ForeignKey("short_candidates.id"), nullable=True, index=True)
    rendered_short_id: Mapped[int | None] = mapped_column(
        ForeignKey("rendered_shorts.id"), nullable=True, index=True)
    language: Mapped[str | None] = mapped_column(String(10), nullable=True, index=True)
    stage: Mapped[str] = mapped_column(String(30), nullable=False)  # selection | script_render
    status: Mapped[str] = mapped_column(String(20), default="queued", index=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    worker_id: Mapped[str | None] = mapped_column(String(120), nullable=True, index=True)
    lease_until: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    heartbeat_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    input_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    output_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    provider_cost_usd: Mapped[float] = mapped_column(Float, default=0.0, server_default="0")
    provider_call_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    cost_cap_usd: Mapped[float | None] = mapped_column(Float, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, onupdate=utc_now)


class PlatformVariant(Base):
    __tablename__ = "platform_variants"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    concept_id: Mapped[int] = mapped_column(ForeignKey("short_form_concepts.id"), index=True)
    script_id: Mapped[int | None] = mapped_column(ForeignKey("short_form_scripts.id"), nullable=True, index=True)
    platform: Mapped[str] = mapped_column(String(40), index=True)
    language: Mapped[str] = mapped_column(String(10), index=True)
    hook: Mapped[str] = mapped_column(Text)
    caption: Mapped[str] = mapped_column(Text, default="")
    description: Mapped[str] = mapped_column(Text, default="")
    cta: Mapped[str] = mapped_column(Text, default="")
    end_card: Mapped[str] = mapped_column(Text, default="")
    subtitle_layout_json: Mapped[str] = mapped_column(Text, default="{}")
    cover_frame_json: Mapped[str] = mapped_column(Text, default="{}")
    duration: Mapped[float | None] = mapped_column(Float, nullable=True)
    destination_json: Mapped[str] = mapped_column(Text, default="{}")
    disclosure_flags_json: Mapped[str] = mapped_column(Text, default="{}")
    rights_flags_json: Mapped[str] = mapped_column(Text, default="{}")
    policy_flags_json: Mapped[str] = mapped_column(Text, default="{}")
    status: Mapped[str] = mapped_column(String(30), default="draft", index=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)


class CrossPlatformFunnel(Base):
    __tablename__ = "cross_platform_funnels"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    platform: Mapped[str] = mapped_column(String(40), index=True)
    source_episode_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    destination_type: Mapped[str] = mapped_column(String(40))
    destination_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    campaign_id: Mapped[str] = mapped_column(String(120), index=True)
    utm_source: Mapped[str | None] = mapped_column(String(120), nullable=True)
    utm_campaign: Mapped[str | None] = mapped_column(String(120), nullable=True)
    attribution_status: Mapped[str] = mapped_column(String(40), default="unavailable", index=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)


class ShortFormPublishingPlan(Base):
    __tablename__ = "short_form_publishing_plans"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id"), index=True)
    source_episode_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    settings_json: Mapped[str] = mapped_column(Text, default="{}")
    plan_json: Mapped[str] = mapped_column(Text, default="[]")
    status: Mapped[str] = mapped_column(String(30), default="draft", index=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)


class ShortFormMetric(Base):
    __tablename__ = "short_form_metrics"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    variant_id: Mapped[int | None] = mapped_column(ForeignKey("platform_variants.id"), nullable=True, index=True)
    platform: Mapped[str] = mapped_column(String(40), index=True)
    metric_date: Mapped[str | None] = mapped_column(String(40), nullable=True, index=True)
    views: Mapped[int] = mapped_column(Integer, default=0)
    unique_viewers: Mapped[int | None] = mapped_column(Integer, nullable=True)
    average_watch_time: Mapped[float | None] = mapped_column(Float, nullable=True)
    completion_rate: Mapped[float | None] = mapped_column(Float, nullable=True)
    rewatches: Mapped[int | None] = mapped_column(Integer, nullable=True)
    likes: Mapped[int] = mapped_column(Integer, default=0)
    comments: Mapped[int] = mapped_column(Integer, default=0)
    shares: Mapped[int] = mapped_column(Integer, default=0)
    saves: Mapped[int] = mapped_column(Integer, default=0)
    profile_visits: Mapped[int | None] = mapped_column(Integer, nullable=True)
    link_clicks: Mapped[int | None] = mapped_column(Integer, nullable=True)
    youtube_clicks: Mapped[int | None] = mapped_column(Integer, nullable=True)
    new_subscribers: Mapped[int | None] = mapped_column(Integer, nullable=True)
    destination_clicks: Mapped[int | None] = mapped_column(Integer, nullable=True)
    youtube_episode_visits: Mapped[int | None] = mapped_column(Integer, nullable=True)
    estimated_conversion_rate: Mapped[float | None] = mapped_column(Float, nullable=True)
    attribution_status: Mapped[str] = mapped_column(String(40), default="unavailable", index=True)
    raw_json: Mapped[str] = mapped_column(Text, default="{}")
    detail_json: Mapped[str] = mapped_column(Text, default="{}")
    model: Mapped[str | None] = mapped_column(String(200), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)


class VoicePerformance(Base):
    """How the narrator performs one spoken version: the tension arc
    (levels 0–3 per beat and sentence) and per sentence the text sent to
    the voice — with ElevenLabs v4 audio tags and timing punctuation —
    next to the plain speech and its display text (subtitles)."""

    __tablename__ = "voice_performances"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id"), index=True)
    story_version_id: Mapped[int] = mapped_column(
        ForeignKey("story_versions.id"), index=True
    )
    language: Mapped[str] = mapped_column(String(20), default="en")
    version: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(20), default="draft", index=True)
    performance_json: Mapped[str] = mapped_column(Text, default="{}")
    validation_json: Mapped[str] = mapped_column(Text, default="{}")
    generation_model: Mapped[str | None] = mapped_column(String(200), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)


class DocumentaryJob(Base):
    """One run of the documentary pipeline for a case: blueprint, audio
    plan, spoken versions, visuals, voice, production script, critique
    and render — per language, as a pilot or the full film."""

    __tablename__ = "documentary_jobs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id"), index=True)
    # None until a "from zero" job has researched and written its master.
    master_version_id: Mapped[int | None] = mapped_column(
        ForeignKey("story_versions.id"), nullable=True)
    mode: Mapped[str] = mapped_column(String(10), default="pilot")
    languages_json: Mapped[str] = mapped_column(Text, default='["en"]')
    pilot_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)
    render_profile: Mapped[str] = mapped_column(String(20), default="preview")
    # Re-plan visuals (new research, verification and shot direction)
    # even when a visual plan already exists.
    refresh_visuals: Mapped[bool] = mapped_column(Boolean, default=False)
    # "From zero": research the case and write the master story first.
    from_zero: Mapped[bool] = mapped_column(Boolean, default=False)
    target_minutes: Mapped[float | None] = mapped_column(Float, nullable=True)
    # Jobs started together (a batch of documentaries).
    batch_id: Mapped[str | None] = mapped_column(String(40), nullable=True, index=True)
    status: Mapped[str] = mapped_column(String(20), default="queued", index=True)
    stage: Mapped[str | None] = mapped_column(String(60), nullable=True)
    progress: Mapped[float] = mapped_column(Float, default=0.0)
    stages_json: Mapped[str] = mapped_column(Text, default="[]")
    result_json: Mapped[str] = mapped_column(Text, default="{}")
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)
    completed_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    # original | follow_up (an update video about a case covered before)
    production_type: Mapped[str] = mapped_column(String(20), default="original")
    follow_up_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Worker bookkeeping (external job runner): who holds the job, when it last reported
    # in, and how often it was queued again automatically after its worker died.
    worker_id: Mapped[str | None] = mapped_column(String(80), nullable=True)
    heartbeat_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    auto_resumes: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    # A finished, repaired spoken version of the job's language: the spoken stage uses it as it is (no adaptation, no new text); everything after it is made for it.
    spoken_version_id: Mapped[int | None] = mapped_column(Integer, nullable=True)


# ---------------------------------------------------------------------------
# Case lifecycle: status history, monitor, videos, follow-ups
# ---------------------------------------------------------------------------


class CaseStatusHistory(Base):
    """Every change of a case's resolution status: who, why, from which
    sources (auditability)."""

    __tablename__ = "case_status_history"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id"), index=True)
    previous_status: Mapped[str | None] = mapped_column(String(30), nullable=True)
    new_status: Mapped[str] = mapped_column(String(30))
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    sources_json: Mapped[str] = mapped_column(Text, default="[]")
    # discovery | verifier | monitor | research | user
    changed_by: Mapped[str] = mapped_column(String(30), default="user")
    status_check_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)


class MonitorRun(Base):
    """One run of the unsolved-case monitor (scheduled or manual)."""

    __tablename__ = "monitor_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    trigger: Mapped[str] = mapped_column(String(20), default="scheduled")
    status: Mapped[str] = mapped_column(String(20), default="running", index=True)
    started_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    cases_checked: Mapped[int] = mapped_column(Integer, default=0)
    deep_checks: Mapped[int] = mapped_column(Integer, default=0)
    status_changes: Mapped[int] = mapped_column(Integer, default=0)
    follow_ups_created: Mapped[int] = mapped_column(Integer, default=0)
    search_calls: Mapped[int] = mapped_column(Integer, default=0)
    fetch_calls: Mapped[int] = mapped_column(Integer, default=0)
    llm_calls: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)


class CaseStatusCheck(Base):
    """One monitor check of one case: fast signal scan, and when a signal
    appears, the deep verification."""

    __tablename__ = "case_status_checks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id"), index=True)
    monitor_run_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    # fast | deep
    stage: Mapped[str] = mapped_column(String(10), default="fast")
    # no_signal | signal | confirmed_change | not_confirmed | unchanged | error
    outcome: Mapped[str] = mapped_column(String(30), default="no_signal")
    previous_status: Mapped[str | None] = mapped_column(String(30), nullable=True)
    current_status: Mapped[str | None] = mapped_column(String(30), nullable=True)
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    queries_json: Mapped[str] = mapped_column(Text, default="[]")
    signals_json: Mapped[str] = mapped_column(Text, default="[]")
    sources_json: Mapped[str] = mapped_column(Text, default="[]")
    new_facts_json: Mapped[str] = mapped_column(Text, default="[]")
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    search_calls: Mapped[int] = mapped_column(Integer, default=0)
    fetch_calls: Mapped[int] = mapped_column(Integer, default=0)
    llm_calls: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)


class Video(Base):
    """A finished film for one language (rendered, later published):
    what the channel has covered, with its YouTube metadata and the case
    status at production/publication."""

    __tablename__ = "videos"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id"), index=True)
    production_script_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    job_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    language: Mapped[str] = mapped_column(String(10), default="en")
    mode: Mapped[str] = mapped_column(String(10), default="full")
    # preview | publish — the rights profile the film was rendered with
    render_profile: Mapped[str] = mapped_column(String(10), default="preview")
    # original | follow_up
    production_type: Mapped[str] = mapped_column(String(20), default="original")
    original_video_id: Mapped[int | None] = mapped_column(
        ForeignKey("videos.id"), nullable=True, index=True)
    episode_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    title: Mapped[str | None] = mapped_column(String(500), nullable=True)
    youtube_title: Mapped[str | None] = mapped_column(String(200), nullable=True)
    youtube_description: Mapped[str | None] = mapped_column(Text, nullable=True)
    youtube_tags_json: Mapped[str] = mapped_column(Text, default="[]")
    status_at_production: Mapped[str] = mapped_column(String(30), default="UNKNOWN")
    status_at_publication: Mapped[str | None] = mapped_column(String(30), nullable=True)
    opening_strategy: Mapped[str | None] = mapped_column(String(40), nullable=True)
    file_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    duration_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)
    # rendered | published | archived
    state: Mapped[str] = mapped_column(String(20), default="rendered", index=True)
    published_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    youtube_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    metadata_json: Mapped[str] = mapped_column(Text, default="{}")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)


class ApprovalBundle(Base):
    """Per-language approval gate for one long film and its Shorts."""

    __tablename__ = "approval_bundles"
    __table_args__ = (UniqueConstraint("case_id", "language", name="uq_approval_bundle_case_language"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id"), index=True)
    language: Mapped[str] = mapped_column(String(10), index=True)
    status: Mapped[str] = mapped_column(String(20), default="draft", index=True)
    visibility: Mapped[str] = mapped_column(String(20), default="private")
    account_connected: Mapped[bool] = mapped_column(Boolean, default=False)
    bundle_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    upload_status: Mapped[str] = mapped_column(String(20), default="not_started")
    upload_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    upload_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    uploaded_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    release_now: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, onupdate=utc_now)

    items = relationship("ApprovalBundleItem", back_populates="bundle", cascade="all, delete-orphan")


class ApprovalBundleItem(Base):
    """One hash-bound film or short inside an approval bundle."""

    __tablename__ = "approval_bundle_items"
    __table_args__ = (
        UniqueConstraint("bundle_id", "item_type", "item_id", name="uq_approval_bundle_item"),
        Index("ix_approval_bundle_items_bundle_status", "bundle_id", "status"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    bundle_id: Mapped[int] = mapped_column(ForeignKey("approval_bundles.id"), index=True)
    item_type: Mapped[str] = mapped_column(String(20))
    item_id: Mapped[int] = mapped_column(Integer)
    label: Mapped[str] = mapped_column(String(500))
    content_hash: Mapped[str] = mapped_column(String(64))
    approved_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, onupdate=utc_now)

    bundle = relationship("ApprovalBundle", back_populates="items")


class FollowUpCandidate(Base):
    """A case covered while UNSOLVED that has since been solved: waits
    for the user's decision; nothing is produced before approval."""

    __tablename__ = "follow_up_candidates"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id"), index=True)
    original_video_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status_check_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    previous_status: Mapped[str] = mapped_column(String(30), default="UNSOLVED")
    new_status: Mapped[str] = mapped_column(String(30), default="SOLVED")
    development: Mapped[str | None] = mapped_column(Text, nullable=True)
    sources_json: Mapped[str] = mapped_column(Text, default="[]")
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    # pending | approved | dismissed | in_production | produced
    state: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    decided_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    follow_up_job_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    follow_up_video_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)


# ---------------------------------------------------------------------------
# Production memory: which picture / which music, where and why
# ---------------------------------------------------------------------------


class MediaUsage(Base):
    """One appearance of a visual asset in a production script."""

    __tablename__ = "media_usages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id"), index=True)
    asset_id: Mapped[int] = mapped_column(ForeignKey("visual_assets.id"), index=True)
    production_script_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    film_key: Mapped[str | None] = mapped_column(String(60), nullable=True, index=True)
    language: Mapped[str | None] = mapped_column(String(10), nullable=True)
    shot_index: Mapped[int | None] = mapped_column(Integer, nullable=True)
    beat_id: Mapped[str | None] = mapped_column(String(20), nullable=True)
    start: Mapped[float | None] = mapped_column(Float, nullable=True)
    end: Mapped[float | None] = mapped_column(Float, nullable=True)
    seconds: Mapped[float | None] = mapped_column(Float, nullable=True)
    kind: Mapped[str | None] = mapped_column(String(20), nullable=True)
    tier: Mapped[int | None] = mapped_column(Integer, nullable=True)
    sentence: Mapped[str | None] = mapped_column(Text, nullable=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    appearance: Mapped[int] = mapped_column(Integer, default=1)
    repeat_justified: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    repeat_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)


class MusicTrack(Base):
    """One generated music cue in the shared library (several variants
    per kind and mood, so films do not share one soundtrack)."""

    __tablename__ = "music_tracks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    track_code: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    kind: Mapped[str] = mapped_column(String(20), index=True)   # bridge | sting | bed | room_tone
    mood: Mapped[str] = mapped_column(String(30), index=True)
    variant: Mapped[int] = mapped_column(Integer, default=1)
    seconds: Mapped[float] = mapped_column(Float, default=20.0)
    loop: Mapped[bool] = mapped_column(Boolean, default=False)
    prompt: Mapped[str] = mapped_column(Text, default="")
    style: Mapped[str | None] = mapped_column(String(200), nullable=True)
    # In which situation of a film the track fits, for agents and the owner.
    situation: Mapped[str] = mapped_column(Text, default="")
    tags_json: Mapped[str] = mapped_column(Text, default="[]")
    provider: Mapped[str] = mapped_column(String(30), default="elevenlabs_sound")
    file_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    characters_paid: Mapped[int | None] = mapped_column(Integer, nullable=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)


class MusicLibraryMiss(Base):
    """A moment the audio director found no fitting library track for: the kind, mood and situation a new track would need."""

    __tablename__ = "music_library_misses"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id"), index=True)
    film_key: Mapped[str] = mapped_column(String(60), index=True)
    after_beat: Mapped[str | None] = mapped_column(String(20), nullable=True)
    kind: Mapped[str] = mapped_column(String(20), index=True)
    mood: Mapped[str] = mapped_column(String(30), index=True)
    situation: Mapped[str] = mapped_column(Text, default="")
    tags_json: Mapped[str] = mapped_column(Text, default="[]")
    mode: Mapped[str] = mapped_column(String(20))   # library | create_if_missing
    track_id: Mapped[int | None] = mapped_column(ForeignKey("music_tracks.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)

    __table_args__ = (UniqueConstraint("film_key", "after_beat", "kind", name="uq_music_miss_film_beat"),)


class MusicUsage(Base):
    """One placement of a music track (or chosen silence) in a film."""

    __tablename__ = "music_usages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    track_id: Mapped[int | None] = mapped_column(ForeignKey("music_tracks.id"), nullable=True,
                                                 index=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id"), index=True)
    film_key: Mapped[str] = mapped_column(String(60), index=True)
    production_script_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    language: Mapped[str | None] = mapped_column(String(10), nullable=True)
    beat_id: Mapped[str | None] = mapped_column(String(20), nullable=True)
    purpose: Mapped[str | None] = mapped_column(String(30), nullable=True)
    mood: Mapped[str | None] = mapped_column(String(30), nullable=True)
    start: Mapped[float | None] = mapped_column(Float, nullable=True)
    end: Mapped[float | None] = mapped_column(Float, nullable=True)
    why: Mapped[str | None] = mapped_column(Text, nullable=True)
    selection_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)


class HostPlan(Base):
    """The on-screen host's plan for one blueprint — language-independent:
    which moments the host appears at (opening / after a beat / final),
    why, which personality dimension shows, the verified memory used and
    the delivery. The words themselves are written natively per language
    (HostSegments)."""

    __tablename__ = "host_plans"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id"), index=True)
    # A story with an editorial blueprint is planned against the blueprint; a story written to a
    # story plan against that plan (then there is no blueprint).
    blueprint_id: Mapped[int | None] = mapped_column(
        ForeignKey("editorial_blueprints.id"), index=True, nullable=True
    )
    story_plan_id: Mapped[int | None] = mapped_column(
        ForeignKey("story_plans.id"), index=True, nullable=True
    )
    version: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(20), default="invalid", index=True)
    plan_json: Mapped[str] = mapped_column(Text, default="{}")
    validation_json: Mapped[str] = mapped_column(Text, default="{}")
    generation_model: Mapped[str | None] = mapped_column(String(200), nullable=True)
    # Part 6g: the persona file and its sha256 these results were made under.
    persona_file: Mapped[str | None] = mapped_column(String(300), nullable=True)
    persona_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)


class HostSegments(Base):
    """The host's on-camera dialogue for one spoken version (one
    language), written natively from the HostPlan, checked for facts,
    memory, repetition and length."""

    __tablename__ = "host_segments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id"), index=True)
    story_version_id: Mapped[int] = mapped_column(
        ForeignKey("story_versions.id"), index=True
    )
    host_plan_id: Mapped[int] = mapped_column(ForeignKey("host_plans.id"), index=True)
    language: Mapped[str] = mapped_column(String(20), default="en", index=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(20), default="draft", index=True)
    segments_json: Mapped[str] = mapped_column(Text, default="[]")
    validation_json: Mapped[str] = mapped_column(Text, default="{}")
    generation_model: Mapped[str | None] = mapped_column(String(200), nullable=True)
    # Part 6g: the persona file and its sha256 these results were made under.
    persona_file: Mapped[str | None] = mapped_column(String(300), nullable=True)
    persona_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)


class FilmOpening(Base):
    """The first seconds of a film: the hook, the context text and the music brief. The English row (kind "master") is made by the opening director from the
    English story; every other language has a row (kind "native") that its own writer wrote again, in that language, from the master and from the language's own
    story. `media_json` holds what was made from it (the voice and music files and their seconds)."""

    __tablename__ = "film_openings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id"), index=True)
    language: Mapped[str] = mapped_column(String(20), index=True)
    kind: Mapped[str] = mapped_column(String(10), default="master")
    story_version_id: Mapped[int | None] = mapped_column(ForeignKey("story_versions.id"), nullable=True, index=True)
    master_opening_id: Mapped[int | None] = mapped_column(ForeignKey("film_openings.id"), nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(20), default="draft", index=True)
    opening_json: Mapped[str] = mapped_column(Text, default="{}")
    media_json: Mapped[str] = mapped_column(Text, default="{}")
    validation_json: Mapped[str] = mapped_column(Text, default="{}")
    generation_model: Mapped[str | None] = mapped_column(String(200), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)


class ShortClip(Base):
    """One short clip of a case in one language (config/parameters/short_clips.json): its idea, its script in four parts and what was made from it. The English row
    (kind "master") is planned from the English spoken text; every other language has a row (kind "native") that its own writer wrote again from the English
    one. `clip_key` (C1 to C5) is the same in every language, so the languages of one idea belong together."""

    __tablename__ = "short_clips"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id"), index=True)
    language: Mapped[str] = mapped_column(String(20), index=True)
    clip_key: Mapped[str] = mapped_column(String(10), index=True)
    kind: Mapped[str] = mapped_column(String(10), default="master")
    story_version_id: Mapped[int | None] = mapped_column(ForeignKey("story_versions.id"), nullable=True, index=True)
    master_clip_id: Mapped[int | None] = mapped_column(ForeignKey("short_clips.id"), nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(20), default="draft", index=True)
    script_json: Mapped[str] = mapped_column(Text, default="{}")
    media_json: Mapped[str] = mapped_column(Text, default="{}")
    validation_json: Mapped[str] = mapped_column(Text, default="{}")
    generation_model: Mapped[str | None] = mapped_column(String(200), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)


class ShortClipMusicTrack(Base):
    """One quiet music bed of the short clips. Each short gets its own bed; new ones are made (and kept here) until the library holds the configured number
    (short_clips.video.music.library_target), after that one of them is taken at random. `variation_key` says which sound variation the prompt had."""

    __tablename__ = "short_clip_music_tracks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    track_code: Mapped[str] = mapped_column(String(60), unique=True, index=True)
    variation_key: Mapped[str] = mapped_column(String(200), unique=True)
    prompt: Mapped[str] = mapped_column(Text, default="")
    seconds: Mapped[float] = mapped_column(Float, default=22.0)
    provider: Mapped[str] = mapped_column(String(30), default="elevenlabs_sound")
    file_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    characters_paid: Mapped[int | None] = mapped_column(Integer, nullable=True)
    use_count: Mapped[int] = mapped_column(Integer, default=0)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)


class OpeningMusicTrack(Base):
    """One stressful piano track for the opening block of a film. Each case gets one that all its languages hear; new ones are made (and kept here) until the library holds the
    configured number (opening_block.music.library_target), after that one of them is taken at random. `variation_key` says which sound variation the prompt had; `case_id` is
    the case that caused it to be made."""

    __tablename__ = "opening_music_tracks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    track_code: Mapped[str] = mapped_column(String(60), unique=True, index=True)
    variation_key: Mapped[str] = mapped_column(String(200), unique=True)
    case_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    prompt: Mapped[str] = mapped_column(Text, default="")
    seconds: Mapped[float] = mapped_column(Float, default=30.0)
    provider: Mapped[str] = mapped_column(String(30), default="elevenlabs_sound")
    file_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    characters_paid: Mapped[int | None] = mapped_column(Integer, nullable=True)
    use_count: Mapped[int] = mapped_column(Integer, default=0)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)


class CoverProposal(Base):
    """HISTORY: the title and the scene of one cover of one language of a case, written by the cover planner before the owner took over the covers (owner order 2026-12-10). The app writes no
    row any more and reads none; the table stays because `cover_variants.proposal_id` points to it."""

    __tablename__ = "cover_proposals"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id"), index=True)
    language: Mapped[str] = mapped_column(String(20), index=True)
    cover_key: Mapped[str] = mapped_column(String(10), index=True)
    kind: Mapped[str] = mapped_column(String(10))
    version: Mapped[int] = mapped_column(Integer, default=1)
    source: Mapped[str] = mapped_column(String(10), default="agent")
    status: Mapped[str] = mapped_column(String(20), default="proposed", index=True)
    title: Mapped[str] = mapped_column(String(300), default="")
    scene_prompt: Mapped[str] = mapped_column(Text, default="")
    image_id: Mapped[int | None] = mapped_column(ForeignKey("cover_images.id"), nullable=True)
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    reason: Mapped[str] = mapped_column(Text, default="")
    validation_json: Mapped[str] = mapped_column(Text, default="{}")
    generation_model: Mapped[str | None] = mapped_column(String(200), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)


class CoverImage(Base):
    """One attempt to make the scene picture of a cover with the image model: the prompt, what the model reported (tokens of text and image, in and out), the runtime,
    the cost booked in the ledger (an estimate until the gateway's rate is confirmed) and the file. A failed attempt is kept with its error."""

    __tablename__ = "cover_images"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id"), index=True)
    language: Mapped[str] = mapped_column(String(20), index=True)
    cover_key: Mapped[str] = mapped_column(String(10), index=True)
    proposal_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    attempt: Mapped[int] = mapped_column(Integer, default=1)
    model: Mapped[str] = mapped_column(String(100))
    size: Mapped[str] = mapped_column(String(20))
    prompt: Mapped[str] = mapped_column(Text, default="")
    ok: Mapped[bool] = mapped_column(Boolean, default=False)
    error: Mapped[str | None] = mapped_column(String(300), nullable=True)
    file_path: Mapped[str | None] = mapped_column(String(300), nullable=True)
    request_id: Mapped[str | None] = mapped_column(String(80), nullable=True)
    text_tokens_in: Mapped[int | None] = mapped_column(Integer, nullable=True)
    image_tokens_in: Mapped[int | None] = mapped_column(Integer, nullable=True)
    text_tokens_out: Mapped[int | None] = mapped_column(Integer, nullable=True)
    image_tokens_out: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cost_usd: Mapped[float | None] = mapped_column(Float, nullable=True)
    cost_eur: Mapped[float | None] = mapped_column(Float, nullable=True)
    cost_source: Mapped[str | None] = mapped_column(String(30), nullable=True)
    provider_call_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)


class HostMemory(Base):
    """What the host remembers across episodes: opinions, reactions,
    corrections, unresolved questions and recurring themes — each tied to
    the case it came from. Only these rows (and the archive of covered
    cases) may be referred to as memories. kind: opinion | reaction |
    correction | open_question | theme. origin: host_plan (written by the
    pipeline) | editor (added or confirmed by a person)."""

    __tablename__ = "host_memories"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id"), index=True)
    kind: Mapped[str] = mapped_column(String(20), default="opinion", index=True)
    text: Mapped[str] = mapped_column(Text)
    origin: Mapped[str] = mapped_column(String(20), default="host_plan")
    host_plan_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)


class HostScene(Base):
    """One host segment on its way to the screen, step by step. Each step's
    result is saved before the next step starts, so a failure (ElevenLabs,
    HeyGen) is retried from where it stopped — the text, the voice and an
    accepted provider job are never produced twice.

    status: planned → voice_ready → avatar_uploaded → avatar_requested →
    avatar_ready (→ composited, timeline insertion). failed_step/last_error
    describe the last failure; the status stays at the last good step.
    history_json: every attempt of every step ({at, step, outcome, detail})."""

    __tablename__ = "host_scenes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id"), index=True)
    story_version_id: Mapped[int] = mapped_column(Integer, index=True)
    host_segments_id: Mapped[int] = mapped_column(Integer, index=True)
    host_segment_id: Mapped[str] = mapped_column(String(20))      # S1, S2 …
    language: Mapped[str] = mapped_column(String(10), index=True)
    channel: Mapped[str] = mapped_column(String(100))
    position: Mapped[str | None] = mapped_column(String(20), nullable=True)
    beat_id: Mapped[str | None] = mapped_column(String(20), nullable=True)
    # the words — frozen when the scene is planned (sha256 ties every
    # later artifact to exactly this text)
    text: Mapped[str] = mapped_column(Text, default="")
    text_sha256: Mapped[str] = mapped_column(String(64), default="")
    # studio and framing
    studio_profile_id: Mapped[str] = mapped_column(String(50))
    studio_asset_id: Mapped[str] = mapped_column(String(80))
    framing_preset: Mapped[str] = mapped_column(String(20))
    host_position_json: Mapped[str] = mapped_column(Text, default="{}")
    host_scale: Mapped[float | None] = mapped_column(Float, nullable=True)
    background_mode: Mapped[str] = mapped_column(String(40),
                                                 default="transparent_avatar_over_studio")
    planned_start: Mapped[float | None] = mapped_column(Float, nullable=True)
    planned_duration: Mapped[float | None] = mapped_column(Float, nullable=True)
    # voice step
    voice_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    voice_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    voice_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    voice_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)
    voice_meta_json: Mapped[str] = mapped_column(Text, default="{}")
    # What the checks of the voice found: Whisper, the pronunciation listening, the fixes tried and
    # the flags a person has to look at.
    voice_checks_json: Mapped[str] = mapped_column(Text, default="{}")
    # The outfit of this video and the look the director's plan was mapped to (with why, and the
    # looks that were considered); the outfit is the same in every scene of the video.
    host_outfit_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # the outfit the owner chose for this scene alone (None: the video's outfit of its language)
    chosen_outfit_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    look_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    look_choice_json: Mapped[str] = mapped_column(Text, default="{}")
    # avatar steps
    avatar_provider: Mapped[str | None] = mapped_column(String(30), nullable=True)
    avatar_id: Mapped[str | None] = mapped_column(String(100), nullable=True)   # look used
    provider_asset_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    provider_asset_voice_sha: Mapped[str | None] = mapped_column(String(64), nullable=True)
    provider_job_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    provider_job_voice_sha: Mapped[str | None] = mapped_column(String(64), nullable=True)
    provider_generation: Mapped[int] = mapped_column(Integer, default=0)
    avatar_video_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    avatar_video_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    avatar_meta_json: Mapped[str] = mapped_column(Text, default="{}")
    # bookkeeping
    status: Mapped[str] = mapped_column(String(30), default="planned", index=True)
    failed_step: Mapped[str | None] = mapped_column(String(30), nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    attempts_json: Mapped[str] = mapped_column(Text, default="{}")
    history_json: Mapped[str] = mapped_column(Text, default="[]")
    running_since: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    # Part 6g: the persona file and its sha256 these results were made under.
    persona_file: Mapped[str | None] = mapped_column(String(300), nullable=True)
    persona_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # Part 7c: the stage direction stored with the scene, and its sha256.
    direction_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    direction_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)


class EpisodeIdentity(Base):
    """The public identity of one case in one channel language: editorial
    title, localized status and the YouTube title built from them. The
    episode number is internal (`episode_sequence`) and never part of the
    default public title. Once published, the title only changes through
    an explicit revision (`title_version`)."""

    __tablename__ = "episode_identities"
    __table_args__ = (UniqueConstraint("case_id", "language", name="uq_episode_identity"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id"), index=True)
    case_uid: Mapped[str | None] = mapped_column(String(20), index=True)
    episode_sequence: Mapped[int | None] = mapped_column(Integer, nullable=True)
    channel_id: Mapped[str] = mapped_column(String(40))
    language: Mapped[str] = mapped_column(String(10))
    editorial_title: Mapped[str | None] = mapped_column(String(300), nullable=True)
    resolution_status: Mapped[str | None] = mapped_column(String(30), nullable=True)
    resolution_label: Mapped[str | None] = mapped_column(String(60), nullable=True)
    youtube_title: Mapped[str | None] = mapped_column(String(200), nullable=True)
    title_family_id: Mapped[str | None] = mapped_column(String(40), nullable=True, index=True)
    thumbnail_title: Mapped[str | None] = mapped_column(String(100), nullable=True)
    thumbnail_status_label: Mapped[str | None] = mapped_column(String(60), nullable=True)
    host_outfit_id: Mapped[str | None] = mapped_column(String(60), nullable=True)
    host_reference_asset: Mapped[str | None] = mapped_column(String(120), nullable=True)
    # an editor approved this title (naming flow); a title copied from the
    # story's own draft is not approved
    title_approved: Mapped[bool] = mapped_column(Boolean, default=False)
    # who chose the title: "owner" (approved or edited by the owner: never changed by the app), "auto" (the best title-and-cover pair, chosen by the app; the owner may replace it), "" (before this existed)
    title_source: Mapped[str] = mapped_column(String(10), default="")
    published: Mapped[bool] = mapped_column(Boolean, default=False)
    published_title: Mapped[str | None] = mapped_column(String(300), nullable=True)
    published_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    title_version: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, onupdate=utc_now)


class CaseTitleCandidate(Base):
    """One proposed editorial title for a case in one language. Rejected
    candidates are kept so the same title is never proposed again."""

    __tablename__ = "case_title_candidates"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id"), index=True)
    language: Mapped[str] = mapped_column(String(10), index=True)
    title: Mapped[str] = mapped_column(String(300))
    title_norm: Mapped[str] = mapped_column(String(300), index=True)
    title_family_id: Mapped[str | None] = mapped_column(String(40), nullable=True, index=True)
    editorial_concept: Mapped[str | None] = mapped_column(Text, nullable=True)
    generation_round: Mapped[int] = mapped_column(Integer, default=1)
    # candidate | selected | rejected
    status: Mapped[str] = mapped_column(String(20), default="candidate", index=True)
    rejection_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    exact_collision: Mapped[bool] = mapped_column(Boolean, default=False)
    near_collision_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    semantic_collision_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    collision_with: Mapped[str | None] = mapped_column(Text, nullable=True)
    memorability_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    curiosity_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    specificity_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    brevity_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    sensationalism_risk: Mapped[float | None] = mapped_column(Float, nullable=True)
    spoiler_risk: Mapped[float | None] = mapped_column(Float, nullable=True)
    epistemic_risk: Mapped[float | None] = mapped_column(Float, nullable=True)
    critic_json: Mapped[str] = mapped_column(Text, default="{}")
    # generated | manual
    origin: Mapped[str] = mapped_column(String(20), default="generated")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)


class Thumbnail(Base):
    """HISTORY: one thumbnail the app composed for an episode identity (case + language) before the owner took over the covers (owner order 2026-12-10). Nothing writes or reads it any more."""

    __tablename__ = "thumbnails"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id"), index=True)
    language: Mapped[str] = mapped_column(String(10), index=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    # draft | approved | rejected
    status: Mapped[str] = mapped_column(String(20), default="draft", index=True)
    brief_json: Mapped[str] = mapped_column(Text, default="{}")
    critic_json: Mapped[str] = mapped_column(Text, default="{}")
    layout_json: Mapped[str] = mapped_column(Text, default="{}")
    file_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    outfit_id: Mapped[str | None] = mapped_column(String(60), nullable=True)
    host_asset_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    primary_asset_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    secondary_asset_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status_label: Mapped[str | None] = mapped_column(String(60), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)
    decided_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)


class ProviderCall(Base):
    """One outgoing HTTP call to an outside service (LLM, voice, search, stock footage...).
    Only host, path (no query string), status, timing and usage numbers are kept, never keys or content."""

    __tablename__ = "provider_calls"
    __table_args__ = (Index("ix_provider_calls_case_created", "case_id", "created_at"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, index=True)
    host: Mapped[str] = mapped_column(String(120), index=True)
    method: Mapped[str] = mapped_column(String(10))
    path: Mapped[str] = mapped_column(String(300))
    status: Mapped[int | None] = mapped_column(Integer, nullable=True)
    ok: Mapped[bool] = mapped_column(Boolean, default=True)
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)
    bytes_in: Mapped[int | None] = mapped_column(Integer, nullable=True)
    tokens_in: Mapped[int | None] = mapped_column(Integer, nullable=True)
    tokens_out: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Of tokens_in, the tokens the provider served from its prompt cache; and of
    # tokens_out, the reasoning tokens.
    tokens_cached: Mapped[int | None] = mapped_column(Integer, nullable=True)
    tokens_reasoning: Mapped[int | None] = mapped_column(Integer, nullable=True)
    reasoning_effort: Mapped[str | None] = mapped_column(String(20), nullable=True)
    # Tokens written to the prompt cache (None = the provider reported none) and the hash of the
    # reusable start of the prompt as sent; request_id is the gateway's id for the call.
    cache_write_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    prompt_prefix_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # Where cost_eur comes from: "provider_reported" (the gateway's own cost), "computed_from_tokens"
    # (the configured price table applied to reported tokens) or "estimate" (the provider reported no usage).
    cost_source: Mapped[str | None] = mapped_column(String(24), nullable=True)
    cost_usd: Mapped[float | None] = mapped_column(Float, nullable=True)
    error: Mapped[str | None] = mapped_column(String(200), nullable=True)
    request_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    case_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    stage: Mapped[str | None] = mapped_column(String(80), nullable=True, index=True)
    model: Mapped[str | None] = mapped_column(String(200), nullable=True)
    units: Mapped[float | None] = mapped_column(Float, nullable=True)
    cost_eur: Mapped[float | None] = mapped_column(Float, nullable=True)
    # True when the provider returned no usage and the configured stage
    # estimate was recorded as a conservative ledger placeholder.
    estimated: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # Recorded/e2e calls are retained for auditability but never count toward
    # a case's spend or EUR budget cap.
    is_test_data: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # Set when the case was deleted: the ledger rows are kept forever, marked.
    case_deleted: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    documentary_job_id: Mapped[int | None] = mapped_column(
        ForeignKey("documentary_jobs.id"), nullable=True, index=True
    )
    # The cost dashboard's view of the row (app/costs): which language and pipeline step it was paid for, the vendor, the
    # object, how sure the price is, how the values were found ("live" or "rule" for old rows) and, when this row only
    # repeats another row of the same call, the id of the row that is counted.
    language: Mapped[str | None] = mapped_column(String(20), nullable=True, index=True)
    step: Mapped[str | None] = mapped_column(String(40), nullable=True, index=True)
    vendor: Mapped[str | None] = mapped_column(String(40), nullable=True, index=True)
    subject: Mapped[str | None] = mapped_column(String(120), nullable=True)
    accuracy: Mapped[str | None] = mapped_column(String(16), nullable=True)
    attribution: Mapped[str | None] = mapped_column(String(10), nullable=True)
    duplicate_of: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)


class CostInvoice(Base):
    """A vendor's real bill for one month, typed in by the owner: the ledger is compared with it."""

    __tablename__ = "cost_invoices"
    __table_args__ = (UniqueConstraint("vendor", "period", name="uq_cost_invoice_vendor_period"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    vendor: Mapped[str] = mapped_column(String(40))
    period: Mapped[str] = mapped_column(String(7))
    amount_eur: Mapped[float] = mapped_column(Float)
    note: Mapped[str | None] = mapped_column(String(300), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)


class CaseEvent(Base):
    """Audit trail of case controls: every pause/resume/stop/delete/restore — who,
    when, case, stage, reason, state before/after and the cost at that moment. The
    case_id is deliberately not a foreign key: the row must outlive a deleted case."""

    __tablename__ = "case_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    case_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    case_name: Mapped[str | None] = mapped_column(String(500), nullable=True)
    action: Mapped[str] = mapped_column(String(30), index=True)
    actor: Mapped[str] = mapped_column(String(120))
    stage: Mapped[str | None] = mapped_column(String(60), nullable=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    state_before: Mapped[str | None] = mapped_column(String(30), nullable=True)
    state_after: Mapped[str | None] = mapped_column(String(30), nullable=True)
    cost_eur_at_event: Mapped[float | None] = mapped_column(Float, nullable=True)
    detail_json: Mapped[str] = mapped_column(Text, default="{}")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)


class CaseTombstone(Base):
    """The record of a deleted case that survives it: id, name, deleted at, who,
    total cost — cost history stays exportable after the case row is gone."""

    __tablename__ = "case_tombstones"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    case_id: Mapped[int] = mapped_column(Integer, index=True)
    name: Mapped[str] = mapped_column(String(500))
    slug: Mapped[str | None] = mapped_column(String(500), nullable=True)
    who: Mapped[str] = mapped_column(String(120))
    total_cost_eur: Mapped[float | None] = mapped_column(Float, nullable=True)
    deleted_at: Mapped[datetime] = mapped_column(UTCDateTime)
    restore_until: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    restored_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    purged_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)


class PolicyEvent(Base):
    """Durable record of a policy decision or retry/audit outcome."""

    __tablename__ = "policy_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, index=True)
    case_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    production_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    language: Mapped[str | None] = mapped_column(String(20), nullable=True, index=True)
    policy: Mapped[str | None] = mapped_column(String(80), nullable=True)
    rule_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    decision: Mapped[str | None] = mapped_column(String(40), nullable=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    context_json: Mapped[str] = mapped_column(Text, default="{}")


class OverrideLog(Base):
    """Every human override, including who made it and how it was reverted."""

    __tablename__ = "override_log"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, index=True)
    actor: Mapped[str | None] = mapped_column(String(200), nullable=True)
    scope_type: Mapped[str | None] = mapped_column(String(80), nullable=True)
    scope_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    field: Mapped[str | None] = mapped_column(String(200), nullable=True)
    old_value_json: Mapped[str] = mapped_column(Text, default="null")
    new_value_json: Mapped[str] = mapped_column(Text, default="null")
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    reverted_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    reverted_by: Mapped[str | None] = mapped_column(String(200), nullable=True)


class EditorialReviewDecision(Base):
    """One automatic editorial review of a picture with unclear rights: who decided, what, and why."""

    __tablename__ = "editorial_review_decisions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id"), index=True)
    asset_id: Mapped[int] = mapped_column(ForeignKey("visual_assets.id"), index=True)
    asset_code: Mapped[str] = mapped_column(String(40), index=True)
    verdict: Mapped[str] = mapped_column(String(20), index=True)   # approved | rejected | kept
    reasons_json: Mapped[str] = mapped_column(Text, default="[]")
    details_json: Mapped[str] = mapped_column(Text, default="{}")
    model: Mapped[str | None] = mapped_column(String(100), nullable=True)
    mode: Mapped[str] = mapped_column(String(20), default="auto")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, index=True)


class AppSetting(Base):
    """Small operator settings that must survive restarts (backup schedule...). One JSON document per key."""

    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(String(80), primary_key=True)
    value_json: Mapped[str] = mapped_column(Text, default="{}")
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)


class BackupRun(Base):
    """One database backup, manual or scheduled."""

    __tablename__ = "backup_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    started_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, index=True)
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    trigger: Mapped[str] = mapped_column(String(12), default="manual")   # manual | scheduled
    status: Mapped[str] = mapped_column(String(12), default="running", index=True)  # running | ok | failed
    dest_dir: Mapped[str] = mapped_column(Text, default="")
    file_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    size_bytes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)


class ExtractionCache(Base):
    """Part 2(e): the same content, prompt version and model is never
    extracted twice — across cases that share a source, and across a
    restart. Keyed by a hash of the extracted content, never the content
    itself (kept small; the real text lives on Source/SourceChunk).

    Test-writing note: this cache is shared across the whole test DB with
    no per-test scoping. Two tests using the exact same literal source
    text will silently serve each other's fake results. Salt test fixture
    text with a short uuid (see tests/test_evidence_depth.py) rather than
    reusing a fixed string across tests.
    """

    __tablename__ = "extraction_cache"
    __table_args__ = (
        UniqueConstraint("content_hash", "prompt_version", "model", name="uq_extraction_cache_key"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    content_hash: Mapped[str] = mapped_column(String(64), index=True)
    prompt_version: Mapped[str] = mapped_column(String(64))
    model: Mapped[str] = mapped_column(String(200))
    result_json: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)


class HostAppearance(Base):
    """What the host looked like in one appearance (Part 7d): the visual
    memory the stage director reads to avoid repeating a whole combination.
    Written once per accepted direction, in the same transaction as the scene's
    direction; never for a failed or rejected one."""

    __tablename__ = "host_appearances"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id"), index=True)
    host_scene_id: Mapped[int] = mapped_column(
        ForeignKey("host_scenes.id"), unique=True, index=True
    )
    language: Mapped[str] = mapped_column(String(10))
    channel: Mapped[str] = mapped_column(String(100), index=True)
    position: Mapped[str | None] = mapped_column(String(20), nullable=True)
    studio_profile_id: Mapped[str] = mapped_column(String(100))
    shots_json: Mapped[str] = mapped_column(Text, default="[]")
    outfit_id: Mapped[str] = mapped_column(String(100))
    look_id: Mapped[str | None] = mapped_column(String(200), nullable=True)
    posture: Mapped[str] = mapped_column(String(60))
    gestures_json: Mapped[str] = mapped_column(Text, default="[]")
    lighting: Mapped[str] = mapped_column(String(60))
    emotion: Mapped[str] = mapped_column(String(40))
    interaction_pattern: Mapped[str | None] = mapped_column(Text, nullable=True)
    persona_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    direction_sha256: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, index=True)


class HostOutfit(Base):
    """The host's outfit for ONE video: one case and one language. Exactly one outfit is selected
    per case and language and it stays the same for every host scene of that video; its looks
    (camera, framing, pose) are what the stage director chooses from."""

    __tablename__ = "host_outfits"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id"), index=True)
    language: Mapped[str] = mapped_column(String(10), index=True)
    name: Mapped[str] = mapped_column(String(200))
    # the outfit of the app's registry (data/outfits/<slug>/) the pictures come from, or None
    # when an own reference picture is given
    outfit_ref: Mapped[str | None] = mapped_column(String(100), nullable=True)
    reference_image_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    reference_image_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # draft | selected | retired (one selected per case and language)
    status: Mapped[str] = mapped_column(String(20), default="draft", index=True)
    # O2 "one fixed picture": this approved look is used for every appearance of the video
    # (no rotation); None = the fitting approved looks rotate in their stored order.
    fixed_look_id: Mapped[int | None] = mapped_column(
        ForeignKey("host_looks.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)
    selected_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)


class HostSectionOutfit(Base):
    """The outfit the owner chose for ONE section (S1, S2 ...) of the host in one language of a case. It exists before any
    text or host scene does; a scene of that section wears it unless the owner chose another one for that scene alone."""

    __tablename__ = "host_section_outfits"
    __table_args__ = (UniqueConstraint("case_id", "language", "section", name="uq_host_section_outfit"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id"), index=True)
    language: Mapped[str] = mapped_column(String(10))
    section: Mapped[str] = mapped_column(String(20))
    outfit_id: Mapped[int] = mapped_column(ForeignKey("host_outfits.id"))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)


class CaseCrimeScene(Base):
    """A crime scene of a case, named once from the evidence and the same for every language: the films show a map of it and of no
    other place. `place` is the string a map search understands (the street address when the evidence has one, else the town);
    `mention_share` is how far into the story (0 to 1) it is first named, so a film of another language puts the map at the same
    stretch of its own narration; None when the story never names it."""

    __tablename__ = "case_crime_scenes"
    __table_args__ = (UniqueConstraint("case_id", "place", name="uq_case_crime_scene"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id"), index=True)
    place: Mapped[str] = mapped_column(String(300))
    kind: Mapped[str] = mapped_column(String(10))
    position: Mapped[int] = mapped_column(Integer, default=0)
    mention_share: Mapped[float | None] = mapped_column(Float, nullable=True)
    source: Mapped[str] = mapped_column(String(300), default="")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)


class HostLook(Base):
    """One look of the host in a channel's studio (Part 7b): a picture of
    him inside the locked studio master (camera, framing, outfit, pose) made
    on request with an image model, approved by the owner, then uploaded to
    HeyGen as a look. The stage director may only choose APPROVED looks."""

    __tablename__ = "host_looks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    studio_profile_id: Mapped[str] = mapped_column(String(100), index=True)
    language: Mapped[str] = mapped_column(String(10))
    camera: Mapped[str] = mapped_column(String(20))
    framing: Mapped[str] = mapped_column(String(20))
    outfit_id: Mapped[str] = mapped_column(String(100))
    # The outfit of a video this look belongs to (None for a look made before outfits belonged
    # to a case) and whether the host sits or stands in it.
    host_outfit_id: Mapped[int | None] = mapped_column(
        ForeignKey("host_outfits.id"), nullable=True, index=True)
    stance: Mapped[str] = mapped_column(String(10), default="SEATED", server_default="SEATED")
    pose: Mapped[str] = mapped_column(String(60))
    prompt: Mapped[str | None] = mapped_column(Text, nullable=True)
    image_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    image_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    image_model: Mapped[str | None] = mapped_column(String(100), nullable=True)
    # requested | generated | approved | rejected
    status: Mapped[str] = mapped_column(String(20), default="requested", index=True)
    approved_by: Mapped[str | None] = mapped_column(String(120), nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    rejected_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    heygen_look_id: Mapped[str | None] = mapped_column(String(200), nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)


class SharedReelAsset(Base):
    """A reusable piece of a host-led reel (outro avatar clip, end card, cover template, music
    track), created once per (asset_type, language, parameters, template_version) and reused by
    every later reel: a content-addressed cache with a use ledger, not a per-reel asset."""

    __tablename__ = "shared_reel_assets"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    asset_key: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    asset_type: Mapped[str] = mapped_column(String(40), index=True)
    language: Mapped[str] = mapped_column(String(10), index=True)
    template_version: Mapped[int] = mapped_column(Integer, default=1)
    parameters_json: Mapped[str] = mapped_column(Text, default="{}")
    file_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    use_count: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)
    last_used_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)


class ClosingClip(Base):
    """One stored variant of the host's closing clip (call to action + identity line): which
    look (outfit, position) and voice spoke which sentences, how long it is and what it cost.
    The video file and its use counter live in the shared asset store row with the same key."""

    __tablename__ = "closing_clips"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    asset_key: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    language: Mapped[str] = mapped_column(String(10), index=True)
    kind: Mapped[str] = mapped_column(String(30))
    look_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    heygen_look_id: Mapped[str] = mapped_column(String(80))
    outfit_label: Mapped[str] = mapped_column(String(200))
    position: Mapped[str] = mapped_column(String(80))
    voice_id: Mapped[str] = mapped_column(String(80))
    sentences_json: Mapped[str] = mapped_column(Text)
    duration_seconds: Mapped[float] = mapped_column(Float)
    cost_eur: Mapped[float] = mapped_column(Float, default=0.0)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)


class HostLedMusicTrack(Base):
    """One real, generated music track in the host-led-reel library: full provenance (prompt,
    provider/model, generation id, plan name, licence terms as read and when) plus the owner's
    manual Content ID checklist outcome. A track marked 'claimed' is excluded from selection."""

    __tablename__ = "host_led_music_tracks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    channel: Mapped[str] = mapped_column(String(10), index=True)
    mood: Mapped[str] = mapped_column(String(40), index=True)
    prompt: Mapped[str] = mapped_column(Text)
    provider: Mapped[str] = mapped_column(String(40))
    model_id: Mapped[str] = mapped_column(String(40))
    provider_generation_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    plan_name: Mapped[str | None] = mapped_column(String(80), nullable=True)
    duration_seconds: Mapped[float] = mapped_column(Float)
    bpm_estimate: Mapped[float | None] = mapped_column(Float, nullable=True)
    bpm_method: Mapped[str | None] = mapped_column(String(40), nullable=True)
    file_path: Mapped[str] = mapped_column(Text)
    file_sha256: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    licence_note: Mapped[str] = mapped_column(Text)
    terms_url: Mapped[str] = mapped_column(Text)
    terms_recorded_date: Mapped[str] = mapped_column(String(20))
    asset_store_key: Mapped[str | None] = mapped_column(String(64), nullable=True)
    content_id_status: Mapped[str] = mapped_column(String(20), default="pending")
    content_id_checked: Mapped[bool] = mapped_column(Boolean, default=False)
    content_id_checked_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    content_id_result: Mapped[str | None] = mapped_column(Text, nullable=True)
    excluded: Mapped[bool] = mapped_column(Boolean, default=False)
    excluded_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)


class HostLedMusicUsage(Base):
    """One reel's use of one host-led music track, so selection can avoid repeating a track
    within the configured recent-clips window for a channel."""

    __tablename__ = "host_led_music_usage"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    track_id: Mapped[int] = mapped_column(ForeignKey("host_led_music_tracks.id"), index=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id"), index=True)
    reel_key: Mapped[str] = mapped_column(String(80))
    used_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)


@event.listens_for(MusicTrack, "before_insert")
@event.listens_for(MusicTrack, "before_update")
def _music_track_needs_situation(_mapper, _connection, track: MusicTrack) -> None:
    """A track is never saved without the situation text and tags that tell agents when to use it."""
    if not (track.situation or "").strip() or not json.loads(track.tags_json or "[]"):
        raise ValueError(f"music track {track.track_code}: situation text and tags are required")


class AutopilotRun(Base):
    """One press of the Start button: the case it works on, the languages it covers, a step log,
    the "needs you" list (what only the owner may decide) and the film jobs it started."""

    __tablename__ = "autopilot_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id"), index=True)
    candidate_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    languages_json: Mapped[str] = mapped_column(Text)
    # running | waiting_owner | completed | failed
    status: Mapped[str] = mapped_column(String(20), default="running", index=True)
    stage: Mapped[str | None] = mapped_column(String(60), nullable=True)
    steps_json: Mapped[str] = mapped_column(Text, default="[]")
    needs_you_json: Mapped[str] = mapped_column(Text, default="[]")
    estimate_json: Mapped[str] = mapped_column(Text, default="{}")
    film_job_ids_json: Mapped[str] = mapped_column(Text, default="{}")
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)
    completed_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)


class OrchestratorState(Base):
    """What the orchestrator saw at its last look (one row, written by the worker every tick, read by the API): the machine, the
    providers' limits, the last decision about starting a film and the recent changes of it."""

    __tablename__ = "orchestrator_state"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    snapshot_json: Mapped[str] = mapped_column(Text, default="{}")
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, onupdate=utc_now)


class CaseProduction(Base):
    """The production choices of one case, saved on the case page before the Autopilot is pressed: the
    languages to produce (a language that is not in the list is never produced). The host outfit of each
    language is kept with the case's outfits, not here."""

    __tablename__ = "case_production"

    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id"), primary_key=True)
    languages_json: Mapped[str] = mapped_column(Text, default="[]")
    saved_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, onupdate=utc_now)


class ChannelSetting(Base):
    """The placeholder for one channel (language x platform): a handle the owner types and a
    `connected` flag that stays false until a real integration exists. Never a credential."""

    __tablename__ = "channel_settings"
    __table_args__ = (UniqueConstraint("language", "platform", name="uq_channel_setting"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    language: Mapped[str] = mapped_column(String(10))
    platform: Mapped[str] = mapped_column(String(30))
    handle: Mapped[str] = mapped_column(String(200), default="")
    connected: Mapped[bool] = mapped_column(Boolean, default=False)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)


class PublishRequest(Base):
    """A dry-run upload request: exactly what would be sent to a platform and when it is
    scheduled. Nothing is sent; `status` stays 'dry_run'."""

    __tablename__ = "publish_requests"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("autopilot_runs.id"), index=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id"))
    language: Mapped[str] = mapped_column(String(10))
    platform: Mapped[str] = mapped_column(String(30))
    kind: Mapped[str] = mapped_column(String(10))
    short_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    request_json: Mapped[str] = mapped_column(Text)
    scheduled_for: Mapped[datetime] = mapped_column(UTCDateTime)
    status: Mapped[str] = mapped_column(String(20), default="dry_run")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)


class OutfitItem(Base):
    """One photo in the outfit library (``data/outfits/<studio>/<outfit>/…``).

    The folder is the source of truth; this table is its mirror — hash-tracked,
    marked ``missing_on_disk`` when a file goes away, never deleted.
    """

    __tablename__ = "outfit_items"
    __table_args__ = (UniqueConstraint("studio", "outfit_slug", "situation",
                                       name="uq_outfit_items_key"),
                      Index("ix_outfit_items_studio_outfit", "studio", "outfit_slug"))

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    studio: Mapped[str] = mapped_column(String(20))
    outfit_slug: Mapped[str] = mapped_column(String(120))
    situation: Mapped[str] = mapped_column(String(160))
    file_path: Mapped[str] = mapped_column(String(500))
    sha256: Mapped[str] = mapped_column(String(64))
    size_bytes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    width: Mapped[int | None] = mapped_column(Integer, nullable=True)
    height: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="available", index=True)
    stance: Mapped[str] = mapped_column(String(20), default="unknown")
    pose_detail_json: Mapped[str] = mapped_column(Text, default="{}")
    issues_json: Mapped[str] = mapped_column(Text, default="[]")
    first_seen_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)
    last_seen_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)


class OutfitDefault(Base):
    """The outfit and library photos the owner chose last for one language: pre-filled for the next film until the
    owner changes them again."""

    __tablename__ = "outfit_defaults"

    language: Mapped[str] = mapped_column(String(20), primary_key=True)
    outfit_ref: Mapped[str] = mapped_column(String(200))
    item_ids_json: Mapped[str] = mapped_column(Text, default="[]")
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)


class OutfitScan(Base):
    """One rescan of the outfit library and its outcome."""

    __tablename__ = "outfit_scans"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    trigger: Mapped[str] = mapped_column(String(30))
    started_at: Mapped[datetime] = mapped_column(UTCDateTime)
    finished_at: Mapped[datetime] = mapped_column(UTCDateTime)
    found: Mapped[int] = mapped_column(Integer, default=0)
    added: Mapped[int] = mapped_column(Integer, default=0)
    updated: Mapped[int] = mapped_column(Integer, default=0)
    missing: Mapped[int] = mapped_column(Integer, default=0)
    problems_json: Mapped[str] = mapped_column(Text, default="[]")


class MvpRequirement(Base):
    """One visual requirement of the Main Visual Planner: what a beat's viewer needs to see,
    tied to a reveal-graph node, with the search rounds it has used and its shortage if unmet."""

    __tablename__ = "mvp_requirements"
    __table_args__ = (UniqueConstraint("visual_plan_id", "requirement_key", name="uq_mvp_requirement_key"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id"), index=True)
    visual_plan_id: Mapped[int] = mapped_column(ForeignKey("visual_plans.id"), index=True)
    graph_id: Mapped[int | None] = mapped_column(ForeignKey("reveal_graphs.id"), nullable=True)
    requirement_key: Mapped[str] = mapped_column(String(80))
    beat_id: Mapped[str] = mapped_column(String(20), index=True)
    node_key: Mapped[str | None] = mapped_column(String(120), nullable=True)
    function: Mapped[str] = mapped_column(String(30))
    entity_key: Mapped[str | None] = mapped_column(String(120), nullable=True, index=True)
    role_needed: Mapped[str] = mapped_column(String(20), default="context")
    priority: Mapped[str] = mapped_column(String(10), default="medium")
    spec_json: Mapped[str] = mapped_column(Text, default="{}")
    status: Mapped[str] = mapped_column(String(20), default="open", index=True)
    rounds_used: Mapped[int] = mapped_column(Integer, default=0)
    shortage_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)

    search_rounds = relationship("MvpSearchRound", cascade="all, delete-orphan")
    candidates = relationship("MvpCandidate", cascade="all, delete-orphan")


class MvpSearchRound(Base):
    """One external search for one unmet requirement: provider, query, yield and cost."""

    __tablename__ = "mvp_search_rounds"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    requirement_id: Mapped[int] = mapped_column(ForeignKey("mvp_requirements.id"), index=True)
    round_no: Mapped[int] = mapped_column(Integer)
    provider: Mapped[str] = mapped_column(String(30))
    query: Mapped[str] = mapped_column(Text)
    new_candidates: Mapped[int] = mapped_column(Integer, default=0)
    cost_eur: Mapped[float | None] = mapped_column(Float, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)


class MvpCandidate(Base):
    """A library asset judged for one requirement. Provenance, identity/context, rights, ethics and
    scene suitability are separate decisions; only `approved` may be shown, and unknown, needs_review
    or transient_failure never count as approval."""

    __tablename__ = "mvp_candidates"
    __table_args__ = (UniqueConstraint("requirement_id", "visual_asset_id", name="uq_mvp_candidate"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    requirement_id: Mapped[int] = mapped_column(ForeignKey("mvp_requirements.id"), index=True)
    visual_asset_id: Mapped[int] = mapped_column(ForeignKey("visual_assets.id"), index=True)
    role: Mapped[str | None] = mapped_column(String(20), nullable=True)
    provenance_status: Mapped[str] = mapped_column(String(20), default="unknown")
    identity_status: Mapped[str] = mapped_column(String(20), default="unknown")
    rights_status: Mapped[str] = mapped_column(String(20), default="unknown")
    ethics_status: Mapped[str] = mapped_column(String(20), default="unknown")
    scene_status: Mapped[str] = mapped_column(String(20), default="unknown")
    final_status: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    reasons_json: Mapped[str] = mapped_column(Text, default="[]")
    verifiers_json: Mapped[str] = mapped_column(Text, default="[]")
    dismissed_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)   # the owner cleared a rejected entry from the review; the verdict stays
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, onupdate=utc_now)


class PersonPhotoHint(Base):
    """The person-photo inspector's table (before the planner plans): for a person the narration names for the FIRST time, the approved
    photos of that person that give nothing away at that point of the text, best first. The main planner reads it and uses the photos
    where its own rules allow."""

    __tablename__ = "person_photo_hints"
    __table_args__ = (Index("ix_person_photo_hints_film", "case_id", "language"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id"), index=True)
    visual_plan_id: Mapped[int] = mapped_column(ForeignKey("visual_plans.id"), index=True)
    language: Mapped[str] = mapped_column(String(20))
    entity_key: Mapped[str] = mapped_column(String(120))
    person_name: Mapped[str] = mapped_column(String(200))
    mention_start: Mapped[float] = mapped_column(Float)              # where in the film the text names the person for the first time
    mention_text: Mapped[str] = mapped_column(Text, default="")
    visual_asset_id: Mapped[int] = mapped_column(ForeignKey("visual_assets.id"), index=True)
    rank: Mapped[int] = mapped_column(Integer, default=1)            # 1 = the photo the planner should prefer
    reason: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)


class EntityNameForm(Base):
    """How the narration of one language (of one text) writes the name of one entity of the case: its full name, first and last name as the
    text spells them. The planner's rules that find a named person or place read it; a Latin-script language is matched by the slug alone."""

    __tablename__ = "entity_name_forms"
    __table_args__ = (UniqueConstraint("case_id", "language", "entity_key", name="uq_entity_name_forms"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id"), index=True)
    language: Mapped[str] = mapped_column(String(20))
    entity_key: Mapped[str] = mapped_column(String(120))
    text_hash: Mapped[str] = mapped_column(String(64))              # the narration the forms were read from
    forms_json: Mapped[str] = mapped_column(Text, default="{}")      # {"full": [...], "first": [...], "last": [...]}
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)


class MvpFilmReview(Base):
    """The persisted owner-review state of one rendered film. A film is a review candidate until
    the owner approves its exact checksum; nothing runs past AWAITING_OWNER_REVIEW without it."""

    __tablename__ = "mvp_film_reviews"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id"), index=True)
    language: Mapped[str] = mapped_column(String(5))
    production_script_id: Mapped[int | None] = mapped_column(ForeignKey("production_scripts.id"),
                                                             nullable=True)
    render_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    render_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    state: Mapped[str] = mapped_column(String(30), default="IMPLEMENTING", index=True)
    validation_json: Mapped[str] = mapped_column(Text, default="{}")
    owner_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)
    decided_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)


class VoiceReview(Base):
    """The hand review of one voiced narration (a person listens, corrects blocks, voices them again, assembles the narration, approves it), or of the host's
    voice of the same version (`kind` "host": its blocks are the host's scenes; there is nothing to assemble or approve)."""

    __tablename__ = "voice_reviews"
    __table_args__ = (UniqueConstraint("story_version_id", "kind", name="uq_voice_review_version_kind"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id"), index=True)
    story_version_id: Mapped[int] = mapped_column(ForeignKey("story_versions.id"), index=True)
    language: Mapped[str] = mapped_column(String(20))
    kind: Mapped[str] = mapped_column(String(12), default="narration")          # narration | host
    status: Mapped[str] = mapped_column(String(20), default="open")             # open | assembled | approved
    assembled_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    assembled_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    assembled_takes_json: Mapped[str] = mapped_column(Text, default="{}")      # block -> the take the assembled narration used
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)


class VoiceBlock(Base):
    """One block of a reviewed narration. `edited` stays true for good once a correction was made (the block is shown yellow); `draft_text` is a
    correction not yet sent to the voice."""

    __tablename__ = "voice_blocks"
    __table_args__ = (UniqueConstraint("review_id", "block_id", name="uq_voice_block"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    review_id: Mapped[int] = mapped_column(ForeignKey("voice_reviews.id"), index=True)
    block_id: Mapped[str] = mapped_column(String(80))
    position: Mapped[int] = mapped_column(Integer)
    canonical_text: Mapped[str] = mapped_column(Text)                          # the approved text of the block, never changed
    voice_text: Mapped[str] = mapped_column(Text)                              # the text of the active take
    draft_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    edited: Mapped[bool] = mapped_column(Boolean, default=False)
    removed: Mapped[bool] = mapped_column(Boolean, default=False, server_default=expression.false())   # taken out of the narration for good
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)


class VoiceBlockWord(Base):
    """A word of a block the person corrected: shown red for good. `finglish` is sent to the voice as an alias of the corrected word."""

    __tablename__ = "voice_block_words"
    __table_args__ = (UniqueConstraint("block_pk", "word_n", name="uq_voice_block_word"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    block_pk: Mapped[int] = mapped_column(ForeignKey("voice_blocks.id"), index=True)
    word_n: Mapped[int] = mapped_column(Integer)
    was: Mapped[str] = mapped_column(String(200))                               # the word before the first correction
    surface: Mapped[str] = mapped_column(String(200))                           # the word as corrected
    finglish: Mapped[str] = mapped_column(String(200), default="")
    pending: Mapped[bool] = mapped_column(Boolean, default=True)                # not sent to the voice yet
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)


class VoiceBlockTake(Base):
    """One voiced take of a block. Exactly one take of a block is active (ticked): the narration is assembled from the active ones."""

    __tablename__ = "voice_block_takes"
    __table_args__ = (UniqueConstraint("block_pk", "take_no", name="uq_voice_block_take"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    block_pk: Mapped[int] = mapped_column(ForeignKey("voice_blocks.id"), index=True)
    take_no: Mapped[int] = mapped_column(Integer)
    source: Mapped[str] = mapped_column(String(12))                             # original | correction
    text_sent: Mapped[str] = mapped_column(Text)
    request_json: Mapped[str] = mapped_column(Text, default="{}")               # the whole request, so the take can be found again without paying
    aliases_json: Mapped[str] = mapped_column(Text, default="[]")               # the alias rules sent (corrected word -> finglish)
    request_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    characters: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cost_eur: Mapped[float] = mapped_column(Float, default=0.0)
    duration_s: Mapped[float | None] = mapped_column(Float, nullable=True)
    active: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)


class VideoTagSet(Base):
    """The YouTube tags of one case in one language (documentary > Tags). `tags_json` is the working list in the owner's order: [{text, category, evidence}]. `origin` says
    who wrote it (ai, or edited by the owner), `approval` pending | approved | rejected. A regeneration never replaces an edited or approved list: its result waits
    in `candidate_json` until the owner takes it or drops it. `source_fingerprint` is that of the case facts the list was written from (a different one now means
    stale). `generation_status`: none | running | done | failed; a running set older than the configured timeout counts as interrupted."""

    __tablename__ = "video_tag_sets"
    __table_args__ = (UniqueConstraint("case_id", "language", name="uq_video_tag_set"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id"), index=True)
    language: Mapped[str] = mapped_column(String(20))
    tags_json: Mapped[str] = mapped_column(Text, default="[]")
    origin: Mapped[str] = mapped_column(String(10), default="ai")
    approval: Mapped[str] = mapped_column(String(10), default="pending")
    generation_status: Mapped[str] = mapped_column(String(10), default="none")
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    candidate_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    validation_json: Mapped[str] = mapped_column(Text, default="{}")
    char_count: Mapped[int] = mapped_column(Integer, default=0)
    source_fingerprint: Mapped[str | None] = mapped_column(String(64), nullable=True)
    generator_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    generation_model: Mapped[str | None] = mapped_column(String(200), nullable=True)
    generated_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, onupdate=utc_now)


class VideoChapters(Base):
    """The YouTube chapters of the film of one case in one language (documentary > Chapters): the list resolved on the finished film's timeline
    (`chapters_json`: chapters and what was dropped), its status (ok | omitted | no_plan | no_render | failed), the production script and chapter plan it was made from and
    their fingerprint (a changed render or plan makes a new list; the same ones keep it), and the estimated extra tokens and price the chapters added to the
    chapter writer's existing calls (`cost_json`)."""

    __tablename__ = "video_chapters"
    __table_args__ = (UniqueConstraint("case_id", "language", name="uq_video_chapters"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id"), index=True)
    language: Mapped[str] = mapped_column(String(20))
    video_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    production_script_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    plan_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(String(12), default="no_render")
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    chapters_json: Mapped[str] = mapped_column(Text, default="{}")
    duration_s: Mapped[float | None] = mapped_column(Float, nullable=True)
    fingerprint: Mapped[str | None] = mapped_column(String(64), nullable=True)
    method: Mapped[str | None] = mapped_column(String(200), nullable=True)
    generation_model: Mapped[str | None] = mapped_column(String(200), nullable=True)
    cost_json: Mapped[str] = mapped_column(Text, default="{}")
    resolved_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)


class VideoDescription(Base):
    """The YouTube description of the film of one case in one language (documentary > Descriptions): `narrative` (written by the chapter writer in its own call), `auto_text` (the whole
    description the app assembled from it: narrative, chapters, disclosure, hashtags, channel; no references) and `edited_text` (the owner's own text: when it exists it is the text
    used and the app never changes it). `status`: ok | no_plan (no narrative yet) | invalid (the narrative failed a check: the film keeps the plain description) | failed. The fingerprint is that
    of everything the assembled text was made from, so a change of chapters, title or sources rebuilds it without a model call."""

    __tablename__ = "video_descriptions"
    __table_args__ = (UniqueConstraint("case_id", "language", name="uq_video_descriptions"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id"), index=True)
    language: Mapped[str] = mapped_column(String(20))
    video_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    plan_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(String(12), default="no_plan")
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    narrative: Mapped[str] = mapped_column(Text, default="")
    auto_text: Mapped[str] = mapped_column(Text, default="")
    edited_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    validation_json: Mapped[str] = mapped_column(Text, default="{}")
    fingerprint: Mapped[str | None] = mapped_column(String(64), nullable=True)
    generation_model: Mapped[str | None] = mapped_column(String(200), nullable=True)
    cost_json: Mapped[str] = mapped_column(Text, default="{}")
    resolved_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    edited_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)


class PublicationAccount(Base):
    """One destination account of the publishing layer: a platform and a language. The secret is never here: `secret_ref` only names where the owner keeps it."""

    __tablename__ = "publication_accounts"
    __table_args__ = (UniqueConstraint("platform", "language", name="uq_publication_account"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    platform: Mapped[str] = mapped_column(String(20))
    language: Mapped[str] = mapped_column(String(20))
    external_id: Mapped[str] = mapped_column(String(80), default="")
    display_name: Mapped[str] = mapped_column(String(200), default="")
    secret_ref: Mapped[str] = mapped_column(String(120), default="")
    status: Mapped[str] = mapped_column(String(20), default="not_connected")
    auto_eligible: Mapped[bool] = mapped_column(Boolean, default=False)
    auto_verified_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, onupdate=utc_now)


class Publication(Base):
    """One asset (a film or a Short) for one destination (platform and language): what is planned for it, its two approvals, and how far a live operation got.
    `content_hash` is the sha256 of the video file; `publication_hash` binds the approval to the file, the cover, the caption, the links and the settings.
    A file that is `published` (or whose publish outcome is unknown) on an account is never published there again."""

    __tablename__ = "publications"
    __table_args__ = (
        UniqueConstraint("case_id", "language", "platform", "kind", "asset_key", "revision", name="uq_publication_item"),
        Index("uq_publication_once", "platform", "account_id", "content_hash", unique=True,
              postgresql_where=text("status IN ('published', 'publish_uncertain')"),
              sqlite_where=text("status IN ('published', 'publish_uncertain')")),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id"), index=True)
    language: Mapped[str] = mapped_column(String(20), index=True)
    platform: Mapped[str] = mapped_column(String(20))
    kind: Mapped[str] = mapped_column(String(10), default="short")
    asset_key: Mapped[str] = mapped_column(String(10))
    revision: Mapped[int] = mapped_column(Integer, default=1, server_default="1")          # 1 for a Short's first publication; a new clip of an already published Short is revision 2, 3 ...
    video_id: Mapped[int | None] = mapped_column(ForeignKey("videos.id"), nullable=True, index=True)
    short_clip_id: Mapped[int | None] = mapped_column(ForeignKey("short_clips.id"), nullable=True)
    account_ref_id: Mapped[int | None] = mapped_column(ForeignKey("publication_accounts.id"), nullable=True)
    account_id: Mapped[str] = mapped_column(String(80), default="")
    content_hash: Mapped[str] = mapped_column(String(64), default="", index=True)
    video_path: Mapped[str] = mapped_column(Text, default="")
    caption: Mapped[str] = mapped_column(Text, default="")
    cover_ref: Mapped[str | None] = mapped_column(String(80), nullable=True)
    cover_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    visibility: Mapped[str] = mapped_column(String(20), default="private")
    metadata_json: Mapped[str] = mapped_column(Text, default="{}")
    metadata_source: Mapped[str] = mapped_column(String(10), default="default")
    sequence: Mapped[int | None] = mapped_column(Integer, nullable=True)
    mode: Mapped[str] = mapped_column(String(12), default="manual")
    status: Mapped[str] = mapped_column(String(20), default="draft", index=True)
    scheduled_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True, index=True)
    window_ends_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    publication_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    hash_inputs_json: Mapped[str] = mapped_column(Text, default="{}")
    content_approved_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    content_approved_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    publication_approved_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    publication_approved_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    attempt_count: Mapped[int] = mapped_column(Integer, default=0)
    container_id: Mapped[str | None] = mapped_column(String(80), nullable=True)
    remote_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    remote_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    published_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, onupdate=utc_now)


class RoutingLink(Base):
    """How viewers of one Short reach a film: a method, what is known about it (recorded, created, verified by a person) and the evidence. A stored URL is not a working link."""

    __tablename__ = "routing_links"
    __table_args__ = (UniqueConstraint("publication_id", "target_destination", "method", name="uq_routing_link"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    publication_id: Mapped[int] = mapped_column(ForeignKey("publications.id"), index=True)
    target_destination: Mapped[str] = mapped_column(String(30))
    method: Mapped[str] = mapped_column(String(24))
    status: Mapped[str] = mapped_column(String(26), default="manual_action_required")
    url: Mapped[str | None] = mapped_column(Text, nullable=True)
    evidence_note: Mapped[str] = mapped_column(Text, default="")
    verified_by: Mapped[str | None] = mapped_column(String(40), nullable=True)
    verified_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, onupdate=utc_now)


class FileHashCache(Base):
    """The sha256 of a large file, kept by path, size and modification time so that a page view does not read a film again. A live operation always hashes the file afresh."""

    __tablename__ = "file_hash_cache"

    path: Mapped[str] = mapped_column(String(1000), primary_key=True)
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    mtime_ns: Mapped[int] = mapped_column(BigInteger)
    sha256: Mapped[str] = mapped_column(String(64))
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, onupdate=utc_now)


class PublishingPlanRun(Base):
    """One run of the AI publishing plan of a case and language: its progress, the recommendations it made (hook analysis, the order of the Shorts per platform, the schedule and its
    reasons, the routing advice, the metadata of every destination), the models and the calls it used. Reopening the Studio shows the newest finished run; nothing is generated again
    unless the owner asks."""

    __tablename__ = "publishing_plan_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id"), index=True)
    language: Mapped[str] = mapped_column(String(20), index=True)
    status: Mapped[str] = mapped_column(String(12), default="running", index=True)
    input_fingerprint: Mapped[str] = mapped_column(String(64), default="")
    progress_json: Mapped[str] = mapped_column(Text, default="[]")
    result_json: Mapped[str] = mapped_column(Text, default="{}")
    agent_run_ids_json: Mapped[str] = mapped_column(Text, default="[]")
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    applied_json: Mapped[str] = mapped_column(Text, default="{}")
    started_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, onupdate=utc_now)


class YouTubeUploadSession(Base):
    """One resumable upload of one publication to YouTube: the session address Google gave (a secret: never returned by the API), how many bytes Google has, and what
    YouTube reported after the upload. At most one session per publication is active at a time (a partial unique index), so a second upload of the same publication can only
    resume the first. The video is uploaded private; nothing here publishes."""

    __tablename__ = "youtube_upload_sessions"
    __table_args__ = (
        Index("uq_youtube_session_active", "publication_id", unique=True,
              postgresql_where=text("status IN ('created', 'uploading', 'interrupted', 'uploaded', 'processing')"),
              sqlite_where=text("status IN ('created', 'uploading', 'interrupted', 'uploaded', 'processing')")),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    publication_id: Mapped[int] = mapped_column(ForeignKey("publications.id"), index=True)
    status: Mapped[str] = mapped_column(String(12), default="created", index=True)
    session_uri: Mapped[str | None] = mapped_column(Text, nullable=True)
    channel_id: Mapped[str] = mapped_column(String(40), default="")
    content_hash: Mapped[str] = mapped_column(String(64), default="")
    metadata_hash: Mapped[str] = mapped_column(String(64), default="")
    privacy: Mapped[str] = mapped_column(String(10), default="private")
    total_bytes: Mapped[int] = mapped_column(BigInteger, default=0)
    bytes_sent: Mapped[int] = mapped_column(BigInteger, default=0)
    remote_video_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    upload_status: Mapped[str | None] = mapped_column(String(20), nullable=True)
    processing_status: Mapped[str | None] = mapped_column(String(20), nullable=True)
    processing_percent: Mapped[int | None] = mapped_column(Integer, nullable=True)
    thumbnail_status: Mapped[str] = mapped_column(String(30), default="pending")
    captions_status: Mapped[str] = mapped_column(String(30), default="pending")
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    required_action: Mapped[str | None] = mapped_column(String(30), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, onupdate=utc_now)


class FacebookUploadSession(Base):
    """One upload of one publication to the Farsi Facebook Page: a Reel (start, binary upload, processing, finish) or a long film (resumable upload to a file handle, then the Page video).
    `ready` means uploaded but not yet finished on Facebook (a Reel Meta has processed, a film's file handle): nothing is on the Page yet. `drafted` and `published` are the two ways to finish (`uncertain`: the finish call got no answer, so the video may be public).
    At most one session per publication is active (partial unique index), and one file goes to one Page at most once (a second partial unique index over the active, drafted and
    published sessions), so a second upload of the same file can only resume the first."""

    __tablename__ = "facebook_upload_sessions"
    __table_args__ = (
        Index("uq_facebook_session_active", "publication_id", unique=True,
              postgresql_where=text("status IN ('created', 'uploading', 'interrupted', 'processing', 'ready')"),
              sqlite_where=text("status IN ('created', 'uploading', 'interrupted', 'processing', 'ready')")),
        Index("uq_facebook_file_once", "page_id", "content_hash", unique=True,
              postgresql_where=text("status IN ('created', 'uploading', 'interrupted', 'processing', 'ready', 'drafted', 'published', 'uncertain')"),
              sqlite_where=text("status IN ('created', 'uploading', 'interrupted', 'processing', 'ready', 'drafted', 'published', 'uncertain')")),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    publication_id: Mapped[int] = mapped_column(ForeignKey("publications.id"), index=True)
    kind: Mapped[str] = mapped_column(String(10), default="short")
    status: Mapped[str] = mapped_column(String(12), default="created", index=True)
    page_id: Mapped[str] = mapped_column(String(40), default="")
    content_hash: Mapped[str] = mapped_column(String(64), default="")
    metadata_hash: Mapped[str] = mapped_column(String(64), default="")
    remote_video_id: Mapped[str | None] = mapped_column(String(60), nullable=True)
    upload_ref: Mapped[str | None] = mapped_column(Text, nullable=True)
    file_handle: Mapped[str | None] = mapped_column(Text, nullable=True)
    total_bytes: Mapped[int] = mapped_column(BigInteger, default=0)
    bytes_sent: Mapped[int] = mapped_column(BigInteger, default=0)
    video_status: Mapped[str | None] = mapped_column(String(20), nullable=True)
    publish_status: Mapped[str | None] = mapped_column(String(20), nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    required_action: Mapped[str | None] = mapped_column(String(30), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, onupdate=utc_now)


class CoverVariant(Base):
    """One version of a cover: the 16:9 film cover (key "long", shape film) or the 9:16 reel cover of a Short (shape reel), handed to the app by the owner (owner order 2026-12-10, `covers/owner_supply.py`;
    `evidence_json` {"source": "owner-supplied file"}). The newest approved version is the cover; the approved one before it is `superseded` and its file kept. Rows of earlier cases that the app rendered
    itself (shapes feed and grid, versions proposed or rejected) stay as history and are never uploaded. Which cover a platform gets is the registry's business."""

    __tablename__ = "cover_variants"
    __table_args__ = (UniqueConstraint("case_id", "language", "cover_key", "shape", "version", name="uq_cover_variant_version"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id"), index=True)
    language: Mapped[str] = mapped_column(String(20), index=True)
    cover_key: Mapped[str] = mapped_column(String(10))
    shape: Mapped[str] = mapped_column(String(8))                                         # reel | feed | grid
    version: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(12), default="proposed", index=True)       # proposed | approved | rejected | superseded
    proposal_id: Mapped[int | None] = mapped_column(ForeignKey("cover_proposals.id"), nullable=True)
    title: Mapped[str] = mapped_column(String(300), default="")
    highlight: Mapped[str] = mapped_column(String(100), default="")
    subject_name: Mapped[str] = mapped_column(String(200), default="")
    photo_asset_id: Mapped[int | None] = mapped_column(ForeignKey("visual_assets.id"), nullable=True)
    file_path: Mapped[str] = mapped_column(Text, default="")
    file_hash: Mapped[str] = mapped_column(String(64), default="")
    width: Mapped[int] = mapped_column(Integer, default=0)
    height: Mapped[int] = mapped_column(Integer, default=0)
    elements_json: Mapped[str] = mapped_column(Text, default="{}")
    problems_json: Mapped[str] = mapped_column(Text, default="[]")
    evidence_json: Mapped[str] = mapped_column(Text, default="{}")                        # what the validator measured and which photograph (with its rights) was used
    approved_by: Mapped[str | None] = mapped_column(String(120), nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)



class TextApproval(Base):
    """The owner's release of the titles of a language for a case (config covers.text_review_languages): who released them, when, and exactly the texts he saw (`texts_json`). A text changed afterwards
    makes the release void; the other languages write their titles only from a valid release. Releases made while cover texts were reviewed still hold them; they are ignored when the release is checked."""

    __tablename__ = "text_approvals"
    __table_args__ = (UniqueConstraint("case_id", "language", name="uq_text_approval_case_language"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id"), index=True)
    language: Mapped[str] = mapped_column(String(10))
    approved_by: Mapped[str] = mapped_column(String(120))
    texts_hash: Mapped[str] = mapped_column(String(64))
    texts_json: Mapped[str] = mapped_column(Text, default="[]")
    approved_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)


class CoverPhotoApproval(Base):
    """HISTORY: the owner's "I'm finished" with the photographs for the covers of a case, from the time the app drew the covers itself. Nothing writes or reads it any more."""

    __tablename__ = "cover_photo_approvals"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id"), unique=True)
    approved_by: Mapped[str] = mapped_column(String(120))
    photo_ids_json: Mapped[str] = mapped_column(Text, default="[]")
    finished_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)
