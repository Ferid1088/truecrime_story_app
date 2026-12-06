"""Reads a screenplay in the format of the owner's scripts: a cast table (role, voice name, voice id, description), scenes under
"====" lines, numbered cue lines (♪ music, ◈ sound, ⏸ silence) and speeches (the role and a tone in «», then the indented words)."""

from __future__ import annotations

import re

from app.audiodrama.models import Character, Cue, Line, Scene, Script
from app.audiodrama.performance import PerformanceError, has_markers, parse_markup
from app.audiodrama.settings import AudioDramaConfig
from app.audiodrama.tags import assign_tags
from app.core.ai_config import ai_config

_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
_CAST = re.compile(r"^(?P<role>\S.*?)\s{2,}(?P<voice>[A-Za-z][A-Za-z0-9_.-]*)\s+(?P<id>[A-Za-z0-9]{20})(?:\s+(?P<desc>.*))?$")
_SCENE = re.compile(r"^(?:صحنه|scene|szene)\s*(?P<num>[\d۰-۹]+)\s*[—:-]?\s*(?P<title>.*)$", re.IGNORECASE)
_CUE = re.compile(r"^(?P<num>[\d۰-۹]+)\.\s+(?P<body>\S.*)$")
_SPEAKER = re.compile(r"^(?P<role>[^«:\[{@]+?)\s*:?\s*(?:«(?P<tone>[^»]*)»)?\s*(?:\[(?P<tag>[a-z ]+)\])?\s*(?:\{(?P<voice>[^}]+)\})?\s*(?:@(?P<perspective>[a-z_]+))?\s*$")
_SPACE = re.compile(r"^\(\s*space\s*:\s*(?P<space>[a-z_]+)\s*\)$")
_ROLE_LIST = re.compile(r"^(?P<role>[^():]+?)\s*\((?P<voice>[A-Za-z]\w*)\)\s*:\s*$")
_RULE = re.compile(r"^[=\-─]{4,}\s*$")
_MARK = {"♪": "music", "◈": "sfx", "⏸": "silence"}
_SPLIT = re.compile(r"([♪◈⏸])")
_TRAIT = re.compile(r"(?P<trait>[a-z_]+)=(?P<value>[0-9.]+)")


class ScriptError(ValueError):
    """The text is not a screenplay of this format (the message says what and where)."""


class ScriptParser:
    def __init__(self, cfg: AudioDramaConfig | None = None):
        self.cfg = cfg or ai_config.audiodrama_settings()

    # -- public -----------------------------------------------------------------
    def parse(self, text: str, language: str = "fa") -> Script:
        lines = text.splitlines()
        if any(_ROLE_LIST.match(ln) for ln in lines) and not any(_SCENE.match(ln.strip()) for ln in lines):
            return self._role_list(lines, language)
        title = next((ln.strip() for ln in lines if ln.strip()), "")
        characters = self._cast(lines)
        if not characters:
            raise ScriptError("the script has no cast table (role, voice name, voice id)")
        scenes: list[Scene] = []
        scene: Scene | None = None
        speech: dict | None = None
        counter = {"line": 0, "cue": 0}

        last: dict | None = None            # the speech that just ended: indented words after a blank line go on with the same voice

        def close_speech():
            nonlocal speech, last
            if speech is None:
                return
            last = speech
            self._add_speech(scene, speech, counter)
            speech = None

        for row, raw in enumerate(lines):
            stripped = raw.strip()
            match = _SCENE.match(stripped)
            if match and not raw.startswith(" "):
                close_speech()
                last = None
                scene = Scene(id=f"S{len(scenes) + 1}", title=match["title"].strip())
                scenes.append(scene)
                continue
            if scene is not None and not raw.startswith(" ") and stripped.lower().startswith(tuple(self.cfg.end_markers)):
                close_speech()
                break
            if scene is None or not stripped or _RULE.match(stripped):
                if not stripped:
                    close_speech()
                continue
            room = _SPACE.match(stripped)
            if room and not raw.startswith(" "):
                if room["space"] not in self.cfg.space.spaces:
                    raise ScriptError(f"scene {scene.id}: the space {room['space']!r} is not in config audiodrama.space.spaces ({', '.join(self.cfg.space.spaces)})")
                scene.space = room["space"]
                continue
            cue = _CUE.match(raw)
            if cue and not raw.startswith(" "):
                close_speech()
                last = None
                self._add_cues(scene, cue["body"], counter)
                continue
            if raw.startswith(" ") and speech is not None:
                speech["parts"].append(stripped)
                speech["rows"].append(row)
                continue
            if raw.startswith(" ") and last is not None and not (stripped.startswith("(") and stripped.endswith(")")):
                speech = {**{k: last[k] for k in ("role", "tone", "tag", "tag_mode", "voice_id", "perspective", "header_row")}, "parts": [stripped], "rows": [row]}
                continue
            speaker = self._speaker(raw, characters, language)
            if speaker:
                close_speech()
                last = None
                speech = {**speaker, "parts": [], "rows": [], "header_row": row}
                continue
            if stripped.startswith("(") and stripped.endswith(")"):
                continue                      # a note to the reader of the script
            raise ScriptError(f"line not understood in scene {scene.id}: {stripped[:60]!r}")
        close_speech()
        if not scenes or not any(s.items for s in scenes):
            raise ScriptError("the script has no scene with lines")
        for line in (i for s in scenes for i in s.items if isinstance(i, Line)):
            if line.speaker not in characters:
                raise ScriptError(f"{line.id}: {line.speaker!r} is not in the cast")
        script = Script(title=title, characters=characters, scenes=scenes, language=language)
        assign_tags(script, self.cfg)
        return script

    # -- a plain list of speeches: "Role (Voice):" and the words under it, one blank line between -------
    def _role_list(self, lines: list[str], language: str) -> Script:
        characters: dict[str, Character] = {}
        scene = Scene(id="S1", title="")
        role: str | None = None
        words: list[str] = []

        def close():
            if role is None or not words:
                return
            text = " ".join(words)
            scene.items.append(Line(id=f"L{len(scene.items) + 1:03d}", speaker=role, text=text, unfinished=text.endswith(("—", "–"))))

        for raw in lines:
            head = _ROLE_LIST.match(raw)
            if head:
                close()
                role, words = head["role"].strip(), []
                voice = head["voice"]
                if voice not in self.cfg.voices:
                    raise ScriptError(f"the voice {voice!r} of {role!r} is not a known voice (config audiodrama.voices)")
                if role not in characters:
                    characters[role] = Character(key=role, voice_id=self.cfg.voices[voice], voice_name=voice,
                                                 is_narrator=role.lower() in {n.lower() for n in self.cfg.narrator_names})
            elif raw.strip():
                if role is None:
                    raise ScriptError(f"words before the first speaker: {raw.strip()[:60]!r}")
                words.append(raw.strip())
        close()
        if not scene.items:
            raise ScriptError("the script has no lines")
        return Script(title="", characters=characters, scenes=[scene], language=language)

    # -- the cast ---------------------------------------------------------------
    def _cast(self, lines: list[str]) -> dict[str, Character]:
        characters: dict[str, Character] = {}
        for raw in lines:
            if _SCENE.match(raw.strip()):
                break
            row = _CAST.match(raw)
            if not row or raw.startswith(" "):
                continue
            role = row["role"].strip()
            description = (row["desc"] or "").strip()
            traits = {m["trait"]: float(m["value"]) for m in _TRAIT.finditer(description)}
            characters[role] = Character(
                key=role, voice_id=row["id"], voice_name=row["voice"], description=_TRAIT.sub("", description).strip(),
                is_narrator=role.lower() in {n.lower() for n in self.cfg.narrator_names}, profile=traits)
        return characters

    def _speaker(self, raw: str, characters: dict[str, Character], language: str) -> dict | None:
        """The header of a speech: the role, the tone, a tag written on it ([whispers]; [none] says no tag) and a voice written on it ({Name}: a voice of the language's pool or the narrator's)."""
        row = _SPEAKER.match(raw.strip())
        if not row or raw.startswith(" ") or row["role"].strip() not in characters:
            return None
        tag = row["tag"]
        if tag and tag != "none" and f"[{tag}]" not in self.cfg.audio_tags.tags.values():
            raise ScriptError(f"the tag [{tag}] is not in the whitelist {sorted(self.cfg.audio_tags.tags.values())}")
        voice_id = ""
        if row["voice"]:
            known = {v.name.lower(): v.id for v in self.cfg.pool(language)} | {"bill": self.cfg.narrator_voice_id} | {c.voice_name.lower(): c.voice_id for c in characters.values() if c.voice_name}
            voice_id = known.get(row["voice"].strip().lower(), "")
            if not voice_id:
                raise ScriptError(f"the voice {{{row['voice']}}} is not in the {language} voice pool")
        perspective = row["perspective"] or ""
        if perspective and perspective not in self.cfg.space.perspectives:
            raise ScriptError(f"the perspective @{perspective} is not in config audiodrama.space.perspectives ({', '.join(self.cfg.space.perspectives)})")
        return {"role": row["role"].strip(), "tone": (row["tone"] or "").strip(), "tag": "" if tag in (None, "none") else f"[{tag}]", "tag_mode": "" if tag is None else ("none" if tag == "none" else "set"),
                "voice_id": voice_id, "perspective": perspective}

    # -- speeches and cues ------------------------------------------------------
    def _add_speech(self, scene: Scene, speech: dict, counter: dict) -> None:
        pending: list[str] = []
        pending_rows: list[int] = []
        first = True

        def flush():
            nonlocal first
            words = " ".join(pending).strip()
            rows = tuple(pending_rows)
            pending.clear()
            pending_rows.clear()
            if not words:
                return
            counter["line"] += 1
            marked, segments = "", []
            if has_markers(words):
                try:
                    marked, (words, segments) = words, parse_markup(words, self.cfg)
                except PerformanceError as e:
                    raise ScriptError(f"line {counter['line']:03d}: {e}") from e
            scene.items.append(Line(
                id=f"L{counter['line']:03d}", speaker=speech["role"], text=words, marked=marked, segments=segments, perspective=speech["perspective"], tone=speech["tone"], tag=speech["tag"], tag_mode=speech["tag_mode"], voice_id=speech["voice_id"],
                unfinished=words.rstrip().endswith(("—", "–")), continues=not first, rows=rows, header_row=speech["header_row"], speech_end=max(speech["rows"], default=speech["header_row"])))
            first = False

        for part, row in zip(speech["parts"], speech["rows"], strict=True):
            if part.startswith("⏸"):
                flush()
                counter["cue"] += 1
                scene.items.append(Cue(id=f"C{counter['cue']:03d}", kind="silence", text=part, seconds=self._seconds(part)))
            else:
                pending.append(part)
                pending_rows.append(row)
        flush()

    def _add_cues(self, scene: Scene, body: str, counter: dict) -> None:
        pieces = [p for p in _SPLIT.split(body) if p.strip()]
        kind = None
        for piece in pieces:
            if piece in _MARK:
                kind = _MARK[piece]
                continue
            if kind is None:
                continue
            counter["cue"] += 1
            seconds = self._seconds(piece) if kind == "silence" else None
            scene.items.append(Cue(id=f"C{counter['cue']:03d}", kind=kind, text=piece.strip(), seconds=seconds))
            if kind == "silence":
                kind = None

    def _seconds(self, text: str) -> float:
        """The length of a pause cue: "دو ثانیه" 2, "نیم ثانیه" 0.5, "یک ثانیه و نیم" 1.5, or digits."""
        normal = text.translate(_DIGITS).replace("⏸", " ")
        digits = re.search(r"(\d+(?:\.\d+)?)", normal)
        if digits:
            return float(digits.group(1))
        words = re.findall(r"[^\s.،,:؛]+", normal)
        stop = next((i for i, w in enumerate(words) if w.startswith("ثانیه")), None)
        if stop is None:
            raise ScriptError(f"the length of the pause is not given: {text.strip()[:60]!r}")
        total = sum(self.cfg.silence_words.get(w, 0.0) + (0.5 if w in self.cfg.silence_half_words else 0.0) for w in words[:stop])
        after = words[stop + 1:stop + 3]
        if len(after) == 2 and after[0] == "و" and after[1] in self.cfg.silence_half_words:
            total += 0.5
        if total <= 0:
            raise ScriptError(f"the length of the pause is not given: {text.strip()[:60]!r}")
        return total
