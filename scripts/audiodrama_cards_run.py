"""The audio drama made from the Director's plan, stage by stage, for any case and language (the app's own code, no hand-written text): the first minutes of the plan's cards (`--minutes`) or all of them.

    PYTHONPATH=. .venv/bin/python scripts/audiodrama_cards_run.py --case 448 --plan 19 --language fa --work data/audiodrama/test2 --minutes 5 --stage dialogue
    ... --stage perform      (state-chain performance pass, interaction plan, a scratch drama version)
    ... --stage voice        (the dry takes; paid)
    ... --stage mix --out "OUT.mp3"      (spot placement, matching, staging, mix, checks; the voices' review gate is the owner's, this marks a test)
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

from app.audiodrama.agents import DramaWriter, InteractionDirector
from app.audiodrama.cards import first_cards
from app.audiodrama.casting import CastingAllocator
from app.audiodrama.critic import OwnerProxyCritic
from app.audiodrama.dialogue import (
    DialogueReviewer,
    DialogueWriter,
    ScreenplayBuilder,
    revert_breaking_corrections,
)
from app.audiodrama.dialogue_qa import DialogueChecker
from app.audiodrama.director import load_plan
from app.audiodrama.edit import replace_line
from app.audiodrama.listener import SoundListener
from app.audiodrama.parser import ScriptParser
from app.audiodrama.production import DramaProduction
from app.audiodrama.report import DramaReport, save
from app.audiodrama.source import case_source
from app.audiodrama.spots import SpotPlanner
from app.audiodrama.state_performer import StatefulPerformer
from app.audiodrama.store import save_plan
from app.audiodrama.transitions import assign_peak, kits_from_cards
from app.audiodrama.versions import save_drama
from app.audiodrama.vocab import TRAITS
from app.core.ai_config import ai_config
from app.db.base import SessionLocal
from app.db.models import Case


def setup(args):
    cfg = ai_config.audiodrama_settings()
    work = Path(args.work)
    cast, cards, _, _ = load_plan(work, cfg)
    cards = cards[:args.cards] if args.cards else first_cards(cards, args.minutes, cfg.drama.words_per_second)
    casting = CastingAllocator(cfg).allocate(cast, cards, cfg.pool(args.language))
    if casting.unresolved:
        raise SystemExit(f"unresolved roles (the owner adds voices or the plan is reduced): {casting.unresolved}")
    return cfg, work, cast, cards, casting


async def dialogue(args) -> None:
    cfg, work, cast, cards, casting = setup(args)
    with SessionLocal() as db:
        source = case_source(db, args.case, args.plan)
        title = db.get(Case, args.case).canonical_title
        writer = DialogueWriter(db, args.case)
        writer.mode = args.mode
        bodies = await writer.write_all(cards, cast, casting, source, args.language)
        bodies, left = await writer.repair_reviewed(cards, bodies, cast, casting, source, args.language)
    print(f"reviewer after the repair rounds: {len(left)} findings, {sum(1 for f in left if f.get('severity') == 'hard')} hard")
    (work / "critic_cues.json").write_text(json.dumps(writer.critic.sound_cues, ensure_ascii=False, indent=1), encoding="utf-8")
    builder = ScreenplayBuilder(cfg, args.language, cast, casting, args.mode)
    text = builder.build(title, cards, bodies)
    script = ScriptParser(cfg).parse(text, args.language)
    with SessionLocal() as db:
        writer = DramaWriter(db, args.case)
        original = {i.id: i.text for i in script.lines()}
        text, review = await writer.native_review(script, args.language, text)
        text, review["reverted"] = revert_breaking_corrections(text, script, original, review["changed"], cards, cast, DialogueChecker(cfg, args.language, args.mode))
        disclaimer = cfg.perspective.disclosure.get(args.language, cfg.disclaimer[args.language].text) if args.mode else cfg.disclaimer[args.language].text
        if script.lines()[0].text != disclaimer:
            text = replace_line(text, script, script.lines()[0].id, disclaimer)
            script.lines()[0].text = disclaimer
        text = writer.character_forms(script, args.language, text)
        text, _ = writer.fix_pronunciation(script, args.language, text)
    print(f"native review: {len(review['changed'])} lines changed, {len(review['kept_original'])} corrections refused by the guards, {len(review['flagged'])} flagged, {len(review['reverted'])} corrections taken back because they broke a dialogue check")
    (work / "screenplay.txt").write_text(text, encoding="utf-8")
    (work / "native_review.json").write_text(json.dumps(review, ensure_ascii=False, indent=1), encoding="utf-8")
    await check(args)


async def check(args) -> None:
    """The dialogue checks of every scene, the checks across the drama and the reviewer's questions, on the screenplay text kept in the work folder."""
    cfg, work, cast, cards, casting = setup(args)
    with SessionLocal() as db:
        source = case_source(db, args.case, args.plan)
    script = ScriptParser(cfg).parse((work / "screenplay.txt").read_text(encoding="utf-8"), args.language)
    checker = DialogueChecker(cfg, args.language, args.mode)
    rows = []
    for scene, card in zip(script.scenes, cards, strict=True):
        spoken = [i for i in scene.items if hasattr(i, "speaker") and not script.characters[i.speaker].is_narrator]
        narrator = [i for i in scene.items if hasattr(i, "speaker") and script.characters[i.speaker].is_narrator]
        rows.append((card, spoken, narrator))
        found = checker.scene(scene, script, card, cast) if not card.is_bridge else None
        print(f"{card.id}: {sum(len(i.text.split()) for i in spoken)} words, hard {found.hard if found else '-'}, warn {found.warn if found else '-'}")
    print("across the drama:", checker.drama(rows, source, cast) or "no finding")
    reviewed: list[dict] = []
    if not args.mode:
        with SessionLocal() as db:
            reviewer = DialogueReviewer(db, args.case)
            reviewed = await reviewer.review(script, cards, args.language, source)
        (work / "scene_gain.json").write_text(json.dumps(reviewer.scene_answers, ensure_ascii=False, indent=1), encoding="utf-8")
    (work / "dialogue_review.json").write_text(json.dumps(reviewed, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"reviewer questions: {len(reviewed)} findings, {sum(1 for f in reviewed if f.get('severity') == 'hard')} hard")
    with SessionLocal() as db:
        critic = OwnerProxyCritic(db, args.case)
        critic.mode = args.mode
        judged = await critic.review(script, cards, cast, args.language)
    (work / "critic_review.json").write_text(json.dumps({"scenes": critic.scene_notes, "findings": judged, "sound_cues": critic.sound_cues}, ensure_ascii=False, indent=1), encoding="utf-8")
    (work / "critic_cues.json").write_text(json.dumps(critic.sound_cues, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"owner critic: {len(judged)} findings, {sum(1 for f in judged if f.get('severity') == 'hard')} hard, {len(critic.sound_cues)} sound cues")


async def perform(args) -> None:
    cfg, work, cast, cards, casting = setup(args)
    text = (work / "screenplay.txt").read_text(encoding="utf-8")
    parser = ScriptParser(cfg)
    script = parser.parse(text, args.language)
    profiles = {r.role: {k: v for k, v in r.traits.items() if k in TRAITS} for r in cast.roles}
    with SessionLocal() as db:
        performer = StatefulPerformer(cards, cast, db, args.case)
        performer.mode = args.mode
        performed, record = await performer.perform(script, text, profiles)
        (work / "performed.txt").write_text(performed, encoding="utf-8")
        (work / "state_records.json").write_text(json.dumps(performer.record_dump(), ensure_ascii=False, indent=1), encoding="utf-8")
        script = parser.parse(performed, args.language)
        plan = await InteractionDirector(db, args.case).direct(script, sounds=False)
        plan.profiles = {**{k: v for k, v in profiles.items()}, **plan.profiles}
        save_plan(plan, work / "plan.json")
        source = case_source(db, args.case, args.plan)
        row = save_drama(db, db.get(Case, args.case), source, performed, script, args.language, {"scratch": True, "test": args.test_name, "cards": [c.id for c in cards]})
        (work / "version.txt").write_text(str(row.id), encoding="utf-8")
    (work / "open_performance_findings.json").write_text(json.dumps(performer.open_problems, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"open variety findings after the retries: {len(performer.open_problems)}")
    print(f"performed; scratch drama version {row.id}; {len(performer.records)} state records")


async def voice(args) -> None:
    cfg, work, *_ = setup(args)
    verdict = json.loads((work / "critic_review.json").read_text(encoding="utf-8")) if (work / "critic_review.json").exists() else None
    hard = [f for f in (verdict or {}).get("findings", []) if f.get("severity") == "hard"]
    if verdict is None or (hard and not args.allow_critic_open):
        raise SystemExit(f"no voice is paid for: the owner critic has not passed the text ({'not run' if verdict is None else f'{len(hard)} hard findings open'}); repair or use --allow-critic-open and report it")
    script = ScriptParser(cfg).parse((work / "performed.txt").read_text(encoding="utf-8"), args.language)
    dry = await DramaProduction(Path(cfg.work_dir)).prepare(script, work / "review")
    print(f"{len(dry.files)} dry takes in {dry.directory}; {dry.paid_characters} characters voiced")
    for finding in dry.findings:
        print(f"  {finding.kind} {finding.line_id}: {finding.message}")


async def mix(args) -> None:
    cfg, work, cast, cards, casting = setup(args)
    script = ScriptParser(cfg).parse((work / "performed.txt").read_text(encoding="utf-8"), args.language)
    out = Path(args.out)
    records = json.loads((work / "state_records.json").read_text(encoding="utf-8")) if (work / "state_records.json").exists() else []
    kits = kits_from_cards(cards)
    with SessionLocal() as db:
        planner = SpotPlanner(db, args.case)
        planner.cues = json.loads((work / "critic_cues.json").read_text(encoding="utf-8")) if (work / "critic_cues.json").exists() else []
        rejected = await planner.plan(kits, script, work / "spots.json")
        peak = assign_peak(kits, script, records, cfg)
        print(f"spots placed: {sum(len(k.spots) for k in kits.values())}, proposals rejected by the rules: {len(rejected)}; emotional peak at line {peak or 'none'}")
        production = DramaProduction(Path(cfg.work_dir), listener=SoundListener(db, args.case))
        result = await production.render(script, out, work / "review", approved=True, plan_file=work / "plan.json", kits=kits, casting=casting)
    print(f"{result.path}: {result.seconds:.1f} s, fixed {len(result.fixed)}, open findings {len(result.findings)}")
    for finding in result.findings:
        print(f"  {finding.kind} {finding.line_id}: {finding.message}")
    if args.probe_noise:
        from app.audiodrama.noise_probe import probe
        starts = [m.first_voice + 4 for m in result.timeline.marks.values() if m.end - m.first_voice > 20][:2]
        found = await probe(result.timeline, [(t, 0) for t in starts])
        (work / "noise_probe.json").write_text(json.dumps(found, ensure_ascii=False, indent=1), encoding="utf-8")
        for row in found:
            print(f"noise probe {row['slice_start_s']:.0f}s {row['variant']:20s} hiss {row.get('hiss')} tape-like {row.get('tape_like')} quality {row.get('quality')}: {row.get('heard')}")
    report = DramaReport(cfg, args.language, args.mode).build(result, script, cards, cast, records)
    save(report, work / args.report)
    print(DramaReport.markdown(report))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--case", type=int, required=True)
    p.add_argument("--plan", type=int)
    p.add_argument("--language", default="fa")
    p.add_argument("--work", required=True)
    p.add_argument("--minutes", type=float)
    p.add_argument("--cards", type=int)
    p.add_argument("--mode", default="", choices=["", "multiperspective"])
    p.add_argument("--stage", choices=["dialogue", "check", "perform", "voice", "mix"], required=True)
    p.add_argument("--out")
    p.add_argument("--report", default="measure.json")
    p.add_argument("--probe-noise", action="store_true", help="after the mix, hear layer variants of two slices with the audio listener model and say where a hiss comes from")
    p.add_argument("--allow-critic-open", action="store_true", help="voice although the owner critic still has hard findings (report them)")
    p.add_argument("--test-name", default="audio drama test")
    arguments = p.parse_args()
    sys.exit(asyncio.run({"dialogue": dialogue, "check": check, "perform": perform, "voice": voice, "mix": mix}[arguments.stage](arguments)) or 0)
