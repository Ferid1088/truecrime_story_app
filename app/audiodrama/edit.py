"""Changing the words of one line of a screenplay text, at the rows where that line stands (a speech may be written over several rows, and the same words may stand in other lines)."""

from __future__ import annotations

from app.audiodrama.models import Script


def replace_line(text: str, script: Script, line_id: str, new: str) -> str:
    """The screenplay text with the words of line `line_id` put in its first row (the indentation stays) and its other rows emptied, so that the rows of the other lines keep their numbers: a
    script parsed before the change can go on being used to change the next line. A later parse of the text reads the same screenplay."""
    line = next(i for i in script.lines() if i.id == line_id)
    if not line.rows:
        raise ValueError(f"line {line_id} was not read from a text: it has no rows")
    rows = text.splitlines()
    first = rows[line.rows[0]]
    rows[line.rows[0]] = first[:len(first) - len(first.lstrip())] + new
    for row in line.rows[1:]:
        rows[row] = ""
    return "\n".join(rows)


def header_text(role: str, tone: str, tag_mode: str, tag: str, voice: str, perspective: str = "") -> str:
    """The header row of a speech: «role  «tone» [tag] {voice} @perspective»; an empty tone, no tag written, the role's own voice and the default perspective leave their part out; «[none]» says no tag."""
    return (role + (f"  «{tone}»" if tone else "") + (f" {tag}" if tag_mode == "set" else " [none]" if tag_mode == "none" else "") + (f" {{{voice}}}" if voice else "")
            + (f" @{perspective}" if perspective else ""))


def _dash(words: str, interrupted: bool) -> str:
    words = words.rstrip()
    return (words.rstrip("—–.… ") + "—") if interrupted and not words.endswith(("—", "–")) else (words.rstrip("—– ") if not interrupted else words)


def edit_line(text: str, script: Script, line_id: str, changes: dict, voice_names: dict[str, str]) -> str:
    """The screenplay text with the changes of one line: `text`, `tone`, `tag` ("" none, "[whispers]" a tag), `role`, `perspective`, `voice` (a name of the ranked pool or the narrator's; "" the role's own) and
    `interrupted` (the line ends with the dash where the next voice cuts in). The words go into the line's rows; a changed header belongs to this line only: a speech with other parts
    before or after it (they are told after a pause) is cut at the line and the other parts keep the header they had. `voice_names` gives the name of a voice id."""
    lines = script.lines()
    line = next(i for i in lines if i.id == line_id)
    rows = text.splitlines()
    words = _dash(changes.get("text", line.performance_text), changes["interrupted"]) if "interrupted" in changes else changes.get("text", line.performance_text).strip()
    first = rows[line.rows[0]]
    rows[line.rows[0]] = first[:len(first) - len(first.lstrip())] + words
    for row in line.rows[1:]:
        rows[row] = ""
    tag_mode, tag = line.tag_mode, (line.tag if line.tag_mode == "set" else "")
    if "tag" in changes:
        tag_mode, tag = ("none", "") if changes["tag"] in ("", None, "none") else ("set", changes["tag"])
    voice = changes["voice"] if "voice" in changes else voice_names.get(line.voice_id, "")
    old = header_text(line.speaker, line.tone, line.tag_mode, line.tag if line.tag_mode == "set" else "", voice_names.get(line.voice_id, ""), line.perspective)
    new = header_text(changes.get("role", line.speaker), changes.get("tone", line.tone), tag_mode, tag, voice, changes.get("perspective", line.perspective))
    if new != old:
        speech = [i for i in lines if i.header_row == line.header_row]
        following = speech[speech.index(line) + 1] if speech.index(line) + 1 < len(speech) else None
        if following is not None:
            rows.insert(following.rows[0], old)                     # the parts after this one keep the header they had
        if line.continues:
            rows.insert(line.rows[0], new)
        else:
            rows[line.header_row] = new
    return "\n".join(rows)


def delete_line(text: str, script: Script, line_id: str) -> str:
    """The text without the line: its rows, and the header and pauses of its speech when the line was all of it."""
    lines = script.lines()
    line = next(i for i in lines if i.id == line_id)
    rows = text.splitlines()
    alone = sum(1 for i in lines if i.header_row == line.header_row) == 1
    doomed = range(line.header_row, line.speech_end + 1) if alone else line.rows                 # a speech that is only this line goes whole, its pauses too
    for row in sorted(doomed, reverse=True):
        del rows[row]
    return "\n".join(rows)


def body_start(text: str) -> int:
    """The row after the first scene's heading (where a line goes that has no line before it)."""
    rows = text.splitlines()
    scene = next(i for i, row in enumerate(rows) if row.strip().lower().startswith(("scene", "صحنه", "szene")))
    return scene + 1 + (1 if scene + 1 < len(rows) and set(rows[scene + 1].strip()) <= set("=-─") and rows[scene + 1].strip() else 0)


def insert_speech(text: str, after_row: int, header: str, words: str) -> str:
    """A new speech (its header and its words) after the row `after_row` (the last row of the speech before it)."""
    rows = text.splitlines()
    rows[after_row + 1:after_row + 1] = [header, f"  {words.strip()}"]
    return "\n".join(rows)
