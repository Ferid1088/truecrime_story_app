"""The host's face in an outfit image (a frame of the studio): found with OpenCV's YuNet detector (config covers.host_face); the studio's wall holds many small photographs of faces, so the host is the
largest face (and, among faces nearly as large, the one the detector is surest of)."""

from __future__ import annotations

import hashlib
from pathlib import Path

import cv2

from app.core.ai_config import ai_config
from app.documentary import storage


class HostFaceError(RuntimeError):
    pass


def _model() -> Path:
    cfg = ai_config.covers_settings().host_face
    path = storage.ROOT / cfg.face_model
    if not path.exists():
        raise HostFaceError(f"the face model {cfg.face_model} is missing: download it from {cfg.face_model_source}")
    if hashlib.sha256(path.read_bytes()).hexdigest() != cfg.face_model_sha256:
        raise HostFaceError(f"the face model {cfg.face_model} is not the one the configuration names")
    return path


def host_face(image: Path) -> tuple[float, float, float, float]:
    """(x, y, width, height) in pixels of the host's face in an outfit image."""
    cfg = ai_config.covers_settings().host_face
    frame = cv2.imread(str(image))
    if frame is None:
        raise HostFaceError(f"the outfit image {image} cannot be read")
    height, width = frame.shape[:2]
    found = cv2.FaceDetectorYN.create(str(_model()), "", (width, height), cfg.min_score, 0.3, 5000).detect(frame)[1]
    if found is None or len(found) == 0:
        raise HostFaceError(f"no face in the outfit image {image.name}")
    largest = max(f[2] * f[3] for f in found)
    near = [f for f in found if f[2] * f[3] >= cfg.host_area_share * largest]
    x, y, w, h = max(near, key=lambda f: f[14])[:4]
    return float(x), float(y), float(w), float(h)
