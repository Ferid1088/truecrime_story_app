"""The audio drama must work for any future case without a change of code, prompts or config: this check greps the drama's code, prompts and config for the specifics of a case that was used while building it
(names, places, case numbers). Test data may use such names; nothing that ships may.
    PYTHONPATH=. .venv/bin/python scripts/check_case_specifics.py        (exit 1 and the hits listed when something case-specific is found)"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCANNED = ("app/audiodrama", "prompts/audiodrama", "config/parameters/audiodrama.json")
CASE_TERMS = r"\b(448|sarah|sara|mayhew|watts|cutts|old bailey|ashley|christie|1561|1562|1563|1565|1566)\b"
HITS = re.compile(CASE_TERMS, re.IGNORECASE)


def scan(root: Path = ROOT, targets: tuple[str, ...] = SCANNED) -> list[str]:
    hits = []
    for target in targets:
        base = root / target
        for path in sorted([base] if base.is_file() else base.rglob("*")):
            if path.is_file() and path.suffix in (".py", ".md", ".json", ".txt"):
                for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                    if HITS.search(line):
                        hits.append(f"{path.relative_to(root)}:{number}: {line.strip()[:120]}")
    return hits


if __name__ == "__main__":
    found = scan()
    print("\n".join(found) if found else "no case-specific term in the drama's code, prompts or config")
    sys.exit(1 if found else 0)
