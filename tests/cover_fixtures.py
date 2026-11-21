"""Covers for the publishing tests: a cover made in the three-shape style and approved, with a real picture file of the right shape (the only kind of cover that publishes)."""

from pathlib import Path

from PIL import Image

from app.db.models import CoverVariant


def approved_cover(db, case_id: int, language: str, key: str, folder: Path, *, status: str = "approved", with_file: bool = True) -> CoverVariant:
    """The approved cover of a key: the 16:9 film shape for "long", the 9:16 reel shape for a Short. `with_file=False` leaves its picture missing."""
    shape = "film" if key == "long" else "reel"
    newest = db.query(CoverVariant).filter_by(case_id=case_id, language=language, cover_key=key, shape=shape).order_by(CoverVariant.version.desc()).first()
    version = (newest.version if newest else 0) + 1
    size = (64, 36) if key == "long" else (36, 64)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"tri_{key}_{shape}_v{version}.jpg"
    if with_file:
        Image.new("RGB", size, (30, 60, 90)).save(path)
    else:
        path.unlink(missing_ok=True)
    row = CoverVariant(case_id=case_id, language=language, cover_key=key, shape=shape, version=version, status=status, title="t", highlight="h", subject_name="", file_path=str(path), file_hash="abc",
                       width=size[0], height=size[1], elements_json="{}", problems_json="[]", evidence_json="{}", approved_by="owner" if status == "approved" else None)
    db.add(row)
    db.commit()
    return row


def remove_covers(db, case_id: int, key: str | None = None) -> None:
    query = db.query(CoverVariant).filter(CoverVariant.case_id == case_id)
    if key is not None:
        query = query.filter(CoverVariant.cover_key == key)
    query.delete(synchronize_session=False)
    db.commit()
