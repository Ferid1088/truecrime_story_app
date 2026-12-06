"""TrueCrime Story Studio API: app, lifespan, CORS and the routers."""

import logging
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.core.provider_mode import assert_safe_provider_mode

assert_safe_provider_mode()

if os.environ.get("TC_TEST_NO_NETWORK") == "1":
    from app.core.network_guard import install as _install_test_network_guard

    _install_test_network_guard()

# these read the environment: they come after the provider-mode guard above
from app.core.policy import PolicyError, policy_exception_handler  # noqa: E402
from app.db.schema import init_schema  # noqa: E402

init_schema()

from app.core import observability  # noqa: E402

observability.setup()


@asynccontextmanager
async def _lifespan(_app):
    """Recover interrupted work on startup and run the lifecycle scheduler."""
    from app.db.base import SessionLocal
    from app.documentary.recovery import recover_after_restart
    from app.lifecycle import scheduler
    from app.shortform.export import ffmpeg_caption_capability

    caption_capability = ffmpeg_caption_capability()
    if not caption_capability["available"]:
        logging.getLogger(__name__).warning(
            "Shorts disabled for production renders: %s", caption_capability["reason"]
        )

    db = SessionLocal()
    try:
        from app.core.config import settings
        from app.services.background_jobs import recover_after_restart

        recover_after_restart(db, include_documentary_jobs=settings.job_runner != "external")
        # the outfit library mirrors data/outfits on every start
        from app.outfits.library import scan_library
        scan_library(db, trigger="startup")
        from app.youtube_publishing.uploader import sweep_interrupted
        sweep_interrupted(db)
        from app.meta_publishing.facebook_publisher import sweep_interrupted as sweep_facebook
        sweep_facebook(db)
    except Exception as e:  # never block the app from starting
        logging.getLogger(__name__).error("startup recovery failed: %s", e)
    finally:
        db.close()
    observability.purge_old_calls()
    from app import backup as backup_service

    db = SessionLocal()
    try:
        backup_service.recover_interrupted(db)
    except Exception as e:  # noqa: BLE001
        logging.getLogger(__name__).error("backup recovery failed: %s", e)
    finally:
        db.close()
    from app.publishing import automatic

    scheduler.start()
    backup_service.start()
    automatic.start()
    try:
        yield
    finally:
        automatic.stop()
        backup_service.stop()
        scheduler.stop()


app = FastAPI(
    lifespan=_lifespan,
    title="TrueCrime Story Studio",
    version="1.0.0",
    description="Research -> Facts -> Contradictions -> Story Direction -> Writing -> Critique",
)
app.add_exception_handler(PolicyError, policy_exception_handler)  # type: ignore[arg-type]

from app.api import (  # noqa: E402
    background_jobs,
    cases,
    controls,
    costs,
    discovery,
    language_pipeline,
    ops,
    outfit_library,
    research,
    stories,
    story_plans,
    system,
)
from app.api import backup as backup_api  # noqa: E402

if os.environ.get("TC_TEST_NO_NETWORK") == "1":
    from app.api import e2e  # noqa: E402
from app.autopilot.api import router as autopilot_router  # noqa: E402
from app.orchestration.api import router as orchestrator_router  # noqa: E402
from app.documentary.api import router as documentary_router  # noqa: E402
from app.documentary.block_review.api import router as block_review_router  # noqa: E402
from app.documentary.block_review.host_api import router as host_voice_review_router  # noqa: E402
from app.documentary.block_review.clip_api import router as clip_voice_review_router  # noqa: E402
from app.documentary.block_review.opening_api import router as opening_voice_review_router  # noqa: E402
from app.documentary.block_review.drama_api import router as drama_voice_review_router  # noqa: E402
from app.covers.api import router as covers_router  # noqa: E402
from app.covers.text_api import router as cover_texts_router  # noqa: E402
from app.covers.persian_review_api import router as persian_review_router  # noqa: E402
from app.covers.variants_api import router as cover_variants_router  # noqa: E402
from app.tags.api import router as tags_router  # noqa: E402
from app.documentary.youtube_chapters_api import router as youtube_chapters_router  # noqa: E402
from app.documentary.youtube_description_api import router as youtube_description_router  # noqa: E402
from app.documentary.opening_api import router as opening_router  # noqa: E402
from app.documentary.detective.api import router as detective_router  # noqa: E402
from app.documentary.drawing.api import router as drawing_router  # noqa: E402
from app.documentary.monitoring import router as monitoring_router  # noqa: E402
from app.documentary.mvp.api import router as mvp_router  # noqa: E402
from app.documentary.studio_api import router as studio_router  # noqa: E402
from app.lifecycle.api import router as lifecycle_router  # noqa: E402
from app.longform.api import router as longform_router  # noqa: E402
from app.naming.api import router as naming_router  # noqa: E402
from app.meta_publishing.api import router as meta_publishing_router  # noqa: E402
from app.meta_publishing.facebook_api import router as facebook_publishing_router  # noqa: E402
from app.publishing.api import router as publishing_router  # noqa: E402
from app.publishing.intelligence.api import router as publishing_intelligence_router  # noqa: E402
from app.youtube_publishing.api import router as youtube_publishing_router  # noqa: E402
from app.shortform.api import router as shortform_router  # noqa: E402
from app.shortform.closing_api import router as closing_router  # noqa: E402
from app.shortform.clips_api import router as short_clips_router  # noqa: E402
from app.costs.api import router as cost_dashboard_router  # noqa: E402
from app.thumbnails.api import router as thumbnail_router  # noqa: E402

# The stage routers first (same precedence as before the split), then the case-level API.
for _router in (
    *( (e2e.router,) if os.environ.get("TC_TEST_NO_NETWORK") == "1" else () ),
    background_jobs.router,
    documentary_router,
    detective_router,
    drawing_router,
    monitoring_router,
    mvp_router,
    lifecycle_router,
        longform_router,
        naming_router,
    thumbnail_router,
    studio_router,
    shortform_router,
    closing_router,
    short_clips_router,
    meta_publishing_router,
    facebook_publishing_router,
    publishing_router,
    publishing_intelligence_router,
    youtube_publishing_router,
    autopilot_router,
    orchestrator_router,
    block_review_router,
    host_voice_review_router,
    drama_voice_review_router,
    opening_voice_review_router,
    clip_voice_review_router,
    covers_router,
    cover_variants_router,
    cover_texts_router,
    persian_review_router,
    tags_router,
    youtube_chapters_router,
    youtube_description_router,
    opening_router,
    system.router,
    costs.router,
    cost_dashboard_router,
    controls.router,
    outfit_library.router,
    discovery.router,
    cases.router,
    research.router,
    stories.router,
    language_pipeline.router,
    story_plans.router,
    ops.router,
    backup_api.router,
):
    app.include_router(_router)

from app.core import security  # noqa: E402

app.include_router(security.router)
# Added first = inside CORS, so even a 401 carries the CORS headers the browser needs to read it.
app.add_middleware(security.SecurityMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=sorted(security.allowed_origins()),
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)
# Last added = outermost: the request id and the access log cover everything, security answers included.
app.add_middleware(observability.RequestContextMiddleware)
