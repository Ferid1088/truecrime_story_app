"""The hand review of an audio drama's voices (review kind "drama"): the same review as the host's (blocks with text and voice, corrections, takes ticked, finish and reopen),
the blocks being the lines of the drama's screenplay (a version of kind "drama") in script order; a line's role, tone, tag, voice, words and cut-off dash are changed in the screenplay text itself, a line can be deleted (and restored until the owner approves) and a line added. The dry takes the drama's studio made are the blocks' first takes (nothing
is voiced again); a correction is a new take of that one line; a ticked take puts its words into the screenplay. When the owner finishes the review the takes he heard are
recorded: the mix of the drama (DramaProduction.render) runs only on them and only while the review is finished."""

from __future__ import annotations

import json
from pathlib import Path

from sqlalchemy.orm import Session

from app.audiodrama.balance import cast_problems
from app.audiodrama.edit import body_start, delete_line, edit_line, header_text, insert_speech
from app.audiodrama.matching import matching_hash
from app.audiodrama.models import DramaPlan, Line, Script
from app.audiodrama.parser import ScriptParser
from app.audiodrama.performance import resolve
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
        db.add(VoiceBlockTake(block_pk=block.id, take_no=1, source="original", text_sent=line.performance_text, request_json=json.dumps(S.record_of(request), ensure_ascii=False),
                              duration_s=duration, active=True))
    db.commit()
    return review


def voice_names() -> dict[str, str]:
    cfg = ai_config.audiodrama_settings()
    return {v.id: v.name for pool in cfg.voices_by_language.values() for v in pool} | {cfg.narrator_voice_id: "Bill"}


def pairs(db: Session, version: StoryVersion, review: VoiceReview | None = None) -> list[tuple[VoiceBlock, Line]]:
    """The review's blocks that are in the script (not deleted), in order, with the line each one is: the n-th block is the n-th line of the screenplay. Block ids stay as they were made; the
    ids of the parsed lines (L001...) follow the text, so a deleted or added line moves them."""
    review = review or S.get_review(db, version, DRAMA)
    lines = script_of(version).lines()
    if review is None:
        return []
    blocks = S.blocks_of(db, review)
    if len(blocks) != len(lines):
        raise S.ReviewError(f"the review has {len(blocks)} lines and the screenplay {len(lines)}: they no longer agree")
    return list(zip(blocks, lines, strict=True))


def line_of(db: Session, review: VoiceReview, block_id: str) -> tuple[VoiceBlock, Line]:
    version = db.get(StoryVersion, review.story_version_id)
    return next((b, line) for b, line in pairs(db, version, review) if b.block_id == block_id)


def extras_for(db: Session, version: StoryVersion) -> dict[str, dict]:
    """What the page shows of each line besides its words: who speaks, in which tone, with which voice, the tag, whether the line is cut off by the next voice, and the text the voice is sent."""
    review = S.get_review(db, version, DRAMA)
    script, names = script_of(version), voice_names()
    rows = pairs(db, version, review) if review else [(None, line) for line in script.lines()]
    return {(block.block_id if block else line.id): {
        "role": line.speaker, "tone": line.tone, "voice": names.get(line.voice_id or script.characters[line.speaker].voice_id, ""), "voice_written": names.get(line.voice_id, ""),
        "narrator": script.characters[line.speaker].is_narrator, "interrupted": line.unfinished, "tag": line.tag, "tag_mode": line.tag_mode,
        "sent_text": studio().request(script.characters[line.speaker], line, 0, version.language or "fa").text, "marked": line.performance_text, "perspective": line.perspective,
        "default_perspective": script.characters[line.speaker].perspective, "performance": performance_of(line)} for block, line in rows}


def performance_of(line: Line) -> list[dict]:
    """The segments of a line as the voice gets them (delivery, speed, stability, style, gap before) and its sounds, for the page."""
    cfg = ai_config.audiodrama_settings()
    return [{"kind": p.kind, "delivery": p.name, "text": p.text, "speed": p.speed, "stability": p.stability, "style": p.style, "gap_before_s": p.gap_before_s}
            for p in resolve(line, cfg, line.tag)]


def overview_extras(db: Session, version: StoryVersion, review: VoiceReview) -> dict:
    """What the page needs to offer: the roles, the tags and the voices a line can be given, and the lines taken out of the script (they can be put back)."""
    cfg, script = ai_config.audiodrama_settings(), script_of(version)
    removed = db.query(VoiceBlock).filter_by(review_id=review.id, removed=True).order_by(VoiceBlock.position).all()
    return {"options": {"roles": list(script.characters), "tags": list(cfg.audio_tags.tags.values()), "voices": [{"name": v.name, "id": v.id} for v in cfg.pool(version.language or "fa")] + [{"name": "Bill", "id": cfg.narrator_voice_id}],
                        "perspectives": [{"name": k, "description": p.description} for k, p in cfg.space.perspectives.items()],
                        "deliveries": {k: d.description for k, d in cfg.performance.deliveries.items()}, "sounds": list(cfg.performance.nonverbal)},
            "deleted": [{"block_id": b.block_id, **json.loads(b.draft_text or "{}")} for b in removed if b.draft_text]}


def line_needs_sending(db: Session, block: VoiceBlock) -> bool:
    """A line needs a new take when what the voice would be sent (the tag and the words, and the voice) is not what the ticked take was made from; a tone or a role label that changes nothing of that does not."""
    review = db.get(VoiceReview, block.review_id)
    version = db.get(StoryVersion, review.story_version_id)
    mine = next(((b, line) for b, line in pairs(db, version, review) if b.block_id == block.block_id), None)
    if mine is None:
        return False
    takes = S.takes_of(db, block)
    if not takes:
        return True
    script = script_of(version)
    request = studio().request(script.characters[mine[1].speaker], mine[1], 0, review.language)
    active = json.loads(next(t for t in takes if t.active).request_json)
    return request.text != active["text"] or request.voice_id != active["voice_id"]


def _save(db: Session, review: VoiceReview, version: StoryVersion, text: str) -> None:
    ScriptParser().parse(text, version.language or "fa")             # a text that cannot be read is refused before it is stored
    version.story_text, version.text_hash = text, text_hash(text)
    review.status = "open"
    db.commit()


def edit_fields(db: Session, review: VoiceReview, block_id: str, fields: dict) -> VoiceBlock:
    """Changes one line in the screenplay (any of text (with its performance markers), tone, tag, role, voice, perspective, interrupted). The line needs a new take only when the voice would be sent something else."""
    block, line = line_of(db, review, block_id)
    version = db.get(StoryVersion, review.story_version_id)
    cfg = ai_config.audiodrama_settings()
    names = voice_names()
    if fields.get("role") is not None and fields["role"] not in script_of(version).characters:
        raise S.ReviewError(f"the cast has no role {fields['role']!r}")
    if fields.get("tag") not in (None, "") and fields["tag"] not in cfg.audio_tags.tags.values():
        raise S.ReviewError(f"the tag {fields['tag']!r} is not in the whitelist")
    if fields.get("perspective") not in (None, "") and fields["perspective"] not in cfg.space.perspectives:
        raise S.ReviewError(f"the perspective {fields['perspective']!r} is not in config audiodrama.space.perspectives")
    if fields.get("voice") not in (None, "") and fields["voice"] not in names.values():
        raise S.ReviewError(f"the voice {fields['voice']!r} is not in the language's voice pool")
    changes = {k: v for k, v in fields.items() if v is not None}
    if "text" in changes and not changes["text"].strip():
        raise S.ReviewError("a line needs words; delete the line instead")
    _save(db, review, version, edit_line(version.story_text, script_of(version), line.id, changes, names))
    block.voice_text, block.edited = next(i for b, i in pairs(db, version, review) if b.block_id == block_id).text, True
    db.commit()
    return block


def delete_block(db: Session, review: VoiceReview, block_id: str) -> None:
    """Takes the line out of the screenplay; the block stays (removed) with the line's state, so that the owner can put it back until he approves."""
    block, line = line_of(db, review, block_id)
    version = db.get(StoryVersion, review.story_version_id)
    if len(pairs(db, version, review)) <= 1:
        raise S.ReviewError("the last line of the drama cannot be deleted")
    names = voice_names()
    state = {"role": line.speaker, "tone": line.tone, "tag": line.tag, "tag_mode": line.tag_mode, "voice": names.get(line.voice_id, ""), "text": line.performance_text, "perspective": line.perspective}
    _save(db, review, version, delete_line(version.story_text, script_of(version), line.id))
    block.removed, block.draft_text = True, json.dumps(state, ensure_ascii=False)
    db.commit()


def _place_after(db: Session, version: StoryVersion, review: VoiceReview, block: VoiceBlock | None) -> int:
    """The text row after which a line that stands after `block` goes (the end of that line's speech); None: the start of the first scene."""
    if block is None:
        return body_start(version.story_text) - 1
    return line_of(db, review, block.block_id)[1].speech_end


def _add(db: Session, review: VoiceReview, version: StoryVersion, after_row: int, state: dict, block: VoiceBlock) -> None:
    header = header_text(state["role"], state.get("tone", ""), state.get("tag_mode", "none" if not state.get("tag") else "set"), state.get("tag", ""), state.get("voice", ""), state.get("perspective", ""))
    _save(db, review, version, insert_speech(version.story_text, after_row, header, state["text"]))
    block.voice_text = state["text"]


def restore_block(db: Session, review: VoiceReview, block_id: str) -> VoiceBlock:
    """Puts a deleted line back where it was (after the line that stood before it)."""
    block = db.query(VoiceBlock).filter_by(review_id=review.id, block_id=block_id, removed=True).one_or_none()
    if block is None:
        raise S.ReviewError(f"no deleted line {block_id!r}")
    version = db.get(StoryVersion, review.story_version_id)
    before = [b for b in S.blocks_of(db, review) if b.position < block.position]
    state = json.loads(block.draft_text)
    if state["role"] not in script_of(version).characters:
        raise S.ReviewError(f"the cast has no role {state['role']!r} any more")
    after_row = _place_after(db, version, review, before[-1] if before else None)
    block.removed, block.draft_text = False, None
    _add(db, review, version, after_row, state, block)
    return block


def add_block_after(db: Session, review: VoiceReview, after_block_id: str, fields: dict) -> VoiceBlock:
    """A new line after a line (role, tone, tag, voice, words): a block of its own (no take yet: it needs one) in the order of the script."""
    version = db.get(StoryVersion, review.story_version_id)
    if fields["role"] not in script_of(version).characters or not fields.get("text", "").strip():
        raise S.ReviewError("a new line needs a role of the cast and words")
    anchor = line_of(db, review, after_block_id)[1]
    last = [b for b, line in pairs(db, version, review) if line.header_row == anchor.header_row][-1]
    known = [int(b.block_id[1:]) for b in db.query(VoiceBlock).filter_by(review_id=review.id).all() if b.block_id.startswith("N") and b.block_id[1:].isdigit()]
    db.query(VoiceBlock).filter(VoiceBlock.review_id == review.id, VoiceBlock.position > last.position).update({VoiceBlock.position: VoiceBlock.position + 1})
    block = VoiceBlock(review_id=review.id, block_id=f"N{max(known, default=0) + 1:03d}", position=last.position + 1, canonical_text=fields["text"], voice_text=fields["text"], edited=True)
    db.add(block)
    db.flush()
    state = {"role": fields["role"], "tone": fields.get("tone", ""), "text": fields["text"].strip(), "voice": fields.get("voice", ""),
             "tag": fields.get("tag") or "", "tag_mode": "set" if fields.get("tag") else "none"}
    _add(db, review, version, anchor.speech_end, state, block)
    return block


def audio_path(_db: Session, block: VoiceBlock, take: VoiceBlockTake) -> Path:
    language = take_language(take)
    return studio().files_of(S.request_of(json.loads(take.request_json)), language)[0]


def take_language(take: VoiceBlockTake) -> str:
    return json.loads(take.request_json).get("language") or "fa"


async def send(db: Session, review: VoiceReview, block: VoiceBlock, takes: list[VoiceBlockTake]) -> VoiceBlockTake:
    """Voices one line again (a paid take of that line alone, another seed): the line as the screenplay has it now (its tag, words and voice). The new take is ticked; the earlier takes stay."""
    version = db.get(StoryVersion, review.story_version_id)
    script, voices = script_of(version), studio()
    _, line = line_of(db, review, block.block_id)
    cfg = ai_config.audiodrama_settings()
    attempt = (max(json.loads(t.request_json)["seed"] for t in takes) + 1 - cfg.seed) if takes else 0
    character = script.characters[line.speaker]
    request = voices.request(character, line, attempt, review.language)
    await voices.take(character, line, review.language, attempt)
    audio, meta = voices.files_of(request, review.language)
    duration = json.loads(meta.read_text(encoding="utf-8"))["duration"]
    characters = len(request.text)
    price = float(load_pricing()["tts"][request.model_id]["eur_per_1m_characters"])
    for t in takes:
        t.active = False
    row = VoiceBlockTake(block_pk=block.id, take_no=len(takes) + 1, source="correction", text_sent=line.performance_text, request_json=json.dumps(S.record_of(request), ensure_ascii=False),
                         characters=characters, cost_eur=characters / 1_000_000 * price, duration_s=duration, active=True)
    db.add(row)
    block.voice_text, block.draft_text = line.text, None
    review.status = "open"
    db.commit()
    return row


def apply(db: Session, block: VoiceBlock, take: VoiceBlockTake) -> None:
    """The ticked take's sound state becomes the line's in the screenplay: its words, its tag (none when the take was made without) and its voice (the role's own when it is that one)."""
    review = db.get(VoiceReview, block.review_id)
    version = db.get(StoryVersion, review.story_version_id)
    _, line = line_of(db, review, block.block_id)
    script, names = script_of(version), voice_names()
    record = json.loads(take.request_json)
    tag = record["text"].split(" ", 1)[0] if record["text"].startswith("[") else ""
    changes: dict = {"text": take.text_sent}
    if tag != line.tag:
        changes["tag"] = tag
    wanted = record["voice_id"]
    if wanted != (line.voice_id or script.characters[line.speaker].voice_id):
        changes["voice"] = "" if wanted == script.characters[line.speaker].voice_id else names.get(wanted, "")
    version.story_text = edit_line(version.story_text, script, line.id, changes, names)
    version.text_hash = text_hash(version.story_text)


def on_finish(db: Session, review: VoiceReview) -> None:
    """The owner is finished: the takes he heard (each line's ticked take: its attempt and the file's fingerprint) are what the mix may use, keyed by the line ids the mix reads from the text."""
    version = db.get(StoryVersion, review.story_version_id)
    cfg, voices = ai_config.audiodrama_settings(), studio()
    attempts, takes = {}, {}
    for block, line in pairs(db, version, review):
        take = S.active_take(db, block)
        request = S.request_of(json.loads(take.request_json))
        attempts[line.id] = request.seed - cfg.seed
        takes[line.id] = fingerprint(voices.files_of(request, version.language or "fa")[0])
    review.assembled_takes_json = json.dumps({"attempts": attempts, "takes": takes, "matching": matching_hash(cfg)})
    review.assembled_at = utc_now()


def approved_takes(db: Session, version: StoryVersion) -> dict:
    """What the owner approved ({"attempts", "takes", "matching"}) for DramaProduction.render, or ApprovalRequired while the review is not finished (any change of a line reopens it)."""
    review = S.get_review(db, version, DRAMA)
    if review is None or review.status != "approved":
        raise ApprovalRequired("the voices of this drama are not approved in the review (Farsi review > Audio drama voices): nothing is mixed")
    approved = json.loads(review.assembled_takes_json)
    if approved.get("matching") != matching_hash(ai_config.audiodrama_settings()):
        raise ApprovalRequired("the voice matching changed after the owner approved the voices (or the approval is older than the matching): the voices must be reviewed again")
    return approved
