"""The words of the conversational model: the behaviour traits of a character and the kinds of interaction between two voices."""

from __future__ import annotations

from enum import StrEnum

# What a character is like in a conversation: every trait is a number from 0 (not at all) to 1 (very much).
TRAITS = (
    "interruption_tendency",
    "conversational_dominance",
    "turn_taking_style",             # 0 waits politely for the end of a sentence, 1 takes the turn
    "response_latency",              # 0 answers at once, 1 takes a long time
    "listening_behavior",            # 0 passive, 1 actively reacts while listening
    "backchannel_frequency",
    "overlap_tolerance",
    "silence_tolerance",
    "impulsiveness",
    "conflict_response",             # 0 withdraws, 1 confronts
    "hesitation_behavior",
    "sentence_completion_tendency",
    "self_repair_behavior",
    "conversational_assertiveness",
)


class InteractionType(StrEnum):
    NORMAL_TURN = "normal_turn"
    HARD_INTERRUPTION = "hard_interruption"
    SOFT_INTERRUPTION = "soft_interruption"
    COOPERATIVE_OVERLAP = "cooperative_overlap"
    COMPETITIVE_OVERLAP = "competitive_overlap"
    BACKCHANNEL = "backchannel"
    SENTENCE_COMPLETION = "sentence_completion"
    FAILED_INTERRUPTION = "failed_interruption"
    FLOOR_RECLAIMING = "floor_reclaiming"
    IMMEDIATE_REACTION = "immediate_reaction"
    DELAYED_REACTION = "delayed_reaction"
    NONVERBAL_REACTION = "nonverbal_reaction"
    SHARED_LAUGHTER = "shared_laughter"
    SELF_REPAIR = "self_repair"
    ABANDONED_UTTERANCE = "abandoned_utterance"
    MEANINGFUL_SILENCE = "meaningful_silence"


# The interactions in which a voice comes in over the one that still speaks (the planned interruptions that the checks count).
INTERRUPTIONS = frozenset({InteractionType.HARD_INTERRUPTION, InteractionType.SOFT_INTERRUPTION, InteractionType.COMPETITIVE_OVERLAP, InteractionType.FAILED_INTERRUPTION})
