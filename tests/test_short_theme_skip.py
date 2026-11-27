from types import SimpleNamespace

from app.shortform import pipeline, studio_texts


def test_a_short_whose_title_fails_the_owners_theme_rule_is_skipped_so_the_run_goes_on():
    queue = SimpleNamespace(status="running", error=None)
    pipeline._settle_failure(queue, studio_texts.ShortTextsFailed("no title of en C1 could be made: none is about betrayal"))
    assert queue.status == "skipped" and "no title of en C1" in queue.error


def test_any_other_error_still_fails_the_short():
    queue = SimpleNamespace(status="running", error=None)
    pipeline._settle_failure(queue, TimeoutError())
    assert queue.status == "failed" and queue.error.startswith("TimeoutError")
