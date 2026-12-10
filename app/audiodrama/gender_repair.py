"""The targeted repair of gender disagreements in a finished spoken version (owner order 2026-12-10): only the flagged places are corrected, the text is never written again. The finder is `GenderAudit`; a flagged
paragraph goes to one small model call that changes ONLY the gendered forms (noun, article, pronoun, adjective, participle) and returns the paragraph otherwise word for word; the answer is checked (one paragraph, same
names, same digits, the flagged word gone, at most `gender_repair_max_changed_share` of the words changed) and refused with the reason otherwise, a paragraph that stays refused stops the repair. The role titles that
carry the other gender are corrected by one more call. The result is a new spoken version that keeps the perspective data (same turns, genders, voices, `adapted_from`); `changed` lists the paragraphs whose text is
new, so the voice stage voices those and reuses the cached take of every unchanged paragraph (the cache key of a take is its text, its neighbours' text and the voice)."""

from __future__ import annotations

import difflib
import json
import re

from app.agents.runner import agent_def, run_agent
from app.agents.story import save_story_version, stored_sections, structure_without_text
from app.audiodrama.agents import Staged
from app.audiodrama.film_adapt import names_of
from app.audiodrama.film_perspective import KEPT
from app.audiodrama.gender_audit import Flag, GenderAudit
from app.audiodrama.title_gender import TitleGender
from app.core.prompts import prompt
from app.db.models import Case, StoryVersion
from app.documentary import film_integrity

_WORD = re.compile(r"[\w'’]+")


class GenderRepairError(RuntimeError):
    """A flagged paragraph or title stayed refused after the repair rounds: nothing is saved."""


def changed_words(old: str, new: str) -> int:
    a, b = old.split(), new.split()
    return sum(max(i2 - i1, j2 - j1) for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes() if tag != "equal")


class GenderRepair(Staged):
    def plan(self, version: StoryVersion) -> dict:
        """The dry run (no model call): the flagged places, the paragraphs a repair would touch and the wrong role titles."""
        audit = GenderAudit(version, self.cfg)
        flags = audit.flags()
        touched = audit.paragraphs_to_touch()
        return {"flags": flags, "paragraphs": touched, "titles": audit.wrong_titles(), "characters": sum(len(audit.paragraphs[b][n - 1]) for b, n in touched),
                "characters_with_neighbours": sum(len(audit.paragraphs[b][k - 1]) for b, n in touched for k in {n - 1, n, n + 1} if 1 <= k <= len(audit.paragraphs[b]))}

    async def repair(self, db, case: Case, master: StoryVersion, version: StoryVersion) -> tuple[StoryVersion, list[tuple[str, int]]]:
        plan = self.plan(version)
        if not plan["paragraphs"] and not plan["titles"]:
            return version, []
        audit = GenderAudit(version, self.cfg)
        by_place: dict[tuple[str, int], list[Flag]] = {}
        for flag in plan["flags"]:
            by_place.setdefault((flag.beat, flag.paragraph), []).append(flag)
        fixed = {place: await self._paragraph(version.language, audit.paragraphs[place[0]][place[1] - 1], flags, audit) for place, flags in by_place.items()}
        titles = await self._titles(version.language, plan["titles"], audit)
        struct, plan_of_master = json.loads(version.narrative_structure), structure_without_text(json.loads(master.narrative_structure or "{}"))
        sections = [{"id": s["id"], "text": "\n\n".join(fixed.get((s["id"], n), p) for n, p in enumerate(audit.paragraphs[s["id"]], 1))} for s in stored_sections(version)]
        meta = self._renamed(struct["perspective"], titles)
        saved = save_story_version(
            db, case, plan_of_master, sections, "\n\n".join(s["text"] for s in sections), 0.0, None, "not_evaluated", json.loads(version.critic_notes or "{}"), version.language, None, kind="spoken",
            writer_prompt="audiodrama/film_gender_repair", master_version_id=master.id, native_quality_score=version.native_quality_score,
            semantic_consistency_score=version.semantic_consistency_score, factual_consistency_score=version.factual_consistency_score,
            extra_structure={**{k: struct[k] for k in KEPT if k in struct}, "perspective": meta, "perspective_source_version_id": struct.get("perspective_source_version_id"),
                             "adapted_from_version_id": struct.get("adapted_from_version_id"), "gender_repair": {"from": version.id, "changed": [list(p) for p in sorted(fixed)], "titles": titles}})
        saved = film_integrity.ensure_disclosure(db, case, master, saved, version.language)
        film_integrity.assert_clean(db, case, saved, version.language)
        return saved, sorted(fixed)

    # -- one paragraph ----------------------------------------------------------------------------------------------------------
    async def _paragraph(self, language: str, old: str, flags: list[Flag], audit: GenderAudit) -> str:
        rules = self.cfg.film_adaptation
        payload = {"task": "paragraph", "language": language, "gender_agreement": rules.gender_agreement[language].note, "paragraph": old,
                   "flagged": [{"word": f.word, "should_be": f.should_be, "person": f.role, "gender": f.gender} for f in flags],
                   "people": {r: audit.meta["roles"][r].get("gender") for r in audit.meta["roles"]}}
        refused: list[str] = []
        for _ in range(rules.gender_repair_max_rounds + 1):
            data = await self._ask({**payload, "your_last_answer_was_refused_fix_this": refused}, f"Gender repair {flags[0].beat}:{flags[0].paragraph} {language}")
            new = str(data.get("text") or "").strip() if isinstance(data, dict) else ""
            refused = self._refusals(old, new, flags)
            if not refused:
                return new
        raise GenderRepairError(f"the paragraph {flags[0].beat}:{flags[0].paragraph} ({language}) stayed refused: {'; '.join(refused)}")

    def _refusals(self, old: str, new: str, flags: list[Flag]) -> list[str]:
        rules, why = self.cfg.film_adaptation, []
        if not new or "\n" in new:
            return ["answer with the one paragraph in \"text\", no line break"]
        gendered = [w for f in flags for w in (f.word, f.should_be)]          # a German role noun is capitalized like a name: the flagged words are left out of the name comparison
        pattern = re.compile(rf"(?<![\w'’])(?:{'|'.join(map(re.escape, gendered))})\w{{0,3}}(?![\w'’])", re.IGNORECASE)          # also its plural or inflected form (Arbeiter -> Arbeiterinnen)
        if names_of(pattern.sub(" ", old)) != names_of(pattern.sub(" ", new)):
            why.append("a name changed: names stay exactly as they are")
        if re.findall(r"\d+", old) != re.findall(r"\d+", new):
            why.append("a number changed")
        left = [f.word for f in flags if re.search(rf"(?<![\w'’]){re.escape(f.word)}(?![\w'’])", new, re.IGNORECASE)]
        if left:
            why.append(f"the wrong form is still in the text: {', '.join(left)}")
        moved = changed_words(old, new)
        if moved > max(rules.gender_repair_min_changed_words, rules.gender_repair_max_changed_share * len(old.split())):
            why.append(f"{moved} words changed: change ONLY the gendered forms (noun, article, pronoun, adjective, participle) and keep every other word as it is")
        return why

    # -- the role titles --------------------------------------------------------------------------------------------------------
    async def _titles(self, language: str, wrong: dict[str, list[str]], audit: GenderAudit) -> dict[str, str]:
        """The title of every person whose article or noun has the other gender, in the form of the person's gender; the title keeps its other words."""
        if not wrong:
            return {}
        rules, words = self.cfg.film_adaptation, self.cfg.film_perspective.speaker_labels.languages[language]
        payload = {"task": "titles", "language": language, "gender_agreement": rules.gender_agreement[language].note, "titles": {t: audit.meta["roles"][t].get("gender") for t in wrong}}
        refused: list[str] = []
        for _ in range(rules.gender_repair_max_rounds + 1):
            data = await self._ask({**payload, "your_last_answer_was_refused_fix_this": refused}, f"Gender repair titles {language}")
            given = data.get("titles") if isinstance(data, dict) else None
            given = {str(k): str(v).strip() for k, v in given.items()} if isinstance(given, dict) else {}
            refused = [f"«{t}»: give the title in the {audit.meta['roles'][t].get('gender')} form" for t in wrong if not given.get(t) or TitleGender(words).conflicts(given[t], str(audit.meta['roles'][t].get("gender")))]
            if not refused:
                return {t: given[t] for t in wrong}
        raise GenderRepairError(f"the role titles stayed refused: {'; '.join(refused)}")

    @staticmethod
    def _renamed(meta: dict, titles: dict[str, str]) -> dict:
        """The perspective data with the corrected titles as the names of the people (roles, the speaker of every paragraph); everything else (genders, voices, tones, turns) as it was."""
        name = lambda r: titles.get(r, r)           # noqa: E731
        return {**meta, "roles": {name(r): x for r, x in meta["roles"].items()}, "paragraphs": {b: {n: name(r) for n, r in rows.items()} for b, rows in meta["paragraphs"].items()}}

    async def _ask(self, payload: dict, label: str):
        agent = self.cfg.film_adaptation.gender_repair_agent
        data, _ = await self._run(label, lambda: run_agent(agent, self.gen, json.dumps(payload, ensure_ascii=False), system=prompt("audiodrama/film_gender_repair")), agent_def(agent).role)
        return data
