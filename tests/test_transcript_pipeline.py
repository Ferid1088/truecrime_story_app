"""Tests for the multilingual transcript-intelligence pipeline
(Master_Prompt): cleaning/segmentation, claim extraction, cross-video
clustering, independence analysis, verification/promotion, dossier merge,
and the source-separation originality gates.

All LLM calls are scripted — no real provider cost.
"""

import asyncio
import hashlib
import json
import uuid

import pytest

from app.providers.generation.base import GenerationResult

# ---------------------------------------------------------------------------
# fixtures
# ---------------------------------------------------------------------------


def _mk_case(db):
    from app.db.models import Case
    from app.utils import slugify

    title = f"TP Case {uuid.uuid4().hex[:8]}"
    c = Case(canonical_title=title, slug=slugify(title), language="en")
    db.add(c)
    db.commit()
    db.refresh(c)
    return c


def _mk_video(db, case, video_id=None, channel="DocChannel",
              channel_url=None, language="en", **kw):
    from app.db.models import VideoSource

    vid = video_id or f"v{uuid.uuid4().hex[:9]}"
    v = VideoSource(
        case_id=case.id, video_id=vid,
        url=f"https://www.youtube.com/watch?v={vid}",
        title=kw.pop("title", f"Video {vid}"),
        channel_name=channel,
        channel_url=channel_url or f"https://yt/c/{channel}",
        language=language, classification="documentary",
        transcript_status=kw.pop("transcript_status", "available"), **kw,
    )
    db.add(v)
    db.commit()
    db.refresh(v)
    return v


def _mk_segment(db, video, index, text, start=None, end=None,
                canonical=None, language="en"):
    from app.db.models import TranscriptSegment

    s = TranscriptSegment(
        video_source_id=video.id, segment_index=index,
        start_seconds=start if start is not None else index * 30.0,
        end_seconds=end if end is not None else index * 30.0 + 30.0,
        text_original=text, language=language,
        canonical_text_en=canonical,
        content_hash=hashlib.sha256(text.lower().encode()).hexdigest(),
    )
    db.add(s)
    db.commit()
    db.refresh(video)
    return s


def _claim(db, case, video, text, cluster_id=None, ctype="fact",
           conf=0.9, ts=0.0, **kw):
    from app.db.models import TranscriptClaim

    c = TranscriptClaim(
        case_id=case.id, video_source_id=video.id,
        canonical_claim_en=text, original_language="en",
        claim_type=ctype, timestamp_start=ts, timestamp_end=ts + 5,
        confidence=conf, cluster_id=cluster_id, **kw,
    )
    db.add(c)
    db.commit()
    return c


class FakeGen:
    """Scripted generation provider."""

    def __init__(self):
        self.structured = {}
        self.calls = []

    def is_configured(self):
        return True

    def _result(self):
        return GenerationResult(
            text="ok", model="m/fake", provider="fake",
            total_tokens=10, cost_usd=0.0001,
        )

    async def generate_text(self, role, system, user):
        self.calls.append(("text", role, user))
        r = self._result()
        r.text = "ok"
        return r

    async def generate_structured(self, role, system, user):
        self.calls.append(("json", role, user))
        v = self.structured.get(role, {})
        out = v(system, user) if callable(v) else v
        return out, self._result()


def _patch_gen(monkeypatch, fake):
    """Services bind get_generation_provider via `from ... import` at module
    level — patch both the source module and every consumer namespace."""
    import app.providers.generation as gen_mod

    monkeypatch.setattr(gen_mod, "get_generation_provider", lambda: fake)
    for mod_name in (
        "app.services.claims",
        "app.agents.transcript_intel",
        "app.services.video_research",
    ):
        import importlib

        mod = importlib.import_module(mod_name)
        if hasattr(mod, "get_generation_provider"):
            monkeypatch.setattr(mod, "get_generation_provider", lambda: fake)


def _patch_transcript_provider(monkeypatch, result):
    """result: TranscriptResult | callable(video_id, preferred_languages)."""
    import app.services.video_research as vr

    class _P:
        name = "fake"

        async def get_transcript(self, video_id, preferred_languages=None):
            if callable(result):
                out = result(video_id, preferred_languages)
                if asyncio.iscoroutine(out):
                    out = await out
                return out
            return result

    monkeypatch.setattr(vr, "get_transcript_provider", lambda: _P())


# ---------------------------------------------------------------------------
# cleaning + segmentation (deterministic, no LLM)
# ---------------------------------------------------------------------------


def test_cleaning_removes_artifacts_and_speaker_labels():
    from app.services.transcripts import clean_segments

    raw = [
        {"start_seconds": 0, "end_seconds": 4,
         "text": "[Music] In 2005, four people vanished."},
        {"start_seconds": 4, "end_seconds": 8,
         "text": "NARRATOR: They were never seen again"},
    ]
    cleaned = clean_segments(raw)
    assert "[Music]" not in cleaned[0]["text"]
    assert "NARRATOR:" not in cleaned[1]["text"]
    assert cleaned[0]["start_seconds"] == 0


def test_cleaning_drops_pure_filler_and_rolling_duplicates():
    from app.services.transcripts import clean_segments

    raw = [
        {"start_seconds": 0, "end_seconds": 3, "text": "[Music]"},
        {"start_seconds": 3, "end_seconds": 6, "text": "the family vanished"},
        # rolling-caption duplicate: next line contains the previous one
        {"start_seconds": 6, "end_seconds": 9,
         "text": "the family vanished overnight"},
    ]
    cleaned = clean_segments(raw)
    texts = [c["text"] for c in cleaned]
    assert "[Music]" not in texts
    assert len(cleaned) == 1  # shorter duplicate absorbed into longer


def test_chunks_preserve_provenance(db_session):
    from app.services.transcripts import transcript_chunks

    case = _mk_case(db_session)
    v = _mk_video(db_session, case)
    for i in range(5):
        _mk_segment(db_session, v, i, f"segment {i} has some words here",
                    start=i * 20.0, end=i * 20.0 + 18.0)
    chunks = transcript_chunks(v)
    assert chunks
    for c in chunks:
        assert c["segment_ids"]
        assert c["start_seconds"] < c["end_seconds"]
        assert c["text"]
    # timestamps must be monotonically non-decreasing across chunks
    starts = [c["start_seconds"] for c in chunks]
    assert starts == sorted(starts)


def test_chunks_exclude_garbled_segments(db_session):
    """Part 3(e) item 3: "extract only from the passages that are clean" —
    a segment flagged is_garbled never reaches an extraction chunk."""
    from app.services.transcripts import transcript_chunks

    case = _mk_case(db_session)
    v = _mk_video(db_session, case)
    _mk_segment(db_session, v, 0, "clean segment one here", start=0.0, end=5.0)
    garbled = _mk_segment(db_session, v, 1, "garbled noise segment", start=5.0, end=10.0)
    garbled.is_garbled = True
    db_session.commit()
    _mk_segment(db_session, v, 2, "clean segment two here", start=10.0, end=15.0)

    chunks = transcript_chunks(v)
    all_text = " ".join(c["text"] for c in chunks)
    assert "garbled noise segment" not in all_text
    assert "clean segment one here" in all_text
    assert "clean segment two here" in all_text


def test_video_id_extraction():
    from app.services.video_research import video_id_from_url

    assert video_id_from_url(
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ") == "dQw4w9WgXcQ"
    assert video_id_from_url("https://youtu.be/dQw4w9WgXcQ") == "dQw4w9WgXcQ"
    assert video_id_from_url("not a url") is None


# ---------------------------------------------------------------------------
# acquisition + storage
# ---------------------------------------------------------------------------


def test_store_transcript_persists_timed_segments(db_session):
    from app.providers.transcript.base import (
        TranscriptResult,
        TranscriptSegmentData,
    )
    from app.services.transcripts import store_transcript

    case = _mk_case(db_session)
    v = _mk_video(db_session, case, transcript_status="pending")
    result = TranscriptResult(
        available=True, language="en", transcript_type="auto_caption",
        segments=[
            TranscriptSegmentData(0.0, 5.0, "First line."),
            TranscriptSegmentData(5.0, 10.0, "Second line."),
        ],
    )
    n = store_transcript(db_session, v, result)
    assert n == 2
    assert v.transcript_status == "available"
    segs = sorted(v.segments, key=lambda s: s.segment_index)
    assert segs[0].start_seconds == 0.0
    assert segs[1].end_seconds == 10.0
    assert segs[0].text_original == "First line."


def test_store_transcript_scores_auto_caption_quality_and_flags_garbled_segments(db_session):
    """Part 3(e) item 3: auto-caption transcripts get a deterministic
    per-segment garbled flag and a video-level quality verdict — no model
    call, computed at storage time."""
    from app.providers.transcript.base import (
        TranscriptResult,
        TranscriptSegmentData,
    )
    from app.services.transcripts import store_transcript

    case = _mk_case(db_session)
    v = _mk_video(db_session, case, transcript_status="pending", research_language="en")
    result = TranscriptResult(
        available=True, language="en", transcript_type="auto_caption",
        segments=[
            TranscriptSegmentData(0.0, 5.0, "The keeper was last seen on the rock."),
            TranscriptSegmentData(5.0, 10.0, "sooooooooo yeah the lighthouse"),
            TranscriptSegmentData(10.0, 15.0, "Investigators searched the area for days."),
        ],
    )
    store_transcript(db_session, v, result)

    assert v.transcript_quality_verdict in ("good", "degraded", "poor")
    assert v.transcript_quality_score is not None
    segs = sorted(v.segments, key=lambda s: s.segment_index)
    assert segs[1].is_garbled is True
    assert segs[0].is_garbled is False
    assert segs[2].is_garbled is False


def test_manual_caption_transcript_is_trusted_without_quality_scoring(db_session):
    """Manual captions are preferred/trusted by type already — they skip
    the auto-caption-only scoring entirely, even if the text looks noisy."""
    from app.providers.transcript.base import (
        TranscriptResult,
        TranscriptSegmentData,
    )
    from app.services.transcripts import store_transcript

    case = _mk_case(db_session)
    v = _mk_video(db_session, case, transcript_status="pending", research_language="en")
    result = TranscriptResult(
        available=True, language="en", transcript_type="manual",
        segments=[TranscriptSegmentData(0.0, 5.0, "sooooooooo yeah weird text")],
    )
    store_transcript(db_session, v, result)

    assert v.transcript_quality_verdict == "good"
    assert v.transcript_quality_score == 1.0
    assert v.segments[0].is_garbled is False


def test_unavailable_transcript_stores_status_only(db_session):
    from app.providers.transcript.base import TranscriptResult
    from app.services.transcripts import store_transcript

    case = _mk_case(db_session)
    v = _mk_video(db_session, case, transcript_status="pending")
    n = store_transcript(
        db_session, v,
        TranscriptResult(available=False, reason="no captions"),
    )
    assert n == 0
    assert v.transcript_status == "unavailable"


# ---------------------------------------------------------------------------
# normalization (canonical English alongside original)
# ---------------------------------------------------------------------------


def test_normalization_fills_canonical_en(db_session, monkeypatch):
    from app.services.transcripts import normalize_transcript

    fake = FakeGen()

    def _norm(system, user):
        items = json.loads(user)["items"]
        return {"translations": [
            {"id": i["id"], "text_en": f"EN: {i['text'][:20]}"}
            for i in items
        ]}

    fake.structured["transcript_normalizer"] = _norm
    _patch_gen(monkeypatch, fake)

    case = _mk_case(db_session)
    v = _mk_video(db_session, case, language="de")
    s1 = _mk_segment(db_session, v, 0, "Der Fall begann in Nannup.",
                     language="de")
    s2 = _mk_segment(db_session, v, 1, "Vier Menschen verschwanden.",
                     language="de")

    updated = asyncio.run(normalize_transcript(db_session, v))
    db_session.refresh(s1)
    db_session.refresh(s2)
    assert updated == 2
    # original text is NEVER overwritten
    assert s1.text_original == "Der Fall begann in Nannup."
    assert s1.canonical_text_en.startswith("EN:")


def test_english_segments_skip_normalization(db_session, monkeypatch):
    from app.services.transcripts import normalize_transcript

    fake = FakeGen()
    _patch_gen(monkeypatch, fake)
    case = _mk_case(db_session)
    v = _mk_video(db_session, case, language="en")
    _mk_segment(db_session, v, 0, "English text", canonical="English text")
    assert asyncio.run(normalize_transcript(db_session, v)) == 0
    assert not fake.calls


# ---------------------------------------------------------------------------
# claim extraction
# ---------------------------------------------------------------------------


def test_extraction_produces_timestamped_typed_claims(db_session, monkeypatch):
    from app.agents.transcript_intel import TranscriptIntelligenceAgent

    fake = FakeGen()
    fake.structured["transcript_intelligence_extractor"] = lambda s, u: {
        "claims": [
            {"canonical_claim_en": "Four people vanished in 2005",
             "claim_type": "timeline_event", "confidence": 0.9,
             "certainty": "supported", "segment_indices": [0]},
            {"canonical_claim_en": "The farmhouse door was locked",
             "claim_type": "scene_detail", "confidence": 0.8,
             "certainty": "unverified", "segment_indices": [1]},
        ],
        "narrative_insights": [
            {"type": "important_question",
             "canonical_text_en": "Why was the door locked from inside?",
             "segment_indices": [1]},
        ],
    }
    _patch_gen(monkeypatch, fake)
    case = _mk_case(db_session)
    v = _mk_video(db_session, case)
    _mk_segment(db_session, v, 0, "Four people vanished.", 0.0, 5.0,
                canonical="Four people vanished.")
    _mk_segment(db_session, v, 1, "The door was locked.", 30.0, 35.0,
                canonical="The door was locked.")

    counts = asyncio.run(
        TranscriptIntelligenceAgent().extract(db_session, case, v))

    assert counts == {"claims": 2, "insights": 1, "visual_leads": 0}

    from app.db.models import NarrativeInsight, TranscriptClaim
    claims = db_session.query(TranscriptClaim).all()
    assert len(claims) == 2
    assert all(c.case_id == case.id for c in claims)
    assert claims[0].claim_type == "timeline_event"
    # timestamps come from the referenced SEGMENTS, not model claims
    assert claims[0].timestamp_start == 0.0
    assert claims[1].timestamp_start == 30.0
    ins = db_session.query(NarrativeInsight).all()
    assert ins[0].insight_type == "important_question"


def test_extraction_stores_each_claims_own_people_and_locations(db_session, monkeypatch):
    """Part 3(e) item 1: the extractor's own people/locations per claim are
    stored on TranscriptClaim (not just left empty) — the raw material
    promote_clusters later unions onto the canonical Fact."""
    from app.agents.transcript_intel import TranscriptIntelligenceAgent
    from app.db.models import TranscriptClaim

    fake = FakeGen()
    fake.structured["transcript_intelligence_extractor"] = lambda s, u: {
        "claims": [
            {"canonical_claim_en": "Jane Doe vanished near Lakeview",
             "claim_type": "timeline_event", "confidence": 0.9,
             "certainty": "supported", "segment_indices": [0],
             "people": ["Jane Doe"], "locations": ["Lakeview"]},
        ],
        "narrative_insights": [],
    }
    _patch_gen(monkeypatch, fake)
    case = _mk_case(db_session)
    v = _mk_video(db_session, case)
    _mk_segment(db_session, v, 0, "Jane Doe vanished near Lakeview.", 0.0, 5.0,
                canonical="Jane Doe vanished near Lakeview.")

    asyncio.run(TranscriptIntelligenceAgent().extract(db_session, case, v))

    claim = db_session.query(TranscriptClaim).filter_by(video_source_id=v.id).one()
    assert json.loads(claim.people_json) == ["Jane Doe"]
    assert json.loads(claim.locations_json) == ["Lakeview"]


def test_quote_claim_verified_only_on_manual_caption_with_matching_text(db_session, monkeypatch):
    """Part 3(e) item 3: a direct quote is only ever safe to present as one
    when it is both (a) deterministically present in the real segment text
    and (b) from a manual caption — never an auto-caption, whatever the
    language, and never just the model's own say-so."""
    from app.agents.transcript_intel import TranscriptIntelligenceAgent
    from app.db.models import TranscriptClaim

    fake = FakeGen()
    quoted_text = 'Moore said, "The damage is done," to the inspector.'
    fake.structured["transcript_intelligence_extractor"] = lambda s, u: {
        "claims": [
            {"canonical_claim_en": "The damage is done", "claim_type": "quote",
             "quote_classification": "interview_quote", "confidence": 0.9,
             "certainty": "supported", "segment_indices": [0]},
        ],
        "narrative_insights": [],
    }
    _patch_gen(monkeypatch, fake)

    # Manual caption, text genuinely present in the segment -> verified.
    case_a = _mk_case(db_session)
    v_manual = _mk_video(db_session, case_a, transcript_type="manual")
    _mk_segment(db_session, v_manual, 0, quoted_text, canonical=quoted_text)
    asyncio.run(TranscriptIntelligenceAgent().extract(db_session, case_a, v_manual))
    claim_manual = db_session.query(TranscriptClaim).filter_by(video_source_id=v_manual.id).one()
    assert claim_manual.quote_verified is True

    # Auto-caption, SAME matching text -> never verified, by policy.
    case_b = _mk_case(db_session)
    v_auto = _mk_video(db_session, case_b, transcript_type="auto_caption")
    _mk_segment(db_session, v_auto, 0, quoted_text, canonical=quoted_text)
    asyncio.run(TranscriptIntelligenceAgent().extract(db_session, case_b, v_auto))
    claim_auto = db_session.query(TranscriptClaim).filter_by(video_source_id=v_auto.id).one()
    assert claim_auto.quote_verified is False

    # Manual caption, but the real segment text does NOT contain the quote
    # -> verification genuinely fails on the text-match itself.
    case_c = _mk_case(db_session)
    v_mismatch = _mk_video(db_session, case_c, transcript_type="manual")
    _mk_segment(db_session, v_mismatch, 0, "A completely unrelated sentence about the weather.",
               canonical="A completely unrelated sentence about the weather.")
    asyncio.run(TranscriptIntelligenceAgent().extract(db_session, case_c, v_mismatch))
    claim_mismatch = db_session.query(TranscriptClaim).filter_by(
        video_source_id=v_mismatch.id).one()
    assert claim_mismatch.quote_verified is False


def test_non_quote_claim_leaves_quote_verified_unset(db_session, monkeypatch):
    """Nothing to check for a claim that was never classified as a quote —
    same "None means not applicable" convention as Fact.quote_verified."""
    from app.agents.transcript_intel import TranscriptIntelligenceAgent
    from app.db.models import TranscriptClaim

    fake = FakeGen()
    fake.structured["transcript_intelligence_extractor"] = lambda s, u: {
        "claims": [
            {"canonical_claim_en": "The farmhouse door was locked",
             "claim_type": "scene_detail", "confidence": 0.8,
             "certainty": "unverified", "segment_indices": [0]},
        ],
        "narrative_insights": [],
    }
    _patch_gen(monkeypatch, fake)
    case = _mk_case(db_session)
    v = _mk_video(db_session, case, transcript_type="manual")
    _mk_segment(db_session, v, 0, "The farmhouse door was locked from inside.",
               canonical="The farmhouse door was locked from inside.")
    asyncio.run(TranscriptIntelligenceAgent().extract(db_session, case, v))
    claim = db_session.query(TranscriptClaim).filter_by(video_source_id=v.id).one()
    assert claim.quote_verified is None


# ---------------------------------------------------------------------------
# clustering + independence
# ---------------------------------------------------------------------------


def test_cross_language_claims_cluster(db_session, monkeypatch):
    """Same fact asserted in en + de + fa transcripts merges into ONE
    cluster via the semantic clusterer."""
    from app.services.claims import cluster_claims

    fake = FakeGen()
    # deterministic merge won't catch these (different scripts) —
    # the claim_clusterer LLM groups them.
    fake.structured["claim_clusterer"] = lambda s, u: {
        "groups": [
            {"canonical_claim_en": "Four people vanished in 2005",
             "claim_ids": [c["id"] for c in json.loads(u)["claims"]]},
        ]
    }
    _patch_gen(monkeypatch, fake)

    case = _mk_case(db_session)
    v_en = _mk_video(db_session, case, channel="EnDoc")
    v_de = _mk_video(db_session, case, channel="DeDoku")
    v_fa = _mk_video(db_session, case, channel="FaDoc")
    _claim(db_session, case, v_en, "Four people vanished in 2005 xq")
    _claim(db_session, case, v_de, "Vier Personen verschwanden 2005 xq")
    _claim(db_session, case, v_fa, "چهار نفر در سال ۲۰۰۵ ناپدید شدند")

    res = asyncio.run(cluster_claims(db_session, case))
    assert res["clusters"] == 1

    from app.db.models import ClaimCluster
    cl = db_session.query(ClaimCluster).filter(ClaimCluster.case_id == case.id).one()
    assert len(json.loads(cl.member_claim_ids_json)) == 3
    # three different channels => three independent families
    assert cl.independent_source_family_count == 3
    assert set(json.loads(cl.languages_json)) == {"en"}


def test_semantic_merge_runs_in_bounded_batches_and_covers_every_claim(db_session, monkeypatch):
    """A live case with 1,569 singleton claims (29 distinct true-crime channels) never
    merged a single one: _semantic_merge sliced to only the first claim_clustering.batch_size
    claims and silently dropped the rest from the LLM pass, so cross-channel paraphrases
    past that slice could never be recognized as the same claim. Every claim must get a
    chance, batch_size at a time — the same pattern verify_clusters already uses."""
    from app.core.ai_config import ai_config
    from app.db.models import ClaimCluster
    from app.services.claims import cluster_claims

    monkeypatch.setattr(ai_config.claim_clustering, "batch_size", 2)
    seen_batches = []

    def groups(system, user):
        claims = json.loads(user)["claims"]
        seen_batches.append([c["id"] for c in claims])
        # merge the batch's two claims into one group; a lone leftover claim stays singleton
        return {"groups": [{"canonical_claim_en": claims[0]["text"],
                            "claim_ids": [c["id"] for c in claims]}]} if len(claims) > 1 else {"groups": []}

    fake = FakeGen()
    fake.structured["claim_clusterer"] = groups
    _patch_gen(monkeypatch, fake)

    case = _mk_case(db_session)
    channels = [_mk_video(db_session, case, channel=f"Channel{i}") for i in range(5)]
    claim_ids = [_claim(db_session, case, v, f"distinct paraphrase {i} xq").id
                 for i, v in enumerate(channels)]

    res = asyncio.run(cluster_claims(db_session, case))

    # every claim up to a mergeable pair reached the LLM pass, in bounded batches — not
    # just the first 2; a lone trailing claim has nothing to merge with, so it is kept
    # singleton without spending a call on it.
    assert seen_batches == [claim_ids[0:2], claim_ids[2:4]]
    assert res["claims"] == 5
    assert res["clusters"] == 3  # {1,2} merged, {3,4} merged, 5 stays a singleton
    family_counts = sorted(c.independent_source_family_count
                           for c in db_session.query(ClaimCluster).filter(
                               ClaimCluster.case_id == case.id))
    assert family_counts == [1, 2, 2]  # the two merged clusters span two channels each


def test_same_channel_counts_as_one_family(db_session, monkeypatch):
    from app.services.claims import cluster_claims

    fake = FakeGen()
    fake.structured["claim_clusterer"] = lambda s, u: {
        "groups": [
            {"canonical_claim_en": "shared claim",
             "claim_ids": [c["id"] for c in json.loads(u)["claims"]]},
        ]
    }
    _patch_gen(monkeypatch, fake)
    case = _mk_case(db_session)
    v1 = _mk_video(db_session, case, channel="SameChan")
    v2 = _mk_video(db_session, case, channel="SameChan")
    _claim(db_session, case, v1, "Shared claim phrasing one")
    _claim(db_session, case, v2, "Shared claim phrasing two")

    res = asyncio.run(cluster_claims(db_session, case))
    from app.db.models import ClaimCluster
    assert res["clusters"] == 1
    cl = db_session.query(ClaimCluster).filter(ClaimCluster.case_id == case.id).one()
    assert cl.independent_source_family_count == 1


def test_clusterer_failure_keeps_singletons(db_session, monkeypatch):
    """A provider error must never lose claims — singles become singleton
    clusters."""
    from app.services.claims import cluster_claims

    fake = FakeGen()

    async def _boom(role, system, user):
        raise RuntimeError("provider down")

    fake.generate_structured = _boom
    _patch_gen(monkeypatch, fake)
    case = _mk_case(db_session)
    v = _mk_video(db_session, case)
    _claim(db_session, case, v, "Completely unrelated alpha")
    _claim(db_session, case, v, "Totally different beta")

    res = asyncio.run(cluster_claims(db_session, case))
    assert res["clusters"] == 2
    assert res["claims"] == 2


def test_independence_marks_same_family_derivative(db_session):
    from app.services.claims import compute_independence

    case = _mk_case(db_session)
    v1 = _mk_video(db_session, case, channel="OneChan",
                   published_at="2020-01-01")
    v2 = _mk_video(db_session, case, channel="OneChan",
                   published_at="2021-01-01")
    # same channel => same creator family => second is derivative
    res = compute_independence(db_session, case)
    db_session.refresh(v1)
    db_session.refresh(v2)
    assert res["primary"] == 1
    assert res["derivative"] == 1
    assert v1.source_independence == "primary"
    assert v2.source_independence == "likely_derivative"
    assert v2.likely_derivative_of == v1.id


def test_video_source_reliability_score_combines_classification_independence_quality():
    """Part 3(e) item 2: deterministic, no model call — real signals this
    pipeline already computes elsewhere (classification, independence,
    transcript quality), combined into one score."""
    from app.db.models import VideoSource
    from app.services.claims import video_source_reliability_score

    best = VideoSource(case_id=1, video_id="a", url="https://e/a", title="t",
                       classification="official", source_independence="primary",
                       transcript_quality_verdict="good")
    worst = VideoSource(case_id=1, video_id="b", url="https://e/b", title="t",
                        classification="creator_narration",
                        source_independence="likely_derivative",
                        transcript_quality_verdict="poor")
    best_score = video_source_reliability_score(best)
    worst_score = video_source_reliability_score(worst)
    assert best_score > worst_score
    assert 0.05 <= worst_score <= 0.95
    assert 0.05 <= best_score <= 0.95


def test_independence_sets_source_reliability_score_from_video_quality(db_session):
    """Part 3(e) item 2: Source.reliability_score was never set for a video
    source at all (always the 0.5 model default) — compute_independence
    now sets it from the video's real, already-computed classification/
    independence/transcript quality."""
    from app.db.models import Source
    from app.services.claims import compute_independence

    case = _mk_case(db_session)
    high_src = Source(case_id=case.id, title="Official court video", url="https://e/x",
                      source_type="youtube_video", reliability_score=0.5)
    low_src = Source(case_id=case.id, title="Narrated recap", url="https://e/y",
                     source_type="youtube_video", reliability_score=0.5)
    db_session.add_all([high_src, low_src])
    db_session.commit()
    high_v = _mk_video(db_session, case, source_id=high_src.id)
    high_v.classification = "official"
    high_v.transcript_quality_verdict = "good"
    low_v = _mk_video(db_session, case, source_id=low_src.id)
    low_v.classification = "creator_narration"
    low_v.transcript_quality_verdict = "poor"
    db_session.commit()

    compute_independence(db_session, case)
    db_session.refresh(high_src)
    db_session.refresh(low_src)
    assert high_src.reliability_score > 0.5
    assert low_src.reliability_score < 0.5


# ---------------------------------------------------------------------------
# verification + promotion into Facts
# ---------------------------------------------------------------------------


def _clustered_claims(db, case, videos, text):
    """One claim per video, all sharing one cluster."""
    from app.db.models import ClaimCluster

    cl = ClaimCluster(case_id=case.id, canonical_claim_en=text,
                      claim_type="fact", support_status="unverified",
                      confidence=0.8)
    db.add(cl)
    db.flush()
    for i, v in enumerate(videos):
        _claim(db, case, v, text, cluster_id=cl.id, ts=i * 10)
    cl.member_claim_ids_json = json.dumps(
        [c.id for c in cl_member_query(db, cl)])
    cl.independent_source_family_count = len(videos)
    db.commit()
    return cl


def cl_member_query(db, cl):
    from app.db.models import TranscriptClaim
    return db.query(TranscriptClaim).filter(
        TranscriptClaim.cluster_id == cl.id).all()


def test_verified_cluster_promotes_to_fact_with_provenance(
        db_session, monkeypatch):
    from app.db.models import Fact
    from app.services.claims import (
        promote_clusters,
        verify_clusters,
    )

    fake = FakeGen()
    fake.structured["evidence_verifier"] = lambda s, u: {
        "verdicts": [
            {"cluster_id": c["id"],
             "verification_status": "strongly_supported",
             "confidence": 0.9, "supporting_fact_ids": [],
             "supporting_source_ids": []}
            for c in json.loads(u)["clusters"]
        ]
    }
    _patch_gen(monkeypatch, fake)

    case = _mk_case(db_session)
    v1 = _mk_video(db_session, case, channel="ChanA")
    v2 = _mk_video(db_session, case, channel="ChanB")
    cl = _clustered_claims(
        db_session, case, [v1, v2], "Four people vanished in 2005")

    asyncio.run(verify_clusters(db_session, case))
    db_session.refresh(cl)
    assert cl.support_status == "strongly_supported"

    res = promote_clusters(db_session, case)
    assert res["promoted"] == 1

    fact = db_session.query(Fact).filter(Fact.case_id == case.id).one()
    assert "vanished" in fact.claim
    # provenance: claim -> segment -> video -> timestamp trace survives
    member_ids = json.loads(fact.transcript_claim_ids_json)
    assert len(member_ids) == 2
    assert cl.promoted_fact_id == fact.id


def test_video_entities_are_unioned_onto_the_promoted_fact(db_session):
    """Part 3(e) item 1: a video's own people/locations (TranscriptClaim.
    people_json/locations_json) reach the canonical Fact once promoted —
    previously every video-promoted Fact had empty entity lists, so a
    video's own entities never flowed anywhere, including the web
    research job's query context (which reads Fact.people_json)."""
    from app.db.models import ClaimCluster, Fact
    from app.services.claims import promote_clusters

    case = _mk_case(db_session)
    v1 = _mk_video(db_session, case, channel="ChanA")
    v2 = _mk_video(db_session, case, channel="ChanB")
    cl = ClaimCluster(case_id=case.id, canonical_claim_en="Four people vanished in 2005",
                      claim_type="fact", support_status="strongly_supported", confidence=0.8)
    db_session.add(cl)
    db_session.flush()
    c1 = _claim(db_session, case, v1, "Four people vanished in 2005", cluster_id=cl.id,
               people_json=json.dumps(["Jane Doe"]), locations_json=json.dumps(["Lakeview"]))
    c2 = _claim(db_session, case, v2, "Four people vanished in 2005", cluster_id=cl.id,
               people_json=json.dumps(["Jane Doe", "John Roe"]), locations_json=json.dumps([]))
    cl.member_claim_ids_json = json.dumps([c1.id, c2.id])
    db_session.commit()

    res = promote_clusters(db_session, case)
    assert res["promoted"] == 1
    fact = db_session.query(Fact).filter(Fact.case_id == case.id).one()
    assert json.loads(fact.people_json) == ["Jane Doe", "John Roe"]
    assert json.loads(fact.locations_json) == ["Lakeview"]


def test_unverified_cluster_never_promotes(db_session):
    from app.db.models import Fact
    from app.services.claims import promote_clusters

    case = _mk_case(db_session)
    v = _mk_video(db_session, case)
    _clustered_claims(db_session, case, [v], "A creator's speculation")
    res = promote_clusters(db_session, case)
    assert res["promoted"] == 0
    assert db_session.query(Fact).filter(
        Fact.case_id == case.id).count() == 0


def test_creator_narration_quote_never_promotes(db_session):
    """Part 20 rule: creator narration is not an approved quote."""
    from app.db.models import ClaimCluster, Fact
    from app.services.claims import promote_clusters

    case = _mk_case(db_session)
    v = _mk_video(db_session, case)
    cl = ClaimCluster(case_id=case.id, canonical_claim_en="a quote",
                      claim_type="quote", support_status="supported",
                      confidence=0.9)
    db_session.add(cl)
    db_session.flush()
    _claim(db_session, case, v, "a quote", cluster_id=cl.id,
           ctype="quote", quote_classification="creator_narration")
    cl.member_claim_ids_json = json.dumps(
        [c.id for c in cl_member_query(db_session, cl)])
    db_session.commit()

    res = promote_clusters(db_session, case)
    assert res["promoted"] == 0
    assert db_session.query(Fact).filter(
        Fact.case_id == case.id).count() == 0


def test_strongly_supported_requires_independent_families(
        db_session, monkeypatch):
    """Deterministic guard: LLM saying 'strongly_supported' is downgraded
    to 'supported' when the cluster has a single source family."""
    from app.services.claims import verify_clusters

    fake = FakeGen()
    fake.structured["evidence_verifier"] = lambda s, u: {
        "verdicts": [
            {"cluster_id": c["id"],
             "verification_status": "strongly_supported",
             "confidence": 0.9,
             "supporting_fact_ids": [], "supporting_source_ids": []}
            for c in json.loads(u)["clusters"]
        ]
    }
    _patch_gen(monkeypatch, fake)
    case = _mk_case(db_session)
    v = _mk_video(db_session, case)
    cl = _clustered_claims(db_session, case, [v], "single-source claim")
    asyncio.run(verify_clusters(db_session, case))
    db_session.refresh(cl)
    assert cl.support_status == "supported"  # downgraded, not promoted to strong


def test_verification_runs_in_bounded_batches_and_covers_every_cluster(
        db_session, monkeypatch):
    """A large case's clusters are verified verify_batch_size at a time (one
    call over 1,626 clusters was truncated by the model on a live run) and
    every cluster still gets its verdict."""
    from app.db.models import ClaimCluster
    from app.services.claims import verify_clusters

    seen_batches = []

    def verdicts(system, user):
        batch = json.loads(user)["clusters"]
        seen_batches.append(len(batch))
        return {"verdicts": [{"cluster_id": c["id"], "verification_status": "supported",
                              "confidence": 0.7} for c in batch]}

    fake = FakeGen()
    fake.structured["evidence_verifier"] = verdicts
    _patch_gen(monkeypatch, fake)
    from app.core.ai_config import ai_config

    monkeypatch.setattr(ai_config.claim_clustering, "verify_batch_size", 2)
    case = _mk_case(db_session)
    v = _mk_video(db_session, case)
    for i in range(5):
        _clustered_claims(db_session, case, [v], f"distinct claim number {i}")
    out = asyncio.run(verify_clusters(db_session, case))

    assert seen_batches == [2, 2, 1]
    assert out == {"verified": 5}
    statuses = {c.support_status for c in db_session.query(ClaimCluster).filter(
        ClaimCluster.case_id == case.id)}
    assert statuses == {"supported"}


def test_a_truncated_verification_answer_is_halved_and_verified_clusters_are_not_repaid(
        db_session, monkeypatch):
    """Case 8: one 60-cluster answer was cut off at max_tokens and the whole video
    research failed after 45 paid batches. The batch is halved on truncation, and
    a re-run only verifies the clusters that still have no verdict."""
    from app.core.ai_config import ai_config
    from app.db.models import ClaimCluster
    from app.providers.generation.base import GenerationError
    from app.services.claims import verify_clusters

    calls = []

    def verdicts(system, user):
        batch = json.loads(user)["clusters"]
        calls.append(len(batch))
        if len(batch) > 2:
            raise GenerationError("invalid_output", "completion truncated at max_tokens for model m.")
        return {"verdicts": [{"cluster_id": c["id"], "verification_status": "supported",
                              "confidence": 0.7} for c in batch]}

    fake = FakeGen()
    fake.structured["evidence_verifier"] = verdicts
    _patch_gen(monkeypatch, fake)
    monkeypatch.setattr(ai_config.claim_clustering, "verify_batch_size", 8)
    case = _mk_case(db_session)
    v = _mk_video(db_session, case)
    for i in range(8):
        _clustered_claims(db_session, case, [v], f"distinct claim number {i}")
    assert asyncio.run(verify_clusters(db_session, case)) == {"verified": 8}
    assert calls == [8, 4, 2, 2, 4, 2, 2]
    calls.clear()
    assert asyncio.run(verify_clusters(db_session, case)) == {"verified": 0} and calls == []
    assert {c.support_status for c in db_session.query(ClaimCluster).filter(
        ClaimCluster.case_id == case.id)} == {"supported"}


# ---------------------------------------------------------------------------
# dossier merge
# ---------------------------------------------------------------------------


def test_dossier_merges_facts_and_claims_with_provenance(db_session):
    from app.db.models import Fact
    from app.services.dossier import build_dossier

    case = _mk_case(db_session)
    db_session.add(Fact(
        case_id=case.id, claim="Web-sourced fact",
        category="context", confidence=0.9, event_date="2005-01-01",
    ))
    db_session.commit()
    v = _mk_video(db_session, case)
    _claim(db_session, case, v, "An unverified video claim", conf=0.6)

    dossier = build_dossier(db_session, case)
    assert len(dossier["verified_facts"]) == 1
    assert len(dossier["unverified_claims"]) == 1
    assert dossier["stats"]["transcript_claims"] == 1
    # provenance chain on the dossier's fact entries
    entry = dossier["verified_facts"][0]
    assert entry["evidence_id"].startswith("F")
    assert "source_refs" in entry


def test_dossier_never_contains_raw_transcript(db_session):
    from app.db.models import Fact
    from app.services.dossier import build_dossier

    case = _mk_case(db_session)
    db_session.add(Fact(case_id=case.id, claim="a fact",
                        category="context", confidence=0.9))
    v = _mk_video(db_session, case)
    secret = "UNIQUE_RAW_TRANSCRIPT_PHRASE"
    _mk_segment(db_session, v, 0, secret)
    db_session.commit()

    blob = json.dumps(build_dossier(db_session, case))
    assert secret not in blob


# ---------------------------------------------------------------------------
# originality gates
# ---------------------------------------------------------------------------


def test_transcript_phrase_overlap_gate_trips(db_session):
    from app.services.similarity import check_text_similarity

    case = _mk_case(db_session)
    v = _mk_video(db_session, case)
    transcript_text = (
        "the nannup four disappeared without a trace on a cold winter "
        "morning and the farmhouse door was found locked from the inside "
        "leaving behind cars keys wallets and unfinished coffee"
    )
    _mk_segment(db_session, v, 0, transcript_text)
    # story wholesale copies the transcript's phrasing
    story = "In July 2005. " + transcript_text + " Police searched."
    result = check_text_similarity(db_session, case.id, story)
    assert result["status"] == "fail"
    assert result["worst_video_source_id"] == v.id


def test_original_story_passes_similarity_gate(db_session):
    from app.services.similarity import check_text_similarity

    case = _mk_case(db_session)
    v = _mk_video(db_session, case)
    _mk_segment(db_session, v, 0,
                "the nannup four disappeared without a trace")
    story = (
        "Something happened in the southwest of Australia that no "
        "investigator could explain. An entire household had vanished "
        "overnight, leaving investigators with a puzzle that would "
        "persist for decades and resist every conventional explanation "
        "offered by detectives, journalists and the local community alike."
    )
    result = check_text_similarity(db_session, case.id, story)
    assert result["status"] == "pass"


def test_structure_gate_flags_replayed_beat_order(db_session):
    from app.services.similarity import check_structure_similarity

    case = _mk_case(db_session)
    v = _mk_video(db_session, case)
    types = ["fact", "scene_detail", "timeline_event", "quote",
             "contradiction", "investigation_detail"]
    for i, t in enumerate(types):
        _claim(db_session, case, v, f"claim {i}", ctype=t, ts=i * 10)
    sections = [{"narrative_value": t} for t in types]
    result = check_structure_similarity(db_session, case.id, sections)
    assert result["status"] == "fail"


def test_structure_gate_passes_different_order(db_session):
    from app.services.similarity import check_structure_similarity

    case = _mk_case(db_session)
    v = _mk_video(db_session, case)
    for i, t in enumerate(["fact", "fact", "fact", "fact"]):
        _claim(db_session, case, v, f"claim {i}", ctype=t, ts=i * 10)
    sections = [{"narrative_value": t} for t in
                ["human_detail", "contradiction", "quote", "legal"]]
    result = check_structure_similarity(db_session, case.id, sections)
    assert result["status"] == "pass"


# ---------------------------------------------------------------------------
# acquisition failure isolation
# ---------------------------------------------------------------------------


def test_video_processing_failure_marks_video(db_session, monkeypatch):
    """An acquisition failure marks the video failed; the caller loop in
    run_video_research continues to the next candidate."""
    from app.services.video_research import _acquire_and_process

    async def _fail(video_id, preferred_languages=None):
        raise RuntimeError("Transcript disabled")

    _patch_transcript_provider(monkeypatch, _fail)
    case = _mk_case(db_session)
    v = _mk_video(db_session, case)
    import pytest
    with pytest.raises(RuntimeError):
        asyncio.run(_acquire_and_process(db_session, case, v))


def test_identical_transcript_skips_reextraction(db_session, monkeypatch):
    """extraction_cache_key: the same transcript corpus on a re-run reuses
    stored claims — zero additional provider spend (Part 39)."""
    from app.db.models import TranscriptClaim
    from app.providers.transcript.base import (
        TranscriptResult,
        TranscriptSegmentData,
    )
    from app.services.video_research import _acquire_and_process

    result = TranscriptResult(
        available=True, language="en", transcript_type="manual",
        segments=[TranscriptSegmentData(0.0, 5.0, "The family disappeared.")],
    )
    _patch_transcript_provider(monkeypatch, result)
    fake = FakeGen()
    fake.structured["transcript_intelligence_extractor"] = lambda s, u: {
        "claims": [{"canonical_claim_en": "Cached claim",
                    "claim_type": "fact", "confidence": 0.8,
                    "segment_indices": [0]}],
        "narrative_insights": [],
    }
    _patch_gen(monkeypatch, fake)

    case = _mk_case(db_session)
    v = _mk_video(db_session, case, transcript_status="pending")
    asyncio.run(_acquire_and_process(db_session, case, v))
    n_calls = len(fake.calls)
    assert n_calls > 0

    # Second pass over identical content: cached — no new extraction calls.
    out = asyncio.run(_acquire_and_process(db_session, case, v))
    assert out.get("cached") is True
    assert out["claims"] == 1
    assert len(fake.calls) == n_calls
    assert db_session.query(TranscriptClaim).filter(
        TranscriptClaim.case_id == case.id).count() == 1


def test_acquire_and_process_end_to_end(db_session, monkeypatch):
    from app.providers.transcript.base import (
        TranscriptResult,
        TranscriptSegmentData,
    )
    from app.services.video_research import _acquire_and_process

    result = TranscriptResult(
        available=True, language="en", transcript_type="manual",
        segments=[
            TranscriptSegmentData(0.0, 5.0, "The family disappeared."),
            TranscriptSegmentData(5.0, 10.0, "Police found nothing."),
        ],
    )
    _patch_transcript_provider(monkeypatch, result)
    fake = FakeGen()
    fake.structured["transcript_intelligence_extractor"] = lambda s, u: {
        "claims": [{"canonical_claim_en": "A claim",
                    "claim_type": "fact", "confidence": 0.8,
                    "segment_indices": [0]}],
        "narrative_insights": [],
    }
    _patch_gen(monkeypatch, fake)

    case = _mk_case(db_session)
    v = _mk_video(db_session, case, transcript_status="pending")
    out = asyncio.run(_acquire_and_process(db_session, case, v))
    assert out["segments"] == 2
    assert out["claims"] == 1
    db_session.refresh(v)
    assert v.transcript_status == "processed"
    assert v.processed_at is not None


# ---------------------------------------------------------------------------
# API surface
# ---------------------------------------------------------------------------


def test_videos_endpoint_lists_case_videos(client, db_session):
    case = _mk_case(db_session)
    _mk_video(db_session, case)
    r = client.get(f"/api/cases/{case.id}/videos")
    assert r.status_code == 200
    body = r.json()
    assert len(body) == 1
    assert body[0]["transcript_status"] == "available"
    assert body[0]["channel_name"] == "DocChannel"


def test_videos_endpoint_shows_caption_quality_and_contradiction_count(client, db_session):
    """Part 3(e) item 5: each video's caption quality and the number of
    stored contradictions citing its Source."""
    import json

    from app.db.models import Contradiction, Source

    case = _mk_case(db_session)
    src = Source(case_id=case.id, title="Video source", url="https://e/vs",
                 source_type="youtube_video")
    other = Source(case_id=case.id, title="Other", url="https://e/o", source_type="article")
    db_session.add_all([src, other])
    db_session.commit()
    _mk_video(db_session, case, source_id=src.id, transcript_quality_verdict="degraded",
              transcript_quality_score=0.6)
    db_session.add_all([
        Contradiction(case_id=case.id, topic="a", description="d",
                      source_ids_json=json.dumps([src.id, other.id])),
        Contradiction(case_id=case.id, topic="b", description="d",
                      source_ids_json=json.dumps([other.id])),
    ])
    db_session.commit()
    body = client.get(f"/api/cases/{case.id}/videos").json()[0]
    assert body["transcript_quality_verdict"] == "degraded"
    assert body["transcript_quality_score"] == 0.6
    assert body["contradiction_count"] == 1


def test_video_detail_includes_claims_and_segments(client, db_session):
    case = _mk_case(db_session)
    v = _mk_video(db_session, case)
    _mk_segment(db_session, v, 0, "segment text", canonical="segment text")
    _claim(db_session, case, v, "a claim", ts=3.0)
    r = client.get(f"/api/cases/{case.id}/videos/{v.id}")
    assert r.status_code == 200
    body = r.json()
    assert len(body["segments"]) == 1
    assert body["segments"][0]["start_seconds"] == 0.0
    assert len(body["claims"]) == 1
    assert body["claims"][0]["canonical_claim_en"] == "a claim"


def test_dossier_endpoint_returns_schema(client, db_session):
    case = _mk_case(db_session)
    r = client.get(f"/api/cases/{case.id}/dossier")
    assert r.status_code == 200
    body = r.json()
    for key in ("verified_facts", "timeline", "contradictions",
                "unverified_claims", "narrative_questions", "stats"):
        assert key in body


def test_claim_clusters_endpoint(client, db_session):
    case = _mk_case(db_session)
    v = _mk_video(db_session, case)
    cl = _clustered_claims(db_session, case, [v], "clustered claim")
    r = client.get(f"/api/cases/{case.id}/claim-clusters")
    assert r.status_code == 200
    body = r.json()
    assert len(body) == 1
    assert body[0]["id"] == cl.id
    assert body[0]["claims"][0]["video"] == v.video_id


def test_video_research_finding_no_video_fails_instead_of_completing(db_session, monkeypatch):
    """'completed' with zero videos hid a broken discovery; no video found is a
    failed job with the reason."""
    import app.services.video_research as vr
    from app.db.models import Case, ResearchJob
    from app.utils import slugify

    case = Case(canonical_title="No Video Case", slug=slugify("No Video Case"), language="en")
    db_session.add(case)
    db_session.commit()
    job = ResearchJob(job_type="video_research", case_id=case.id, status="queued",
                      provider="truecrime")
    db_session.add(job)
    db_session.commit()

    async def nothing(db, case, job):
        return []

    monkeypatch.setattr(vr, "_discover_engine", nothing)
    monkeypatch.setattr(vr.ai_config.youtube_research, "discovery_provider", "engine")
    with pytest.raises(vr.VideoDiscoveryError, match="No Video Case"):
        asyncio.run(vr.run_video_research(db_session, case, job))


def _research_job(db_session, case):
    from app.db.models import ResearchJob

    job = ResearchJob(job_type="video_research", case_id=case.id, status="queued",
                      provider="truecrime")
    db_session.add(job)
    db_session.commit()
    return job


def _cand(video_id, relevance, classification="unknown", language="en"):
    return {"video_id": video_id, "url": f"https://www.youtube.com/watch?v={video_id}",
            "title": f"title {video_id}", "language": language, "research_language": language,
            "relevance": relevance, "classification": classification}


def _run_research(db_session, monkeypatch, candidates, verdicts=None):
    """run_video_research over fake candidates; every transcript is processed
    with zero new claims (a video that only confirms known facts)."""
    import app.agents.video_relevance as vrel
    import app.services.video_research as vr
    from app.db.models import VideoSource

    case = _mk_case(db_session)
    job = _research_job(db_session, case)

    async def discovered(db, case, job):
        return candidates

    async def processed_no_news(db, case, video):
        video.transcript_status = "processed"
        return {"segments": 3, "claims": 0, "insights": 0}

    async def checked(self, db, case_id, title, batch):
        return {c["video_id"]: (verdicts or {}).get(c["video_id"], (True, "")) for c in batch}

    monkeypatch.setattr(vr, "_discover_engine", discovered)
    monkeypatch.setattr(vr, "_acquire_and_process", processed_no_news)
    monkeypatch.setattr(vrel.VideoRelevanceChecker, "check", checked)
    monkeypatch.setattr(vr.ai_config.youtube_research, "discovery_provider", "engine")
    stats = asyncio.run(vr.run_video_research(db_session, case, job))
    rows = {v.video_id: v for v in db_session.query(VideoSource).filter(
        VideoSource.case_id == case.id)}
    return stats, rows


def test_relevant_videos_beyond_the_old_caps_are_all_processed(db_session, monkeypatch):
    """Case 8 lost 7 relevant videos to a per-language count cap of 4. There is no
    count cap and no novelty stop: 30 relevant English videos that add no new
    claim are all processed."""
    ids = [f"relevant{i:04d}x" for i in range(30)]
    stats, rows = _run_research(db_session, monkeypatch, [_cand(i, 0.75) for i in ids])
    assert stats["videos_processed"] == 30 and stats["videos_skipped"] == 0
    assert {r.transcript_status for r in rows.values()} == {"processed"}


def test_unrelated_video_is_skipped_with_its_reason_and_the_rest_runs(db_session, monkeypatch):
    stats, rows = _run_research(db_session, monkeypatch,
                                [_cand("docdocdocd", 0.75, "documentary"), _cand("lowlowlowl", 0.05)])
    assert rows["lowlowlowl"].transcript_status == "skipped"
    assert rows["lowlowlowl"].skip_reason == "unrelated_to_case"
    assert rows["docdocdocd"].transcript_status == "processed"
    assert stats["videos_skipped"] == 1


def test_borderline_video_is_decided_by_the_relevance_check(db_session, monkeypatch):
    stats, rows = _run_research(
        db_session, monkeypatch,
        [_cand("goodgoodgoo", 0.4), _cand("badbadbadba", 0.3), _cand("silentsilen", 0.35)],
        verdicts={"badbadbadba": (False, "different case"), "goodgoodgoo": (True, "about it")})
    assert rows["goodgoodgoo"].transcript_status == "processed"
    assert rows["silentsilen"].transcript_status == "processed"  # no verdict: never dropped
    assert rows["badbadbadba"].skip_reason == "not_relevant: different case"


def test_deleting_a_source_detaches_and_skips_its_video(db_session):
    """Deleting case 447's wrong video source failed with a foreign key error (HTTP 500)."""
    from app.api.cases import delete_source
    from app.db.models import Source

    case = _mk_case(db_session)
    source = Source(case_id=case.id, title="t", url="https://www.youtube.com/watch?v=x",
                    source_type="youtube_video")
    db_session.add(source)
    db_session.commit()
    video = _mk_video(db_session, case, source_id=source.id)

    assert delete_source(case.id, source.id, db_session) == {"deleted": source.id}
    db_session.refresh(video)
    assert (video.source_id, video.transcript_status, video.skip_reason) == (
        None, "skipped", "source_removed")


def test_unscored_video_from_the_youtube_api_goes_through_the_relevance_check(db_session, monkeypatch):
    """Case 447 processed three videos about other cases because a candidate with no
    relevance score bypassed the gate."""
    stats, rows = _run_research(
        db_session, monkeypatch, [_cand("otherother1", None), _cand("sameaasamea", None)],
        verdicts={"otherother1": (False, "different case"), "sameaasamea": (True, "about it")})
    assert rows["otherother1"].skip_reason == "not_relevant: different case"
    assert rows["sameaasamea"].transcript_status == "processed"
    assert stats["videos_skipped"] == 1


def test_a_skipped_video_is_reconsidered_when_the_relevance_gate_allows_it(db_session, monkeypatch):
    import app.services.video_research as vr
    from app.db.models import ResearchJob, VideoSource

    case = _mk_case(db_session)
    job = ResearchJob(job_type="video_research", case_id=case.id, status="queued",
                      provider="truecrime")
    db_session.add(job)
    db_session.commit()
    candidate = {"video_id": "againagain", "url": "https://www.youtube.com/watch?v=againagain",
                 "title": "t", "language": "en", "research_language": "en",
                 "relevance": 0.5, "classification": "documentary"}
    vr._log_skipped_video(db_session, case, candidate, "unrelated_to_case")
    db_session.commit()

    async def discovered(db, case, job):
        return [candidate]

    async def no_transcript(db, case, video):
        return {"segments": 0, "claims": 0, "insights": 0}

    monkeypatch.setattr(vr, "_discover_engine", discovered)
    monkeypatch.setattr(vr, "_acquire_and_process", no_transcript)
    monkeypatch.setattr(vr.ai_config.youtube_research, "discovery_provider", "engine")
    asyncio.run(vr.run_video_research(db_session, case, job))
    rows = db_session.query(VideoSource).filter(VideoSource.video_id == "againagain").all()
    assert len(rows) == 1 and rows[0].transcript_status != "skipped"


def test_extraction_stores_visual_leads_with_timestamp_and_owner(db_session, monkeypatch):
    """Part 3(d): a lead records what real footage is shown, where (timestamp
    from the cited segments, not the model), and the owner only if named;
    an unknown lead type becomes "other"; an empty description is skipped."""
    from app.agents.transcript_intel import TranscriptIntelligenceAgent
    from app.db.models import VisualLead

    fake = FakeGen()
    fake.structured["transcript_intelligence_extractor"] = lambda s, u: {
        "claims": [],
        "visual_leads": [
            {"type": "court_footage", "description_en": "Courtroom arraignment footage",
             "original_owner": "County Court TV", "segment_indices": [1]},
            {"type": "hologram", "description_en": "A strange clip",
             "segment_indices": [0]},
            {"type": "photo", "description_en": "  ", "segment_indices": [0]},
        ],
    }
    _patch_gen(monkeypatch, fake)
    case = _mk_case(db_session)
    v = _mk_video(db_session, case)
    _mk_segment(db_session, v, 0, "Here is a clip.", 0.0, 5.0, canonical="Here is a clip.")
    _mk_segment(db_session, v, 1, "Footage from the courtroom.", 30.0, 35.0,
                canonical="Footage from the courtroom.")

    counts = asyncio.run(TranscriptIntelligenceAgent().extract(db_session, case, v))
    assert counts["visual_leads"] == 2
    leads = {lead.description_en: lead for lead in db_session.query(VisualLead).filter_by(case_id=case.id)}
    court = leads["Courtroom arraignment footage"]
    assert (court.lead_type, court.original_owner, court.timestamp_start) == (
        "court_footage", "County Court TV", 30.0)
    other = leads["A strange clip"]
    assert (other.lead_type, other.original_owner) == ("other", None)

    asyncio.run(TranscriptIntelligenceAgent().extract(db_session, case, v))
    assert db_session.query(VisualLead).filter_by(case_id=case.id).count() == 2


def test_visual_leads_endpoints(client, db_session):
    from app.db.models import VisualLead

    case = _mk_case(db_session)
    v = _mk_video(db_session, case)
    db_session.add(VisualLead(case_id=case.id, video_source_id=v.id, lead_type="bodycam",
                              description_en="Bodycam of the arrest", timestamp_start=12.0))
    db_session.commit()
    listing = client.get(f"/api/cases/{case.id}/visual-leads").json()
    assert [(x["lead_type"], x["timestamp_start"]) for x in listing] == [("bodycam", 12.0)]
    detail = client.get(f"/api/cases/{case.id}/videos/{v.id}").json()
    assert detail["visual_leads"][0]["description_en"] == "Bodycam of the arrest"


def test_regional_caption_tag_is_stored_as_the_base_language(db_session):
    """A YouTube "en-US"/"de-DE" caption tag made one language look like two
    in the per-language view and sent an English transcript through the paid
    normalizer; it is stored as the base language."""
    from app.db.models import Source
    from app.providers.transcript.base import TranscriptResult, TranscriptSegmentData
    from app.services.transcripts import store_transcript

    case = _mk_case(db_session)
    src = Source(case_id=case.id, title="v", url="https://e/v", source_type="youtube_video")
    db_session.add(src)
    db_session.commit()
    v = _mk_video(db_session, case, source_id=src.id, language="unknown")
    result = TranscriptResult(
        available=True, language="en-US", transcript_type="manual",
        segments=[TranscriptSegmentData(0.0, 5.0, "The family disappeared.")],
    )
    store_transcript(db_session, v, result)
    db_session.refresh(src)
    assert (v.language, src.language) == ("en", "en")
    assert v.segments[0].language == "en"
    assert v.segments[0].canonical_text_en == "The family disappeared."


def test_a_normalizer_call_never_holds_more_segments_than_the_cheap_model_can_answer(db_session, monkeypatch):
    from app.core.ai_config import ai_config
    from app.services.transcripts import normalize_transcript

    sizes = []
    fake = FakeGen()

    def _norm(system, user):
        items = json.loads(user)["items"]
        sizes.append(len(items))
        return {"translations": [{"id": i["id"], "text_en": "EN"} for i in items]}

    fake.structured["transcript_normalizer"] = _norm
    _patch_gen(monkeypatch, fake)
    monkeypatch.setattr(ai_config.transcript_chunking, "normalize_max_segments", 3)
    monkeypatch.setattr(ai_config.transcript_chunking, "target_tokens", 100000)
    case = _mk_case(db_session)
    v = _mk_video(db_session, case, language="de")
    for n in range(8):
        _mk_segment(db_session, v, n, f"Satz {n}", language="de")

    updated = asyncio.run(normalize_transcript(db_session, v))

    assert updated == 8 and sizes == [3, 3, 2], "one chunk of 8 segments is asked in batches of at most 3"
    assert ai_config.transcript_chunking.__class__.model_fields["normalize_max_segments"].is_required()
