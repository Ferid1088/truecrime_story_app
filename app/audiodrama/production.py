"""One audio drama from screenplay to mp3 in two steps, with the owner's review between them.
1. `prepare`: voice every line alone and hand over the dry takes (one numbered file per line and a text index) for the owner to listen to. Nothing is mixed.
2. `render`, only with the owner's approval of those takes: direct (who speaks over whom, which sounds), make the sounds, place everything on the timeline
   by the real word times, mix, check, and repair only the faulty interaction. No line is voiced anew after the approval: the mix uses exactly the takes
   that were reviewed (checked against the manifest), a take that no longer matches stops the mix."""

from __future__ import annotations

import asyncio
import hashlib
import json
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from app.audiodrama.agents import InteractionDirector
from app.audiodrama.casting import Casting
from app.audiodrama.library import LocationLibrary
from app.audiodrama.listener import Heard, SoundListener, VerifiedSounds
from app.audiodrama.matching import MatchResult, VoiceMatcher, matching_hash
from app.audiodrama.mixer import Mixer, MixReport
from app.audiodrama.models import (
    Character,
    DramaPlan,
    Finding,
    Interaction,
    Line,
    Script,
    SoundSpec,
    Take,
)
from app.audiodrama.music import MotifLibrary
from app.audiodrama.planner import InteractionPlanner, PlanError
from app.audiodrama.qa import QualityChecker
from app.audiodrama.store import load_plan, plan_to_dict, save_plan
from app.audiodrama.studio import SoundStudio, TakeStudio
from app.audiodrama.timeline import SoundFile, Timeline, TimelineBuilder
from app.audiodrama.transitions import SceneKit
from app.audiodrama.vocab import InteractionType
from app.core.ai_config import ai_config


def fingerprint(path: str | Path) -> str:
    """A take's file (named by a hash of its text, voice and settings) and its sound: what the owner heard."""
    return f"{Path(path).name}:{hashlib.sha256(Path(path).read_bytes()).hexdigest()}"


class ApprovalRequired(RuntimeError):
    """The mix was asked for without the owner's approval of the dry takes, or the takes are no longer the ones he reviewed."""


@dataclass
class DryTakes:
    directory: Path
    files: list[Path]
    index: Path
    paid_characters: int
    findings: list[Finding]


@dataclass
class RenderResult:
    path: Path
    seconds: float
    findings: list[Finding]
    fixed: list[Finding]
    paid_characters: int
    report: MixReport
    timeline: Timeline = field(repr=False, default_factory=Timeline)
    matching: MatchResult | None = field(repr=False, default=None)
    sound_checks: list[Heard] = field(default_factory=list)       # what the listener heard of every library sound it was asked about
    noise: dict[str, float | None] = field(default_factory=dict)   # the hiss-band level of each layer and of the master's pauses (Mixer.noise_report)


class DramaProduction:
    def __init__(self, work: Path | None = None, voices: TakeStudio | None = None, sounds: SoundStudio | None = None,
                 director: InteractionDirector | None = None, narrator_voice_id: str | None = None, listener: SoundListener | None = None):
        self.cfg = ai_config.audiodrama_settings()
        self.work = work or Path(self.cfg.work_dir)
        self.work.mkdir(parents=True, exist_ok=True)
        self._voices, self._sounds, self._director = voices, sounds, director
        self.listener = listener                 # None: the library's sounds are not heard (a test with fake sounds)
        self.sound_checks: list[Heard] = []
        self.narrator_voice_id = narrator_voice_id
        self.planner = InteractionPlanner(self.cfg)

    # -- the cast ------------------------------------------------------------------------------
    def cast(self, script: Script, plan: DramaPlan) -> None:
        """The narrator's voice (the drama's own choice, else the drama's configured narrator, else the app's voice of the language, else the script's), every character's traits
        (the script's, then the director's, over the defaults) and their places in the room."""
        app_voice = ai_config.voice.languages.get(script.language)
        narrator_voice = self.narrator_voice_id or self.cfg.narrator_voice_id or (app_voice.voice_id if app_voice else None)
        speaking = [c for c in script.characters.values() if not c.is_narrator]
        names = {voice_id: name for name, voice_id in self.cfg.voices.items()}
        names.update({v.id: v.name for v in self.cfg.pool(script.language)})
        genders = {v.id: v.gender for v in self.cfg.pool(script.language)}
        for character in script.characters.values():
            if character.is_narrator and narrator_voice:
                character.voice_id = narrator_voice
            character.voice_name = names.get(character.voice_id, character.voice_name)
            character.gender = genders.get(character.voice_id, "male")
            character.profile = self.cfg.profile_of({**plan.profiles.get(character.key, {}), **character.profile})
        for character in script.characters.values():
            if character.is_narrator:
                character.perspective = self.cfg.space.narrator_perspective
        for index, character in enumerate(speaking):
            place = plan.positions.get(character.key)
            slot = self.cfg.positions[index % len(self.cfg.positions)]
            character.pan = float(place["pan"]) if place and "pan" in place else slot.pan
            character.perspective = str(place["perspective"]) if place and "perspective" in place else slot.perspective

    # -- the plan ---------------------------------------------------------------------------------
    async def plan(self, script: Script, plan_file: Path | None = None) -> DramaPlan:
        if plan_file is not None and plan_file.exists():
            plan = load_plan(plan_file)
        else:
            director = self._director or InteractionDirector()
            plan = await director.direct(script)
            if plan_file is not None:
                save_plan(plan, plan_file)
        problems = self.planner.validate(script, plan)
        if problems:
            raise PlanError("; ".join(problems))
        return plan

    # -- voices and sounds -----------------------------------------------------------------------
    async def voice_all(self, script: Script, attempts: dict[str, int]) -> dict[str, Take]:
        studio = self._voices or TakeStudio(self.work)
        self._voices = studio
        lines = script.lines()
        takes = await asyncio.gather(*[studio.take(script.characters[line.speaker], line, script.language, attempts.get(line.id, 0))
                                       for line in lines])
        return {line.id: take for line, take in zip(lines, takes, strict=True)}

    def room_tones(self, script: Script) -> dict[str, SoundSpec]:
        """The room tone of every space the drama's scenes are in (one bed per space, looped under its scenes): `room:<space>` -> what the sound model makes."""
        spaces = {scene.space or self.cfg.space.default_space for scene in script.scenes}
        return {f"room:{name}": SoundSpec(cue_id=f"room:{name}", prompt=self.cfg.space.spaces[name].bed_prompt, seconds=self.cfg.sound.room_tone_seconds, role="bed",
                                          duck_db=self.cfg.sound.duck.db)
                for name in sorted(spaces) if self.cfg.space.spaces[name].bed_prompt}

    async def sound_all(self, plan: DramaPlan, mixer: Mixer, script: Script | None = None) -> dict[str, SoundFile]:
        studio = self._sounds or SoundStudio(self.work)
        specs = {**plan.sounds, **(self.room_tones(script) if script is not None else {})}
        paths = await asyncio.gather(*[studio.sound(spec) for spec in specs.values()])
        return {cue_id: SoundFile(str(path), mixer.duration(str(path))) for cue_id, path in zip(specs, paths, strict=True)}

    # -- step 1: the dry takes for the owner's review ----------------------------------------------
    async def prepare(self, script: Script, review_dir: Path) -> DryTakes:
        """Voice every line (a take that lost words or has a wrong pace is voiced again, at most `max_fix_rounds` times) and write the files
        the owner listens to: `NNN_<line>_<voice>.mp3` per line, `index.txt` with the speaker and the words, and the manifest the mix checks."""
        self.cast(script, DramaPlan())
        checker = QualityChecker(Mixer(self.cfg.mix, self.cfg.seed, self.cfg.loudness), self.cfg)
        attempts: dict[str, int] = {}
        for round_ in range(self.cfg.checks.max_fix_rounds + 1):
            takes = await self.voice_all(script, attempts)
            findings = [f for f in checker.takes(script, takes) if f.action == "retake"]
            if not findings or round_ == self.cfg.checks.max_fix_rounds:
                break
            for finding in findings:
                self._repair(DramaPlan(), attempts, finding)
        review_dir.mkdir(parents=True, exist_ok=True)
        for old in review_dir.glob("[0-9][0-9][0-9]_*"):
            old.unlink()
        files, rows, manifest = [], [], {}
        for number, line in enumerate(script.lines(), 1):
            character = script.characters[line.speaker]
            target = review_dir / f"{number:03d}_{line.id}_{character.voice_name or 'voice'}.mp3"
            shutil.copyfile(takes[line.id].path, target)
            files.append(target)
            manifest[line.id] = self._fingerprint(takes[line.id])
            rows.append(f"{number:03d} | {line.id} | {character.key} ({character.voice_name}) | {takes[line.id].speech_end - takes[line.id].speech_start:.1f} s | {line.text}")
        index = review_dir / "index.txt"
        index.write_text("\n".join(rows) + "\n", encoding="utf-8")
        (review_dir / "manifest.json").write_text(json.dumps({"takes": manifest, "attempts": attempts, "matching": matching_hash(self.cfg)}, indent=1), encoding="utf-8")
        return DryTakes(directory=review_dir, files=files, index=index, paid_characters=self._voices.paid_characters if self._voices else 0,
                        findings=[f for f in checker.takes(script, takes)])

    @staticmethod
    def _fingerprint(take: Take) -> str:
        """The take's file (named by a hash of its text, voice and settings) and its sound: what the owner heard."""
        return fingerprint(take.path)

    # -- step 2: the mix, only after the approval ------------------------------------------------------
    def _reviewed(self, review_dir: Path) -> dict:
        manifest = review_dir / "manifest.json"
        if not manifest.exists():
            raise ApprovalRequired(f"there are no reviewed takes in {review_dir}: run the dry takes first and let the owner listen to them")
        return json.loads(manifest.read_text(encoding="utf-8"))

    async def voice_walla(self, script: Script, kits: dict[str, SceneKit], casting: Casting) -> dict[str, Take]:
        """The background voices of every scene's card as ordinary short takes by voices that have no speaking part in that scene (keyed `<scene>:w<n>`)."""
        studio = self._voices or TakeStudio(self.work)
        self._voices = studio
        jobs, keys = [], []
        for scene_id, kit in kits.items():
            for number, line in enumerate(kit.walla[:len(self.cfg.entry.walla_at_s)], 1):
                voice = casting.voices[line.role]
                character = Character(key=line.role, voice_id=voice.id, voice_name=voice.name, gender=voice.gender, perspective=line.perspective)
                jobs.append(studio.take(character, Line(id=f"{scene_id}:w{number}", speaker=line.role, text=line.text), script.language))
                keys.append(f"{scene_id}:w{number}")
        return dict(zip(keys, await asyncio.gather(*jobs), strict=True))

    async def kit_sounds(self, kits: dict[str, SceneKit], mixer: Mixer) -> dict[str, SoundFile]:
        """The library files the scene kits ask for: each used location's bed, the murmur where a scene has people about, only the spots a line gave a reason for, and every motif the config's entry and the cards
        use. Each bed, spot and murmur is heard by the listener (when there is one) and left out if every attempt was rejected."""
        studio = VerifiedSounds(self._sounds or SoundStudio(self.work), self.listener)
        wanted: dict[str, set[str]] = {}
        crowds: set[str] = set()
        for kit in kits.values():
            if not kit.bridge:
                wanted.setdefault(kit.location, set()).update(cue.spot for cue in kit.spots)
                if kit.people_present:
                    crowds.add(kit.location)
        staging = self.cfg.staging.music
        motifs = ({kit.motif for kit in kits.values() if kit.motif} | ({staging.underscore_default, staging.underscore_past_default, staging.sting_motif} if staging.underscore else set()) | {self.cfg.entry.theme_open, self.cfg.entry.theme_close, self.cfg.entry.grief_motif, self.cfg.entry.past_motif_default, "sting"}
                  | {r.signature for r in self.cfg.transitions.values() if r.signature})
        custom = {cue.spot: cue.prompt for kit in kits.values() if not kit.bridge for cue in kit.spots if cue.prompt}
        library = LocationLibrary(studio, self.cfg)
        paths = {**await library.files({k: {s for s in v if s not in custom} for k, v in wanted.items()}, crowds), **await library.custom_files(custom), **await MotifLibrary(studio, self.cfg).files(motifs)}
        self.sound_checks = studio.checks
        return {cue: SoundFile(str(path), mixer.duration(str(path))) for cue, path in paths.items()}

    async def render(self, script: Script, out: Path, review_dir: Path | None, approved: bool, plan_file: Path | None = None,
                     reviewed: dict | None = None, kits: dict[str, SceneKit] | None = None, casting: Casting | None = None) -> RenderResult:
        """`reviewed` is what the owner approved ({"attempts": line -> attempt, "takes": line -> fingerprint}): the app's review gives it; without it the manifest of `review_dir` does."""
        if not approved:
            raise ApprovalRequired("the dry takes are not approved by the owner: nothing is mixed")
        reviewed = reviewed if reviewed is not None else self._reviewed(review_dir)
        plan = await self.plan(script, plan_file)
        self.cast(script, plan)
        mixer = Mixer(self.cfg.mix, self.cfg.seed, self.cfg.loudness)
        takes = await self.voice_all(script, reviewed["attempts"])
        changed = [lid for lid, take in takes.items() if self._fingerprint(take) != reviewed["takes"].get(lid)]
        if changed:
            raise ApprovalRequired(f"the takes of {changed} are not the ones the owner reviewed (the text or the voice changed): review them again")
        walla = await self.voice_walla(script, kits, casting) if kits else {}
        matched = self.match(script, {**takes, **walla}, reviewed)
        takes = matched.takes
        walla = {k: takes[k] for k in walla}
        sounds = await self.kit_sounds(kits, mixer) if kits else await self.sound_all(plan, mixer, script)
        builder, checker = TimelineBuilder(self.cfg), QualityChecker(mixer, self.cfg)
        fixed: list[Finding] = []
        for round_ in range(self.cfg.checks.max_fix_rounds + 1):
            timeline = builder.build(script, plan, takes, sounds, kits, walla)
            master, report = mixer.render(timeline)
            findings = checker.check(script, plan, takes, timeline, report, matched.report, kits)
            todo = [f for f in findings if f.action == "adjust" and f.line_id and all((f.kind, f.line_id) != (g.kind, g.line_id) for g in fixed)]
            if not todo or round_ == self.cfg.checks.max_fix_rounds:
                break
            for finding in todo:
                self._repair(plan, {}, finding)
                fixed.append(finding)
        noise = mixer.noise_report(timeline, master)
        limit = self.cfg.checks.max_pause_hf_dbfs
        if noise.get("master_pauses") is not None and noise["master_pauses"] > limit:
            findings.append(Finding("hiss", None, f"the master holds {noise['master_pauses']:.1f} dBFS in {self.cfg.checks.hiss_low_hz:g}-{self.cfg.checks.hiss_high_hz:g} Hz in its pauses, at most {limit:g}: audible as tape hiss (layers: {noise})", "none"))
        mixer.export(master, out)
        if self.cfg.mix.export_stems:
            for character in script.characters:
                stem, _ = mixer.render(timeline, only_track=character)
                mixer.export(stem, out.with_name(f"{out.stem} - {character}.mp3"))
        remaining = [f for f in findings if f not in fixed]
        out.with_suffix(".json").write_text(json.dumps({
            "seconds": timeline.total, "plan": plan_to_dict(plan), "fixed": [vars(f) for f in fixed], "findings": [vars(f) for f in remaining],
            "placements": [{**vars(p), "type": p.type.value} for p in timeline.placements]}, ensure_ascii=False, indent=1), encoding="utf-8")
        return RenderResult(path=out, seconds=timeline.total, findings=remaining, fixed=fixed,
                            paid_characters=(self._voices.paid_characters if self._voices else 0), report=report, timeline=timeline, matching=matched, sound_checks=self.sound_checks, noise=noise)

    def match(self, script: Script, takes: dict[str, Take], reviewed: dict, with_before: bool = False) -> MatchResult:
        """The takes through the voice matching chain. What the owner approved was approved with a matching (its hash is part of the approval, like the take files): a different matching asks for the review again."""
        matcher = VoiceMatcher(self.work, self.cfg)
        if reviewed.get("matching") != matcher.hash:
            raise ApprovalRequired("the voice matching is not the one the voices were reviewed with (or the approval is older than the matching): review the voices again")
        narrators = {line.id for line in script.lines() if script.characters[line.speaker].is_narrator}
        return matcher.match(takes, narrators, measure=True, with_before=with_before)

    @staticmethod
    def _repair(plan: DramaPlan, attempts: dict[str, int], finding: Finding) -> None:
        """Only the line or the interaction the finding names is touched."""
        line_id = finding.line_id
        if line_id is None:
            return
        if finding.action == "retake":
            attempts[line_id] = attempts.get(line_id, 0) + 1
            return
        interaction = plan.interactions.get(line_id) or Interaction(line_id, InteractionType.NORMAL_TURN, "the next turn")
        if "amount_s" in finding.detail:
            interaction.amount_s = finding.detail["amount_s"]
        if "duck_db" in finding.detail:
            interaction.duck_db = finding.detail["duck_db"]
        plan.interactions[line_id] = interaction
