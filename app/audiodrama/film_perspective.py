"""The multi-perspective mode of a production film (owner order 2026-12-09): the film's spoken text is told by the central narrator, who hands over briefly to the people who lived the story, in the first person.
It runs once per language after the spoken version is approved and before everything that reads the spoken text (the editorial plan, the voice performance, the voices): selected paragraphs of the spoken
version are replaced by a person's first-person turn (the paragraph count of a beat stays, so the blueprint, the pictures and the beats are untouched), the narrator's paragraph before it gets one plain sentence
that introduces the person, and the result is saved as a new spoken version that carries the speaker of every replaced paragraph and the voice of every person (`narrative_structure["perspective"]`). The voice stage
voices a person's paragraphs with that person's voice (`performance.build_directed_performance`, `VoiceRenderer.speak_block`).

Reused, not rebuilt: the Director agent (`audiodrama_director`, model role `drama_writer`) with its own prompt `prompts/audiodrama/film_perspective.md`, the language's voice rules and native layer (`DialogueWriter._prefix`),
the craft checks (`CraftChecker`: calendar dates, calques, repeated words, grief loops, cited documents), the filler table of the performance settings, the language's voice pool of the audio drama."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass

from app.agents.runner import run_agent
from app.agents.story import (
    _paragraphs,
    save_story_version,
    stored_sections,
    structure_without_text,
)
from app.audiodrama.agents import Staged
from app.audiodrama.dialogue import DialogueWriter
from app.audiodrama.dialogue_craft import CraftChecker
from app.audiodrama.film_voices import cast_film, scaled_craft, windows_of
from app.audiodrama.findings import finding
from app.audiodrama.models import Line
from app.audiodrama.performance import count_fillers
from app.core.prompts import prompt
from app.db.models import Case, StoryVersion
from app.documentary.spoken import _fold, lost_names, named_anchors
from app.providers.generation.base import GenerationError
from app.services.owner_story import is_owner_story

_DIGIT = re.compile(r"\d")
_WORDS = re.compile(r"[\w']+")
KEPT = ("blueprint_id", "source_version_id", "beat_sections", "pilot_seconds", "pilot_beat_ids", "evidence_fingerprint")      # what a spoken version's structure carries besides the text


@dataclass
class Turn:
    """A person's turn: one or several paragraphs in a row of a beat that the person tells in the first person (`parts`, one text per paragraph; `text` is the run). `paragraph` is the first of them (1-based);
    `lead_in` is the narrator's one sentence that hands over (appended to the narrator paragraph before the turn), empty when the person speaks again or follows another person's turn."""

    beat: str
    paragraph: int
    role: str
    lead_in: str
    text: str
    parts: tuple[str, ...] = ()

    def __post_init__(self):
        if not self.parts:
            self.parts = (self.text,)
        else:
            self.text = " ".join(self.parts)

    @property
    def last(self) -> int:
        return self.paragraph + len(self.parts) - 1

    @property
    def key(self) -> str:
        return f"{self.beat}:{self.paragraph}"


@dataclass
class Assignment:
    """One run of paragraphs of a beat that one person tells (the cast pass decides it, the writing pass writes it)."""

    beat: str
    first: int
    last: int
    role: str

    @property
    def key(self) -> str:
        return f"{self.beat}:{self.first}"


class CastRefused(RuntimeError):
    """The cast of the story stayed refused after its repair round."""


class FilmPerspective(Staged):
    min_share = 0.0                        # the gate of this film: config film_perspective.min_share, or owner_story_min_share for an owner-written story (set by `apply`)
    culprits: dict[str, int] = {}          # the withheld names of the story (folded) -> the number of the act that reveals them
    beat_acts: dict[str, int] = {}         # a beat id -> the number of its act

    async def apply(self, db, case: Case, master: StoryVersion, version: StoryVersion, language: str) -> StoryVersion:
        """The spoken version with its first-person turns: `version` itself when it has them already or the language is not in the config, else a new spoken version saved from it."""
        rules = self.cfg.film_perspective
        self.min_share = rules.owner_story_min_share if is_owner_story(master) else rules.min_share
        struct = json.loads(version.narrative_structure or "{}")
        sections = stored_sections(version)
        if language in rules.languages and struct.get("perspective"):
            return self._refresh(db, version, struct, language)           # the turns stay; the voices follow today's config (a grieving relative's voice and style)
        if language not in rules.languages or not sections:
            return version
        paras = {s["id"]: _paragraphs(s["text"]) for s in sections}
        self.culprits, self.beat_acts = self._poirot(db, case, struct)
        roles, turns, open_findings = await self._plan(sections, paras, language)
        voices = self._voices(roles, turns, language)
        dropped = sorted({t.role for t in turns} - set(voices))
        turns = [t for t in turns if t.role in voices]
        if dropped:
            open_findings.append(f"no voice of the {language} pool fits {', '.join(dropped)}: their turns were dropped (more voices of their gender and tone are needed)")
        report = share_report(turns, paras)
        if report["share"] < self.min_share:
            raise ShareTooLow(f"after the people without a voice were dropped ({', '.join(dropped) or 'none'}) the people tell {report['share']:.0%} of the story, at least {self.min_share:.0%} are required: the {language} pool has too few voices of the needed genders and tones")
        new = self._rewrite(sections, paras, turns)
        meta = {"roles": {r: {**roles[r], **voices[r]} for r in sorted({t.role for t in turns})},
                "paragraphs": {sid: {str(n): t.role for t in turns if t.beat == sid for n in range(t.paragraph, t.last + 1)} for sid in paras if any(t.beat == sid for t in turns)},
                "turns": len(turns), "open_findings": open_findings, "language": language, "share": report, "first_pass": getattr(self, "first_pass", None), "cast_notes": getattr(self, "cast_notes", [])}
        critique = json.loads(version.critic_notes or "{}")
        plan = structure_without_text(json.loads(master.narrative_structure or "{}"))
        return save_story_version(
            db, case, plan, new, "\n\n".join(s["text"] for s in new), 0.0, None, "not_evaluated", critique, language, None, kind="spoken",
            writer_prompt="audiodrama/film_perspective", master_version_id=master.id, native_quality_score=version.native_quality_score,
            semantic_consistency_score=version.semantic_consistency_score, factual_consistency_score=version.factual_consistency_score,
            extra_structure={**{k: struct[k] for k in KEPT if k in struct}, "perspective": meta, "perspective_source_version_id": version.id})

    @staticmethod
    def _poirot(db, case: Case, struct: dict) -> tuple[dict[str, int], dict[str, int]]:
        """(the withheld names of the case, each name word of three letters or more -> the act that reveals it; a beat -> its act) from the case's story plan and the spoken version's editorial blueprint."""
        from app.audiodrama.source import SourceError, case_source
        from app.db.models import EditorialBlueprint

        digits = lambda text: int(re.sub(r"\D", "", str(text)) or 0)           # noqa: E731
        try:
            withheld = case_source(db, case.id).withheld_names
        except SourceError:
            withheld = []
        names = {_fold(w): digits(entry.get("reveal_act")) or 99 for entry in withheld for w in re.findall(r"[\w']+", str(entry.get("name") or "")) if len(w) >= 3}
        row = db.get(EditorialBlueprint, struct.get("blueprint_id") or -1)
        beats = json.loads(row.blueprint_json or "{}").get("beats") or [] if row else []
        master = db.get(StoryVersion, struct.get("source_version_id") or -1)
        paragraphs = [p for s in (stored_sections(master) or []) for p in _paragraphs(s["text"])] if master else []
        act_at, current = [], 0
        for para in paragraphs:                    # the story's acts are marked in its text ([[ACT:act3]]): the act of a paragraph is the last marker before it
            marker = re.search(r"\[\[ACT:\s*([^\]]+)\]\]", para)
            current = digits(marker.group(1)) if marker else current
            act_at.append(current)
        return names, {b["id"]: (act_at[b["paragraphs"][0] - 1] if 0 < b["paragraphs"][0] <= len(act_at) else digits(b.get("act_id"))) for b in beats if b.get("id")}

    def _refresh(self, db, version: StoryVersion, struct: dict, language: str) -> StoryVersion:
        """The version's voices and voice styles allotted again from its saved people and turns (the text and the speakers do not change); saved in place when they changed."""
        meta = struct["perspective"]
        roles = {r: x for r, x in meta["roles"].items()}
        turns = [Turn(beat, int(n), role, "", "") for beat, paras in meta["paragraphs"].items() for n, role in paras.items()]
        voices = self._voices(roles, turns, language)
        changed = False
        for role, voice in voices.items():
            if any(meta["roles"][role].get(k) != v for k, v in voice.items()):
                meta["roles"][role].update(voice)
                changed = True
        if changed:
            version.narrative_structure = json.dumps(struct, ensure_ascii=False)
            db.commit()
        return version

    # -- stage one: the cast of the whole story; stage two: the turns, chunk by chunk --------------------------------------
    async def _plan(self, sections: list[dict], paras: dict[str, list[str]], language: str) -> tuple[dict[str, dict], list[Turn], list[str]]:
        """Stage one casts the whole story once (who lived what, who tells which paragraphs, with a word budget so that the people carry the target share, every person with a voice of the pool); stage two writes the turns of that
        plan chunk by chunk. The checks are a safety net: at most one repair round per chunk, what still fails stays with the narrator and is recorded."""
        rules = self.cfg.film_perspective
        ids = [s["id"] for s in sections]
        roles, plan = await self._cast(paras, ids, language)
        turns: list[Turn] = []
        open_findings: list[str] = []
        self.first_pass = {"assigned": len(plan), "ok_first": 0, "repaired": 0, "dropped": 0, "refused": {}}
        for first in range(0, len(ids), rules.chunk_beats):
            chunk = ids[first:first + rules.chunk_beats]
            written, left = await self._write(chunk, [a for a in plan if a.beat in chunk], paras, roles, turns, ids, language)
            turns += written
            open_findings += left
        turns = self._lead_ins(turns, paras, ids)
        achieved = share_of(turns, paras)
        if achieved < self.min_share:
            raise ShareTooLow(f"the people tell {achieved:.0%} of the story, at least {self.min_share:.0%} are required (config film_perspective.min_share, owner_story_min_share for an owner story): {len(turns)} turns by {len({t.role for t in turns})} people; first pass {self.first_pass}")
        return roles, turns, open_findings

    async def _cast(self, paras: dict[str, list[str]], ids: list[str], language: str) -> tuple[dict[str, dict], list[Assignment]]:
        """The cast of the story, `cast_beats` beats at a time; the people found so far are given to the next part (the same people return), and the plan of each part carries the share of its own words."""
        rules = self.cfg.film_perspective
        pool = self.cfg.pool(language)
        roles: dict[str, dict] = {}
        plan: list[Assignment] = []
        self.cast_notes: list[str] = []
        for first in range(0, len(ids), rules.cast_beats):
            part = ids[first:first + rules.cast_beats]
            total = sum(len(p.split()) for b in part for p in paras[b])
            payload = {"language": language, "narrator": "the narrator", "last_beat_of_the_film_stays_with_the_narrator": ids[-1], "people_so_far": roles,
                       "beats": [{"id": b, "paragraphs": {str(i): p for i, p in enumerate(paras[b], 1)}} for b in part],
                       "rules": {"share_of_the_words_the_people_tell": rules.target_share, "words_in_these_beats": total, "words_the_people_must_tell_in_these_beats": round(rules.target_share * total),
                                 "turn_words": [rules.min_turn_words, rules.max_turn_words], "one_run_holds_at_most_words_of_narration": rules.max_run_source_words, "max_people_in_the_whole_film": min(rules.max_roles, len(pool) - 1),
                                 "voices_available": {g: sum(1 for v in pool if v.gender == g and v.id != self.cfg.narrator_voice_id) for g in ("female", "male")},
                                 "judge_and_prosecutor_words_at_most": round(rules.max_formal_word_share * total), "people_who_lived_it_share_at_least": rules.min_lived_share}}
            refused: list[str] = []
            soft: list[str] | None = None
            for attempt in range(2):          # one repair round; after it the soft findings (too much judge, one person carrying too much) are recorded and the judge's turns are trimmed to the cap
                user = json.dumps({**payload, "your_last_answer_was_refused_fix_this": refused}, ensure_ascii=False)
                data = await self._ask(f"Film cast {part[0]}-{part[-1]}", "audiodrama/film_cast", user, f"film{self.case_id or ''}:cast:{language}", language)
                found, more = self._read_cast(data, language)
                more = [a for a in (Assignment(a.beat, max(a.first, 2) if a.beat == ids[0] else a.first, a.last, a.role) for a in more if a.beat != ids[-1]) if a.first <= a.last]          # paragraph 1 of the film is the disclosure and the last beat stays with the narrator          # the last beat of the film stays with the narrator: a row for it is no assignment
                soft = [] if attempt == 1 else None
                refused = self._cast_problems({**roles, **found}, more, paras, ids, total, language, part, soft)
                if not refused:
                    break
            else:
                raise CastRefused(f"the cast of beats {part[0]}-{part[-1]} was refused after the repair round: " + "; ".join(refused[:8]))
            roles.update({r: v for r, v in found.items() if r not in roles})
            self._name_judges(roles, paras, language)
            plan += self._trim_formal({**roles}, self._after_scene(more, plan, ids[0]), paras, total)
            self.cast_notes += soft or []
        plan = self._split(plan, paras)
        planned = sum(len(p.split()) for a in plan for p in paras[a.beat][a.first - 1:a.last]) / max(1, sum(len(p.split()) for rows in paras.values() for p in rows))
        if planned < self.min_share:
            raise ShareTooLow(f"the cast plans {planned:.0%} of the story for the people, at least {self.min_share:.0%} are required (config film_perspective.min_share, owner_story_min_share for an owner story): the story has too few people who lived it to carry it")
        return roles, plan

    async def _ask(self, label: str, system: str, user: str, cache_key: str, language: str):
        """One call of the Director agent; an answer the gateway cut off (the stream ended without a finish reason) is asked for again, up to `call_attempts` times."""
        for attempt in range(self.cfg.film_perspective.call_attempts):
            try:
                data, _ = await self._run(label, lambda: run_agent("audiodrama_director", self.gen, user, system=prompt(system), prefix=DialogueWriter._prefix(language), cache_key=cache_key), "drama_writer")
                return data
            except GenerationError as error:
                if error.kind != "invalid_output" or attempt + 1 == self.cfg.film_perspective.call_attempts:
                    raise
        raise AssertionError("unreachable")

    def _lead_ins(self, turns: list[Turn], paras: dict[str, list[str]], ids: list[str]) -> list[Turn]:
        """The narrator's hand-over sentence is kept where it belongs: at a person's first turn and where a person comes back after `lead_in_gap_beats` beats or more, and only where the paragraph before is the
        narrator's (never inside another person's words). The writers give one with every turn; the ones that would repeat an introduction or stand inside a turn are dropped here."""
        order = sorted(turns, key=lambda t: (ids.index(t.beat), t.paragraph))
        covered = {(t.beat, n) for t in order for n in range(t.paragraph, t.last + 1)}
        out, last_beat = [], {}
        for t in order:
            at = ids.index(t.beat)
            previous = (t.beat, t.paragraph - 1) if t.paragraph > 1 else ((ids[at - 1], len(paras[ids[at - 1]])) if at else None)
            introduce = t.role not in last_beat or at - last_beat[t.role] >= self.cfg.film_perspective.lead_in_gap_beats
            out.append(Turn(t.beat, t.paragraph, t.role, t.lead_in if t.lead_in and introduce and previous is not None and previous not in covered else "", "", t.parts))
            last_beat[t.role] = at
        return out

    @staticmethod
    def _after_scene(part: list[Assignment], before: list[Assignment], opening: str = "") -> list[Assignment]:
        """A person's first run never starts at the first paragraph of a beat: that paragraph is the narrator's, it sets the scene (the date, the place, who the person is) and the narrator hands over to the person after it."""
        seen = {a.role for a in before}
        out = []
        for a in part:
            first = a.first
            scene = 2 if a.beat == opening else 1          # the first beat starts with the disclosure: its narrator paragraph that sets the scene is the second
            if a.role not in seen and first <= scene:
                first = scene + 1
            seen.add(a.role)
            if first <= a.last:
                out.append(Assignment(a.beat, first, a.last, a.role))
        return out

    def _trim_formal(self, roles: dict[str, dict], plan: list[Assignment], paras: dict[str, list[str]], total: int) -> list[Assignment]:
        """Judge and prosecutor runs beyond `max_formal_word_share` of a part are given back to the narrator, the longest first."""
        size = lambda a: sum(len(p.split()) for p in paras[a.beat][a.first - 1:a.last])           # noqa: E731
        formal = sorted((a for a in plan if roles[a.role]["filler_class"] == "judge"), key=size, reverse=True)
        cap, spent, drop = self.cfg.film_perspective.max_formal_word_share * total, sum(size(a) for a in formal), []
        for a in formal:
            if spent <= cap:
                break
            drop.append(a)
            spent -= size(a)
        return [a for a in plan if a not in drop]

    def _split(self, plan: list[Assignment], paras: dict[str, list[str]]) -> list[Assignment]:
        """A run that holds more than `max_run_source_words` words of narration is cut at paragraph boundaries into shorter runs of the same person (the turn that replaces each stays inside `max_turn_words`)."""
        limit, out = self.cfg.film_perspective.max_run_source_words, []
        for a in plan:
            first, words = a.first, 0
            for n in range(a.first, a.last + 1):
                size = len(paras[a.beat][n - 1].split())
                if n > first and words + size > limit:
                    out.append(Assignment(a.beat, first, n - 1, a.role))
                    first, words = n, 0
                words += size
            out.append(Assignment(a.beat, first, a.last, a.role))
        return out

    def _kind(self, row: dict) -> str:
        """The kind of person (a key of `person_state`): the model's own word when it is one, else by the person's standing (a court official is a judge's kind, anybody else a witness's)."""
        known = self.cfg.film_perspective.person_state
        kind = str(row.get("filler_class") or "").lower()
        if kind in known:
            return kind
        return "judge" if str(row.get("standing") or "").lower() in ("judge", "prosecutor", "official") else "witness"

    def _read_cast(self, data, language: str) -> tuple[dict[str, dict], list[Assignment]]:
        roles: dict[str, dict] = {}
        for r in (data.get("people") if isinstance(data, dict) else None) or []:
            if isinstance(r, dict) and str(r.get("role") or "").strip():
                roles[self._marks(str(r["role"]).strip(), language)] = {"gender": str(r.get("gender") or "male"), "age": str(r.get("age") or "middle_aged"), "filler_class": self._kind(r),
                                                 "hesitation": float(r.get("hesitation") or 0.5), "who": self._marks(str(r.get("who") or ""), language), "lived": self._marks(str(r.get("lived") or ""), language),
                                                 "standing": str(r.get("standing") or "").lower()}
        plan = []
        for a in (data.get("plan") if isinstance(data, dict) else None) or []:
            try:
                first, last = (int(x) for x in (a["paragraphs"][0], a["paragraphs"][-1]))
                role = self._marks(str(a["role"]).strip(), language)
                if role.lower() not in {"narrator", "the narrator", *(n.lower() for n in self.cfg.narrator_names)}:          # the narrator keeps what is not assigned: a row for him is no assignment
                    plan.append(Assignment(str(a["beat"]), first, last, role))
            except (KeyError, TypeError, ValueError, IndexError):
                continue
        return roles, sorted(plan, key=lambda x: (x.beat, x.first))

    def _honorifics(self, paras: dict[str, list[str]], language: str) -> list[dict]:
        """The people the source names with an honorific ("Mrs. Justice Smith", "Mr Smith"): the text as the source writes it, the gender it implies, whether it is a judge's, the words of the name."""
        cues = self.cfg.film_perspective.gender_cues.get(language)
        if cues is None:
            return []
        gender = {h: g for g, hs in cues.honorifics.items() for h in hs}
        pattern = re.compile(rf"\b({'|'.join(map(re.escape, gender))})\.?((?:\s+(?:{'|'.join(map(re.escape, cues.judicial))}))?)\s+([A-Z][\w'’-]+(?:\s+[A-Z][\w'’-]+)?)")
        found: dict[str, dict] = {}
        for rows in paras.values():
            for text in rows:
                for m in pattern.finditer(text):
                    shown = f"{m.group(1)}{m.group(2)} {m.group(3)}"
                    found.setdefault(shown, {"text": shown, "gender": gender[m.group(1)], "judicial": bool(m.group(2).strip()), "name": {_fold(w) for w in m.group(3).split()}})
        return list(found.values())

    def recast(self, db, version: StoryVersion, role: str, gender: str, language: str) -> StoryVersion:
        """One person of a saved spoken version cast again with the gender the source gives (the pronouns of the person's description follow, the honorific of a judge is recorded), with a voice of the language's pool
        that no other person of the film has; the other people keep their voices and the text is not touched."""
        struct = json.loads(version.narrative_structure or "{}")
        meta = struct["perspective"]
        spec = meta["roles"][role]
        others = {x["voice_id"] for r, x in meta["roles"].items() if r != role}
        pool = [v for v in self.cfg.pool(language) if v.id not in others]
        spec["gender"] = gender
        cues = self.cfg.film_perspective.gender_cues.get(language)
        swap = cues.swap.get(gender, {}) if cues else {}
        for field in ("who", "lived"):
            spec[field] = re.sub(r"[\w']+", lambda m: (swap[m.group(0).lower()].capitalize() if m.group(0)[:1].isupper() else swap[m.group(0).lower()]) if m.group(0).lower() in swap else m.group(0), spec.get(field, ""))
        casting = cast_film({role: spec}, language, self.cfg, pool)
        if casting.unresolved:
            raise CastRefused(f"{role}: " + "; ".join(casting.unresolved.values()))
        voice = casting.voices[role]
        spec.update(voice_id=voice.id, voice_name=voice.name, voice_tone=voice.tone)
        stored = stored_sections(version)
        self._name_judges({role: spec}, {s["id"]: _paragraphs(s["text"]) for s in stored}, language)
        if (problems := self._gender_problems({role: spec}, {role}, {s["id"]: _paragraphs(s["text"]) for s in stored}, language)):
            raise CastRefused("; ".join(problems))
        version.narrative_structure = json.dumps(struct, ensure_ascii=False)
        db.commit()
        return version

    def _name_judges(self, roles: dict[str, dict], paras: dict[str, list[str]], language: str) -> None:
        """A judge the source names by honorific carries it ("Mrs. Justice Smith"): it is how a judge is addressed and shown, title first."""
        judicial = [h for h in self._honorifics(paras, language) if h["judicial"]]
        for spec in roles.values():
            if spec["filler_class"] == "judge" and spec.get("standing") in ("judge", "") and len(judicial) == 1:
                spec["honorific"] = judicial[0]["text"]

    def _gender_problems(self, roles: dict[str, dict], plan_roles: set[str], paras: dict[str, list[str]], language: str) -> list[str]:
        """A person's gender agrees with every honorific, name and pronoun the source gives for that person: a judge the source calls «Mrs. Justice Smith» is a woman; the words the cast pass wrote about a person
        (who, lived) use the pronouns of the person's gender."""
        cues, why = self.cfg.film_perspective.gender_cues.get(language), []
        if cues is None:
            return why
        honorifics = self._honorifics(paras, language)
        for role in plan_roles & set(roles):
            spec = roles[role]
            about = f"{role} {spec.get('who', '')} {spec.get('lived', '')}"
            tokens = {_fold(w) for w in _WORDS.findall(about)}
            for h in honorifics:
                relevant = (h["judicial"] and (spec["filler_class"] == "judge" and spec.get("standing") in ("judge", "")) ) or bool(h["name"] & tokens)
                if relevant and h["gender"] != spec["gender"]:
                    why.append(f"{role}: the source calls this person «{h['text']}», a {h['gender']}, and the cast says {spec['gender']}: the person's gender is the source's")
            words = [w.lower() for w in re.findall(r"[^\W\d_]+", f"{spec.get('who', '')} {spec.get('lived', '')}")]          # "He's" is he and s
            for gender, pronouns in cues.pronouns.items():
                if gender != spec["gender"] and any(w in pronouns for w in words):
                    why.append(f"{role}: «who» and «lived» use {gender} pronouns, the person is {spec['gender']}")
        return why

    def _cast_problems(self, roles: dict[str, dict], plan: list[Assignment], paras: dict[str, list[str]], ids: list[str], total: int, language: str, part: list[str] | None = None, soft: list[str] | None = None) -> list[str]:
        rules, why = self.cfg.film_perspective, []
        for name, spec in roles.items():
            blocked = [w for w in rules.blocked_role_words.get(language, []) if re.search(rf"\b{re.escape(w)}", f"{name} {spec.get('who', '')}".lower())]
            if spec["standing"] in rules.blocked_standings or blocked:
                why.append(f"{name}: a perpetrator, defendant, suspect or convicted person never speaks")
        taken: set[tuple[str, int]] = set()
        words, formal = 0, 0
        for a in plan:
            if a.beat not in paras or a.beat == ids[-1] or (part is not None and a.beat not in part) or not 1 <= a.first <= a.last <= len(paras[a.beat]):
                why.append(f"{a.beat} {a.first}-{a.last}: the paragraphs must lie inside a beat that is not the last one")
                continue
            if a.role not in roles:
                why.append(f"{a.beat} {a.first}-{a.last}: the role {a.role!r} is not in people")
                continue
            span = {(a.beat, n) for n in range(a.first, a.last + 1)}
            if span & taken:
                why.append(f"{a.beat} {a.first}-{a.last}: overlaps another assignment")
            taken |= span
            n = sum(len(p.split()) for p in paras[a.beat][a.first - 1:a.last])
            words += n
            formal += n if roles[a.role]["filler_class"] == "judge" else 0
        if words < rules.cast_part_min_share * total:
            why.append(finding("assign_more", words=words, total=total, share=words / max(total, 1), low=rules.cast_part_min_share, target=rules.target_share))
        if words and formal / total > rules.max_formal_word_share:
            (why if soft is None else soft).append(finding("too_much_formal", share=formal / total, limit=rules.max_formal_word_share))
        by_person: dict[str, int] = {}
        for a in plan:
            if a.beat in paras and 1 <= a.first <= a.last <= len(paras[a.beat]):
                by_person[a.role] = by_person.get(a.role, 0) + sum(len(p.split()) for p in paras[a.beat][a.first - 1:a.last])
        for role, n in by_person.items():
            if words and n / words > rules.max_person_share and len(by_person) > 1:
                (why if soft is None else soft).append(finding("one_person_too_much", role=role, share=n / words, limit=rules.max_person_share))
        why += self._gender_problems(roles, {a.role for a in plan}, paras, language)
        casting = cast_film({r: s for r, s in roles.items() if any(a.role == r for a in plan)}, language, self.cfg)
        if casting.unresolved:
            why.append("no voice of the pool for: " + "; ".join(f"{r} ({m})" for r, m in casting.unresolved.items()) + ": fewer people of that gender or other ages")
        return why

    async def _write(self, chunk: list[str], plan: list[Assignment], paras: dict[str, list[str]], roles: dict[str, dict], before: list[Turn], ids: list[str], language: str
                     ) -> tuple[list[Turn], list[str]]:
        """The turns of the assignments of a chunk, written with the fixed cast; one repair round for the turns the checks refuse."""
        rules = self.cfg.film_perspective
        if not plan:
            return [], []
        spoke = {t.role for t in before}
        accepted: dict[str, Turn] = {}
        refused: list[str] = []
        for attempt in range(rules.max_rounds + 1):
            left = [a for a in plan if a.key not in accepted]
            if not left:
                break
            payload = {"language": language, "narrator": "the narrator", "cast": {r: {"gender": v["gender"], "age": v["age"], "kind": v["filler_class"], "hesitation": v["hesitation"], "who": v["who"], "lived": v.get("lived", "")} for r, v in roles.items()},
                       "beats": [{"id": b, "paragraphs": {str(i): p for i, p in enumerate(paras[b], 1)}} for b in chunk],
                       "write": [{"beat": a.beat, "paragraphs": list(range(a.first, a.last + 1)), "role": a.role, "target_words": self._target(a, paras), "lead_in": "none: this person has spoken before or follows another person's turn" if (a.role in spoke or any(t.beat == a.beat and t.last + 1 == a.first for t in [*before, *accepted.values()])) else "one or two plain sentences of the narrator that say who the person is and hand over"} for a in left],
                       "share": self._share_note(plan, left, paras),
                       "your_last_answer_was_refused_fix_this": refused}
            user = json.dumps(payload, ensure_ascii=False)
            data = await self._ask(f"Film turns {chunk[0]}-{chunk[-1]}", "audiodrama/film_perspective", user, f"film{self.case_id or ''}:perspective:{language}", language)
            _, turns = self._read(data, language)
            fresh = []
            for a in left:
                mine = sorted((t for t in turns if t.beat == a.beat and a.first <= t.paragraph <= a.last), key=lambda t: t.paragraph)
                if not mine:
                    self.first_pass["refused"]["no turn written for the run"] = self.first_pass["refused"].get("no turn written for the run", 0) + 1
                elif any(t.role != a.role for t in mine):
                    self.first_pass["refused"]["wrong person"] = self.first_pass["refused"].get("wrong person", 0) + 1
                else:          # the person's words in one text (or in several, one per paragraph), cut again into the paragraphs of the run
                    fresh.append(Turn(a.beat, a.first, a.role, next((t.lead_in for t in mine if t.lead_in), ""), "", self._fit(" ".join(t.text for t in mine), paras, a)))
            bad = self._turn_level(fresh, roles, paras, chunk, list(before) + list(accepted.values()), language)
            wrong = {where for where, _ in bad}
            for t in fresh:
                if t.key not in wrong:
                    accepted[t.key] = t
                    spoke.add(t.role)
            self.first_pass["ok_first" if attempt == 0 else "repaired"] += sum(1 for t in fresh if t.key not in wrong)
            for _, why in bad:
                reason = why[:60]
                self.first_pass["refused"][reason] = self.first_pass["refused"].get(reason, 0) + 1
            refused = [f"{where}: {why}" for where, why in bad] + [f"{a.key}: write the turn for exactly these paragraphs and this person" for a in left if a.key not in {t.key for t in fresh}]
        dropped = [a for a in plan if a.key not in accepted]
        self.first_pass["dropped"] += len(dropped)
        return list(accepted.values()), [f"open {a.key} ({a.role}): the turn stayed with the narrator after the repair round: {'; '.join(refused)[:200]}" for a in dropped][:1] if dropped else []

    def _share_note(self, plan: list[Assignment], left: list[Assignment], paras: dict[str, list[str]]) -> dict:
        """What the film asks of these runs: a run that is refused stays with the narrator and lowers the share of the film that the people tell, which must reach the target (config film_perspective.target_share, never below min_share)."""
        words = lambda runs: sum(len(p.split()) for a in runs for p in paras[a.beat][a.first - 1:a.last])           # noqa: E731
        rules = self.cfg.film_perspective
        return {"film_share_the_people_must_tell": rules.target_share, "film_share_that_must_never_be_missed": self.min_share, "words_of_these_runs": words(plan), "words_still_to_be_written": words(left),
                "note": "every run still to be written must come back accepted: write it so that the checks pass (first person, only the paragraph's facts, no name the narrator just said), a refused run is lost to the narrator"}

    @staticmethod
    def _fit(text: str, paras: dict[str, list[str]], a: Assignment) -> tuple[str, ...]:
        """One text cut at sentence ends into as many parts as the run has paragraphs, each part about as long as its source paragraph (a text with fewer sentences fills the first paragraphs only)."""
        n = a.last - a.first + 1
        sentences = [x for x in re.split(r"(?<=[.!?…])\s+", text.strip()) if x]
        if n == 1 or len(sentences) < 2:
            return (text.strip(),)
        weights = [len(p.split()) for p in paras[a.beat][a.first - 1:a.last]]
        goal = [sum(weights[:k + 1]) / sum(weights) for k in range(n)]
        total, used, parts, current = sum(len(x.split()) for x in sentences), 0, [], []
        for k, x in enumerate(sentences):
            current.append(x)
            used += len(x.split())
            if len(parts) < n - 1 and (used / total >= goal[len(parts)] or len(sentences) - k - 1 <= n - 1 - len(parts)):
                parts.append(" ".join(current))
                current = []
        if current:
            parts.append(" ".join(current))
        return tuple(parts)

    @staticmethod
    def _target(a: Assignment, paras: dict[str, list[str]]) -> int:
        return round(sum(len(p.split()) for p in paras[a.beat][a.first - 1:a.last]) * 1.2)

    def _marks(self, text: str, language: str) -> str:
        """A mark of another script that a model wrote into the language's text becomes the language's own (config dialogue.foreign_marks)."""
        for wrong, right in self.cfg.dialogue.foreign_marks.get(language, {}).items():
            text = text.replace(wrong, right)
        return text

    def _read(self, data, language: str) -> tuple[dict[str, dict], list[Turn]]:
        roles: dict[str, dict] = {}
        for r in (data.get("roles") if isinstance(data, dict) else None) or []:
            if isinstance(r, dict) and str(r.get("role") or "").strip():
                roles[self._marks(str(r["role"]).strip(), language)] = {"gender": str(r.get("gender") or "male"), "age": str(r.get("age") or "middle_aged"), "filler_class": self._kind(r),
                                                 "hesitation": float(r.get("hesitation") or 0.5), "who": self._marks(str(r.get("who") or ""), language), "standing": str(r.get("standing") or "").lower()}
        turns = []
        for t in (data.get("turns") if isinstance(data, dict) else None) or []:
            try:
                parts = tuple(self._marks(str(x).strip(), language) for x in ([t["text"]] if t.get("text") else t.get("paragraphs") or []))
                turns.append(Turn(str(t["beat"]), int(t["paragraph"]), self._marks(str(t["role"]).strip(), language), self._marks(str(t.get("lead_in") or "").strip(), language), "", parts))
            except (KeyError, TypeError, ValueError):
                continue
        return roles, turns

    # -- the checks (deterministic) ---------------------------------------------------------------------------------------
    def _turn_level(self, turns: list[Turn], roles: dict[str, dict], paras: dict[str, list[str]], allowed: list[str], others: list[Turn], language: str) -> list[tuple[str, str]]:
        """What is wrong with each single turn (`others`: the turns that already stand: a paragraph is in one turn only)."""
        found = []
        craft = CraftChecker(self.cfg, language)
        taken = {(t.beat, n) for t in others for n in range(t.paragraph, t.last + 1)}
        for t in turns:
            where = t.key
            if t.beat not in paras or t.beat not in allowed:
                found.append((t.beat, "no turn is allowed in this beat (the last beat and beats outside the chunk keep the narrator)"))
                continue
            if t.paragraph < 1 or t.last > len(paras[t.beat]):
                found.append((where, "the paragraphs of a turn must lie inside the beat"))
                continue
            if any((t.beat, n) in taken for n in range(t.paragraph, t.last + 1)):
                found.append((where, "a paragraph belongs to one turn only (the turns that are there stay)"))
                continue
            taken |= {(t.beat, n) for n in range(t.paragraph, t.last + 1)}
            if t.role not in roles:
                found.append((where, f"the role {t.role!r} is not in roles or cast_so_far"))
                continue
            found += [(where, why) for why in self._turn_problems(t, roles[t.role], paras, craft, language, t.role, others)]
        return found

    def _turn_problems(self, t: Turn, role: dict, paras: dict[str, list[str]], craft: CraftChecker, language: str, title: str = "", others: list[Turn] | None = None) -> list[str]:
        rules, why = self.cfg.film_perspective, []
        blocked_words = [w for w in rules.blocked_role_words.get(language, []) if re.search(rf"\b{re.escape(w)}", f"{title} {role.get('who', '')}".lower())]
        if role.get("standing") in rules.blocked_standings or blocked_words:
            why.append("a convicted person, a defendant or a suspect never speaks in a voice of his or her own (the narrator keeps the paragraph; a documented written quote stays a quote of the narrator)")
        statements = [p for p in rules.blocked_statements.get(language, []) if re.search(p, t.text, re.IGNORECASE)]
        if statements:
            why.append("this says what no voice may say: a grief label such as 'I am broken', a confession in a killer's voice, or sexual violence")
        why += [f"{name} is named before the story reveals the culprits' names (act {act}) or a culprit is named in a person's turn" for name, act in self._named_early(t)]
        words = len(t.text.split())
        neighbour = any(o.beat == t.beat and o.role != t.role and (o.last + 1 == t.paragraph or t.last + 1 == o.paragraph) for o in others or [])
        low_words = rules.exchange_min_words if neighbour else rules.min_turn_words
        if not low_words <= words <= rules.max_turn_words:
            why.append(f"{words} words, between {low_words} and {rules.max_turn_words} (a turn is several paragraphs in a row; short only inside a documented exchange of different people)")
        if _DIGIT.search(t.text) or _DIGIT.search(t.lead_in):
            why.append("digits: numbers are written in words")
        if t.text.count("?") > rules.max_questions_per_turn:
            why.append("questions: a person tells and may ask himself or herself one question, never a string of questions to the listener")
        introduced = any(o.role == t.role and (o.beat, o.paragraph) < (t.beat, t.paragraph) for o in others or [])
        before_is_turn = any(o.beat == t.beat and o.last + 1 == t.paragraph for o in others or [])
        if t.lead_in and (len(t.lead_in.split()) > rules.max_lead_in_words or len(re.findall(r"[.!?]", t.lead_in)) > 3):
            why.append(f"the lead_in is one or two plain sentences (at most {rules.max_lead_in_words} words) of the narrator that say who the person is and hand over")
        if not t.lead_in and not introduced and not before_is_turn:
            why.append("the first turn of a person needs a lead_in: the narrator says who the person is and hands over")
        ids = list(paras)
        previous = ids[ids.index(t.beat) - 1] if ids.index(t.beat) > 0 else None
        carries = (t.paragraph >= 2 and not before_is_turn) or (t.paragraph == 1 and previous is not None and not any(o.beat == previous and o.last == len(paras[previous]) for o in others or []))
        if t.lead_in and not carries:
            why.append(finding("lead_in_has_no_paragraph"))

        line = Line(id="T", speaker=t.role, text=t.text)
        scaled = CraftChecker(scaled_craft(self.cfg, words), language) if words > rules.repeat_scale_words else craft
        why += [m.split(": ", 1)[-1] for m in (craft.months([line]) if not craft.months([Line(id="S", speaker=t.role, text=" ".join(paras[t.beat][t.paragraph - 1:t.last]))]) else []) + craft.sources([line]) + craft.calques([line]) + scaled.self_repeats([line]) + craft.grief_loops(windows_of(line, rules.repeat_scale_words))]
        if count_fillers(t.text, self.cfg, language) > rules.max_fillers_per_turn * max(1, round(words / rules.max_turn_words * 2)):
            why.append(f"more than {rules.max_fillers_per_turn} hesitation sounds in one turn: a tic")
        original = " ".join(paras[t.beat][t.paragraph - 1:t.last])
        rest = " ".join(p for i, p in enumerate(paras[t.beat], 1) if not t.paragraph <= i <= t.last)
        exempt = set(rules.lost_name_exempt.get(language, []))
        before = paras[t.beat][t.paragraph - 2] if t.paragraph >= 2 else ""          # what the narrator said just before need not be said again
        lost = [n for n in lost_names(original, f"{t.text} {t.lead_in} {rest} {before}") if n not in exempt]
        if lost:
            why.append(f"the facts of the paragraph must still be said: missing {', '.join(lost)}")
        why += self._repeats_narrator(t, paras, language)
        low = t.text.lower()
        record = [p for p in rules.record_phrases.get(language, []) if re.search(rf"\b{re.escape(p)}\b", low)] if role["filler_class"] not in rules.expert_classes else []        # an officer, examiner or judge may tell what was found, concluded or documented
        if record:
            why.append(finding("restates_record", words=", ".join(record)))
        pronouns = {w.lower() for w in rules.personal_words.get(language, [])}
        pronouns |= {w.lower() for w in rules.plural_first_person.get(language, [])}          # "we" of the officers who searched, of the parents who were told
        if pronouns and role["filler_class"] != "judge" and not (pronouns & set(re.findall(r"[\w']+", low))):
            why.append("no first person singular (I, my, me): a turn is what this one person lived, not what 'we' or the record says")
        limit = rules.avg_sentence_words.get(role["filler_class"])
        sentences = [x for x in re.split(r"(?<=[.!?…])\s+", t.text) if x.strip()]
        if limit and sentences and len(t.text.split()) / len(sentences) > limit:
            why.append(f"sentences of {len(t.text.split()) / len(sentences):.0f} words on average, at most {limit:g} for this kind of person: broken, short, concrete sentences")
        return why

    def _repeats_narrator(self, t: Turn, paras: dict[str, list[str]], language: str) -> list[str]:
        """A person tells his or her own experience and does not say again what the narrator said just before (the narrator's paragraph before the turn and the hand-over sentence): the names of places and people and the months that stand there are not in the turn."""
        ids = list(paras)
        at = ids.index(t.beat)
        before = paras[t.beat][t.paragraph - 2] if t.paragraph >= 2 else (paras[ids[at - 1]][-1] if at else "")
        said = {_fold(w) for w in _WORDS.findall(t.text)}
        dates = self.cfg.dialogue.craft.date_recital.get(language)
        months = {m.lower() for m in dates.months} if dates else set()
        context = f"{before} {t.lead_in}"
        names = set(named_anchors(context)) - set(self.culprits) if t.lead_in else set()          # the names of the story's people are spoken by those who know them; the places the narrator has just given are not said again right after a hand-over
        known = names | {_fold(m) for m in months if m in context.lower()}
        again = sorted(known & said)
        return [f"the turn says again what the narrator just said ({', '.join(again)}): the narrator gives the date, the place and who the person is; the person tells only what he or she saw, did and felt"] if again else []

    def _named_early(self, t: Turn) -> list[tuple[str, int]]:
        """The withheld names (culprits) that the turn, its lead-in or its role title say in a beat that comes before the act that reveals them (the Poirot rule holds for everything that is spoken); a beat whose act is unknown counts as before."""
        beat_act = self.beat_acts.get(t.beat, 0)
        said = {_fold(w) for w in re.findall(r"[\w']+", f"{t.text} {t.lead_in} {t.role}")}
        return [(name, reveal) for name, reveal in self.culprits.items() if name in said and beat_act < reveal]

    # -- voices ------------------------------------------------------------------------------------------------------------
    def _voices(self, roles: dict[str, dict], turns: list[Turn], language: str) -> dict[str, dict]:
        """One own voice of the language's drama pool per role that has a turn, cast by the audio-drama casting allocator (gender, age band, and the tone that fits the kind of person: a grieving relative gets
        a subdued voice, never a bright one); the narrator's voice is never cast. A role no voice fits is reported by the allocator and left without a turn."""
        spoken = {r: roles[r] for r in dict.fromkeys(t.role for t in turns) if r in roles}
        casting = cast_film(spoken, language, self.cfg)
        return {role: {"voice_id": v.id, "voice_name": v.name, "voice_tone": v.tone} for role, v in casting.voices.items()}

    # -- the new text -------------------------------------------------------------------------------------------------------
    @staticmethod
    def _rewrite(sections: list[dict], paras: dict[str, list[str]], turns: list[Turn]) -> list[dict]:
        rows = {s["id"]: list(paras[s["id"]]) for s in sections}
        ids = [s["id"] for s in sections]
        for t in turns:
            for i, part in enumerate(t.parts):
                rows[t.beat][t.paragraph - 1 + i] = part.strip()
        for t in turns:
            if t.lead_in:           # the narrator's sentence that hands over ends the paragraph before the turn (the last one of the beat before, for a turn at the first paragraph)
                beat, n = (t.beat, t.paragraph - 2) if t.paragraph >= 2 else (ids[ids.index(t.beat) - 1], len(rows[ids[ids.index(t.beat) - 1]]) - 1)
                rows[beat][n] = f"{rows[beat][n].rstrip()} {t.lead_in.strip()}"
        return [{"id": s["id"], "text": "\n\n".join(rows[s["id"]])} for s in sections]


def share_of(turns: list[Turn], paras: dict[str, list[str]]) -> float:
    """The share of the film's words that the people tell in their own voices."""
    total = sum(len(p.split()) for rows in paras.values() for p in rows)
    return sum(len(p.split()) for t in turns for p in paras[t.beat][t.paragraph - 1:t.last]) / total if total else 0.0


def share_report(turns: list[Turn], paras: dict[str, list[str]]) -> dict:
    """What the people tell: the share of the words, the turns, the people and the words (of the source paragraphs) per person."""
    per: dict[str, int] = {}
    for t in turns:
        per[t.role] = per.get(t.role, 0) + sum(len(p.split()) for p in paras[t.beat][t.paragraph - 1:t.last])
    return {"share": round(share_of(turns, paras), 3), "turns": len(turns), "people": len(per), "words_per_person": per}


class ShareTooLow(RuntimeError):
    """The people of the film tell less of it than the config requires: the stage stops with the share and the reason."""


def speakers_of(version: StoryVersion) -> dict:
    """The speaker metadata a spoken version carries ({} for a film told by the narrator alone)."""
    struct = json.loads(version.narrative_structure or "{}")
    return struct.get("perspective") or {}
