"""The month May is said "mey": written «مِی» wherever the words around it make it the month (a day before it, «ماه» or a word that opens a part of the month, a year after it), and «مه» (fog) stays."""

import pytest

from app.core.ai_config import ai_config
from app.documentary.persian_pronunciation import MAY, fix_may
from app.documentary.spoken_numbers import reader_for


@pytest.mark.parametrize("before,after", [
    ("دوم مه دو هزار و بیست‌وچهار", f"دوم {MAY} دو هزار و بیست‌وچهار"),
    ("۵ مه", f"۵ {MAY}"), ("5 مه", f"5 {MAY}"), ("بیست و پنجم مه", f"بیست و پنجم {MAY}"), ("سی‌ام مه", f"سی‌ام {MAY}"), ("پونزدهم مه", f"پونزدهم {MAY}"),
    ("بیست‌ویکم مه، کنار رود", f"بیست‌ویکم {MAY}، کنار رود"), ("بیست‌وهشتم مه", f"بیست‌وهشتم {MAY}"), ("اول مه", f"اول {MAY}"), ("در ماه مه", f"در ماه {MAY}"), ("اواخر مه", f"اواخر {MAY}"), ("در مه ۲۰۲۴ کارگرها", f"در {MAY} ۲۰۲۴ کارگرها"),
    ("در مه هزار و نهصد و نود", f"در {MAY} هزار و نهصد و نود"),
])
def test_a_may_in_a_date_context_gets_the_kasra(before, after):
    assert fix_may(before) == (after, 1)


@pytest.mark.parametrize("fog", ["در مه فرو رفت", "مه غلیظ بود", "مه", "از میان مه صدایی اومد", "توی مه گم شد."])
def test_fog_stays_fog(fog):
    assert fix_may(fog) == (fog, 0)


def test_a_may_that_is_already_right_is_not_changed_again():
    assert fix_may(f"ماه {MAY}") == (f"ماه {MAY}", 0)


def test_the_documentary_number_reader_says_the_month_may_with_the_kasra():
    reader = reader_for("fa", ai_config.voice.number_words["fa"], ai_config.voice.number_max)
    assert reader.month_name(5, 2024) == MAY and reader.month_name(4, 2024) == "آوریل"


def test_the_correction_is_among_the_owners_corrections_the_writer_and_the_editor_read():
    rows = ai_config.native_corrections["fa"]
    assert any(MAY in row.right and "مه" in row.wrong for row in rows)
