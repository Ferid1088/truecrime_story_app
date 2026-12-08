"""The review of a drama's plan, before one line of dialogue is written: deterministic checks first (`PlanChecker`: the rules of the master design section 5, hard or warn), then one reviewer pass that asks
questions about the cards, then the anchor verifier that reads each anchor against the sentences of the English final it points at. A hard finding goes back to the Director with the card id and the rule."""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass

from app.agents.runner import run_agent
from app.audiodrama.agents import Staged
from app.audiodrama.cards import CastPlan, SceneCard
from app.audiodrama.casting import CastingAllocator
from app.audiodrama.dialogue_craft import CraftChecker
from app.audiodrama.native_speech import native_speech, role_class
from app.audiodrama.settings import AudioDramaConfig
from app.audiodrama.source import CaseSource, SourceError
from app.core.ai_config import ai_config
from app.core.prompts import prompt
from app.language_pipeline.riddle import name_leaks

HARD, WARN = "hard", "warn"


@dataclass
class PlanFinding:
    card: str                 # a card id, a role, or "plan"
    rule: str
    severity: str
    message: str

    def __str__(self) -> str:
        return f"[{self.severity}] {self.card} {self.rule}: {self.message}"


class PlanChecker:
    """The deterministic plan checks. `check` returns every finding; nothing is fixed or dropped here."""

    def __init__(self, cfg: AudioDramaConfig | None = None, language: str = "fa", mode: str = ""):
        self.cfg = cfg or ai_config.audiodrama_settings()
        self.language = language
        self.mode = mode
        self._found: list[PlanFinding] = []

    def check(self, cast: CastPlan, cards: list[SceneCard], source: CaseSource, target_minutes: float | None = None) -> list[PlanFinding]:
        self._found = []
        order = [a.id for a in source.acts]
        if len({c.id for c in cards}) != len(cards):
            self._add("plan", "ids", HARD, "two cards have the same id")
        self._cast(cast)
        for card in cards:
            self._card(card, cast, order)
        self._runtime(cards, target_minutes or self.cfg.drama.target_minutes)
        self._sequence(cards, cast)
        self._transitions(cards)
        self._names(cast, cards, source)
        self._court(cards, cast)
        self._narrator(cards)
        self._redundancy(cards)
        self._casting(cast, cards)
        self._craft(cast, cards)
        return self._found

    def hard(self, findings: list[PlanFinding]) -> list[PlanFinding]:
        return [f for f in findings if f.severity == HARD]

    def _add(self, card: str, rule: str, severity: str, message: str) -> None:
        self._found.append(PlanFinding(card, rule, severity, message))

    # -- the cast ---------------------------------------------------------------------------------
    def _cast(self, cast: CastPlan) -> None:
        narrators = {n.lower() for n in self.cfg.narrator_names}
        for role in cast.roles:
            if role.role.lower() in narrators or role.function.lower() in narrators:
                self._add(role.role, "narrator_role", HARD, "the narrator is not a role of the cast plan: the program has its own narrator voice; remove this role")
            if role.age_band in self.cfg.cards.children and role.kind != "walla":
                self._add(role.role, "speaking_child", HARD, "a child never speaks in the drama (a walla voice at most)")
            if role.kind != "walla" and not role.introduction.tokens:
                self._add(role.role, "introduction", HARD, "the introduction names no title or name (tokens)")
            if len(role.reinforcements) < 2 and role.kind == "major":
                self._add(role.role, "reinforcements", WARN, "a major role needs two later reinforcements of its title or name")

    # -- one card ---------------------------------------------------------------------------------
    def _card(self, card: SceneCard, cast: CastPlan, act_order: list[str]) -> None:
        scenes, cards = self.cfg.scenes, self.cfg.cards
        if card.act not in act_order:
            self._add(card.id, "act", HARD, f"the act {card.act!r} is not an act of the plan")
        roles = card.speaking
        unknown = [r for r in [*roles, *(w.role for w in card.entry_walla)] if r not in cast.names()]
        if unknown:
            self._add(card.id, "cast", HARD, f"roles not in the cast plan: {unknown}: every speaking role and every background voice of a card is a row of the cast plan (background voices with kind walla), return the cast rows too or use a role the cast plan has")
        if len(set(roles)) != len(roles):
            self._add(card.id, "voices", HARD, "a role is listed twice in the scene")
        limit = self.cfg.court.max_speaking_voices if card.function == "court" else scenes.max_speaking_voices
        if len(roles) > limit:
            self._add(card.id, "voices", HARD, f"{len(roles)} speaking voices, at most {limit}")
        if card.is_bridge:
            self._bridge(card)
            return
        if not roles:
            self._add(card.id, "voices", HARD, "a played scene needs speaking people")
        seconds = card.seconds(self.cfg.drama.words_per_second)
        if seconds < scenes.min_s:
            self._add(card.id, "scene_short", WARN, f"{seconds:.0f} s, a scene under {scenes.min_s:g} s may be too thin")
        if seconds > scenes.max_s and card.function != "court":
            self._add(card.id, "scene_long", WARN, f"{seconds:.0f} s, over {scenes.max_s:g} s")
        if card.words_target < scenes.min_words:
            self._add(card.id, "scene_words", WARN, f"{card.words_target} words, under {scenes.min_words}")
        if card.words_target > scenes.max_words_non_court and card.function != "court":
            self._add(card.id, "scene_words", WARN, f"{card.words_target} words, over {scenes.max_words_non_court}")
        if self.mode and card.words_target >= self.cfg.perspective.min_two_voices_words and len(roles) < 2:
            self._add(card.id, "two_voices", HARD, f"a story segment of {card.words_target} words has {len(roles)} character voice(s), at least 2: a second person who lived it (a colleague, a relative, a witness) adds a view; or make the segment shorter")
        self._arrival(card)
        self._introductions(card, cast)
        self._jump(card)
        craft = self.cfg.dialogue.craft
        if len(card.action.split()) < craft.min_action_words:
            self._add(card.id, "action", HARD, f"a played scene needs its one concrete action (what people DO on stage: open, carry, look for, refuse, hand over: at least {craft.min_action_words} words) in \"action\": a scene that is only talk about events is an interview")
        for name, text in (("want", card.want), ("obstacle", card.obstacle), ("turning_point", card.turning_point)):
            if len(text.split()) < craft.min_turn_words:
                self._add(card.id, "no_turn", HARD, f"a played scene needs its {name} (at least {craft.min_turn_words} words): what a person wants, what stands in the way, and the turn after which the situation is different and the listener knows something new; a scene without them is people being in a room")
        if card.words_target >= craft.min_scene_voices_words and len(roles) < craft.min_scene_voices:
            self._add(card.id, "scene_voices", WARN, f"{len(roles)} speaking voices in a scene of {card.words_target} words: a real scene of this size has {craft.min_scene_voices} or more (colleagues among themselves, bystanders, a second witness) within the unique-voice limit")
        for person in card.characters:
            grief = person.grief_class in ("close_family", "friend")
            states = {person.entry_state, person.exit_state, person.peak}
            if card.phase == "before_death" and (not states <= set(cards.past_states) or any("grief" in o for o in person.overlay)):
                self._add(card.id, "past_grief", HARD, f"{person.role}: a scene before the death (nobody has died yet) carries no grief and only the states {cards.past_states}")
            if card.phase == "after_death" and grief and not {person.entry_state, person.exit_state} <= set(cards.grief_states):
                self._add(card.id, "grief_floor", HARD, f"{person.role} ({person.grief_class}) must carry grief ({cards.grief_states}) in and out of every scene after the death")
        if card.trait_demo and card.trait_demo.role not in roles:
            self._add(card.id, "trait_demo", HARD, "the person who shows the trait is not in the scene")

    def _jump(self, card: SceneCard) -> None:
        """A scene that opens a jump in time (into the past or back to the present) opens with the narrator's short line of relative time ("three weeks earlier", chosen from the story's own timeline), spoken by the narrator
        before the first voice; never a calendar date. The program speaks it; the writer of the scene does not."""
        craft, jump = self.cfg.dialogue.craft, card.transition_in in (self.cfg.cards.to_past, self.cfg.cards.to_present)
        line = card.narrator_line.strip()
        if not jump:
            if line:
                self._add(card.id, "narrator_line", HARD, "only a scene that opens a jump in time carries a narrator line (a bridge card is for anything else, and it needs two sentences)")
            return
        words = line.split()
        if not line or len(words) > craft.time_jump_max_words:
            self._add(card.id, "time_jump_line", HARD, f"a jump in time needs the narrator's line of relative time in narrator_line (1 to {craft.time_jump_max_words} words, e.g. 'three weeks earlier', 'back in the present'), got {len(words)} words")
        elif craft.time_jump_words.get(self.language) and not any(w.lower() in line.lower() for w in craft.time_jump_words[self.language]):
            self._add(card.id, "time_jump_line", HARD, f"the jump line {line!r} holds none of the relative-time words {craft.time_jump_words.get(self.language)}: say how long before or after, in the story's own span")
        for problem in CraftChecker(self.cfg, self.language).bridge_plain(line, False):
            self._add(card.id, "time_jump_line", HARD, problem)

    def _bridge(self, card: SceneCard) -> None:
        if not card.narrator_line.strip():
            self._add(card.id, "bridge", HARD, "a bridge card has the narrator's line")
        elif len([x for x in re.split(r"(?<=[.!?؟])\s+", card.narrator_line.strip()) if x]) < self.cfg.dialogue.craft.min_bridge_sentences:
            self._add(card.id, "lonely_bridge", HARD, f"a card of one narrator sentence is not a scene (at least {self.cfg.dialogue.craft.min_bridge_sentences} sentences): put the sentence into the narrator_line of the scene that opens a jump, or drop it")
        seconds = card.seconds(self.cfg.drama.words_per_second)
        if seconds > self.cfg.scenes.narrator_line_max_s:
            self._add(card.id, "bridge", HARD, f"the narrator's line runs {seconds:.0f} s, at most {self.cfg.scenes.narrator_line_max_s:g}")
        for problem in CraftChecker(self.cfg, self.language).bridge_plain(card.narrator_line, bool(card.date_said_aloud.strip())):
            self._add(card.id, "bridge_note", HARD, problem)
        for sentence in re.split(r"(?<=[.!?؟])\s+", card.narrator_line.strip()):
            if len(sentence.split()) > self.cfg.narrator_limits.sentence_max_words:
                self._add(card.id, "narrator_sentence", HARD, f"a narrator sentence of {len(sentence.split())} words, at most {self.cfg.narrator_limits.sentence_max_words}: shorten it or split it into two sentences")

    def _arrival(self, card: SceneCard) -> None:
        lib = self.cfg.sound.locations.get(card.location)
        if lib is None:
            self._add(card.id, "ambience", HARD, f"the location {card.location!r} is not in the library {list(self.cfg.sound.locations)}")
        else:
            spots = self.cfg.cards.spots_per_card
            if len(card.spots) > spots or any(s not in lib.spots for s in card.spots):
                self._add(card.id, "ambience", HARD, f"at most {spots} spots of the library for {card.location} ({list(lib.spots)}), got {card.spots}")
        if not card.place_anchor.strip() or not card.place_words:
            self._add(card.id, "place_anchor", HARD, "the card has no place anchor (the line that names the place or the job in the first turns) with its place words")
        walla, c = card.entry_walla, self.cfg.cards
        if not card.entry_walla_reason and not c.walla_lines_min <= len(walla) <= c.walla_lines_max:
            self._add(card.id, "entry_walla", HARD, f"{c.walla_lines_min}-{c.walla_lines_max} background lines are needed (or a stated reason), got {len(walla)}")
        for line in walla:
            if line.role in card.speaking:
                self._add(card.id, "entry_walla", HARD, f"{line.role} speaks in the scene and cannot also be a background voice")
        if not card.since_last_scene.strip():
            self._add(card.id, "since_last_scene", WARN, "no statement what changed since the last scene")

    def _introductions(self, card: SceneCard, cast: CastPlan) -> None:
        for person in card.characters:
            if person.role not in cast.names():
                continue
            role = cast.role(person.role)
            if person.first_appearance:
                intro = role.introduction
                if not intro.line.strip() or not intro.tokens:
                    self._add(card.id, "introduction", HARD, f"{person.role} appears for the first time without the exact words that introduce the person")
                elif intro.by not in card.speaking and not (self.mode and intro.by.lower() in {n.lower() for n in self.cfg.narrator_names}):
                    self._add(card.id, "introduction", HARD, f"{person.role} is introduced by {intro.by!r}, who is not in the scene")
                elif self._avoided_address(cast, role, intro):
                    self._add(card.id, "intro_address", HARD, f"{person.role} is introduced with {intro.tokens}, a form a civilian does not use for this role: use the native-speech address table's form for a civilian speaking to this role")
                elif intro.by == person.role and intro.method not in ("M2", "M5"):
                    self._add(card.id, "introduction", HARD, f"{person.role} introduces itself but the method is {intro.method}: only a self-introduction (M2) or a role known by its own call (M5) comes from the person; otherwise another person in the scene says the title or name")

    def _avoided_address(self, cast: CastPlan, role, intro) -> bool:
        classes = self.cfg.dialogue.craft.address_classes
        if intro.by not in cast.names() or intro.by == role.role:
            return False
        target, speaker = role_class(role.function, classes), role_class(cast.role(intro.by).function, classes)
        return speaker == "civilian" and target != "civilian" and any(t in avoided or avoided in t for t in intro.tokens for avoided in native_speech(self.language).avoided_forms("civilian", target))

    # -- the length ---------------------------------------------------------------------------------
    def _runtime(self, cards: list[SceneCard], target_minutes: float) -> None:
        total = sum(c.seconds(self.cfg.drama.words_per_second) for c in cards)
        bridges = sum(c.seconds(self.cfg.drama.words_per_second) for c in cards if c.is_bridge)
        if total and bridges / total > self.cfg.scenes.bridge_max_share:
            self._add("plan", "bridge_share", HARD, f"bridges are {bridges / total:.0%} of the runtime, at most {self.cfg.scenes.bridge_max_share:.0%}")
        if total / 60 > target_minutes * 1.0:
            self._add("plan", "runtime_over_target", WARN, f"the drama runs {total / 60:.1f} min against the soft target {target_minutes:g} min: a warning only, the story takes the time it needs")
        elif total / 60 < target_minutes * 0.5:
            self._add("plan", "runtime_under_target", WARN, f"the drama runs {total / 60:.1f} min against the soft target {target_minutes:g} min")

    # -- the order: new facts, merged places, feelings that continue ---------------------------------
    def _sequence(self, cards: list[SceneCard], cast: CastPlan) -> None:
        seen: set[str] = set()
        last_exit: dict[str, str] = {}
        hand_offs: dict[str, int] = {}
        played = [c for c in cards if not c.is_bridge]
        after_death_seen = False
        for index, card in enumerate(cards):
            new = [a for a in card.anchors if not a.callback and a.id not in seen]
            if not card.is_bridge and not new and not card.state_change.strip():
                self._add(card.id, "new_anchor", HARD, "a played scene needs a new anchored fact or a declared state change; otherwise it does not exist (merge or drop it)")
            seen.update(a.id for a in card.anchors)
            if card.phase == "after_death" and card.time_layer == "present":
                after_death_seen = True
            elif after_death_seen and card.time_layer == "present" and card.phase == "before_death" and not card.is_bridge:
                self._add(card.id, "phase_order", HARD, "a present scene before the death follows one after it")
            if card.is_bridge:
                continue
            for person in card.characters:
                before = last_exit.get(person.role)
                step = self.cfg.cards.ladder
                if before and not card.time_gap and abs(step.get(person.entry_state, 0) - step.get(before, 0)) > self.cfg.cards.max_ladder_step:
                    self._add(card.id, "ladder", HARD, f"{person.role} leaves the last scene {before} and enters this one {person.entry_state}: more than {self.cfg.cards.max_ladder_step} step without a declared time gap")
                last_exit[person.role] = person.exit_state
            if card.ending_type == "hand_off":
                hand_offs[card.act] = hand_offs.get(card.act, 0) + 1
                if hand_offs[card.act] > self.cfg.cards.hand_off_max_per_act:
                    self._add(card.id, "ending", HARD, f"more than {self.cfg.cards.hand_off_max_per_act} hand-offs in act {card.act}")
            if card.ending_type == "cliff" and not self._ends_act(cards, index):
                self._add(card.id, "ending", HARD, "a cliff ending belongs only to the last scene of an act")
            nxt = next((c for c in cards[index + 1:] if not c.is_bridge), None)
            if nxt and nxt.location == card.location and nxt.time_layer == card.time_layer and not nxt.time_gap and set(nxt.speaking) == set(card.speaking):
                self._add(nxt.id, "merge", HARD, f"it follows {card.id} in the same place and time layer with the same people and no time gap, in the same act or the next: it is one scene: merge the two cards into one (list the absorbed beats in \"merged\", keep every anchor, and play one action), or, if the story really moves, give it another place of the library and other people")
        for a, b in zip(played, played[1:], strict=False):
            if set(a.speaking) == set(b.speaking) and a.function == b.function and a.location != b.location and not b.time_gap and b.time_layer == a.time_layer and [c.exit_state for c in a.characters] == [c.entry_state for c in b.characters]:
                self._add(b.id, "same_people_same_state", WARN, f"the same people in the same state as in {a.id}: does it need to be a new scene?")

    @staticmethod
    def _ends_act(cards: list[SceneCard], index: int) -> bool:
        return index + 1 == len(cards) or cards[index + 1].act != cards[index].act

    def _transitions(self, cards: list[SceneCard]) -> None:
        cfg, clock, last_jump = self.cfg, 0.0, None
        before = None
        for card in cards:
            seconds = card.seconds(cfg.drama.words_per_second)
            if not card.is_bridge and before is not None and card.time_layer != before.time_layer:
                want = cfg.cards.to_past if card.time_layer == "past" else cfg.cards.to_present
                if card.transition_in != want or not card.motif.strip():
                    self._add(card.id, "transition", HARD, f"a change of the time layer needs transition {want} and a motif id, got {card.transition_in!r} / {card.motif!r}")
                if last_jump is not None and clock - last_jump < cfg.scenes.max_jump_per_s:
                    self._add(card.id, "jump_spacing", HARD, f"two time jumps {clock - last_jump:.0f} s apart, at least {cfg.scenes.max_jump_per_s:g} s")
                last_jump = clock
            if card.date_said_aloud:
                limit = cfg.narrator_limits
                if len(card.date_said_aloud.split()) > limit.date_line_max_words or card.time_gap_days <= limit.date_line_min_gap_days:
                    self._add(card.id, "date_line", HARD, f"a spoken date is for jumps over {limit.date_line_min_gap_days} days and at most {limit.date_line_max_words} words")
            if card.motif and card.motif not in cfg.music.motifs:
                self._add(card.id, "motif", HARD, f"the motif {card.motif!r} is not in the library {sorted(cfg.music.motifs)}")
            clock += seconds
            if not card.is_bridge:
                before = card

    # -- names: the Poirot rule ---------------------------------------------------------------------
    def _names(self, cast: CastPlan, cards: list[SceneCard], source: CaseSource) -> None:
        plan = {"acts": [{"id": a.id} for a in source.acts], "withheld_names": cast.withheld(source.withheld_names)}
        for card in cards:
            for leak in name_leaks(plan, f"[[ACT:{card.act}]]\n" + "\n".join(card.texts())):
                self._add(card.id, "withhold", HARD, leak)
        for role in cast.roles:
            first = next((c for c in cards if c.id == role.first_scene), None)
            if first:
                strings = [role.role, role.introduction.line, *role.reinforcements, role.verbal_tic, role.trait_demo]
                for leak in name_leaks(plan, f"[[ACT:{first.act}]]\n" + "\n".join(strings)):
                    self._add(role.role, "withhold", HARD, f"{leak}: in the cast row of {role.role!r} (its introduction, reinforcements, tic or trait demo): a withheld person is never named there, say 'my daughter' or the kinship word")

    # -- the court --------------------------------------------------------------------------------
    def _court(self, cards: list[SceneCard], cast: CastPlan) -> None:
        court = self.cfg.court
        for card in (c for c in cards if c.function == "court"):
            if len(card.movements) != court.movements:
                self._add(card.id, "court", HARD, f"the court scene has {len(card.movements)} movements, {court.movements} are needed")
            functions = {f.strip() for r in card.speaking if r in cast.names() for f in re.split(r"[,/+&]", cast.role(r).function)}
            missing = [f for f in court.required_functions if f not in functions]
            if missing:
                self._add(card.id, "court", HARD, f"the court scene lacks the functions {missing}: a role may hold several functions (write them in the cast row's function separated by commas, for example \"usher, clerk\"), and every required function is spoken by a role of the scene")
            sourced = [a for a in card.anchors if a.cls == "sourced"]
            if len(sourced) < court.min_sourced_anchors:
                self._add(card.id, "court", HARD, f"{len(sourced)} sourced anchors in the court scene, at least {court.min_sourced_anchors}: a court scene made of colour is invented")
            if court.gavel_allowed and not any("gavel" in spot for spot in card.spots):
                self._add(card.id, "court", HARD, "the court scene has a gavel (court.gavel_allowed): the judge calls order with it, take the library's gavel spot")
            if not court.gavel_allowed and any(re.search(rf"\b{w}\b", t, re.IGNORECASE) for t in card.texts() for w in court.gavel_words):
                self._add(card.id, "court", HARD, "a gavel in a court where it is not allowed (court.gavel_allowed is false): use the crowd, the usher and the hush")

    # -- the narrator -------------------------------------------------------------------------------
    def _narrator(self, cards: list[SceneCard]) -> None:
        limits = self.cfg.narrator_limits
        for card in cards:
            if card.is_bridge:
                continue
            for anchor in card.anchors:
                if anchor.spoken_by not in card.speaking and not (self.mode and anchor.spoken_by.lower() in {n.lower() for n in self.cfg.narrator_names}):
                    self._add(card.id, "anchor_speaker", HARD, f"anchor {anchor.id} is spoken by {anchor.spoken_by!r}, who is not a speaking person of the scene (the narrator may not play it)")
        words = {c.id: (len(c.narrator_line.split()) if c.is_bridge else c.words_target) for c in cards}
        total = sum(words.values())
        narrator = sum(len(c.narrator_line.split()) for c in cards)
        if total and narrator / total > limits.share_max:
            self._add("plan", "narrator_share", HARD, f"the narrator has {narrator / total:.0%} of the planned words, at most {limits.share_max:.0%}")
        for act in {c.act for c in cards}:
            in_act = [c for c in cards if c.act == act]
            act_total = sum(words[c.id] for c in in_act)
            act_narrator = sum(len(c.narrator_line.split()) for c in in_act)
            if act_total and act_narrator / act_total > limits.act_share_max:
                self._add("plan", "narrator_share", HARD, f"act {act}: the narrator has {act_narrator / act_total:.0%}, at most {limits.act_share_max:.0%}")

    # -- redundancy ---------------------------------------------------------------------------------
    def _redundancy(self, cards: list[SceneCard]) -> None:
        if not self.cfg.redundancy.enabled:
            return
        first_ref: dict[str, str] = {}
        for index, card in enumerate(cards):
            for anchor in card.anchors:
                for ref in anchor.refs:
                    if anchor.callback and self.cfg.redundancy.callback_allowed and ref in first_ref:
                        continue
                    if anchor.callback and ref not in first_ref:
                        self._add(card.id, "callback", WARN, f"anchor {anchor.id} is marked callback to {ref}, but no earlier card plays it: counted as the play of {ref} here")
                    if ref in first_ref and first_ref[ref] != card.id:
                        self._add(card.id, "repeated_fact", HARD, f"anchor {anchor.id} points at {ref}, which {first_ref[ref]} already plays: a fact is played once (cut the anchor here, or mark it callback only because {first_ref[ref]} really played it)")
                    else:
                        first_ref.setdefault(ref, card.id)
            if card.is_bridge:
                near = [c for c in (cards[index - 1] if index else None, cards[index + 1] if index + 1 < len(cards) else None) if c is not None and not c.is_bridge]
                refs = {r for a in card.anchors for r in a.refs}
                if refs and any(refs <= {r for a in n.anchors for r in a.refs} for n in near):
                    self._add(card.id, "narrator_repeats_scene", HARD, "the narrator's line repeats facts the neighbouring scene plays: no narrator re-telling of a played scene")

    # -- craft: a cast that is used, dramatised scenes ----------------------------------------------------
    def _craft(self, cast: CastPlan, cards: list[SceneCard]) -> None:
        craft = self.cfg.dialogue.craft
        speaking = {r for c in cards for r in c.speaking}
        for role in cast.roles:
            if role.kind != "walla" and role.role not in speaking:
                self._add(role.role, "silent_role", HARD, "a cast role that no card lets speak: give it lines in a card or remove the role from the cast plan")
        voices = [r for r in cast.roles if r.kind != "walla"]
        room = len(self.cfg.pool(self.language))
        if len(voices) < min(craft.min_cast_roles, room):
            self._add("plan", "cast_thin", HARD if len(voices) < craft.min_cast_roles_hard else WARN, f"{len(voices)} speaking roles in the cast plan, at least {min(craft.min_cast_roles, room)}: a story has more people than its leads (colleagues, a second witness, a relative): add the supporting roles the acts need, one unique voice each")
        selfish = [r.role for r in voices if r.introduction.method == "M2"]
        if len(selfish) > craft.max_self_introductions:
            self._add("plan", "self_introductions", HARD, f"{len(selfish)} roles introduce themselves ({selfish}), at most {craft.max_self_introductions}: others say the title or name (M1, M4, M5), or the situation shows the role; nobody introduces themselves like a form")
        played = [c for c in cards if not c.is_bridge]
        for act in {c.act for c in cards} - {c.act for c in played}:
            self._add("plan", "act_without_scene", HARD, f"act {act} has only narrator bridges: an act of facts, news or press is dramatised in at least one played scene in which people live through it (a briefing room, a family hearing it, colleagues reacting, a call); the narrator is only the bridge between scenes")
        words = sum(c.words_target for c in played)
        asking = sum(c.words_target for c in played if c.function == "questioning")
        if words and asking / words > craft.max_questioning_word_share:
            self._add("plan", "questioning_share", HARD, f"questioning scenes are {asking / words:.0%} of the played words, at most {craft.max_questioning_word_share:.0%}: events are dramatised in real time (the discovery, the call, the arrest are played by the people who were there), not told to an interviewer")

    # -- casting ------------------------------------------------------------------------------------
    def _casting(self, cast: CastPlan, cards: list[SceneCard]) -> None:
        result = CastingAllocator(self.cfg).allocate(cast, cards, self.cfg.pool(self.language))
        for role, why in result.unresolved.items():
            self._add(role, "casting", HARD, f"no voice for this role: {why}")


class PlanReviewer(Staged):
    """The reviewer pass (questions only, about the cards, never about text) and the anchor verifier, both by the reviewer model."""

    async def review(self, source: CaseSource, cast: CastPlan, cards: list[SceneCard], language: str) -> list[PlanFinding]:
        payload = {"language": language, "cast_plan": asdict(cast), "cards": [c.to_dict() for c in cards], "acts": [{"id": a.id, "title": a.plan.get("title"), "purpose": a.plan.get("purpose")} for a in source.acts]}
        key = f"audiodrama{self.case_id or ''}:planreview:{language}"
        data, _ = await self._run("Drama plan review", lambda: run_agent("audiodrama_plan_reviewer", self.gen, json.dumps(payload, ensure_ascii=False), system=prompt("audiodrama/plan_review"), cache_key=key), "interaction_director")
        return [PlanFinding(str(f.get("card") or "plan"), str(f.get("question") or "review"), HARD if f.get("severity") == "hard" else WARN, str(f.get("message") or ""))
                for f in (data.get("findings") if isinstance(data, dict) else None) or []]

    async def verify_anchors(self, source: CaseSource, cards: list[SceneCard], language: str) -> list[PlanFinding]:
        """Each anchor against the sentences it points at: present (the claim is in them), contradicted or absent; and each new claim of the card: supported, colour or unsupported. Contradicted, absent
        or unsupported is hard, except for a `colour` or `procedure` anchor, where only a contradiction is."""
        rows = []
        for card in cards:
            if card.is_bridge and not card.anchors:
                continue
            rows.append({"card": card.id, "function": card.function, "anchors": [
                {"id": a.id, "claim": a.claim, "class": a.cls, "sentences": {ref: self._sentence(source, ref) for ref in a.refs}} for a in card.anchors],
                "beats": [card.want, card.obstacle, card.turning_point, card.state_change, *card.merged]})
        found: list[PlanFinding] = []
        size = ai_config.audiodrama_settings().cards.verify_batch_cards
        for start in range(0, len(rows), size):
            data, _ = await self._run("Drama anchor verifier", lambda batch=rows[start:start + size]: run_agent(
                "audiodrama_plan_reviewer", self.gen, json.dumps({"language": language, "cards": batch}, ensure_ascii=False), system=prompt("audiodrama/anchor_verifier"),
                cache_key=f"audiodrama{self.case_id or ''}:anchors"), "interaction_director")
            found += self._verdicts(data, cards)
        return found

    @staticmethod
    def _sentence(source: CaseSource, ref: str) -> str:
        try:
            return source.sentence(ref)
        except SourceError:
            return "(no such sentence)"

    @staticmethod
    def _verdicts(data, cards: list[SceneCard]) -> list[PlanFinding]:
        klass = {(c.id, a.id): a.cls for c in cards for a in c.anchors}
        found = []
        for row in (data.get("anchors") if isinstance(data, dict) else None) or []:
            verdict, cls = row.get("verdict"), klass.get((row.get("card"), row.get("anchor")), "sourced")
            if verdict == "contradicted" or (verdict in ("absent", "unsupported") and cls == "sourced"):
                found.append(PlanFinding(str(row.get("card")), "anchor", HARD, f"anchor {row.get('anchor')} is {verdict}: {row.get('why', '')}"))
        for row in (data.get("claims") if isinstance(data, dict) else None) or []:
            if row.get("verdict") == "unsupported":
                found.append(PlanFinding(str(row.get("card")), "new_claim", HARD, f"an invented claim: {row.get('claim', '')} ({row.get('why', '')})"))
        return found
