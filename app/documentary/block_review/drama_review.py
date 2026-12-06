"""The hand review of an audio drama's voices (review kind "drama"): the same review as the host's (blocks with text and voice, corrections, takes ticked, finish and reopen),
the blocks being the lines of the drama's screenplay (a version of kind "drama") in script order. The dry takes the drama's studio made are the blocks' first takes (nothing
is voiced again); a correction is a new take of that one line; a ticked take puts its words into the screenplay. When the owner finishes the review the takes he heard are
recorded: the mix of the drama (DramaProduction.render) runs only on them and only while the review is finished."""

from __future__ import annotations

import json
from pathlib import Path

from sqlalchemy.orm import Session

from app.audiodrama.balance import cast_problems
from app.audiodrama.models import DramaPlan, Line, Script
from app.audiodrama.parser import ScriptParser
from app.audiodrama.production import ApprovalRequired, DramaProduction, fingerprint
from app.audiodrama.studio import TakeStudio
from app.core.ai_config import ai_config
from app.db.models import StoryVersion, VoiceBlock, VoiceBlockTake, VoiceReview
from app.documentary.block_review import service as S
from app.services.cost_model import load_pricing
from app.utils import text_hash, utc_now

DRAMA = "drama"


def allowed(language: str) -> bool:
    return language in ai_config.audiodrama_settings().review_languages


def post_speed(_language: str) -> float:
    """The drama's takes are played as they are voiced (no speed-up of a finished file)."""
    return 1.0


def script_of(version: StoryVersion) -> Script:
    """The version's screenplay with its cast voices (the narrator's voice from the drama's config)."""
    script = ScriptParser().parse(version.story_text, version.language or "fa")
    DramaProduction().cast(script, DramaPlan())
    return script


def lines_of(_db: Session, version: StoryVersion) -> list[Line]:
    return script_of(version).lines() if version.kind == DRAMA else []


def studio() -> TakeStudio:
    cfg = ai_config.audiodrama_settings()
    return TakeStudio(Path(cfg.work_dir))


def current_review(db: Session, version: StoryVersion) -> VoiceReview | None:
    return S.get_review(db, version, DRAMA)


def open_review(db: Session, version: StoryVersion) -> VoiceReview:
    """The review of the drama's voices (made once; opening it again changes nothing). The dry takes already made are registered as take 1 of each line; nothing is voiced or paid."""
    if not allowed(version.language or "") or version.kind != DRAMA:
        raise S.ReviewError("the voice review of a drama is only for a drama version in a review language")
    review = S.get_review(db, version, DRAMA)
    if review is not None:
        return review
    script, voices, language = script_of(version), studio(), version.language or "fa"
    wrong = cast_problems(script, ai_config.audiodrama_settings())
    if wrong:
        raise S.ReviewError("the drama is not cast from its language's voices: " + "; ".join(wrong))
    found = []
    for line in script.lines():
        request = voices.request(script.characters[line.speaker], line, 0, language)
        audio, meta = voices.files_of(request, language)
        if not (audio.exists() and meta.exists()):
            raise S.ReviewError(f"the dry take of line {line.id} is not among the drama's files: voice the drama first (scripts/audiodrama_render.py)")
        found.append((line, request, json.loads(meta.read_text(encoding="utf-8"))["duration"]))
    review = VoiceReview(case_id=version.case_id, story_version_id=version.id, language=language, kind=DRAMA)
    db.add(review)
    db.flush()
    for position, (line, request, duration) in enumerate(found):
        block = VoiceBlock(review_id=review.id, block_id=line.id, position=position, canonical_text=line.text, voice_text=line.text)
        db.add(block)
        db.flush()
        db.add(VoiceBlockTake(block_pk=block.id, take_no=1, source="original", text_sent=line.text, request_json=json.dumps(S.record_of(request), ensure_ascii=False),
                              duration_s=duration, active=True))
    db.commit()
    return review


def extras_for(_db: Session, version: StoryVersion) -> dict[str, dict]:
    """What the page shows of each line besides its words: who speaks, in which tone, with which voice, and whether the line is cut off by the next voice."""
    script = script_of(version)
    return {line.id: {"role": line.speaker, "tone": line.tone, "voice": script.characters[line.speaker].voice_name, "narrator": script.characters[line.speaker].is_narrator,
                      "interrupted": line.unfinished, "tag": line.tag} for line in script.lines()}


def audio_path(_db: Session, block: VoiceBlock, take: VoiceBlockTake) -> Path:
    language = take_language(take)
    return studio().files_of(S.request_of(json.loads(take.request_json)), language)[0]


def take_language(take: VoiceBlockTake) -> str:
    return json.loads(take.request_json).get("language") or "fa"


async def send(db: Session, review: VoiceReview, block: VoiceBlock, takes: list[VoiceBlockTake], text: str, rules: list[dict]) -> VoiceBlockTake:
    """Voices one line again (a paid take of that line alone, another seed): its corrected text, or the text it has. The new take is ticked; the earlier takes stay."""
    if rules:
        raise S.ReviewError("a drama line has no alias words: correct the spelling in the text itself")
    version = db.get(StoryVersion, review.story_version_id)
    script, voices = script_of(version), studio()
    line = next(i for i in script.lines() if i.id == block.block_id)
    cfg = ai_config.audiodrama_settings()
    attempt = max(json.loads(t.request_json)["seed"] for t in takes) + 1 - cfg.seed
    spoken = Line(id=line.id, speaker=line.speaker, text=text, tone=line.tone, unfinished=line.unfinished, tag=line.tag)
    request = voices.request(script.characters[line.speaker], spoken, attempt, review.language)
    await voices.take(script.characters[line.speaker], spoken, review.language, attempt)
    audio, meta = voices.files_of(request, review.language)
    duration = json.loads(meta.read_text(encoding="utf-8"))["duration"]
    characters = len(text)
    price = float(load_pricing()["tts"][request.model_id]["eur_per_1m_characters"])
    for t in takes:
        t.active = False
    row = VoiceBlockTake(block_pk=block.id, take_no=len(takes) + 1, source="correction", text_sent=text, request_json=json.dumps(S.record_of(request), ensure_ascii=False),
                         characters=characters, cost_eur=characters / 1_000_000 * price, duration_s=duration, active=True)
    db.add(row)
    block.voice_text, block.draft_text = text, None
    review.status = "open"
    apply(db, block, row)
    db.commit()
    return row


def apply(db: Session, block: VoiceBlock, take: VoiceBlockTake) -> None:
    """The ticked take's words become the line's words in the drama's screenplay (the mix reads the screenplay): the line that stands there, found by its place among lines of the same words."""
    review = db.get(VoiceReview, block.review_id)
    version = db.get(StoryVersion, review.story_version_id)
    lines = script_of(version).lines()
    line = next(i for i in lines if i.id == block.block_id)
    if line.text == take.text_sent:
        return
    before = sum(1 for i in lines[:lines.index(line)] if i.text == line.text)
    start = -1
    for _ in range(before + 1):
        start = version.story_text.index(line.text, start + 1)
    version.story_text = version.story_text[:start] + take.text_sent + version.story_text[start + len(line.text):]
    version.text_hash = text_hash(version.story_text)


def on_finish(db: Session, review: VoiceReview) -> None:
    """The owner is finished: the takes he heard (each line's ticked take: its attempt and the file's fingerprint) are what the mix may use."""
    version = db.get(StoryVersion, review.story_version_id)
    cfg, voices = ai_config.audiodrama_settings(), studio()
    attempts, takes = {}, {}
    for block in S.blocks_of(db, review):
        take = S.active_take(db, block)
        request = S.request_of(json.loads(take.request_json))
        attempts[block.block_id] = request.seed - cfg.seed
        takes[block.block_id] = fingerprint(voices.files_of(request, version.language or "fa")[0])
    review.assembled_takes_json = json.dumps({"attempts": attempts, "takes": takes})
    review.assembled_at = utc_now()


def approved_takes(db: Session, version: StoryVersion) -> dict:
    """What the owner approved ({"attempts", "takes"}) for DramaProduction.render, or ApprovalRequired while the review is not finished (any change of a line reopens it)."""
    review = S.get_review(db, version, DRAMA)
    if review is None or review.status != "approved":
        raise ApprovalRequired("the voices of this drama are not approved in the review (Farsi review > Audio drama voices): nothing is mixed")
    return json.loads(review.assembled_takes_json)
