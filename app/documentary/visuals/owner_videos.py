"""Videos the owner names for a case: each becomes a film candidate (under the true-crime allowance, with its credit on screen)
and goes through the same download, cutting and description as any footage. The owner's choice is the stored evidence."""

from __future__ import annotations

import asyncio
import re

from sqlalchemy.orm import Session

from app.db.models import Case, VideoSource
from app.documentary.visuals import youtube_clips as YC
from app.services.video_rights import FILM_CANDIDATE, TRUE_CRIME_CHANNEL

VIDEO_ID = re.compile(r"(?:v=|youtu\.be/|/shorts/)([\w-]{11})")


class OwnerVideoError(ValueError):
    """The link is not a YouTube video that can be read."""


def video_id_of(url: str) -> str:
    found = VIDEO_ID.search(url or "")
    if not YC.is_youtube(url) or not found:
        raise OwnerVideoError(f"not a YouTube video link: {url}")
    return found.group(1)


def read_details(url: str) -> dict:
    """What YouTube says about the video (no download)."""
    import yt_dlp

    with yt_dlp.YoutubeDL({"quiet": True, "no_warnings": True, "skip_download": True, "noplaylist": True}) as ydl:
        return ydl.extract_info(url, download=False)


def _published(details: dict) -> str | None:
    day = str(details.get("upload_date") or "")
    return f"{day[:4]}-{day[4:6]}-{day[6:8]}" if len(day) == 8 else None


async def add(db: Session, case: Case, urls: list[str], reader=read_details) -> list[VideoSource]:
    """Stores each video as a film candidate of the case (an existing row of the same video is changed to one)."""
    rows = []
    for url in urls:
        video_id = video_id_of(url)
        details = await asyncio.to_thread(reader, url)
        channel = details.get("channel") or details.get("uploader")
        fields = {"url": f"https://www.youtube.com/watch?v={video_id}", "title": (details.get("title") or "")[:1000], "channel_name": channel,
                  "channel_url": details.get("channel_url"), "description": details.get("description"), "published_at": _published(details),
                  "duration_seconds": int(details["duration"]) if details.get("duration") else None, "discovery_query": "chosen by the owner",
                  "use": FILM_CANDIDATE, "rights_status": "editorial_review_required", "source_class": TRUE_CRIME_CHANNEL,
                  "use_reason": "the owner chose this video for the film", "class_evidence": "the owner named this video for the case",
                  "attribution_text": f"{details.get('title') or 'Video'} / {channel}"}
        row = db.query(VideoSource).filter_by(case_id=case.id, video_id=video_id).first()
        if row is None:
            row = VideoSource(case_id=case.id, video_id=video_id, platform="youtube", classification="unknown", transcript_status="discovered", **fields)
            db.add(row)
        else:
            for key, value in fields.items():
                setattr(row, key, value)
        db.commit()
        rows.append(row)
    return rows
