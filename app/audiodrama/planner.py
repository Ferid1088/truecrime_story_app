"""When does the second voice come in? The director says what kind of interaction it is and why; the numbers come from here:
the range of that kind (config), moved by the traits of the two characters and the intensity of the line, with a small seeded offset from the line itself."""

from __future__ import annotations

import hashlib
import math

from app.audiodrama.models import Character, DramaPlan, Interaction, Line, Script, Take
from app.audiodrama.settings import AudioDramaConfig, Timing
from app.audiodrama.vocab import INTERRUPTIONS, InteractionType
from app.core.ai_config import ai_config


class PlanError(ValueError):
    pass


class InteractionPlanner:
    def __init__(self, cfg: AudioDramaConfig | None = None):
        self.cfg = cfg or ai_config.audiodrama_settings()

    # -- checks of a plan before any voice is paid for ------------------------------
    def validate(self, script: Script, plan: DramaPlan) -> list[str]:
        """What is wrong with the plan: an unknown line, no reason, an interruption of a line that is not told unfinished, too many
        special interactions (nothing is added at random)."""
        problems: list[str] = []
        lines = script.lines()
        order = {line.id: i for i, line in enumerate(lines)}
        for line_id, interaction in plan.interactions.items():
            if line_id not in order:
                problems.append(f"{line_id}: there is no such line")
                continue
            if order[line_id] == 0:
                problems.append(f"{line_id}: the first line follows nobody")
                continue
            if not interaction.reason.strip():
                problems.append(f"{line_id}: {interaction.type.value} has no reason")
            holder = lines[order[line_id] - 1]
            if not self._follows_directly(script, holder.id, line_id):
                problems.append(f"{line_id}: a cue stands between it and {holder.id}, so it cannot come in on that line")
            timing = self.cfg.timings[interaction.type.value]
            if timing.holder_unfinished and not holder.unfinished and interaction.trigger_word is None and not interaction.trigger_text:
                problems.append(f"{line_id}: {interaction.type.value} needs the line before it ({holder.id}) to be unfinished (ends with a dash) or a trigger word")
            if interaction.type is InteractionType.BACKCHANNEL and not (interaction.trigger_word is not None or interaction.trigger_text):
                problems.append(f"{line_id}: a backchannel needs the word it reacts to")
            if holder.speaker == lines[order[line_id]].speaker and interaction.type is not InteractionType.SELF_REPAIR and not lines[order[line_id]].continues:
                problems.append(f"{line_id}: the same speaker as the line before it, so this is no change of turn")
        for index, line in enumerate(lines[:-1]):
            follower = lines[index + 1]
            interaction = plan.interactions.get(follower.id)
            if (line.unfinished and follower.speaker != line.speaker and self._follows_directly(script, line.id, follower.id)
                    and (interaction is None or interaction.type is InteractionType.NORMAL_TURN)):
                problems.append(f"{follower.id}: the line before it ({line.id}) is cut off with a dash, so the next voice must cut in (an interruption, a competitive overlap or a sentence completion), not wait")
        special = sum(1 for i in plan.interactions.values() if i.type is not InteractionType.NORMAL_TURN)
        turns = max(1, len(lines) - 1)
        if special / turns > self.cfg.checks.max_interaction_share:
            problems.append(f"{special} of {turns} turns are special: too many (at most {self.cfg.checks.max_interaction_share:.0%})")
        return problems + self._too_few_interruptions(script, plan)

    def _too_few_interruptions(self, script: Script, plan: DramaPlan) -> list[str]:
        """People talking cut each other off: the plan has at least `checks.min_interruptions_per_100_lines` per 100 lines of interruptions, as many as the script has cut-off lines (a line that ends with a dash, the next
        voice another person's) to carry them."""
        lines = script.lines()
        cut = [b.id for a, b in zip(lines, lines[1:], strict=False) if a.unfinished and a.speaker != b.speaker and self._follows_directly(script, a.id, b.id)]
        need = min(len(cut), math.ceil(self.cfg.checks.min_interruptions_per_100_lines * len(lines) / 100))
        planned = sum(1 for i in plan.interactions.values() if i.type in INTERRUPTIONS)
        if planned >= need:
            return []
        return [f"{planned} planned interruptions in {len(lines)} lines, at least {need}: the lines {cut[:6]} follow a cut-off line, make hard or soft interruptions, competitive overlaps or failed interruptions of them where the story presses"]

    @staticmethod
    def _follows_directly(script: Script, first: str, second: str) -> bool:
        items = [i for scene in script.scenes for i in scene.items]
        ids = [getattr(i, "id", None) for i in items]
        return ids.index(second) - ids.index(first) == 1

    # -- the numbers --------------------------------------------------------------------
    @staticmethod
    def _trait(character: Character, name: str) -> float:
        inverse = name.startswith("!")
        value = character.profile[name.lstrip("!")]
        return 1.0 - value if inverse else value

    def _jitter(self, line_id: str) -> float:
        """-0.5..0.5 from a hash of the line and the seed: the same script always sounds the same."""
        raw = int(hashlib.sha256(f"{self.cfg.seed}:{line_id}".encode()).hexdigest()[:8], 16) / 0xFFFFFFFF
        return raw - 0.5

    def amount(self, interaction: Interaction, entering: Character, holder: Character, line: Line) -> float:
        """Seconds of gap or overlap for this interaction."""
        timing = self.cfg.timings[interaction.type.value]
        if interaction.amount_s is not None:
            return min(timing.max_s, max(timing.min_s, interaction.amount_s)) if timing.max_s > timing.min_s else interaction.amount_s
        mine = [self._trait(entering, t) for t in timing.entering]
        point = sum(mine) / len(mine)
        if timing.holding:
            theirs = sum(self._trait(holder, t) for t in timing.holding) / len(timing.holding)
            point = point * (1 - self.cfg.holder_weight) + theirs * self.cfg.holder_weight
        intensity = self.cfg.default_intensity if line.intensity is None else line.intensity
        point += self.cfg.intensity_weight * (intensity - 0.5)
        point += self.cfg.jitter_share * self._jitter(line.id)
        point = min(1.0, max(0.0, point))
        return timing.min_s + point * (timing.max_s - timing.min_s)

    def entry(self, interaction: Interaction, timing: Timing, holder_origin: float, holder: Take, amount: float) -> float:
        """The time (on the drama's clock) at which the first word of the entering line is spoken. `holder_origin` is the clock time of
        second 0 of the holder's take."""
        word = holder.word_index(interaction.trigger_word, interaction.trigger_text)
        anchor = holder.words[word].end if word is not None else holder.speech_end
        if timing.mode == "gap":
            return holder_origin + anchor + amount
        return holder_origin + anchor - amount

    @staticmethod
    def duck_of(interaction: Interaction, timing: Timing) -> float:
        return timing.duck_holder_db if interaction.duck_db is None else interaction.duck_db

    def cuts_holder(self, interaction: Interaction, timing: Timing, holder_line: Line, holder: Take) -> float | None:
        """The fallback: where a line that was not told unfinished is cut off by hand (seconds into the take), or None when no cut is needed."""
        word = holder.word_index(interaction.trigger_word, interaction.trigger_text)
        if word is None or not timing.holder_unfinished or holder_line.unfinished:
            return None
        return holder.words[word].end
