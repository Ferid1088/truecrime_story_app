# Panel 05: Voice matching (owner point 11, "every voice sits in a different room")

Author: acoustic / dialogue post-production expert. I cannot hear. Everything below is measured on files or taken from sources; judgement is marked **[judgement]**. Experiment code lives in the session scratchpad only (no app code changed).

## 1. Short answer

The owner is right, and it is measurable. The dry ElevenLabs takes differ between voices in level (up to 20 dB RMS), in bass and air content (more than 20 dB at the extremes), in the noise left in the pauses (from digital silence to about -55 dB re speech peak) and in how much decay follows a word. Our mixer already puts every voice of a scene into ONE room (one impulse response per space), but it adds that room on top of the baked-in character of each take, so the listener hears two rooms at once. The fix is not a better reverb. It is: normalise the dry take first (remove its own room and noise floor, bring it to a common tonal balance and loudness), then place everybody in the scene's one room and one continuous room tone. This is the standard dialogue-editing order (match, then glue), and it can run offline on Mac without new paid calls.

## 2. Sources (read 2026-12-06; the fetch tool summarises pages, wording not verbatim)

- ElevenLabs Voice Isolator: `POST /v1/audio-isolation`, multipart `audio`, optional `file_format` (`pcm_s16le_16` = 16 kHz mono PCM, lower latency, or `other`). The reference says "removes background noise". https://elevenlabs.io/docs/api-reference/audio-isolation/convert
- Pricing summaries (third-party and the ElevenLabs API pricing page, via search): USD 0.12 per minute, removes "ambient sounds, reverb and interference", up to 500 MB / 1 hour; app credits 1,000 per minute. https://elevenlabs.io/pricing/api (the sentence about reverb comes from the search summary; I did not verify it on a model card, and the API reference itself only says "background noise").
- nara_wpe (WPE, weighted prediction error dereverberation, numpy and TensorFlow, MIT): https://github.com/fgnt/nara_wpe and https://pypi.org/project/nara-wpe. WPE is designed for multichannel input; single channel works but removes less.
- DeepFilterNet: strong noise reduction, dereverberation limited because of its short context (MDPI Sensors 25(3), 630, 2025). https://www.mdpi.com/1424-8220/25/3/630. Learned monaural dereverb beats WPE in papers (USDnet, PESQ 2.53 against 1.78, https://arxiv.org/pdf/2402.00820), but no ready offline model for macOS was tested by me.
- Dialogue matching workflow (iZotope Dialogue Match docs and ADR articles): match EQ to the reference, then reverb (early reflections, tail, density), then room tone as "glue", level it to the existing ambience, crossfade it; ADR "stands out" mostly because of missing or different reverb and ambience. https://www.izotope.com/en/learn/how-to-use-dialogue-match , https://www.premiumbeat.com/blog/audio-editing-tip-matching-adr-and-location-audio-in-post/ , https://www.pro-tools-expert.com/production-expert-1/how-to-get-adr-to-sit-well-in-a-mix
- Not found: a published comparison of resemble-enhance on TTS speech, and any ElevenLabs statement that voices are rendered with a deliberate room. **[judgement]** The room character most likely comes from the training recordings of each voice (clone or library voice) and is reproduced by the model; the isolator is the only vendor-side tool aimed at it.

## 3. Measurements: "different room per voice" in numbers

Data: the eleven Persian library samples on the Desktop (`Fall 448 - Persische Stimmen Proben`, raw ElevenLabs output, the same sentence, 6.4 to 7.3 s, mono 44.1 kHz) and the dry per-line takes of `data/audiodrama/test1/review` (fa) and `review_1563` (en). Method (scripts in the scratchpad: `m3.py`, `m4.py`): 10 ms RMS envelope; "gap" = frames more than 35 dB under the 95th-percentile level; band levels from a Welch spectrum in dB relative to the 1 to 3 kHz band (this removes level and pitch effects better than a plain centroid; a power centroid is dominated by the fundamental and is useless here, Amitis shows 359 Hz).

### 3.1 Same sentence, raw samples (the cleanest proof)

| Voice | RMS dBFS | gap level re peak (dB) | <150 Hz | 150-500 | 500-1k | 3-6k | 6-10k | >10k |
|---|---|---|---|---|---|---|---|---|
| Amitis | -19.6 | -56 | -7.1 | 18.4 | 3.7 | -3.9 | -2.7 | -11.9 |
| Hengameh | -27.3 | -48 | -14.3 | 12.9 | 6.6 | -3.2 | -6.2 | -10.1 |
| Aran | -26.2 | -69 | 5.3 | 9.9 | -0.2 | 3.4 | -4.9 | -10.0 |
| Mard | -24.2 | -58 | 2.4 | 7.8 | -0.6 | -0.7 | -1.8 | -12.2 |
| Arash | -21.8 | -40 | 9.6 | 18.9 | 4.5 | 3.2 | 0.2 | -20.1 |
| Mohammad | -27.3 | -43 | -6.3 | 5.7 | -0.7 | 3.2 | 0.0 | -29.6 |
| Hamid | -35.0 | -37 | 9.2 | 16.7 | 8.1 | 2.5 | 2.2 | -16.1 |
| Mohsen | -21.2 | -43 | 2.2 | 9.8 | 1.0 | -2.2 | -3.3 | -16.4 |
| Std over voices | 4.5 | 10.2 | 8.0 | 4.7 | 3.2 | 2.9 | 2.6 | 6.2 |

Reading **[judgement, from the numbers]**: Hengameh, Amitis, Aylin are high-passed (-14 dB below 150 Hz) while Arash, Hamid, Aran have +5 to +10 dB there (close-mic bass, "boxy"). Mohammad has almost no air above 10 kHz (-30 dB, a band-limited recording), Mard and Amitis carry plenty. The pauses are the "empty room / open window" cue: Hamid, Arash, Mohammad, Hengameh, Mohsen keep a real noise floor in the pauses (-37 to -48 dB under the speech peak, i.e. audible hiss, hum or room), Aran and Amitis pauses are nearly digital silence (-69, -56). A listener hears a voice with floor next to a voice with none as two different places. The level spread of 15 dB RMS is handled by our loudness normalisation but shows how different the sources are.

### 3.2 Dry line takes in the drama (post-cut, time-stretched, so pauses only inside the line)

Median over takes of each voice (n of 3 to 47 takes); same method. Examples: gap re peak: Arash -46, Hengameh -47.5, Mard -48, Aran -55, Bill -66.5, Amitis -74 (fa); Daniel -58, Paul -59, Serena -61, Emily -62, Bill -66, Thomas -69, Giovanni -70 (en). Below 150 Hz: Hengameh -18.7, Amitis -9.3 against Arash +2.7 (fa); Grace -9.7 and Domi -8.7 against Giovanni +3.9 (en). Above 10 kHz: Mohammad -31, Arash -24 against Emily -5 (en). 6 to 10 kHz: James -15.6 against Emily +0.2. The same pattern as 3.1 holds on the real production material, in both languages. Bill (the narrator) is a clean, dry reference at -66 re peak.

### 3.3 What I could not measure

A true RT60 per voice. The takes are short, cut at the first and last word (the tail after the last word is lost, we cut it ourselves) and have no clean free decay. My decay probes (time to fall 20 dB after a word end, 0.06 to 0.61 s over the raw samples, Hengameh 0.61, Hamid 0.54, Amitis 0.11) are indicative only. **[judgement]** Hengameh and Hamid likely carry the most room, but I cannot prove an RT60 number, and I do not claim one.

Also note: ElevenLabs takes are partly gated (about 10% of 10 ms frames are exact digital silence in the raw samples). That is itself a mismatch: a voice that drops to -inf between words sounds "pasted".

## 4. Options ranked

Ranking is for our case (many short TTS takes, one drama, risk to voice life, runs unattended on a Mac Studio).

| # | Option | Quality (expected) | Cost | Speed | Risk to the voice | Status |
|---|---|---|---|---|---|---|
| 1 | Normalise + shared room (this note's chain): gate the take's own pauses, light dereverb, EQ to a common curve, common loudness, ONE room (existing IR) and ONE continuous room tone per scene | good, fixes the cue that matters (different floors and tonal balance) | 0 | seconds per scene | low if the EQ is clamped and the dereverb light | prototyped, measured |
| 2 | ElevenLabs Voice Isolator before step 1 | probably best "clean dry" source (vendor model, no model install) | about 0.12 USD/min of takes (a 45-minute drama of dry speech, about 20 to 25 minutes of voiced material, roughly 3 USD per drama, calculated) | seconds per take, network | unknown: isolators can thin a voice, add "watery" artefacts, treat breath and whisper as noise | NOT testable: our API key returns 401 `missing_permissions: audio_isolation` (measured, 0 EUR spent, 8 calls refused). The owner must enable that key permission. |
| 3 | Learned dereverb/denoise offline (DeepFilterNet for noise, a learned dereverb model, resemble-enhance) | potentially better dereverb than WPE | 0 | slower, needs torch | artefacts on whispers, crying, Persian consonants unknown | not tested (DeepFilterNet install not completed in this session; its dereverb is documented as limited) |
| 4 | WPE only (nara_wpe) | mild; mono WPE gives modest reduction | 0 | seconds | low | included in step 1, effect small and not proven by ear |
| 5 | Convolution with a recorded real-room IR instead of our synthetic IR | more natural than noise-built IR | 0 (free IRs) | fast | none for the voice | optional later, replaces the shared IR |
| 6 | ElevenLabs speech-to-speech / re-voicing everything through one voice | would unify the room because a single model output passes the same path | high, changes the voice identities | slow | high: loses the cast | rejected |
| 7 | Text-to-dialogue endpoint with `audio_effects` (environment, distance) | one pass, but effects apply to the whole dialogue, not per speaker, max 10 voices and 2,000 chars | credits | n/a | breaks our per-segment performance pass | rejected (source: docs/audiodrama_performance.md) |

## 5. The prototype (Persian samples, 8 voices)

Chain in the scratchpad (`chain.py`), on the raw samples:

1. Light dereverb: nara_wpe single channel, STFT 1024/768, delay 3, 12 taps, 3 iterations.
2. Individual noise removal: downward expander, threshold 30 dB under the 95th percentile of the take, 1:2 slope, depth max 50 dB, 50 ms smoothing. Removes each voice's own pause floor.
3. Common tone: band levels (6 bands, relative to 1 to 3 kHz) pulled to the cohort mean, correction per band clamped to +-9 dB, interpolated smoothly (log frequency), plus an 80 Hz high-pass, 8th order.
4. Common loudness: -20 LUFS integrated (the config already has this).
5. ONE room: one pair of impulse responses (RT60 0.35 s, damping 6 kHz, early reflections 18 ms), wet at -17 dB, the same for everybody (this is the existing `space.py` design; the prototype re-implements it).
6. ONE room tone: pink noise at -55 dB under the speech RMS, continuous, shared.

Results (std over the 8 voices; lower is better; every voice has the same measurement before and after):

| Metric | before (std) | after (std) |
|---|---|---|
| RMS level (dB) | 4.5 | 0.5 |
| gap level re peak (dB) | 10.2 | 3.1 |
| gap absolute level (dB) | 9.9 | 2.5 |
| 150-500 Hz | 4.7 | 2.0 |
| 500-1k | 3.2 | 1.1 |
| 3-6k | 2.9 | 1.1 |
| 6-10k | 2.6 | 1.0 |
| <150 Hz | 8.0 | 3.9 (clamp holds back the high-passed female voices) |
| >10 kHz | 6.2 | 4.1 (Mohammad stays band-limited; no air can be invented without a risk of hiss) |
| decay probe t20 (s) | 0.14 | 0.13 (not informative, now dominated by the shared IR) |

Control: loudness alone (file `00 Kontrolle`) removes only the level spread; the rest needs steps 2 to 6.

Listening pairs for the owner: Desktop folder `Fall 448 - Stimmen Abgleich (Test)`: Hengameh, Arash, Mard, Mohammad, each "A Original" and "B Abgeglichen", plus the four in a row (A and B) and the loudness-only control. **Not judged by ear.** One flaw I measured: Hamid's matched file peaks at 0.0 dBFS and clips slightly in the 16-bit prototype (Mard and Mohammad -0.7, -0.8). The app chain must put a true-peak limiter after the room (the mixer already has `_limit`).

## 6. Recommended chain for the app (parameters for `config/parameters/audiodrama.json`, new block `audiodrama.matching`)

**[judgement]** starting values, to be listened to and tuned; none is a sourced number.

```
"matching": {
  "enabled": true,
  "isolator": {"enabled": false, "model": "audio_isolation", "file_format": "other"},
  "dereverb": {"method": "wpe", "delay": 3, "taps": 12, "iterations": 3, "fft": 1024, "hop": 256},
  "expander": {"threshold_db_under_peak": 30, "slope": 2.0, "max_depth_db": 50, "smooth_ms": 50},
  "tone": {"bands_hz": [0, 150, 500, 1000, 3000, 6000, 10000, 20000], "max_correction_db": 9, "highpass_hz": 80, "target": "cohort_mean_of_cast"},
  "loudness_lufs": -20.0,
  "room_tone": {"color": "pink", "level_db_under_speech": 55, "source": "scene_bed"}
}
```

Notes: the tone target should be computed once per cast (all voices of a drama, in the language), written to the cache, and not recomputed per take (otherwise the target moves). For the narrator Bill, do not match him to the cast: he stays outside the scene, dry (perspective `narration`), but should be matched in the same chain once (he is the cleanest). Room tone: the mixer already adds a bed per space (`bed_prompt`, `bed_gain_db`, generated by the sound API). That bed is the shared room tone; the key point is that it must run continuously under a scene's voices and that the per-voice noise floors be removed first (otherwise voices with a floor drown the bed's character).

## 7. How it plugs into the existing pipeline

- Where: a new step between "segment take cut and stretched" (performer) and `Mixer.signal` / `RoomSimulator.process` (space.py). The input is the dry per-segment take; the output is a dry matched take. The room simulation, perspectives, ducking, panning and the loudness stage stay as they are.
- Cache: the matched take is written next to the original under a name that carries the hash of the matching config block and the original take hash (the same scheme as the segment cache, "a change of the config makes a new take name"). Originals are never changed.
- Review and approval: the review takes (`review/*.mp3`) and the approved version must refer to the take hashes. The matching hash belongs into the version fingerprint, so a change of matching settings voids an approval exactly like a change of the text does. **[judgement]** Persian owner voice review should be done on the matched take (what the audience hears), while the original stays downloadable. Do not match after approval without voiding it.
- Order inside the matching step (important): dereverb, expander, tone, loudness. Tone before the expander would boost the noise; loudness last so the gate threshold uses the pre-gain peak.
- Per-segment vs per-line: a take is a joined series of segments with different deliveries. Measure the gate and tone per take of the whole line (one set of filters per line, not per segment) so that the delivery changes stay and do not get different EQ within a line.
- The isolator option: if the owner enables the key permission, insert it as step 0 (cache by take hash, 16 kHz option is NOT suitable: it is lower bandwidth; use `other` and keep 44.1 kHz). Only after an A/B by ear.
- Costs: matching is local (0 EUR). Isolator would be about 0.12 USD per minute, to be booked into the case costs (`/api/cases/{id}/costs`) and subject to the cap, with the "stop before the call if spent >= cap" rule.

## 8. QA metrics: proof that the voices share one space

Run per scene on the dry-matched takes and on the final mix of the scene (two stereo channel average). All thresholds are proposals **[judgement]**:

1. Level: std of per-line integrated loudness within the cast <= 1 LU (prototype: 0.5 dB).
2. Pause floor: std of the gap level (re peak) over the voices <= 4 dB, and no voice with more than 1% of exact digital zeros inside a scene (the reverse mismatch). Prototype 3.1 dB.
3. Tonal match: std of each of the six bands <= 2 dB, except sub-150 and >10 kHz <= 4.5 dB (limit set by the clamp and the source).
4. Reverb match: measure the decay of the room (not of the voice) with a probe: insert a short click burst in a test render and compare the energy decay curve (Schroeder backward integration) of all voices' sends; they must be equal because the IR is shared. For the voices themselves the proxy "level at 200 ms after a word end re word end" should show a std <= 2 dB across voices; the blind estimate on the raw samples is not reliable, so keep the proxy as a trend, not a gate.
5. Intelligibility: the existing ASR check (words lost) must stay equal before and after the matching (<= 1% worse). A dereverb or gate that eats a quiet word is the main risk.
6. Listener model: the app's audio-listening model can be asked, per scene, "does one voice sound like it is in a different place than the others" as a proxy (not a gate, as with the other model-based checks).
7. Clipping: true peak <= -1 dBTP after the room.

## 9. Risks

- **Artefacts**: WPE on one channel can give a light "phasey" or watery colour; the gate can chop soft word endings and breaths, which the performance pass uses deliberately (fillers, sighs). Mitigation: expander threshold 30 dB under peak with slope only 1:2, 50 ms smoothing, never gate the nonverbal sounds from the sound API (they are not TTS and have their own floor); listen to whispers and crying first.
- **Loss of life**: the TTS voice's "air" and small bass boost give it character. A clamp of +-9 dB on 6 bands can make voices more alike than the cast should be. **[judgement]** Match to the cohort mean only partly (e.g. 70%) if the owner finds the cast too uniform; the narrator is deliberately left different.
- **Phase**: the tone stage is a zero-phase FFT filter on the whole take (as in `space.shape`); no comb filter with the reverb send. Mixing a gated and an ungated copy of the same voice is forbidden.
- **Isolator**: unknown artefacts, key permission missing, cost, network. Not recommended as a default until an A/B proves it.
- **Cache and approval**: a changed matching config invalidates every take; the review gate must handle that (hash in the fingerprint). Recompute cost is local.
- **Gaps in my evidence**: no hearing; no RT60; samples are 7-second library clips (their room behaviour may differ from eleven_v4 drama takes); English drama takes only measured by band levels and gap, not with an A/B; Hamid prototype clips at 0 dBFS; DeepFilterNet/learned dereverb not tested.

## Open questions for the other experts

1. Sound design (04): do the scene beds already carry enough room character that a very short shared IR (RT60 0.35 s) is sufficient for small scenes, or should corridor/court rooms use their own IR for all voices? The matching chain assumes every voice gets the SAME IR of the scene.
2. Voice director (02): which voices are meant to be deliberately different (older, rough, distant) so that the tone match must not pull them to the cohort mean? A per-role "keep character" weight (0 to 1) would be needed.
3. Dialogue / Persian (03): are whispers, crying and sobs spoken by TTS voices (segments) or by the sound API? The gate must treat them differently.
4. Director (01): scene changes and time shifts use fades and a "past" voice colour (owner points 5 and 6): should the "past" be a second tone target (warmer, more relaxed) of the same chain? It fits well into the matching block as a named target.
5. All: can the owner enable the key permission `audio_isolation` so the isolator A/B can be measured (about 0.15 USD for the eleven library samples, calculated)?
