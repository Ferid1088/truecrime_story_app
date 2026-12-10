import os
import sys
import tempfile

# This is deliberately independent of credentials and network availability.
# Production provider constructors and non-mock HTTP are blocked for every test.
os.environ["TRUECRIME_TEST_NO_REAL_PROVIDERS"] = "1"

import httpx  # noqa: E402

from app.core.provider_guard import RealProviderUseError  # noqa: E402

_real_async_send = httpx.AsyncClient.send


async def _guarded_async_send(self, request, *args, **kwargs):
    transport = getattr(self, "_transport", None)
    if transport.__class__.__name__ not in {"MockTransport", "ASGITransport"}:
        raise RealProviderUseError(
            "Tests forbid real provider HTTP: AsyncClient.send would reach an "
            "external service. Use a fake, httpx.MockTransport, or an in-process ASGI transport."
        )
    return await _real_async_send(self, request, *args, **kwargs)


httpx.AsyncClient.send = _guarded_async_send  # type: ignore[method-assign]

_PG_URL = os.environ.get("TC_TEST_DATABASE_URL")
_COPY_URL = os.environ.get("TC_COPY_DATABASE_URL")
_PG_ADMIN_URL = os.environ.get("TRUECRIME_TEST_ADMIN_URL")


def _postgres_admin_url(pg_url):
    """Return a verified local admin URL, or None with one actionable line."""
    from sqlalchemy import create_engine, text
    from sqlalchemy.engine import make_url

    parsed = make_url(pg_url)
    candidates = [_PG_ADMIN_URL] if _PG_ADMIN_URL else []
    local_user = os.environ.get("PGUSER") or os.environ.get("USER") or "postgres"
    candidates.append(parsed.set(
        username=local_user, password=None, database="postgres"
    ).render_as_string(hide_password=False))
    if parsed.host in (None, "localhost", "127.0.0.1"):
        candidates.append(f"postgresql+psycopg:///postgres?user={local_user}")
    seen = set()
    for candidate in candidates:
        if not candidate or candidate in seen:
            continue
        seen.add(candidate)
        engine = create_engine(candidate, isolation_level="AUTOCOMMIT")
        try:
            with engine.connect() as connection:
                connection.execute(text("SELECT 1"))
            return candidate
        except Exception:
            pass
        finally:
            engine.dispose()
    print(
        "POSTGRES_TEST_ADMIN_SKIP: no usable TRUECRIME_TEST_ADMIN_URL or local "
        "admin connection; migration-copy tests will be skipped",
        flush=True,
    )
    return None


_PG_RESOLVED_ADMIN = None
if _COPY_URL:
    # An explicit disposable copy is used by the Phase-B reconciliation smoke
    # test.  Unlike the Postgres suite, it must not drop or recreate anything.
    from app.core.test_database_guard import assert_safe_test_database

    assert_safe_test_database(_COPY_URL)
    os.environ["TRUECRIME_DATABASE_URL"] = _COPY_URL
    os.environ["DATABASE_URL"] = _COPY_URL
elif _PG_URL:
    # Run the suite on Postgres: start every run from an empty schema (the tests share one database).
    from app.core.test_database_guard import assert_safe_test_database

    assert_safe_test_database(_PG_URL)
    import sqlalchemy as _sa
    from sqlalchemy.engine import make_url as _make_url

    _PG_RESOLVED_ADMIN = _postgres_admin_url(_PG_URL)
    if _PG_RESOLVED_ADMIN:
        _admin_url = _make_url(_PG_RESOLVED_ADMIN).set(
            database=_make_url(_PG_URL).database
        )
        _eng = _sa.create_engine(_admin_url, isolation_level="AUTOCOMMIT")
        with _eng.connect() as _c:
            _c.execute(_sa.text("DROP SCHEMA public CASCADE"))
            _c.execute(_sa.text("CREATE SCHEMA public"))
            # the schema belongs to the role the tests connect as (locally "truecrime", in CI "postgres")
            _owner = _c.dialect.identifier_preparer.quote(_make_url(_PG_URL).username)
            _c.execute(_sa.text(f"ALTER SCHEMA public OWNER TO {_owner}"))
        _eng.dispose()
        os.environ["TRUECRIME_TEST_ADMIN_URL"] = _PG_RESOLVED_ADMIN
    else:
        os.environ["TRUECRIME_TEST_ADMIN_UNAVAILABLE"] = "1"
    # Settings gives TRUECRIME_DATABASE_URL precedence over DATABASE_URL. Set
    # both explicitly so an inherited live URL can never win over the guarded
    # disposable target.
    os.environ["TRUECRIME_DATABASE_URL"] = _PG_URL
    os.environ["DATABASE_URL"] = _PG_URL
else:
    os.environ.pop("TRUECRIME_DATABASE_URL", None)
    os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mktemp(suffix='.db')}"
# the in-app monitor scheduler never starts inside tests
os.environ["TRUECRIME_DISABLE_SCHEDULER"] = "1"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.db.base import SessionLocal  # noqa: E402
from app.main import app  # noqa: E402


@pytest.fixture(autouse=True)
def _pack_cache_in_a_temp_folder(monkeypatch, tmp_path):
    """A finished creative pack is cached on disk (config creative_pack.cache_dir): a test's packs go to its own temp folder, never to the application's data."""
    from app.core.ai_config import ai_config
    from app.shortform import pack

    monkeypatch.setattr(ai_config.creative_pack, "cache_dir", "pack_cache")
    monkeypatch.setattr(pack, "ROOT", tmp_path)


@pytest.fixture(autouse=True)
def _no_text_review(monkeypatch):
    """The owner's review of English titles and cover texts (config covers.text_review_languages) is off in the other tests: they make covers without it. Its own tests switch it on."""
    from app.core.ai_config import ai_config

    monkeypatch.setattr(ai_config.covers_settings(), "text_review_languages", [])


@pytest.fixture(autouse=True)
def _no_film_perspective_in_other_tests(request, monkeypatch):
    """The first-person turns (gate: the people tell at least half of the film) and the disclosure sentence are made by models and the program in every real film; the other tests run their pipelines with fake models
    that make no turns, so these two stages are off there. The film perspective, adaptation and integrity tests (modules test_film_*) run them."""
    from app.core.ai_config import ai_config

    if not request.module.__name__.startswith("test_film_"):
        monkeypatch.setattr(ai_config.audiodrama_settings().film_perspective, "languages", [])
        monkeypatch.setattr(ai_config.spoken, "disclosure_required", False)


@pytest.fixture(autouse=True)
def _no_transient_retries(monkeypatch):
    """A gateway that refuses a call for a moment is asked again after a pause of seconds (config limits.generation): the other tests fail or fall back at once. Their own tests switch it on."""
    from app.core.ai_config import ai_config

    monkeypatch.setattr(ai_config.limits_settings().generation, "transient_retries", 0)


@pytest.fixture(autouse=True)
def _provider_ledger_settled():
    """The provider-call ledger is written by a background thread: the rows a test queued are written
    before the next test starts (otherwise they land in its row counts)."""
    yield
    from app.core import observability

    observability.flush()


@pytest.fixture(scope="session", autouse=True)
def outfit_root(tmp_path_factory):
    """The outfit pictures are private photos of the owner (data/outfits is not in the repository):
    the tests use a generated set with the same layout, per language and outfit, all poses."""
    from PIL import Image

    from app.outfits import registry

    root = tmp_path_factory.mktemp("outfits")
    poses = ("stand", "standHand", "standPockets", "sitHands", "sitCrossFeet")
    for language in ("en", "de", "fa", "ar", "es", "it", "fr", "pt", "tr"):
        for outfit in ("navySuit", "brownSweater", "blazerJeans"):
            (root / language / outfit).mkdir(parents=True)
            for n, pose in enumerate(poses):   # every pose is a different picture
                Image.new("RGB", (64, 36), (40 + 20 * n, 50, 60)).save(
                    root / language / outfit / f"{language}_{outfit}_{pose}.png")
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(registry, "_ROOT", root)
        yield root


def _delete_case_tree(db, case_id: int) -> None:
    """Delete one test case and rows reachable through its foreign keys."""
    from sqlalchemy import MetaData, Table, inspect, or_, select

    bind = db.get_bind()
    inspector = inspect(bind)
    metadata = MetaData()
    tables = {name: Table(name, metadata, autoload_with=bind)
              for name in inspector.get_table_names()}
    primary_keys = {
        name: tuple(inspector.get_pk_constraint(name)["constrained_columns"])
        for name in tables
    }
    foreign_keys = {name: inspector.get_foreign_keys(name) for name in tables}
    targets: dict[str, set[object]] = {"cases": {case_id}}
    for name, table in tables.items():
        if "case_id" not in table.c or len(primary_keys[name]) != 1:
            continue
        values = db.execute(
            select(table.c[primary_keys[name][0]]).where(table.c.case_id == case_id)
        ).scalars()
        targets.setdefault(name, set()).update(values)

    changed = True
    while changed:
        changed = False
        for name, fks in foreign_keys.items():
            if len(primary_keys[name]) != 1:
                continue
            for fk in fks:
                parent = targets.get(fk["referred_table"])
                if not parent or len(fk["constrained_columns"]) != 1:
                    continue
                column = tables[name].c[fk["constrained_columns"][0]]
                values = db.execute(
                    select(tables[name].c[primary_keys[name][0]]).where(column.in_(parent))
                ).scalars()
                bucket = targets.setdefault(name, set())
                old_size = len(bucket)
                bucket.update(values)
                changed |= len(bucket) != old_size

    depths = {"cases": 0}
    for _ in range(len(tables) + 1):
        for name, fks in foreign_keys.items():
            parents = [depths[fk["referred_table"]] for fk in fks
                       if fk["referred_table"] in depths]
            if parents:
                depths[name] = max(depths.get(name, 0), max(parents) + 1)

    for name in sorted(targets, key=lambda value: depths.get(value, 0), reverse=True):
        table = tables[name]
        predicates = []
        if "case_id" in table.c:
            predicates.append(table.c.case_id == case_id)
        if len(primary_keys[name]) == 1 and targets.get(name):
            predicates.append(table.c[primary_keys[name][0]].in_(targets[name]))
        for fk in foreign_keys[name]:
            parent = targets.get(fk["referred_table"])
            if parent and len(fk["constrained_columns"]) == 1:
                predicates.append(table.c[fk["constrained_columns"][0]].in_(parent))
        if predicates:
            db.execute(table.delete().where(or_(*predicates)))
    db.commit()


@pytest.fixture(scope="session", autouse=True)
def _remove_api_crud_fixture_case():
    yield
    db = SessionLocal()
    try:
        from app.db.models import Case

        case = db.query(Case).filter(Case.canonical_title == "Test Case Alpha").one_or_none()
        if case is not None:
            _delete_case_tree(db, case.id)
    finally:
        db.close()


@pytest.fixture
def client():
    return TestClient(app)


@pytest.fixture
def db_session():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@pytest.fixture
def isolated_pipeline_db(monkeypatch, tmp_path):
    """Give the full documentary golden test a disposable database."""
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    import app.db.base as base
    import app.db.models  # noqa: F401 - populate Base.metadata
    import app.documentary.music as music
    from app.db.migrate import upgrade_database

    # The persistent-template builder supplies a disposable copy through
    # TC_COPY_DATABASE_URL.  Use that database so the child run can copy the
    # actual populated baseline; ordinary suite runs get a fresh per-test DB.
    database_url = os.environ.get("TC_COPY_DATABASE_URL")
    if database_url:
        engine = create_engine(database_url)
    else:
        engine = create_engine(
            f"sqlite:///{tmp_path / 'pipeline-isolated.db'}",
            connect_args={"check_same_thread": False, "timeout": 15},
        )
    upgrade_database(engine)
    monkeypatch.setattr(base, "engine", engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    monkeypatch.setattr(base, "SessionLocal", factory)
    monkeypatch.setattr(sys.modules[__name__], "SessionLocal", factory)
    monkeypatch.setattr(music, "SessionLocal", factory)
    try:
        yield
    finally:
        engine.dispose()


@pytest.fixture
def isolated_host_history(db_session):
    """Give host integration tests a clean cross-case history.

    The test database is intentionally shared for speed, while host
    anti-repetition deliberately reads other cases' persisted segments.
    Clear that boundary explicitly; the test creates its own archive rows.
    """
    from app.db.models import HostAppearance, HostMemory, HostScene, HostSegments

    # what refers to a scene first (its appearance record), then scenes: a row id is reused once its segments row is gone
    db_session.query(HostAppearance).delete(synchronize_session=False)
    db_session.query(HostScene).delete(synchronize_session=False)
    db_session.query(HostSegments).delete(synchronize_session=False)
    db_session.query(HostMemory).delete(synchronize_session=False)
    db_session.commit()
    return db_session


@pytest.fixture(autouse=True)
def _bypass_provider_preflight(monkeypatch):
    """The provider authorization preflight is a live-network probe —
    endpoints should not depend on external provider state in tests.
    Individual tests exercise the preflight itself via a fake provider."""
    async def _ok():
        return {"configured": True, "reachable": True, "authorized": True,
                "status": "authorized"}

    async def _authorized():
        return {"provider": "apimaster", "role": "generation",
                "configured": True, "reachable": True, "authorized": True,
                "models_available": [], "models_missing": [],
                "status": "ok"}

    monkeypatch.setattr(
        "app.api.deps.require_generation_authorized", _ok
    )
    monkeypatch.setattr(
        "app.api.deps.generation_provider_status", _authorized
    )


# --- tests that need optional packages: skipped (not failed) when missing ------
import importlib.util  # noqa: E402

_NEEDS = {
    "cv2": [
        "test_chapters.py::test_the_renderer_draws_the_cards",
        "test_media_library.py::test_clip_frames_follow_the_shot_time_and_hold_at_the_end",
        "test_media_library.py::test_render_plays_clips_muted_under_the_script_audio",
        "test_traceability.py::test_an_interrupted_render_leaves_no_film_under_the_final_name",
        "test_visual_direction.py::test_pipeline_runs_the_gap_stage_and_records_usage",
        "test_visual_production.py::test_render_engine_produces_mp4_with_audio_and_subtitles",
        "test_visual_production.py::test_one_button_pipeline_pilot_end_to_end",
        "test_visual_production.py::test_a_failing_language_does_not_stop_the_others",
        "test_intros.py",
    ],
    "whisper_normalizer": [
        "test_voice_render.py::test_normalization_keeps_numbers_apart_across_commas",
    ],
}


def pytest_ignore_collect(collection_path, config):
    """test_intros imports cv2 at module level: skip the module, not the run."""
    if collection_path.name == "test_intros.py" and importlib.util.find_spec("cv2") is None:
        return True
    return None


def pytest_collection_modifyitems(config, items):
    for dep, ids in _NEEDS.items():
        if importlib.util.find_spec(dep) is not None:
            continue
        mark = pytest.mark.skip(reason=f"optional package '{dep}' is not installed")
        for item in items:
            if any(item.nodeid.endswith(i) for i in ids):
                item.add_marker(mark)


@pytest.fixture(autouse=True)
def _visual_research_without_brave_by_default(monkeypatch):
    """The Brave image/lead/video-link providers reach a paid external API;
    tests of the older providers keep their old provider list, and the new
    providers have their own tests that opt in with a fake backend."""
    from app.core.ai_config import ai_config

    monkeypatch.setattr(ai_config.visual_search, "providers", ["source_pages", "wikimedia"])


@pytest.fixture(autouse=True)
def _story_plan_gate_off_by_default(monkeypatch):
    """Older pipeline tests write masters without a plan; the plan gate and the
    one-button automatic plan have their own tests that turn them on."""
    from app.core.ai_config import ai_config

    monkeypatch.setattr(ai_config.story_plan, "require_approved_plan", False)
    monkeypatch.setattr(ai_config.story_plan, "automatic_approval_in_pipeline", False)


@pytest.fixture(autouse=True)
def _no_title_drafting_in_pipeline_tests(monkeypatch):
    """Pipeline tests use scripted model answers; the naming stage (many
    model calls) and the tags stage have their own tests."""
    from app.core.ai_config import ai_config

    monkeypatch.setattr(ai_config.case_naming, "generate_in_pipeline", False)
    monkeypatch.setattr(ai_config.tags_settings(), "generate_in_pipeline", False)


@pytest.fixture(autouse=True)
def _deny_outbound_network_in_hermetic_runs(monkeypatch):
    """Pipeline children and explicit E2E test runs may only use loopback."""
    if os.environ.get("SOUNDNESS_CHILD") == "1" or os.environ.get("TC_TEST_NO_NETWORK") == "1":
        from no_network import install

        install(monkeypatch)


@pytest.fixture(autouse=True)
def _no_listening_review_unless_a_test_asks(monkeypatch):
    """The semantic audio review listens with a model: tests of the voice and the host run without it. The tests of the review itself switch
    their language on."""
    from app.core.ai_config import ai_config

    monkeypatch.setattr(ai_config.semantic_review, "languages", [])


@pytest.fixture(autouse=True)
def _open_coverage_unless_a_test_asks(request, monkeypatch):
    """The pipeline tests run films made of fakes (black pauses, long holds): the picture-track
    limits are open. The tests of the coverage gate use the real limits."""
    from app.core.ai_config import ai_config

    monkeypatch.setattr(ai_config.rights, "enforce", "rights_not_a_filter" not in request.node.nodeid)
    if "research_supply" not in request.node.nodeid:
        monkeypatch.setattr(ai_config.visual_search, "max_expansions_per_entity", 0)
    if "zoom_map" not in request.node.nodeid:   # the zoom maps (browser, open data) have their own tests
        monkeypatch.setattr(ai_config.zoom_map, "enabled", False)
    if "coverage_fill" in request.node.nodeid or "editorial_review" in request.node.nodeid:
        return
    for field in ("max_card_stretch_seconds", "max_black_seconds", "max_still_seconds"):
        monkeypatch.setattr(ai_config.coverage, field, 1e9)
    monkeypatch.setattr(ai_config.coverage, "max_card_share", 1.0)


@pytest.fixture(autouse=True)
def roomy_machine(monkeypatch):
    """The orchestrator judges the real machine and the real provider limits; a test that is not about it gets a roomy host and no stagger."""
    from app.core import concurrency
    from app.core.ai_config import ai_config
    from app.orchestration import governor
    from app.orchestration.host import HostSample

    concurrency.reset_throttles()
    monkeypatch.setattr(governor, "sample_host", lambda: HostSample(free_gb=64.0, total_gb=64.0, load_per_core=0.1, cores=8))
    monkeypatch.setattr(ai_config.orchestrator, "settle_seconds", 0.0)
    yield
    concurrency.reset_throttles()


@pytest.fixture()
def four_host_appearances(monkeypatch):
    """The host tests that plan four appearances (opening, two mid, outro) run with that count, whatever the live configuration says."""
    from app.core.ai_config import ai_config

    monkeypatch.setattr(ai_config.host, "min_appearances", 4)
    monkeypatch.setattr(ai_config.host, "max_appearances", 4)
    monkeypatch.setattr(ai_config.host, "short_film_min_appearances", 4)
    monkeypatch.setattr(ai_config.host, "mid_roles", [])


@pytest.fixture(autouse=True)
def _clean_opening_music(request):
    """The opening tests make music tracks and book them (once per track code): start and end without those rows, so that no test sees another one's tracks or bookings."""
    if not request.node.fspath.basename.startswith("test_opening"):
        yield
        return
    from app.db.models import OpeningMusicTrack, ProviderCall

    db_session = request.getfixturevalue("db_session")

    def wipe():
        db_session.rollback()
        db_session.query(OpeningMusicTrack).delete()
        db_session.query(ProviderCall).filter(ProviderCall.request_id.like("music_opening:openingbed_%")).delete(synchronize_session=False)
        db_session.commit()

    wipe()
    yield
    wipe()


@pytest.fixture
def persian_schedule(monkeypatch):
    """Persian publishing is off in config/publishing.json (since 2026-12-08); tests that use "fa" as an arbitrary language of a publication plan give it the schedule it once had."""
    from app.publishing.config import LanguageConfig, publishing_config

    monkeypatch.setitem(publishing_config().languages, "fa", LanguageConfig(enabled=True, timezone="Asia/Tehran", publish_time_local="18:00"))
