"""Read-only: the live state of the published full YouTube films of cases (videos.list, 1 quota unit per film) with the application's own stored state, written as the rollback record.

    PYTHONPATH=. .venv/bin/python scripts/title_refresh_record.py OUT.json 442 443 444 445 446

Per film: the live title, description, tags, language, category and thumbnail URLs (and the downloaded live thumbnail file with its sha256), and the stored publication caption, metadata, cover file and hash.
Nothing is changed on YouTube or in the database."""

from __future__ import annotations

import asyncio
import hashlib
import json
import sys
from pathlib import Path

import httpx

from app.db.base import SessionLocal
from app.db.models import CoverVariant, Publication
from app.documentary import storage
from app.youtube_publishing.channels import YouTubeChannels
from app.youtube_publishing.client import YouTubeClient, YouTubeError
from app.youtube_publishing.oauth import OAuthError

LANGUAGES = ("en", "de", "ar", "es", "it", "fr", "pt", "tr")


async def thumbnail_file(url: str, target: Path) -> dict:
    async with httpx.AsyncClient(timeout=60) as http:
        response = await http.get(url)
    response.raise_for_status()
    target.write_bytes(response.content)
    return {"path": str(target), "sha256": hashlib.sha256(response.content).hexdigest(), "bytes": len(response.content)}


async def main(out: Path, case_ids: list[int]) -> dict:
    record: dict = {"films": [], "units_used": 0, "errors": []}
    with SessionLocal() as db:
        channels = YouTubeChannels(db)
        pubs = (db.query(Publication).filter(Publication.platform == "youtube", Publication.kind == "film", Publication.status == "published", Publication.case_id.in_(case_ids),
                                             Publication.language.in_(LANGUAGES)).order_by(Publication.case_id, Publication.language).all())
        for pub in pubs:
            oauth = channels.oauth(pub.language)
            try:
                status = oauth.status()
                video = await YouTubeClient(oauth).video(pub.remote_id)
            except (YouTubeError, OAuthError) as exc:
                record["errors"].append({"publication": pub.id, "case": pub.case_id, "language": pub.language, "video": pub.remote_id, "error": oauth.tokens.redact(str(exc))})
                continue
            record["units_used"] += 1
            snippet = video["snippet"]
            thumbs = snippet.get("thumbnails") or {}
            best = thumbs.get("maxres") or thumbs.get("standard") or thumbs.get("high") or {}
            cover = db.get(CoverVariant, int(pub.cover_ref.split(":")[1])) if (pub.cover_ref or "").startswith("film:") else None
            live_file = await thumbnail_file(best["url"], out.parent / "old_thumbs" / f"{pub.remote_id}.jpg") if best.get("url") else None
            record["films"].append({
                "publication": pub.id, "case": pub.case_id, "language": pub.language, "video_id": pub.remote_id, "channel_id": snippet.get("channelId"), "channel_title": snippet.get("channelTitle"),
                "scopes": status.get("scopes"), "privacy": (video.get("status") or {}).get("privacyStatus"),
                "live": {"title": snippet.get("title"), "description": snippet.get("description"), "tags": snippet.get("tags") or [], "defaultLanguage": snippet.get("defaultLanguage"),
                         "categoryId": snippet.get("categoryId"), "thumbnails": {k: v.get("url") for k, v in thumbs.items()}, "thumbnail_file": live_file},
                "stored": {"caption": pub.caption, "metadata_json": json.loads(pub.metadata_json or "{}"), "cover_ref": pub.cover_ref,
                           "cover_file": cover.file_path if cover else None, "cover_file_hash": cover.file_hash if cover else None, "cover_status": cover.status if cover else None,
                           "cover_title": cover.title if cover else None}})
    out.write_text(json.dumps(record, ensure_ascii=False, indent=1))
    return record


if __name__ == "__main__":
    result = asyncio.run(main(Path(sys.argv[1]), [int(a) for a in sys.argv[2:]]))
    print(json.dumps({"films": len(result["films"]), "units_used": result["units_used"], "errors": result["errors"]}, ensure_ascii=False, indent=1))
