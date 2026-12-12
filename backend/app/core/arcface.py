"""
app/core/arcface.py
Server-side ArcFace face embeddings (512-d) from a browser-supplied face crop.

The browser already runs face-api.js, so it sends a small JPEG of the face
region plus face-api's 5 landmarks (eye centres, nose tip, mouth corners) in
that crop's pixel coordinates. Here the face is aligned to ArcFace's standard
112x112 template with a similarity transform, scaled to [-1, 1] and embedded.

Why this pipeline (LFW View-2, docs/paper/benchmark/FACE_FUSION_RESULTS.md):
the earlier server code (stretch to 640x480 + Haar crop, 90.9%) and DeepFace's
OpenCV detector (87.3%) cropped inconsistently. With this alignment ArcFace
reaches 96.5% — still not better than face-api.js (97.1%) on its own, but the
two combined (app/core/face_match.py) reach 97.5% and halve false rejections
at FAR 0.1%. The crop is used for the check and never stored.

Requires deepface + tensorflow (+ tf-keras) + opencv. is_available() is False
without them, and callers fall back to the face-api.js descriptor.
"""

from __future__ import annotations

import base64
import os
import threading
from typing import List, Optional, Sequence

# TensorFlow's oneDNN kernels made one ArcFace pass take 40-60 s instead of ~0.3 s
# on an Intel i5-1235U (hybrid P/E cores). Must be set before TensorFlow loads.
os.environ.setdefault("TF_ENABLE_ONEDNN_OPTS", "0")
os.environ.setdefault("TF_CPP_MIN_LOG_LEVEL", "2")

EMBEDDING_DIM = 512
# Standard ArcFace 112x112 alignment template (InsightFace), in this order:
# left eye, right eye, nose tip, left mouth corner, right mouth corner (image left/right).
TEMPLATE_112 = [
    (38.2946, 51.6963),
    (73.5318, 51.5014),
    (56.0252, 71.7366),
    (41.5493, 92.3655),
    (70.7299, 92.2041),
]
MAX_IMAGE_BYTES = 400_000      # a face crop is ~10-40 KB; refuse anything absurd

_model = None
_model_lock = threading.Lock()
_available: Optional[bool] = None


def is_available() -> bool:
    """True when deepface/tensorflow/opencv import and the model builds."""
    global _available
    if _available is None:
        try:
            _get_model()
            _available = True
        except Exception as exc:          # ImportError, missing weights, ...
            print(f"[ArcFace] unavailable, using face-api.js descriptors: {exc}")
            _available = False
    return _available


def _get_model():
    global _model
    if _model is None:
        with _model_lock:
            if _model is None:
                from deepface import DeepFace
                _model = DeepFace.build_model("ArcFace").model
    return _model


def decode_image(data: str):
    """data: URL or raw base64 JPEG/PNG -> BGR ndarray."""
    import cv2
    import numpy as np
    if "," in data[:100]:
        data = data.split(",", 1)[1]
    raw = base64.b64decode(data, validate=False)
    if len(raw) > MAX_IMAGE_BYTES:
        raise ValueError("Face image is too large.")
    img = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError("Face image could not be decoded.")
    return img


def align(img_bgr, five: Sequence[Sequence[float]]):
    """Warp the face so its 5 landmarks land on the ArcFace template; returns 112x112 BGR."""
    import cv2
    import numpy as np
    src = np.asarray(five, dtype=np.float32).reshape(5, 2)
    if not np.all(np.isfinite(src)):
        raise ValueError("Invalid face landmarks.")
    dst = np.asarray(TEMPLATE_112, dtype=np.float32)
    m, _ = cv2.estimateAffinePartial2D(src, dst, method=cv2.LMEDS)
    if m is None:
        raise ValueError("Could not align the face.")
    return cv2.warpAffine(img_bgr, m, (112, 112), borderValue=0.0)


_infer_lock = threading.Lock()


def embed_aligned(face_bgr_112) -> List[float]:
    x = (face_bgr_112[:, :, ::-1].astype("float32") - 127.5) / 128.0     # BGR -> RGB, [-1, 1]
    model = _get_model()
    with _infer_lock:                     # one inference at a time (~0.3 s on CPU)
        out = model(x[None], training=False).numpy()[0]
    return [float(v) for v in out]


async def embed_crop(crop) -> Optional[List[float]]:
    """Endpoint helper: FaceCrop -> ArcFace embedding, or None when ArcFace is
    unavailable or the crop is unusable. Runs off the event loop so a ~0.3 s
    inference never stalls other requests."""
    if crop is None:
        return None
    import asyncio
    if not await asyncio.to_thread(is_available):
        return None
    try:
        return await asyncio.to_thread(embed, crop.image, crop.landmarks)
    except Exception as exc:              # bad image / landmarks: fall back to face-api
        print(f"[ArcFace] crop skipped: {exc}")
        return None


def embed(image_b64: str, five: Sequence[Sequence[float]]) -> List[float]:
    """Browser face crop + its 5 landmarks -> 512-d ArcFace embedding."""
    return embed_aligned(align(decode_image(image_b64), five))


def is_arcface(vec) -> bool:
    return isinstance(vec, (list, tuple)) and len(vec) == EMBEDDING_DIM and not isinstance(vec[0], (list, tuple))
