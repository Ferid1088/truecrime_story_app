"""What the drama is written from: the case's active story plan and the act texts of its English final (the plan's act markers split the text)."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.core.ai_config import ai_config
from app.db.models import Case, StoryPlan, StoryVersion
from app.language_pipeline.store import FINAL, RETIRED, pipeline_of

_MARKER = re.compile(r"\[\[ACT:([^\]]+)\]\]")
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"'“‘(])")
_PLAN_KEYS = ("id", "title", "purpose", "key_beats", "open_loops", "resolved_loops", "do_not_reveal")


class SourceError(RuntimeError):
    pass


@dataclass(frozen=True)
class ActSource:
    """One act of the story: what the plan wants of it and what the English final says in it."""

    id: str
    plan: dict
    text: str
    words: int

    def sentences(self) -> list[tuple[str, str]]:
        """The act's sentences with their ids (`<act>.s<n>`, from 1): the plan's anchors point at them."""
        flat = " ".join(self.text.split())
        abbreviations = {a.lower() for a in ai_config.audiodrama_settings().cards.sentence_abbreviations}
        parts, start = [], 0
        for found in _SENTENCE_END.finditer(flat):
            last_word = flat[start:found.start()].split()[-1].rstrip(".").lower()
            if last_word in abbreviations:
                continue
            parts.append(flat[start:found.start()].strip())
            start = found.end()
        parts.append(flat[start:].strip())
        parts = [p for p in parts if p]
        return [(f"{self.id}.s{n}", sentence) for n, sentence in enumerate(parts, 1)]


@dataclass(frozen=True)
class CaseSource:
    case_id: int
    plan_id: int
    final_id: int
    central_question: str
    last_answer: str
    withheld_names: list[dict]
    acts: list[ActSource]
    court_remarks: str = ""      # the verified remarks of the court with paragraph numbers ("[12] text"), only when the owner approved them as a second source for the court scene

    def sentence(self, sentence_id: str) -> str:
        """The text of a sentence id of the English final; a paragraph number of the court remarks gives its paragraph."""
        for act in self.acts:
            for known, text in act.sentences():
                if known == sentence_id:
                    return text
        for row in self.court_remarks.splitlines():
            if row.startswith(f"[{sentence_id}]"):
                return row.split("]", 1)[1].strip()
        raise SourceError(f"no sentence {sentence_id!r} in the source")

    def share(self, act: ActSource) -> float:
        """The act's share of the story, from the words the English final spends on it."""
        total = sum(a.words for a in self.acts)
        return act.words / total if total else 1 / len(self.acts)


def split_acts(text: str) -> dict[str, str]:
    parts = _MARKER.split(text or "")
    return {parts[i].strip(): parts[i + 1].strip() for i in range(1, len(parts) - 1, 2)}


def case_source(db: Session, case_id: int, plan_id: int | None = None, court_remarks: str = "") -> CaseSource:
    """The newest approved plan of the case (or `plan_id`) with the newest English final written from it that the app approved. `court_remarks` is a second source for the court scene (paragraph-numbered
    text) and is given only when the owner approved it."""
    case = db.get(Case, case_id)
    if case is None:
        raise SourceError(f"no case {case_id}")
    query = db.query(StoryPlan).filter(StoryPlan.case_id == case_id, StoryPlan.language == "en")
    plan = db.get(StoryPlan, plan_id) if plan_id else query.filter(StoryPlan.status == "approved").order_by(StoryPlan.id.desc()).first()
    if plan is None:
        raise SourceError(f"case {case_id} has no approved English story plan")
    final = next((row for row in db.query(StoryVersion).filter(
        StoryVersion.case_id == case_id, StoryVersion.kind == FINAL, StoryVersion.language == "en", StoryVersion.status != RETIRED)
        .order_by(StoryVersion.id.desc()) if row.status == "ready" and pipeline_of(row).get("plan_id") == plan.id), None)
    if final is None:
        raise SourceError(f"case {case_id} has no ready English final written from plan {plan.id}")
    data = json.loads(plan.plan_json)
    by_act = split_acts(final.story_text)
    acts = []
    for act in data.get("acts") or []:
        text = by_act.get(str(act["id"]))
        if text is None:
            raise SourceError(f"the English final {final.id} has no text for act {act['id']}")
        acts.append(ActSource(id=str(act["id"]), plan={k: act[k] for k in _PLAN_KEYS if k in act}, text=text, words=len(text.split())))
    return CaseSource(case_id=case_id, plan_id=plan.id, final_id=final.id, central_question=str(data.get("central_question") or ""),
                      last_answer=str(data.get("last_answer") or ""), withheld_names=list(data.get("withheld_names") or []), acts=acts, court_remarks=court_remarks)
