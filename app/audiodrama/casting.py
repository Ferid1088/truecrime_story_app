"""The casting allocator: which voice of the language's pool plays which role. Deterministic code, never a guess: a role that no voice can play without breaking a rule stays UNRESOLVED and is printed.

The rules (cross-review D29): (a) the voice's gender fits the role and its age band is at most `casting.max_age_distance` bands from the role's; (b) EVERY speaking role has its own voice: no voice plays two speaking roles in one drama (owner rule), so the number of roles of a gender is limited by the voices of that gender in the pool; a role without a
free voice is unresolved and reported (the Director merges or drops minor roles, or the narrator carries them; the owner adds voices); (c) the narrator's voice is never cast; (d) a BACKGROUND voice (kind walla:
the murmur of colleagues, a crowd, a call across a room) is not a role of the story: it takes a voice of its gender that does not speak in any scene where the background voice is heard (interpretation of the
owner's rule, reported)."""

from __future__ import annotations

from dataclasses import dataclass, field

from app.audiodrama.cards import CastPlan, CastRole, SceneCard
from app.audiodrama.settings import AudioDramaConfig, CastVoice


@dataclass
class Casting:
    voices: dict[str, CastVoice] = field(default_factory=dict)
    unresolved: dict[str, str] = field(default_factory=dict)         # role -> why no voice fits

    def voice_id(self, role: str) -> str:
        return self.voices[role].id


class CastingAllocator:
    def __init__(self, cfg: AudioDramaConfig, tones: dict[str, list[str]] | None = None, native_first: bool = False):
        self.cfg = cfg
        self.native_first = native_first          # a premade multilingual voice is a fallback: it is cast only when no native voice of the language fits
        self.tones = tones or {}          # filler class -> the tones of voice (CastVoice.tone) fit for it, best first; a class not named takes any voice (the film's grieving relatives get a subdued voice)

    def allocate(self, plan: CastPlan, cards: list[SceneCard], pool: list[CastVoice]) -> Casting:
        pool = [v for v in pool if v.id != self.cfg.narrator_voice_id]
        scenes = self._scenes(plan, cards)
        result = Casting()
        rank = {"major": 0, "minor": 1, "walla": 2}
        for role in sorted(plan.roles, key=lambda r: (rank[r.kind], -len(scenes[r.role]), r.role)):
            options = self._options(role, pool, result, plan, scenes)
            if not options:
                result.unresolved[role.role] = self._why(role, pool)
                continue
            _, voice = min(options, key=lambda o: o[0])
            result.voices[role.role] = voice
        return result

    @staticmethod
    def _scenes(plan: CastPlan, cards: list[SceneCard]) -> dict[str, set[int]]:
        """The positions of the cards in which each role is heard (speaking or as a background voice)."""
        scenes: dict[str, set[int]] = {r.role: set() for r in plan.roles}
        for index, card in enumerate(cards):
            for role in {*card.speaking, *(w.role for w in card.entry_walla)}:
                scenes.setdefault(role, set()).add(index)
        return scenes

    def _band_distance(self, role: CastRole, voice: CastVoice) -> int | None:
        bands = self.cfg.casting.age_bands
        if voice.age not in bands:
            return None
        return abs(bands.index(role.age_band) - bands.index(voice.age))

    def _options(self, role: CastRole, pool: list[CastVoice], result: Casting, plan: CastPlan, scenes: dict[str, set[int]]) -> list[tuple[tuple, CastVoice]]:
        speaking_taken = {v.id for r, v in result.voices.items() if plan.role(r).kind != "walla"}
        out = []
        for position, voice in enumerate(pool):
            distance = self._band_distance(role, voice)
            if voice.gender != role.gender or distance is None or distance > self.cfg.casting.max_age_distance:
                continue
            fit = self.tones.get(role.filler_class)
            if fit is not None and voice.tone not in fit:
                continue
            if role.kind == "walla":
                heard_with = [r for r, v in result.voices.items() if v.id == voice.id and scenes[r] & scenes[role.role]]
                shared = sum(1 for r, v in result.voices.items() if v.id == voice.id and plan.role(r).kind == "walla")
                if not heard_with:
                    out.append(((shared, distance, position), voice))
            elif voice.id not in speaking_taken:
                out.append((((voice.label_source.startswith("ElevenLabs premade") if self.native_first else False), distance, fit.index(voice.tone) if fit else 0, position), voice))
        return out

    def _why(self, role: CastRole, pool: list[CastVoice]) -> str:
        fitting = [v.name for v in pool if v.gender == role.gender and (self._band_distance(role, v) or 0) <= self.cfg.casting.max_age_distance]
        if not fitting:
            return f"no {role.gender} voice of age {role.age_band} (+-{self.cfg.casting.max_age_distance}) in the pool"
        return f"every fitting voice ({', '.join(fitting)}) already plays another role or speaks in the same scenes: the pool has too few {role.gender} voices for the cast (the owner adds voices)"
