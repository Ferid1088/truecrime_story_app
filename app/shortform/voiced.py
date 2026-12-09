"""What a Short that is cut from a film is made of when its sound exists: the cut audio with its length, the subtitle cues and the labels on the Short's own clock. The folder of a case's Short sounds and
the length check (a Short is 20 to 58 seconds, config short_form.production) are here too."""

from __future__ import annotations

import asyncio
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.core.ai_config import ai_config
from app.documentary import storage


class ShortLengthError(RuntimeError):
    """The Short is outside the length it must have."""

    def __init__(self, seconds: float, low: float, high: float):
        super().__init__(f"the short is {seconds:.1f} s, it must be {low:g} to {high:g} s")
        self.seconds, self.low, self.high = seconds, low, high


@dataclass(frozen=True)
class Voiced:
    seconds: float
    cues: list[dict]
    labels: list[dict]
    speakers: list[dict]
    audio: Path


def folder(case_id: int, language: str) -> Path:
    d = storage.case_dir(case_id) / "short_voices" / language
    d.mkdir(parents=True, exist_ok=True)
    return d


def checked_length(seconds: float) -> None:
    prod = ai_config.short_form.production
    if not prod.min_seconds <= seconds <= prod.max_seconds:
        raise ShortLengthError(seconds, prod.min_seconds, prod.max_seconds)


def run_sync(awaitable):
    """Run a coroutine from synchronous queue code, also when an event loop is already running in this thread."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(awaitable)
    result: list[Any] = []
    error: list[BaseException] = []

    def runner() -> None:
        try:
            result.append(asyncio.run(awaitable))
        except BaseException as exc:  # pragma: no cover - defensive bridge
            error.append(exc)

    thread = threading.Thread(target=runner, daemon=True)
    thread.start()
    thread.join()
    if error:
        raise error[0]
    return result[0]
