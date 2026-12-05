"""Owner decision 2026-12-05: the narration is voiced as plain text. No ElevenLabs audio tag (such as [whispering]) reaches the voice; the spoken writer is told to write street talk."""

from app.core.ai_config import ai_config
from app.core.prompts import prompt
from app.documentary.performance import attach_speech
from app.documentary.spoken import writer_system_prompt

RECORDS = [{"speech": "Er geht nach Hause.", "display": None, "tts": "[slowly] Er geht nach Hause.", "level": 2}]


def _block():
    return {"block_id": "B1", "sentence_count": 1, "text": "Er geht nach Hause."}


def test_audio_tags_are_off_in_config():
    assert ai_config.voice_performance.audio_tags is False


def test_without_tags_the_voice_gets_the_plain_sentence_and_no_tagged_text():
    block = _block()
    assert attach_speech([block], RECORDS, use_tags=False) == []
    assert block["sentences"][0]["tts"] == "Er geht nach Hause." and "tts_text" not in block
    tagged = _block()
    attach_speech([tagged], RECORDS, use_tags=True)
    assert tagged["tts_text"].startswith("[slowly]")          # the mechanism is still there, only switched off


def test_the_spoken_writer_and_critic_ask_for_street_talk_and_no_delivery_tags():
    for language in ("de", "fa", "en"):
        text = writer_system_prompt(language)
        assert "STREET TALK" in text and "No bracketed tags" in text
    assert "on the street" in prompt("documentary/spoken/critic_system_prompt")


def test_the_persian_style_forbids_court_and_report_language_and_the_writer_is_told_not_to_talk_like_a_lawyer():
    from app.documentary.spoken import STYLE_GUIDES

    assert "طبق شواهد" in STYLE_GUIDES["fa"] and "دادستانی اعلام کرد" in STYLE_GUIDES["fa"]          # named as the phrases not to use
    assert "like a court report or a lawyer" in writer_system_prompt("fa")


def test_every_language_has_a_street_talk_guide_and_none_still_describes_a_podcast_storyteller_at_a_table():
    from app.documentary.spoken import STYLE_GUIDES

    street = {"en": "on the street", "de": "auf der Straße", "fa": "خیابون", "ar": "في الشارع", "es": "en la calle", "it": "per strada",
              "fr": "dans la rue", "pt": "na rua", "tr": "sokakta"}
    assert set(street) == set(ai_config.multilingual.producible_languages)
    for language, phrase in street.items():
        assert phrase in STYLE_GUIDES[language], language
