"""Append an owner complaint to the lessons register (config/parameters/owner_lessons.json) as a rule wired to a real check. The check must exist (a code check `module:Class.method`, a critic question id of
prompts/audiodrama/owner_critic.md, or the voice listener); the script refuses a lesson without one and the test suite proves every lesson resolves.

    PYTHONPATH=. .venv/bin/python scripts/audiodrama_lesson.py --source "Test 7 #2" --rule "plain description" --kind critic --ref emotion_fit --bad "invented bad example" --good "invented good example"
    PYTHONPATH=. .venv/bin/python scripts/audiodrama_lesson.py --list
"""

from __future__ import annotations

import argparse

from app.audiodrama import lessons


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--list", action="store_true")
    for name in ("source", "rule", "kind", "ref", "bad", "good"):
        p.add_argument(f"--{name}")
    a = p.parse_args()
    if a.list:
        for lesson in lessons.load():
            print(f"{lesson.id} [{lesson.kind}:{lesson.ref}] {lesson.rule}")
        return
    if not all([a.source, a.rule, a.kind, a.ref, a.bad, a.good]):
        p.error("--source --rule --kind --ref --bad --good are all needed")
    print(lessons.append(a.rule, a.source, a.kind, a.ref, a.bad, a.good))


if __name__ == "__main__":
    main()
