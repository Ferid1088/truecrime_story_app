"""The voice listener: a voiced line is heard by the listening model, the verdict is kept beside the take and not asked twice."""

import asyncio

from audiodrama_plan_support import CFG, POOL, parsed
from audiodrama_support import FakeGen

from app.audiodrama.casting import CastingAllocator
from app.audiodrama.dialogue import ScreenplayBuilder
from app.audiodrama.parser import ScriptParser
from app.audiodrama.voice_listener import VoiceListener

CAST, CARDS = parsed()
CASTING = CastingAllocator(CFG).allocate(CAST, CARDS, POOL)
BODY = "officer  «calm»\n  detective, welcome to the desk, one two three.\n\ndetective  «tired»\n  officer, one and two.\n"
ANSWER = {"heard": "welcome to the desk", "words": "same", "feeling": "tired", "feeling_matches": "yes", "natural": True, "glitch": "none", "note": ""}


def test_the_takes_are_heard_in_order_and_the_verdict_is_kept_beside_the_take(tmp_path):
    script = ScriptParser(CFG).parse(ScreenplayBuilder(CFG, "fa", CAST, CASTING).build("x", [CARDS[0]], [BODY]), "fa")
    for n, line in enumerate(script.lines(), 1):
        (tmp_path / f"{n:03d}_{line.id}_Voice.mp3").write_bytes(b"audio" + bytes([n]))
    gen = FakeGen(plan=ANSWER)
    heard = asyncio.run(VoiceListener(gen=gen).hear_all(script, tmp_path))
    assert [h.line for h in heard] == [line.id for line in script.lines()] and heard[1].feeling == "tired" and heard[1].natural
    assert gen.calls[1][1]["intended_feeling"] == "calm" and len(list(tmp_path.glob("*.voice_heard.json"))) == len(heard)
    again = FakeGen(plan=ANSWER)
    asyncio.run(VoiceListener(gen=again).hear_all(script, tmp_path))
    assert again.calls == []
