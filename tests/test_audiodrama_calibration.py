"""The calibration's pitch measure finds the pitch of a tone and nothing in silence."""

import numpy as np
from audiodrama_support import RATE, tone, wav_bytes

from scripts.audiodrama_calibrate import median_f0


def test_the_median_pitch_of_a_tone_is_its_frequency_and_silence_has_none(tmp_path):
    voiced, silent = tmp_path / "v.wav", tmp_path / "s.wav"
    voiced.write_bytes(wav_bytes(tone(1.0, 0.3, 180.0)))
    silent.write_bytes(wav_bytes(np.zeros(RATE, dtype=np.float32)))
    assert abs(median_f0(str(voiced), RATE, 70, 400) - 180.0) < 6.0
    assert median_f0(str(silent), RATE, 70, 400) is None
