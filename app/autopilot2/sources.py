"""The links the owner gives Autopilot2 for pictures, videos and audio: parsed from free text (one link per line, an optional category in front) and stored as the case's sources with their provenance. The picture
search reads the case's sources first (reliability order), and every YouTube link is also a film candidate of the case (`app/documentary/visuals/owner_videos.py`)."""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import urlparse

from sqlalchemy.orm import Session

from app.core.ai_config import ai_config
from app.db.models import Case, Source
from app.documentary.visuals import owner_videos as OV
from app.documentary.visuals import youtube_clips as YC

LINE = re.compile(r"^(?:(?P<category>[A-Za-z_]+)\s*(?:\||:\s)\s*)?(?P<url>https?://\S+)$")


class SourceError(ValueError):
    """A line of the owner's sources cannot be used; the message names the line."""


@dataclass(frozen=True)
class SourceLine:
    url: str
    category: str


def parse(text: str | None) -> list[SourceLine]:
    """`https://...`, `category | https://...` or `category: https://...` per line; a YouTube link without a category is a video, any other link gets the default category. A link given twice counts once."""
    cfg = ai_config.autopilot2
    found: dict[str, SourceLine] = {}
    for number, raw in enumerate((text or "").splitlines(), 1):
        line = raw.strip()
        if not line:
            continue
        match = LINE.match(line)
        if match is None:
            raise SourceError(f"line {number} is not a link (one http(s) link per line, optionally 'category | link'): {line[:80]}")
        url = match["url"].rstrip(".,;")
        if not urlparse(url).hostname:
            raise SourceError(f"line {number} has no host name: {url[:80]}")
        category = (match["category"] or (cfg.video_category if YC.is_youtube(url) else cfg.default_category)).lower()
        if category not in cfg.source_categories:
            raise SourceError(f"line {number}: unknown category {category!r}; use one of {', '.join(sorted(cfg.source_categories))}")
        found.setdefault(url, SourceLine(url, category))
    if len(found) > cfg.max_source_lines:
        raise SourceError(f"{len(found)} links; at most {cfg.max_source_lines} are taken")
    return list(found.values())


def is_video(line: SourceLine) -> bool:
    return line.category == ai_config.autopilot2.video_category and YC.is_youtube(line.url)


class OwnerSources:
    """Stores the owner's links for one case; a failed YouTube read is recorded on the source and reported, never hidden."""

    def __init__(self, db: Session, case: Case, video_reader=OV.read_details):
        self.db, self.case, self.video_reader = db, case, video_reader

    def _row(self, line: SourceLine) -> Source:
        cfg = ai_config.autopilot2
        parts = urlparse(line.url)
        host = (parts.hostname or "").removeprefix("www.")
        return Source(
            case_id=self.case.id, title=f"Owner source ({line.category}): {host}{parts.path}"[:1000], url=line.url,
            source_type=cfg.source_categories[line.category], publisher=host, reliability_score=cfg.owner_source_reliability,
            retrieval_method=cfg.retrieval_method, retrieval_notes=f"Given by the owner in Autopilot2 as {line.category}: first-priority source for pictures, videos and audio; the story is the owner's own.")

    async def save(self, lines: list[SourceLine]) -> dict:
        saved, videos, failed = 0, 0, []
        for line in lines:
            self.db.add(self._row(line))
            saved += 1
        self.db.commit()
        for line in (x for x in lines if is_video(x)):
            try:
                await OV.add(self.db, self.case, [line.url], self.video_reader)
                videos += 1
            except Exception as exc:  # noqa: BLE001 - yt-dlp raises many kinds; each one is shown to the owner
                self.db.rollback()
                failed.append({"url": line.url, "reason": f"{type(exc).__name__}: {exc}"[:300]})
                row = self.db.query(Source).filter_by(case_id=self.case.id, url=line.url).first()
                row.retrieval_notes = (row.retrieval_notes or "") + f" The video could not be read as a film candidate: {failed[-1]['reason']}"
                self.db.commit()
        return {"saved": saved, "videos_added": videos, "videos_failed": failed}


def owner_source_count(db: Session, case_id: int) -> int:
    return db.query(Source).filter(Source.case_id == case_id, Source.retrieval_method == ai_config.autopilot2.retrieval_method).count()
