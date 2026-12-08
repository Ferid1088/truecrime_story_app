"""The multi-perspective mode of a production film (owner order 2026-12-09): the film's spoken text is told by the central narrator, who hands over briefly to the people who lived the story, in the first person.
It runs once per language after the spoken version is approved and before everything that reads the spoken text (the editorial plan, the voice performance, the voices): selected paragraphs of the spoken
version are replaced by a person's first-person turn (the paragraph count of a beat stays, so the blueprint, the pictures and the beats are untouched), the narrator's paragraph before it gets one plain sentence
that introduces the person, and the result is saved as a new spoken version that carries the speaker of every replaced paragraph and the voice of every person (`narrative_structure["perspective"]`). The voice stage
voices a person's paragraphs with that person's voice (`performance.build_directed_performance`, `VoiceRenderer.speak_block`).

Reused, not rebuilt: the Director agent (`audiodrama_director`, model role `drama_writer`) with its own prompt `prompts/audiodrama/film_perspective.md`, the language's voice rules and native layer (`DialogueWriter._prefix`),
the craft checks (`CraftChecker`: calendar dates, calques, repeated words, grief loops, cited documents), the filler table of the performance settings, the language's voice pool of the audio drama."""

from __future__ import annotations

import json
import math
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
from app.audiodrama.film_voices import cast_film
from app.audiodrama.models import Line
from app.audiodrama.performance import count_fillers
from app.core.prompts import prompt
from app.db.models import Case, StoryVersion
from app.documentary.spoken import _fold, lost_names

_DIGIT = re.compile(r"\d")
KEPT = ("blueprint_id", "source_version_id", "beat_sections", "pilot_seconds", "pilot_beat_ids", "evidence_fingerprint")      # what a spoken version's structure carries besides the text


@dataclass
class Turn:
    beat: str
    paragraph: int            # 1-based, at least 2
    role: str
    lead_in: str
    text: str


class FilmPerspective(Staged):
    culprits: dict[str, int] = {}          # the withheld names of the story (folded) -> the number of the act that reveals them
    beat_acts: dict[str, int] = {}         # a beat id -> the number of its act

    async def apply(self, db, case: Case, master: StoryVersion, version: StoryVersion, language: str) -> StoryVersion:
        """The spoken version with its first-person turns: `version` itself when it has them already or the language is not in the config, else a new spoken version saved from it."""
        rules = self.cfg.film_perspective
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
        turns = [t for t in turns if t.role in voices]
        if not turns:
            return version
        new = self._rewrite(sections, paras, turns)
        meta = {"roles": {r: {**roles[r], **voices[r]} for r in sorted({t.role for t in turns})},
                "paragraphs": {sid: {str(t.paragraph): t.role for t in turns if t.beat == sid} for sid in paras if any(t.beat == sid for t in turns)},
                "turns": len(turns), "open_findings": open_findings, "language": language}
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

    # -- the model's plan, chunk by chunk ---------------------------------------------------------------------------
    async def _plan(self, sections: list[dict], paras: dict[str, list[str]], language: str) -> tuple[dict[str, dict], list[Turn], list[str]]:
        rules = self.cfg.film_perspective
        roles: dict[str, dict] = {}
        turns: list[Turn] = []
        open_findings: list[str] = []
        ids = [s["id"] for s in sections]
        for first in range(0, len(ids), rules.chunk_beats):
            chunk = ids[first:first + rules.chunk_beats]
            allowed = [b for b in chunk if rules.skip_first_beats <= ids.index(b) < len(ids) - rules.skip_last_beats]
            kept, new_roles, left = await self._chunk(chunk, allowed, paras, roles, turns, ids, language)
            roles.update(new_roles)
            turns += kept
            open_findings += left
        return roles, turns, open_findings

    async def _chunk(self, chunk: list[str], allowed: list[str], paras: dict[str, list[str]], roles: dict[str, dict], before: list[Turn], ids: list[str], language: str
                     ) -> tuple[list[Turn], dict[str, dict], list[str]]:
        rules = self.cfg.film_perspective
        payload = {"language": language, "narrator": self.cfg.narrator_names[0], "beats": [{"id": b, "paragraphs": {str(i): p for i, p in enumerate(paras[b], 1)}, "may_have_a_turn": b in allowed} for b in chunk],
                   "cast_so_far": {r: {"gender": v["gender"], "age": v["age"], "who": v.get("who", "")} for r, v in roles.items()},
                   "rules": {"turn_words": [rules.min_turn_words, rules.max_turn_words], "max_roles_in_all": rules.max_roles, "roles_so_far": len(roles),
                             "beats_in_a_row_with_a_turn_at_most": rules.max_consecutive_beats_with_turn}}
        last_beats = {t.beat for t in before}
        accepted: dict[str, Turn] = {}          # the turns that passed, kept from round to round: a later round only adds
        new_roles: dict[str, dict] = {}
        refused: list[str] = []
        for _ in range(rules.max_rounds + 1):
            payload = {**payload, "accepted_turns": [{"beat": t.beat, "paragraph": t.paragraph, "role": t.role} for t in accepted.values()],
                       "your_last_answer_was_refused_fix_this": refused}
            user = json.dumps(payload, ensure_ascii=False)
            data, _ = await self._run(f"Film perspective {chunk[0]}-{chunk[-1]}", lambda user=user: run_agent(
                "audiodrama_director", self.gen, user, system=prompt("audiodrama/film_perspective"), prefix=DialogueWriter._prefix(language),
                cache_key=f"film{self.case_id or ''}:perspective:{language}"), "drama_writer")
            round_roles, turns = self._read(data, language)
            known = {**roles, **new_roles, **round_roles}
            held = last_beats | set(accepted)
            bad = self._turn_level([t for t in turns if t.beat not in accepted], known, paras, allowed, held, language)
            wrong = {where for where, _ in bad}
            for t in turns:
                if t.beat not in accepted and t.beat not in wrong and f"{t.beat}:{t.paragraph}" not in wrong:
                    accepted[t.beat] = t
            new_roles.update({r: v for r, v in round_roles.items() if any(t.role == r for t in accepted.values())})
            short = self._chunk_level(list(accepted.values()), {**roles, **new_roles}, ids, allowed, last_beats)
            if not short:
                return list(accepted.values()), new_roles, []
            refused = [f"{where}: {why}" for where, why in bad + short]
        return list(accepted.values()), new_roles, [f"open {where}: {why}" for where, why in short]       # what the model could not make right stays the narrator's; the film goes on and the record shows it

    def _marks(self, text: str, language: str) -> str:
        """A mark of another script that a model wrote into the language's text becomes the language's own (config dialogue.foreign_marks)."""
        for wrong, right in self.cfg.dialogue.foreign_marks.get(language, {}).items():
            text = text.replace(wrong, right)
        return text

    def _read(self, data, language: str) -> tuple[dict[str, dict], list[Turn]]:
        roles: dict[str, dict] = {}
        for r in (data.get("roles") if isinstance(data, dict) else None) or []:
            if isinstance(r, dict) and str(r.get("role") or "").strip():
                roles[self._marks(str(r["role"]).strip(), language)] = {"gender": str(r.get("gender") or "male"), "age": str(r.get("age") or "middle_aged"), "filler_class": str(r.get("filler_class") or "witness"),
                                                 "hesitation": float(r.get("hesitation") or 0.5), "who": self._marks(str(r.get("who") or ""), language), "standing": str(r.get("standing") or "").lower()}
        turns = []
        for t in (data.get("turns") if isinstance(data, dict) else None) or []:
            try:
                turns.append(Turn(str(t["beat"]), int(t["paragraph"]), self._marks(str(t["role"]).strip(), language), self._marks(str(t.get("lead_in") or "").strip(), language), self._marks(str(t["text"]).strip(), language)))
            except (KeyError, TypeError, ValueError):
                continue
        return roles, turns

    # -- the checks (deterministic) ---------------------------------------------------------------------------------------
    def _problems(self, turns: list[Turn], roles: dict[str, dict], paras: dict[str, list[str]], ids: list[str], allowed: list[str], last_beats: set[str], language: str) -> list[tuple[str, str]]:
        return self._turn_level(turns, roles, paras, allowed, last_beats, language) + self._chunk_level(turns, roles, ids, allowed, last_beats)

    def _turn_level(self, turns: list[Turn], roles: dict[str, dict], paras: dict[str, list[str]], allowed: list[str], held: set[str], language: str) -> list[tuple[str, str]]:
        """What is wrong with each single turn (`held`: beats that already have a turn, which a beat may not get twice)."""
        rules, found = self.cfg.film_perspective, []
        craft = CraftChecker(self.cfg, language)
        seen: set[str] = set()
        for t in turns:
            where = f"{t.beat}:{t.paragraph}"
            if t.beat not in paras or t.beat not in allowed:
                found.append((t.beat, "no turn is allowed in this beat (the last beat and beats outside the chunk keep the narrator)"))
                continue
            if t.beat in seen:
                found.append((where, "one turn per beat at most"))
            seen.add(t.beat)
            if not 2 <= t.paragraph <= len(paras[t.beat]):
                found.append((where, "the paragraph must be at least 2 and inside the beat: the narrator's paragraph before it carries the lead_in"))
                continue
            if t.role not in roles:
                found.append((where, f"the role {t.role!r} is not in roles or cast_so_far"))
                continue
            found += [(where, why) for why in self._turn_problems(t, roles[t.role], paras, craft, language, t.role)]
        has, window = {t.beat for t in turns} | held, rules.max_consecutive_beats_with_turn + 1
        ids = list(paras)
        for k in range(len(ids) - window + 1):
            if all(ids[k + j] in has for j in range(window)) and ids[k + window - 1] in {t.beat for t in turns}:
                found.append((ids[k + window - 1], f"more than {rules.max_consecutive_beats_with_turn} beats in a row with a turn"))
        return found

    def _chunk_level(self, turns: list[Turn], roles: dict[str, dict], ids: list[str], allowed: list[str], last_beats: set[str]) -> list[tuple[str, str]]:
        """What is wrong with the chunk as a whole: the share of experts, the number of people and the number of turns."""
        rules, found = self.cfg.film_perspective, []
        experts = [t for t in turns if roles.get(t.role, {}).get("filler_class") in rules.expert_classes]
        if len(turns) >= 2 and len(experts) / len(turns) > rules.max_expert_turn_share:
            found.append(("roles", f"{len(experts)} of {len(turns)} turns are by officers, examiners or judges, at most {rules.max_expert_turn_share:.0%}: the finders, witnesses and relatives the story shows speak too (or fewer turns)"))
        need = math.ceil(rules.min_turn_share_of_beats * len(allowed))
        if len(turns) < need:
            found.append(("turns", f"{len(turns)} turns for {len(allowed)} beats, at least {need}: ADD turns (the accepted ones stay) for the people who WERE there in these beats (the officers who found or searched, the detective who examined, the examiner who could or could not say, relatives, neighbours, finders), each a short turn of what he or she saw, did or felt, built only from the facts the paragraph already states"))
        if len(roles) > rules.max_roles:
            found.append(("roles", f"{len(roles)} people, at most {rules.max_roles} in all"))
        return found

    def _turn_problems(self, t: Turn, role: dict, paras: dict[str, list[str]], craft: CraftChecker, language: str, title: str = "") -> list[str]:
        rules, why = self.cfg.film_perspective, []
        blocked_words = [w for w in rules.blocked_role_words.get(language, []) if re.search(rf"\b{re.escape(w)}", f"{title} {role.get('who', '')}".lower())]
        if role.get("standing") in rules.blocked_standings or blocked_words:
            why.append("a convicted person, a defendant or a suspect never speaks in a voice of his or her own (the narrator keeps the paragraph; a documented written quote stays a quote of the narrator)")
        statements = [p for p in rules.blocked_statements.get(language, []) if re.search(p, t.text, re.IGNORECASE)]
        if statements:
            why.append("this says what no voice may say: a grief label such as 'I am broken', a confession in a killer's voice, or sexual violence")
        why += [f"{name} is named before the story reveals the culprits' names (act {act}) or a culprit is named in a person's turn" for name, act in self._named_early(t)]
        words = len(t.text.split())
        if not rules.min_turn_words <= words <= rules.max_turn_words:
            why.append(f"{words} words, between {rules.min_turn_words} and {rules.max_turn_words}")
        if _DIGIT.search(t.text) or _DIGIT.search(t.lead_in):
            why.append("digits: numbers are written in words")
        if "?" in t.text:
            why.append("a question: a person tells, never asks the listener")
        if not t.lead_in or len(t.lead_in.split()) > 25 or len(re.findall(r"[.!?]", t.lead_in)) > 2:
            why.append("the lead_in is one plain sentence (at most 25 words) of the narrator that names the role and hands over")
        line = Line(id="T", speaker=t.role, text=t.text)
        why += [m.split(": ", 1)[-1] for m in craft.months([line]) + craft.sources([line]) + craft.calques([line]) + craft.self_repeats([line]) + craft.grief_loops([line])]
        if count_fillers(t.text, self.cfg, language) > rules.max_fillers_per_turn:
            why.append(f"more than {rules.max_fillers_per_turn} hesitation sounds in one turn: a tic")
        original = paras[t.beat][t.paragraph - 1]
        rest = " ".join(p for i, p in enumerate(paras[t.beat], 1) if i != t.paragraph)
        lost = lost_names(original, f"{t.text} {t.lead_in} {rest}")
        if lost:
            why.append(f"the facts of the paragraph must still be said: missing {', '.join(lost)}")
        low = t.text.lower()
        record = [p for p in rules.record_phrases.get(language, []) if re.search(rf"\b{re.escape(p)}\b", low)]
        if record:
            why.append(f"this restates a record, a court or a press release ({', '.join(record)}): a person tells only what he or she saw, did, found, felt or knew by being there; a role that only repeats the record gets no voice, the narrator keeps the paragraph")
        pronouns = {w.lower() for w in rules.personal_words.get(language, [])}
        if pronouns and not (pronouns & set(re.findall(r"[a-z']+", low))):
            why.append("no first person singular (I, my, me): a turn is what this one person lived, not what 'we' or the record says")
        limit = rules.avg_sentence_words.get(role["filler_class"])
        sentences = [x for x in re.split(r"(?<=[.!?…])\s+", t.text) if x.strip()]
        if limit and sentences and len(t.text.split()) / len(sentences) > limit:
            why.append(f"sentences of {len(t.text.split()) / len(sentences):.0f} words on average, at most {limit:g} for this kind of person: broken, short, concrete sentences")
        witness = role["filler_class"] in ("witness", "family", "child") and role["hesitation"] >= 0.4
        if witness and words >= self.cfg.film_perspective.min_filler_role_words and not count_fillers(t.text, self.cfg, language):
            why.append("a witness or relative of this kind has a hesitation (an «Um...», «Er...», a restart) in a turn of this length")
        return why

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
        by_beat = {t.beat: t for t in turns}
        out = []
        for s in sections:
            rows = list(paras[s["id"]])
            t = by_beat.get(s["id"])
            if t is not None:
                rows[t.paragraph - 2] = f"{rows[t.paragraph - 2].rstrip()} {t.lead_in.strip()}"
                rows[t.paragraph - 1] = t.text.strip()
            out.append({"id": s["id"], "text": "\n\n".join(rows)})
        return out


def speakers_of(version: StoryVersion) -> dict:
    """The speaker metadata a spoken version carries ({} for a film told by the narrator alone)."""
    struct = json.loads(version.narrative_structure or "{}")
    return struct.get("perspective") or {}
