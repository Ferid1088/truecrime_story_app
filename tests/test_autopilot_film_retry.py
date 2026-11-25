"""A film that stopped on a passing provider error is resumed by the Autopilot itself (a bounded number of times); any other failure stays a task for the owner."""

from types import SimpleNamespace

import pytest

from app.autopilot.runner import AutopilotRunner


class Jobs:
    def __init__(self):
        self.launched = []

    def prepare_resume(self, film, count_auto_resume=False):
        film.auto_resumes += 1
        film.status = "queued"

    def launch(self, film_id):
        self.launched.append(film_id)


class Db:
    def commit(self):
        pass


@pytest.mark.parametrize("error", [
    "No language could be told: de: spoken: GenerationError: APIMaster error (HTTP 500): empty response from Gemini API.",
    "No language could be told: en: spoken: GenerationError: APIMaster model unavailable (404).",
    "APIMaster error (HTTP 503): cpu overloaded",
])
def test_a_film_that_stopped_on_a_passing_provider_error_is_resumed(error):
    film, jobs = SimpleNamespace(id=7, status="failed", error=error, auto_resumes=0), Jobs()
    assert AutopilotRunner._auto_resume_transient_film(Db(), film, jobs) is True
    assert jobs.launched == [7] and film.auto_resumes == 1


def test_a_film_that_stopped_for_another_reason_is_left_to_the_owner():
    film, jobs = SimpleNamespace(id=7, status="failed", error="The voice provider refused the text.", auto_resumes=0), Jobs()
    assert AutopilotRunner._auto_resume_transient_film(Db(), film, jobs) is False and jobs.launched == []
