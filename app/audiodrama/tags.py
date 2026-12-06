"""The acted emotion of a line: the tone «...» the screenplay gives a line maps to one ElevenLabs v4 audio tag (config audiodrama.audio_tags), on at most a share of the lines."""

from __future__ import annotations

from app.audiodrama.models import Line, Script
from app.audiodrama.settings import AudioDramaConfig


def tag_for(tone: str, cfg: AudioDramaConfig) -> tuple[int, str] | None:
    """(priority, tag) of the first rule whose words stand in the tone; the earlier the rule, the stronger the emotion."""
    for priority, rule in enumerate(cfg.audio_tags.tones):
        if any(word in tone for word in rule.words):
            return priority, cfg.audio_tags.tags[rule.tag]
    return None


def assign_tags(script: Script, cfg: AudioDramaConfig) -> None:
    """Sets `line.tag`. A tag written on a line's header stays (and [none] means no tag); the others get the tag their tone acts: the strongest emotions first, never more than `max_share` of all lines
    together with the written ones, one tag per line. The words of a line are unchanged."""
    lines = script.lines()
    for line in lines:
        if line.tag_mode == "":
            line.tag = ""
    if not cfg.audio_tags.enabled:
        for line in lines:
            line.tag = line.tag if line.tag_mode == "set" else ""
        return
    room = int(cfg.audio_tags.max_share * len(lines)) - sum(1 for line in lines if line.tag)
    found = [(tag[0], index, line, tag[1]) for index, line in enumerate(lines) if line.tag_mode == "" and (tag := tag_for(line.tone, cfg))]
    for _, _, line, tag in sorted(found, key=lambda row: row[:2])[:max(0, room)]:
        line.tag = tag


def spoken_text(line: Line) -> str:
    """What is sent to the voice: the tag, then the line's words (the tag is not part of the words)."""
    return f"{line.tag} {line.text}" if line.tag else line.text
