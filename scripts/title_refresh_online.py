"""Put the refreshed title, description, tags and cover on published YouTube films (owner order 2026-12-10), one film after the other, reading each back.

    PYTHONPATH=. .venv/bin/python scripts/title_refresh_online.py PLAN.json COVERS.json RECORD.json LOG.jsonl [--go | --verify] [--read-attempts 5] [--read-pause 10] [--films 442:en 442:de ...] [--limit N]

PLAN.json: [{publication, case, language, video_id, title, caption, tags}] (the texts to send); COVERS.json: [{case, language, new_variant}] (the rendered cover versions); RECORD.json: the rollback record of
`title_refresh_record.py`. Without --go nothing is changed on YouTube: it only checks. For each film: the live video must still be what the record holds (else stop); the new cover version is approved; `update_metadata`
(title, description, tags in one videos.update, with the PolicyEvent `youtube_metadata_updated` holding before and after) and `replace_thumbnail` follow; the video is read back and its title, description, tags and
thumbnail are compared. It stops at the first mismatch or error. Quota: units are booked in `youtube_quota_ledger` (videos.update 50, thumbnails.set 50, videos.list 1 each) and the run stops before the share of the
daily pool given by --max-share (default 0.7) is passed."""

from __future__ import annotations

import asyncio
import hashlib
import json
import sys
from datetime import datetime, time
from io import BytesIO
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
import numpy as np
from PIL import Image

from app.core.ai_config import ai_config
from app.covers import variants as V
from app.db.base import SessionLocal
from app.db.models import Publication, YoutubeQuotaLedger
from app.documentary import storage
from app.identity.titles import get_identity
from app.youtube_publishing.readback import settled
from app.youtube_publishing.uploader import Refused, YouTubeUploader, compose_description

UNITS = {"videos.list": 1, "videos.update": 50, "thumbnails.set": 50}
STOP = RuntimeError


def book(db, case_id: int, endpoint: str) -> None:
    db.add(YoutubeQuotaLedger(case_id=case_id, endpoint=endpoint, units=UNITS[endpoint], stage="title_refresh"))
    db.commit()


def used_today(db) -> int:
    pacific = ZoneInfo("America/Los_Angeles")
    start = datetime.combine(datetime.now(pacific).date(), time.min, pacific)
    return sum(r.units for r in db.query(YoutubeQuotaLedger).filter(YoutubeQuotaLedger.created_at >= start).all())


def small(image: Image.Image) -> np.ndarray:
    return np.asarray(image.convert("L").resize((320, 180)), dtype=np.float32)


async def thumbnail_of(video: dict) -> tuple[bytes, str]:
    thumbs = video["snippet"].get("thumbnails") or {}
    url = (thumbs.get("maxres") or thumbs.get("standard") or thumbs.get("high") or {})["url"]
    async with httpx.AsyncClient(timeout=60) as http:
        response = await http.get(url)
    response.raise_for_status()
    return response.content, url


async def refresh_one(db, entry: dict, record: dict, cover: dict, go: bool, max_units: int, attempts: int, pause: float, verify: bool = False) -> dict:
    pub = db.get(Publication, entry["publication"])
    if pub is None or pub.remote_id != entry["video_id"] or pub.language != entry["language"] or pub.case_id != entry["case"] or pub.kind != "film" or pub.status != "published":
        raise STOP(f"publication {entry['publication']} is not the published {entry['case']} {entry['language']} film {entry['video_id']}")
    before = next(f for f in record["films"] if f["publication"] == pub.id)
    uploader = YouTubeUploader.for_publication(db, pub.id)
    session = uploader.session_of(pub.id)
    if session is None or session.remote_video_id != entry["video_id"]:
        raise STOP("the upload session names another video than the publication")
    if used_today(db) + 103 > max_units:
        raise STOP(f"the day's quota share is used up ({used_today(db)} of {max_units} units)")
    live = await uploader.client.video(entry["video_id"])
    book(db, pub.case_id, "videos.list")
    snippet = live["snippet"]
    if verify:
        new_cover = db.get(V.CoverVariant, cover["new_variant"])
        if new_cover is None or new_cover.status != "approved" or new_cover.title != entry["cover_text"]:
            raise STOP("the planned cover version is not approved for this film")
        return {"case": pub.case_id, "language": pub.language, "video_id": pub.remote_id, "verify_only": True, "new_title": entry["title"], **await read_back(db, uploader, pub, entry, before, snippet, new_cover, attempts, pause)}
    if snippet.get("channelId") != before["channel_id"] or snippet["title"] != before["live"]["title"] or snippet["description"] != before["live"]["description"] or sorted(snippet.get("tags") or []) != sorted(before["live"]["tags"]):
        raise STOP("the live video is not what the rollback record holds (changed since the record, or a wrong video)")
    result = {"case": pub.case_id, "language": pub.language, "video_id": pub.remote_id, "go": go, "old_title": snippet["title"], "new_title": entry["title"]}
    if not go:
        return {**result, "checked_only": True}
    new_cover = db.get(V.CoverVariant, cover["new_variant"])
    if new_cover is None or new_cover.status not in ("proposed", "approved") or new_cover.case_id != pub.case_id or new_cover.language != pub.language or new_cover.title != entry["cover_text"]:
        raise STOP("the new cover version is not the one planned for this film")
    if new_cover.status == "proposed":
        V.approve(db, new_cover.id, actor="owner order 2026-12-10", acknowledge_rights=True)
    changed = await uploader.update_metadata(pub.id, title=entry["title"], caption=entry["caption"], tags=entry["tags"])
    book(db, pub.case_id, "videos.update")
    await uploader.replace_thumbnail(pub.id)
    book(db, pub.case_id, "thumbnails.set")
    expected_description = compose_description(db.get(Publication, pub.id))
    ident = get_identity(db, pub.case_id, pub.language)
    if ident is not None:
        ident.published_title = entry["title"]
        db.commit()
    return {**result, **await read_back(db, uploader, pub, entry, before, snippet, new_cover, attempts, pause), "event_before": changed["before"]["title"]}


async def read_back(db, uploader, pub, entry: dict, before: dict, old_snippet: dict, new_cover, attempts: int, pause: float) -> dict:
    """Compare the live video with what was sent (title, description, tags, language, category) and its thumbnail with the new cover; stale reads are repeated (`settled`)."""
    expected_description = compose_description(db.get(Publication, pub.id))
    cover_small = small(Image.open(storage.resolve(new_cover.file_path)))
    old_live = small(Image.open(before["live"]["thumbnail_file"]["path"]))
    seen: dict = {}

    async def check(video: dict) -> dict[str, bool]:
        snippet = video["snippet"]
        content, url = await thumbnail_of(video)
        shown = small(Image.open(BytesIO(content)))
        seen["thumbnail"] = {"url": url, "bytes": len(content), "sha256": hashlib.sha256(content).hexdigest(), "mse_to_new_cover": round(float(np.mean((shown - cover_small) ** 2)), 1),
                             "mse_to_old_thumbnail": round(float(np.mean((shown - old_live) ** 2)), 1)}
        return {"title": snippet["title"] == entry["title"], "description": snippet["description"].strip() == expected_description.strip(), "tags": sorted(snippet.get("tags") or []) == sorted(entry["tags"]),
                "language_kept": snippet.get("defaultLanguage") == old_snippet.get("defaultLanguage") and snippet.get("categoryId") == old_snippet.get("categoryId"),
                "thumbnail": seen["thumbnail"]["mse_to_new_cover"] < 25 and seen["thumbnail"]["mse_to_old_thumbnail"] > 100}

    _, matches, reads = await settled(lambda: uploader.client.video(entry["video_id"]), check, attempts=attempts, pause=pause, on_read=lambda: book(db, pub.case_id, "videos.list"))
    return {"matches": matches, "thumbnail": seen["thumbnail"], "reads": reads, "all_ok": all(matches.values())}


async def main(args: list[str]) -> int:
    go = "--go" in args
    verify = "--verify" in args
    attempts = int(args[args.index("--read-attempts") + 1]) if "--read-attempts" in args else 5
    pause = float(args[args.index("--read-pause") + 1]) if "--read-pause" in args else 10
    limit = int(args[args.index("--limit") + 1]) if "--limit" in args else None
    share = float(args[args.index("--max-share") + 1]) if "--max-share" in args else 0.7
    wanted = set(args[args.index("--films") + 1:]) if "--films" in args else None
    positional = [a for a in args if not a.startswith("--") and (wanted is None or a not in wanted) and a not in (str(limit), str(share), str(attempts), str(pause))]
    plan, covers, record = (json.loads(Path(p).read_text()) for p in positional[:3])
    log = Path(positional[3])
    done = {(json.loads(line)["case"], json.loads(line)["language"]) for line in log.read_text().splitlines() if line.strip() and json.loads(line).get("all_ok")} if log.exists() else set()
    cover_of = {(c["case"], c["language"]): c for c in covers}
    max_units = int(ai_config.youtube_data_api.daily_quota_units * share)
    count = 0
    with SessionLocal() as db:
        for entry in plan:
            key = (entry["case"], entry["language"])
            if (wanted is not None and f"{key[0]}:{key[1]}" not in wanted) or (key in done and not verify):
                continue
            if limit is not None and count >= limit:
                break
            try:
                result = await refresh_one(db, entry, record, cover_of[key], go, max_units, attempts, pause, verify)
            except (STOP, Refused, KeyError) as exc:
                print(json.dumps({"case": key[0], "language": key[1], "stopped": f"{type(exc).__name__}: {exc}"}, ensure_ascii=False))
                return 1
            with log.open("a") as f:
                f.write(json.dumps(result, ensure_ascii=False) + "\n")
            print(json.dumps(result, ensure_ascii=False))
            count += 1
            if (go or verify) and not result["all_ok"]:
                print("STOP: a read-back did not match")
                return 2
    print(json.dumps({"films": count, "units_used_today": used_today(SessionLocal()), "max_units": max_units}))
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main(sys.argv[1:])))
