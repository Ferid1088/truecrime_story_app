"""The text of a checker's finding (prompts/audiodrama/findings.md): what the writer is told when a check fails."""

from __future__ import annotations

from functools import lru_cache

from app.core.prompts import prompt


@lru_cache(maxsize=1)
def _templates() -> dict[str, str]:
    out: dict[str, list[str]] = {}
    current = ""
    for row in prompt("audiodrama/findings").splitlines():
        if row.startswith("## "):
            current = row[3:].strip()
            out[current] = []
        elif current:
            out[current].append(row)
    return {name: "\n".join(rows).strip() for name, rows in out.items()}


def finding(name: str, **values) -> str:
    return _templates()[name].format(**values)
