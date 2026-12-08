"""The dialogue of the drama, one scene card at a time. The writer (model role drama_writer) sees ONE card, the facts it stands on, what the listener has heard, and how the last scene ended; what it writes is read
by the program (the screenplay format), checked against the card (`DialogueChecker`) and asked for again with the exact problems until it passes. The scenes are put together with the cast of the plan and the
voices of the casting into the screenplay text the rest of the app reads."""

from __future__ import annotations

import json
import re

from app.agents.runner import run_agent
from app.audiodrama.agents import DirectorError, Staged, punctuation_block
from app.audiodrama.cards import CastPlan, SceneCard
from app.audiodrama.casting import Casting
from app.audiodrama.craft_profile import hints
from app.audiodrama.critic import OwnerProxyCritic
from app.audiodrama.dialogue_qa import DialogueChecker
from app.audiodrama.edit import replace_line
from app.audiodrama.models import Script
from app.audiodrama.native_speech import native_speech
from app.audiodrama.parser import ScriptError, ScriptParser
from app.audiodrama.source import CaseSource, SourceError
from app.core.ai_config import ai_config
from app.core.prompts import PromptNotFound, prompt
from app.documentary.native import corrections_block


class ScreenplayBuilder:
    """The screenplay text of cards and their scene bodies: title, the cast table (role, voice, description with traits), then every scene with its heading and space."""

    def __init__(self, cfg, language: str, cast: CastPlan, casting: Casting, mode: str = ""):
        self.cfg, self.language, self.cast, self.casting, self.mode = cfg, language, cast, casting, mode
        self.narrator = cfg.narrator_names[0]

    def cast_table(self, cards: list[SceneCard]) -> str:
        used = {r for c in cards for r in (*c.speaking, *(w.role for w in c.entry_walla))}
        rows = [f"{self.narrator}  Bill {self.cfg.narrator_voice_id} narrator, a storyteller talking to a friend"]
        for role in self.cast.roles:
            voice = self.casting.voices.get(role.role)
            if role.role in used and voice is not None:
                traits = " ".join(f"{k}={v:g}" for k, v in role.traits.items())
                rows.append(f"{role.role}  {voice.name} {voice.id} {role.gender}, {role.age_band}, {role.register} {traits}".rstrip())
        return "Cast\n" + "\n".join(rows)

    def bridge(self, card: SceneCard) -> str:
        return f"{self.narrator}  «{self._tone()}»\n  {card.narrator_line.strip()}"

    def _tone(self) -> str:
        return self.cfg.disclaimer[self.language].tone

    def disclaimer(self) -> str:
        notice = self.cfg.disclaimer[self.language]
        text = self.cfg.perspective.disclosure.get(self.language, notice.text) if self.mode else notice.text
        return f"{self.narrator}  «{notice.tone}»\n  {text}\n"

    def narrated(self, card: SceneCard, body: str) -> str:
        """A played scene that opens a jump in time starts with the narrator's line of relative time (the program speaks it; the writer of the scene never writes it)."""
        return f"{self.bridge(card)}\n\n{body}" if card.narrator_line.strip() and not card.is_bridge else body

    def build(self, title: str, cards: list[SceneCard], bodies: list[str]) -> str:
        scenes = []
        for number, (card, body) in enumerate(zip(cards, bodies, strict=True), 1):
            space = "none" if self.mode else (self.cfg.sound.locations[card.location].space if card.location else "none")
            body = (self.disclaimer() + "\n" + body) if number == 1 else body
            scenes.append(f"=====================================================================\nScene {number} — {card.title or card.id}\n=====================================================================\n(space: {space})\n{body.strip()}\n")
        return f"{title}\n{self.cast_table(cards)}\n\n" + "\n".join(scenes)


class DialogueWriter(Staged):
    mode = ""                    # "multiperspective": a central narrator with first-person turns of characters (the inspector's checks and the writer's prompt change, nothing else)

    def payload(self, card: SceneCard, cast: CastPlan, source: CaseSource, heard: list[dict], previous: dict | None, language: str) -> dict:
        roles = [r for r in card.speaking if r in cast.names()]
        card_dict = card.to_dict()
        card_dict["anchors"] = [{"id": a.id, "must_be_true": a.claim, "who_may_show_it": a.spoken_by, "class": a.cls} for a in card.anchors]
        return {"language": language, "mode": self.mode, "narrator": self.cfg.narrator_names[0], "card": card_dict,
                "cast": [cast.role(r).__dict__ | {"introduction": cast.role(r).introduction.__dict__} for r in roles],
                "heard_before": heard, "previous_scene": previous}

    async def write_card(self, card: SceneCard, cast: CastPlan, casting: Casting, source: CaseSource, heard: list[dict], previous: dict | None, language: str,
                         repair: tuple[str, list[str]] | None = None) -> str:
        """The scene body (the speeches) of one card that passes the dialogue checks, or a `DirectorError` naming the card, the text and the hard findings after `dialogue.max_rounds` rounds. With `repair` (a
        body and the reviewer's hard findings about it) the first request already carries them."""
        payload = self.payload(card, cast, source, heard, previous, language)
        builder = ScreenplayBuilder(self.cfg, language, cast, casting, self.mode)
        checker = DialogueChecker(self.cfg, language, self.mode)
        checker.craft.sentences = [self._sentence(source, ref) for a in card.anchors for ref in a.refs]
        key = f"audiodrama{self.case_id or ''}:dialogue:{language}"
        text, problems = repair or ("", [])
        for _ in range(self.cfg.dialogue.max_rounds):
            if problems:
                payload = {**payload, "your_last_text_was_refused_fix_this": problems, "your_last_text": text}
            user = json.dumps(payload, ensure_ascii=False)
            result = await self._run(f"Drama dialogue {card.id}", lambda user=user: run_agent("audiodrama_dialogue_writer", self.gen, user, system=prompt("audiodrama/perspective_card" if self.mode else "audiodrama/dialogue_card"), prefix=self._prefix(language), cache_key=key), "drama_writer")
            text = self._clean(result.text)
            problems = self.problems(text, card, cast, casting, builder, checker)
            if not problems:
                return text
        raise DirectorError(f"card {card.id}: the dialogue failed its checks {self.cfg.dialogue.max_rounds} times: {'; '.join(problems)}\n--- last text ---\n{text}")

    @staticmethod
    def _sentence(source: CaseSource | None, ref: str) -> str:
        try:
            return source.sentence(ref) if source is not None else ""
        except SourceError:
            return ""

    @staticmethod
    def _prefix(language: str) -> str:
        """The stable start of every call: the language's voice rules, the punctuation rule and the owner's corrections of the language (not the act-level drama rules)."""
        try:
            voices = prompt(f"audiodrama/voices_{language}")
        except PromptNotFound:
            voices = prompt("audiodrama/voices_plain")
        craft = ai_config.audiodrama_settings().dialogue.craft
        return voices + punctuation_block(language) + corrections_block(language) + "\n\n" + native_speech(language).prompt_block(craft.native_prompt_patterns, craft.native_prompt_calques) + "\n\n" + hints(language, ("turn_length", "interruption_overlap", "fillers", "orientation_without_narrator", "flashback_signature", "address_forms", "exposition_in_dialogue", "emotional_arc"))

    @staticmethod
    def _clean(text: str) -> str:
        text = re.sub(r"^```\w*\n|\n```$", "", text.strip())
        return text.strip()

    def problems(self, body: str, card: SceneCard, cast: CastPlan, casting: Casting, builder: ScreenplayBuilder, checker: DialogueChecker) -> list[str]:
        """What is wrong with a scene text: not readable, or any hard finding of the dialogue checks."""
        try:
            script = ScriptParser(self.cfg).parse(builder.build("x", [card], [body]), checker.language)
        except ScriptError as e:
            return [f"the text could not be read: {e}"]
        return checker.scene(script.scenes[0], script, card, cast).hard

    def _context(self, cards: list[SceneCard], bodies: list[str], index: int, builder: ScreenplayBuilder, language: str) -> tuple[list[dict], dict | None]:
        """What the writer of card `index` is told of the cards before it: the facts the listener heard, and how the last played scene ended."""
        heard = [{"scene": c.id, "claim": a.claim} for c in cards[:index] for a in c.anchors]
        previous = None
        for card, body in zip(reversed(cards[:index]), reversed(bodies[:index]), strict=False):
            if card.is_bridge:
                continue
            script = ScriptParser(self.cfg).parse(builder.build("x", [card], [body]), language)
            lines = [i for i in script.lines() if not script.characters[i.speaker].is_narrator][-self.cfg.dialogue.context_lines:]
            previous = {"id": card.id, "last_lines": [{"role": i.speaker, "text": i.text} for i in lines], "exit_states": {c.role: c.exit_state for c in card.characters}}
            break
        return heard, previous

    async def write_all(self, cards: list[SceneCard], cast: CastPlan, casting: Casting, source: CaseSource, language: str) -> list[str]:
        """The bodies of all cards in order: a bridge card is the narrator's line; a played card is written with what the listener already heard and how the scene before it ended."""
        builder = ScreenplayBuilder(self.cfg, language, cast, casting, self.mode)
        bodies: list[str] = []
        for index, card in enumerate(cards):
            if card.is_bridge:
                bodies.append(builder.bridge(card))
            else:
                heard, previous = self._context(cards, bodies, index, builder, language)
                bodies.append(builder.narrated(card, await self.write_card(card, cast, casting, source, heard, previous, language)))
        return bodies

    @staticmethod
    def _played_part(card: SceneCard, body: str, builder: ScreenplayBuilder) -> str:
        """The body without the narrator line the program put in front of it."""
        head = builder.bridge(card) + "\n\n" if card.narrator_line.strip() and not card.is_bridge else ""
        return body[len(head):] if head and body.startswith(head) else body

    async def repair_reviewed(self, cards: list[SceneCard], bodies: list[str], cast: CastPlan, casting: Casting, source: CaseSource, language: str) -> tuple[list[str], list[dict]]:
        """The reviewer's hard findings are repaired before anything is voiced: each card with a hard finding is written again with the findings (the dialogue checks still gate it), at most
        `dialogue.craft.review_repair_rounds` rounds; the last review is returned with the bodies (what is left is reported, never hidden)."""
        builder = ScreenplayBuilder(self.cfg, language, cast, casting, self.mode)
        reviewer = DialogueReviewer(self.db, self.case_id, self.gen)
        critic = OwnerProxyCritic(self.db, self.case_id, self.gen)
        critic.mode = self.mode
        self.critic = critic
        history: list[int] = []
        self.open_findings = []
        bodies = list(bodies)
        for round_ in range(self.cfg.dialogue.craft.review_repair_rounds + 1):
            script = ScriptParser(self.cfg).parse(builder.build("x", cards, bodies), language)
            findings = [] if self.mode else await reviewer.review(script, cards, language, source)         # the drama reviewer's questions are about dialogue; the mode's inspector is the critic
            hard: dict[str, list[str]] = {}
            for f in findings:
                if f.get("severity") == "hard":
                    hard.setdefault(str(f.get("scene")), []).append(f"reviewer ({f.get('question')}) line {f.get('line') or '-'}: {f.get('message')}")
            critic_findings = await critic.review(script, cards, cast, language)
            findings = findings + critic_findings
            for scene_id, messages in critic.hard(critic.top_hard(critic_findings)).items():
                hard.setdefault(scene_id, []).extend(messages)
            count = sum(1 for f in findings if f.get("severity") == "hard")
            history.append(count)
            stalled = len(history) > self.cfg.dialogue.craft.critic_stall_rounds and min(history[-self.cfg.dialogue.craft.critic_stall_rounds:]) >= min(history[:-self.cfg.dialogue.craft.critic_stall_rounds])
            if stalled:
                self.open_findings = [f for f in findings if f.get("severity") == "hard"]
                return bodies, findings
            if not hard or round_ == self.cfg.dialogue.craft.review_repair_rounds:
                return bodies, findings
            for index, card in enumerate(cards):
                if card.id in hard and not card.is_bridge:
                    heard, previous = self._context(cards, bodies, index, builder, language)
                    bodies[index] = builder.narrated(card, await self.write_card(card, cast, casting, source, heard, previous, language, repair=(self._played_part(card, bodies[index], builder), hard[card.id])))
        return bodies, findings


def revert_breaking_corrections(text: str, script: Script, original: dict[str, str], changed: list[str], cards: list[SceneCard], cast: CastPlan, checker: DialogueChecker) -> tuple[str, list[str]]:
    """The native review corrects words; a correction that makes a scene fail a dialogue check it passed before (an introduction, a keyword of an anchor, the place word) is taken back, line by line of that
    scene. Returns the text and the line ids taken back."""
    reverted: list[str] = []
    for scene, card in zip(script.scenes, cards, strict=True):
        if card.is_bridge or not checker.scene(scene, script, card, cast).hard:
            continue
        for line in (i for i in scene.items if hasattr(i, "speaker") and i.id in changed):
            text = replace_line(text, script, line.id, original[line.id])
            line.text = original[line.id]
            reverted.append(line.id)
            if not checker.scene(scene, script, card, cast).hard:
                break
    return text, reverted


class DialogueReviewer(Staged):
    """The reviewer's questions about the finished dialogue (translated or out-of-register lines, jumping feelings, a trait told, a fact told twice, people not introduced). It returns findings with a corrected line
    where it has one; it changes nothing: the dialogue checks are the gate, this is the second pair of eyes."""

    scene_answers: list[dict] = []

    async def review(self, script, cards: list[SceneCard], language: str, source: CaseSource | None = None) -> list[dict]:
        scenes = []
        for scene, card in zip(script.scenes, cards, strict=True):
            scenes.append({"card": card.id, "function": card.function, "want": card.want, "obstacle": card.obstacle, "turning_point": card.turning_point, "anchors": [{"id": a.id, "claim": a.claim, "source": [DialogueWriter._sentence(source, r) for r in a.refs]} for a in card.anchors], "people": [{"role": c.role, "entry": c.entry_state, "peak": c.peak, "exit": c.exit_state} for c in card.characters],
                           "trait_demo": card.trait_demo.__dict__ if card.trait_demo else None,
                           "lines": [{"id": i.id, "role": i.speaker, "text": i.text} for i in scene.items if hasattr(i, "speaker")]})
        user = json.dumps({"language": language, "scenes": scenes}, ensure_ascii=False)
        data, _ = await self._run("Drama dialogue review", lambda: run_agent("audiodrama_dialogue_reviewer", self.gen, user, system=prompt("audiodrama/dialogue_review"),
                                                                           cache_key=f"audiodrama{self.case_id or ''}:dialoguereview:{language}"), "interaction_director")
        self.scene_answers = list(data.get("scenes") or []) if isinstance(data, dict) else []       # what the listener learns and what changes, per scene: kept for the report
        if not isinstance(data, dict):
            return []
        return list(data.get("findings") or []) + self.scene_findings(data.get("scenes") or [], script, cards)

    def scene_findings(self, rows: list[dict], script, cards: list[SceneCard]) -> list[dict]:
        """The reviewer's per-scene answers as hard findings: a scene that gives the listener nothing new and changes nothing (`craft.hard_information_gain`), and a scene in which more than
        `craft.max_business_share` of the lines are only about handling objects or space. A played scene the reviewer did not answer for is not judged."""
        craft, found = self.cfg.dialogue.craft, []
        by_card = {c.id: len([i for i in s.items if hasattr(i, "speaker")]) for s, c in zip(script.scenes, cards, strict=True)}
        for row in rows:
            card_id, lines = str(row.get("scene")), by_card.get(str(row.get("scene")))
            if not lines or lines < craft.min_lines_for_share:
                continue
            if str(row.get("gain")) in craft.hard_information_gain:
                found.append({"scene": card_id, "line": "", "question": "gain", "severity": "hard", "corrected": "",
                              "message": f"the reviewer's verdict is '{row.get('gain')}' (learns: {row.get('learns') or '-'}; changes: {row.get('changes') or '-'}): the scene gives the listener too little new and changes too little: play the card's turning point as an EVENT the listener hears (a fact comes out, something is found, given up, refused, decided, said at last) and let what a person wants and cannot get drive the lines; physical handling is colour only"})
            business = [str(b) for b in row.get("business_lines") or []]
            if len(business) / lines > craft.max_business_share:
                found.append({"scene": card_id, "line": ",".join(business[:6]), "question": "business", "severity": "hard", "corrected": "",
                              "message": f"{len(business)} of {lines} lines are only about handling objects or space (at most {craft.max_business_share:.0%}): cut them; every line carries a want, a piece of information, a feeling or a turn, and handling is a half-line inside it"})
        return found
