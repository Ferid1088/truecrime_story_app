"""The plan of one character-driven Short and of its derivation into the other languages, and the plain-text report of a selection.

A plan names turns (not texts to rewrite): the audio of a Short is the documentary's own takes, cut at turn boundaries. The only words written for a Short are the invitation to the full documentary and
the on-screen identifications; nothing a character says is invented or reworded."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field

from app.shortform.character.rubric import Candidate, Rubric
from app.shortform.character.selection import Selection
from app.shortform.character.settings import CharacterShortsConfig, settings
from app.shortform.character.timeline import SpeakerTimeline, Turn


class DerivationError(ValueError):
    pass


@dataclass
class ShortPlan:
    key: str
    language: str
    turn_ids: list[str]
    start: float
    end: float
    pattern: str
    opening: dict
    ending: dict
    people: list[dict]
    labels: dict[str, str]                      # turn id -> the on-screen identification of its speaker
    source_labels: dict[str, str | None]        # turn id -> "performed" / "authentic" / None (a narrator needs none)
    disclosure: str
    cta: str
    generated_narration: list[str]              # words spoken that no take holds: the invitation only
    scores: dict[str, float]
    total: float
    flags: list[str] = field(default_factory=list)
    visual: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)


def label_of(turn: Turn, language: str, cfg: CharacterShortsConfig) -> str:
    if turn.kind == "narrator":
        return cfg.labels["narrator"][language]
    return turn.speaker[:1].upper() + turn.speaker[1:]


def _first_words(text: str, count: int = 14) -> str:
    return " ".join(text.split()[:count])


def plan_of(key: str, c: Candidate, timeline: SpeakerTimeline, cfg: CharacterShortsConfig | None = None) -> ShortPlan:
    cfg = cfg or settings()
    lang = timeline.language
    first, last = c.turns[0], c.turns[-1]
    people = [{"role": t.speaker, "voice": t.voice, "label": label_of(t, lang, cfg), "named_in_audio": _named(c, t, timeline)}
              for t in {t.speaker: t for t in c.turns}.values()]
    flags = list(c.flags)
    if any(not p["named_in_audio"] and p["role"] != cfg.narrator_key for p in people):
        flags.append("a speaking person is identified by the on-screen label only (the audio does not name the role inside this sequence)")
    if not timeline.visual_timeline:
        flags.append("no visual timeline attached: the film's boards, portraits and reveals cannot be reused for this span yet")
    return ShortPlan(
        key=key, language=lang, turn_ids=[t.id for t in c.turns], start=first.start, end=last.end, pattern=c.pattern,
        opening={"kind": first.kind, "speaker": label_of(first, lang, cfg), "words": _first_words(first.text)},
        ending={"kind": last.kind, "speaker": label_of(last, lang, cfg), "words": " ".join(last.text.split()[-14:])},
        people=people, labels={t.id: label_of(t, lang, cfg) for t in c.turns},
        source_labels={t.id: cfg.labels[cfg.source_types[t.source_type].label][lang] if cfg.source_types[t.source_type].label else None for t in c.turns},
        disclosure=cfg.labels["disclosure"][lang], cta=cfg.cta[lang], generated_narration=[cfg.cta[lang]],
        scores={k: round(v, 3) for k, v in c.scores.items()}, total=c.total, flags=flags,
        visual={"mode": "film_timeline_span" if timeline.visual_timeline else "placeholder", "span": [first.start, last.end]})


def _named(c: Candidate, turn: Turn, timeline: SpeakerTimeline) -> bool:
    return turn.kind == "narrator" or Rubric(timeline).introduced(c, turn)


def derive(plan: ShortPlan, timeline: SpeakerTimeline, cfg: CharacterShortsConfig | None = None) -> ShortPlan:
    """The same Short in another language: the same turns (by id) with that language's own takes and times. Refused when the other language's documentary does not tell the same sequence of speakers."""
    cfg = cfg or settings()
    if timeline.language not in cfg.cta:
        raise DerivationError(f"no invitation is configured for {timeline.language}")
    try:
        turns = [timeline.turn(i) for i in plan.turn_ids]
    except StopIteration as error:
        raise DerivationError(f"{timeline.language} has no turn for one of {plan.turn_ids}") from error
    source = {i: k for i, k in zip(plan.turn_ids, plan.pattern.split("→"), strict=True)}
    if any(("N" if t.kind == "narrator" else "C") != source[t.id] for t in turns):
        raise DerivationError(f"{timeline.language} tells these turns with other speakers than the English master")
    derived = Candidate(turns, 0, 0)
    derived.scores, derived.total, derived.flags = plan.scores, plan.total, [f for f in plan.flags if not f.startswith("no visual")]
    result = plan_of(plan.key, derived, timeline, cfg)
    names = {p["role"]: p["voice"] for p in plan.people}
    result.flags += [f"the voice of {p['role']} differs from the master's ({names.get(p['role'])} -> {p['voice']}): check the character's voice identity" for p in result.people
                     if names.get(p["role"]) and p["voice"] != names[p["role"]]]
    return result


def report(selection: Selection, plans: list[ShortPlan], title: str, top: int = 12) -> str:
    out = [title, "=" * len(title), ""]
    out.append(f"Requested {selection.requested} Shorts; {len(selection.chosen)} supported; {len(selection.considered)} candidate runs scored.")
    out += [f"FLAG: {f}" for f in selection.flags]
    out += ["", "CHOSEN", "------"]
    for plan, c in zip(plans, selection.chosen, strict=True):
        out.append(f"{plan.key}  turns {plan.turn_ids[0]}-{plan.turn_ids[-1]}  {plan.pattern}  {plan.end - plan.start:.1f} s  [{plan.start:.1f} - {plan.end:.1f} s of the mix]  total {plan.total:.3f}")
        out.append(f"   opening ({plan.opening['kind']}, {plan.opening['speaker']}): {plan.opening['words']}")
        out.append(f"   ending  ({plan.ending['kind']}, {plan.ending['speaker']}): ... {plan.ending['words']}")
        out.append("   people: " + "; ".join(f"{p['label']} ({p['voice']}), named in audio: {p['named_in_audio']}" for p in plan.people))
        out.append(f"   context line: none written; speakers are identified by on-screen labels {sorted(set(plan.labels.values()))}")
        out.append(f"   disclosure caption: {plan.disclosure}")
        out.append(f"   CTA (the only generated narration): {plan.cta}")
        out += [f"   {k:32s} {plan.scores[k]:.2f}  {c.notes.get(k, '')}" for k in plan.scores]
        out += [f"   flag: {f}" for f in plan.flags]
        out.append("")
    out += ["BEST REJECTED / NOT CHOSEN CANDIDATES", "-------------------------------------"]
    chosen_ids = {(c.begin, c.stop) for c in selection.chosen}
    rest = sorted((c for c in selection.considered if (c.begin, c.stop) not in chosen_ids), key=lambda c: -c.total)[:top]
    for c in rest:
        reason = "; ".join(c.rejected) or "overlaps a chosen Short or was outscored by a better set"
        out.append(f"{c.turns[0].id}-{c.turns[-1].id} {c.pattern} {c.seconds:.0f}s total {c.total:.3f}: {reason}")
    return "\n".join(out) + "\n"
