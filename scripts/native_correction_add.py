"""Write an owner's correction of a spoken text into config/parameters/native_corrections.json, so that every writer and the native editor of the language
know it from the next text on.
    PYTHONPATH=. .venv/bin/python scripts/native_correction_add.py fa --wrong "…" --right "…" --kind calque --why "…"
(--right empty = the sentence is cut). The kinds are native_writer.kinds in config/parameters/native_writer.json."""

from __future__ import annotations

import argparse

from app.documentary.native import add_correction

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("language")
    parser.add_argument("--wrong", required=True)
    parser.add_argument("--right", default="")
    parser.add_argument("--kind", required=True)
    parser.add_argument("--why", required=True)
    args = parser.parse_args()
    row = add_correction(args.language, args.wrong, args.right, args.kind, args.why)
    print(f"saved: [{row.kind}] {row.wrong} -> {row.right or '(cut)'}")
