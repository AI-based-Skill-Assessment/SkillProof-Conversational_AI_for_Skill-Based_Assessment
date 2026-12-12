"""
app/core/face_match.py
One place that decides "is this the registered face?" for every endpoint.

A registered face template is a list of vectors that may hold both kinds:
  * face-api.js descriptors (128 numbers, computed in the browser), and
  * ArcFace embeddings (512 numbers, computed on the server from a face crop).

Decision rule, in order of preference:
  fusion   both kinds on both sides: combined score (below)
  arcface  only ArcFace is comparable
  faceapi  only face-api.js is comparable — exactly the old rule, so accounts
           registered before ArcFace keep working and gain ArcFace the next time
           they register their face.

Why fusion (LFW View-2, the same 5933 pairs, app pipelines; see
docs/paper/benchmark/FACE_FUSION_RESULTS.md):
                        10-fold acc   EER     FRR @ FAR 0.1%
  face-api.js           97.08%        3.57%   13.33%
  ArcFace               96.51%        4.58%   13.30%
  fusion (w = 0.7)      97.51%        3.33%    7.37%
ArcFace alone is NOT better than face-api.js here; combining them is, mostly
at strict operating points. The old face-api rule (distance < 0.48) gave
FAR 0.00% / FRR 34.31% on these pairs; the fusion threshold below gives
FAR 0.07% / FRR 7.37%. LFW photos are not webcam frames: re-check on study
data (ArcFace probes are logged as modality "face_arc" with RESEARCH_LOGGING).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import List, Optional, Sequence

FACEAPI_MAX_DISTANCE = 0.48      # face-api.js alone: same person when L2 distance < 0.48
ARCFACE_MIN_SIMILARITY = 0.40    # ArcFace alone: cosine >= 0.40 (LFW: FAR 0.03%, FRR 15.2%)

# Fusion: s = w * z(face-api score) + (1 - w) * z(ArcFace score), where the
# face-api score is -L2 distance, the ArcFace score is cosine similarity, and
# z() subtracts the impostor mean and divides by the impostor SD (all from LFW).
FUSION_WEIGHT = 0.7              # chosen on training folds in 7 of 10 LFW folds
FUSION_Z_FACEAPI = (-0.820292, 0.088206)
FUSION_Z_ARCFACE = (0.040987, 0.096622)
FUSION_THRESHOLD = 2.8631        # FAR 0.1% target on LFW (measured FAR 0.07%, FRR 7.37%)


@dataclass
class FaceComparison:
    match: Optional[bool]    # None = nothing comparable (no template of the same kind)
    method: str              # "fusion" | "arcface" | "faceapi" | "none"
    score: float             # fused z-score (fusion), cosine (arcface) or L2 distance (faceapi)
    confidence: float        # 0..1 for display


def _vectors(data, dim_min: int, dim_max: int) -> List[List[float]]:
    out: List[List[float]] = []

    def walk(item):
        if not isinstance(item, (list, tuple)) or not item:
            return
        if isinstance(item[0], (int, float)) and not isinstance(item[0], bool):
            if dim_min <= len(item) <= dim_max:
                out.append([float(x) for x in item])
        else:
            for sub in item:
                walk(sub)

    walk(data)
    return out


def faceapi_vectors(data) -> List[List[float]]:
    return _vectors(data, 64, 128)


def arcface_vectors(data) -> List[List[float]]:
    return _vectors(data, 512, 512)


def has_arcface(template) -> bool:
    return bool(arcface_vectors(template))


def cosine(a: Sequence[float], b: Sequence[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


def l2(a: Sequence[float], b: Sequence[float]) -> float:
    return math.sqrt(sum((x - y) ** 2 for x, y in zip(a, b)))


def merge_templates(faceapi: Optional[list], arcface: Optional[list]) -> Optional[list]:
    """Store both kinds in one list: [face-api poses..., ArcFace poses...]."""
    merged = faceapi_vectors(faceapi or []) + arcface_vectors(arcface or [])
    return merged or None


def fusion_score(distance: float, similarity: float) -> float:
    zf = (-distance - FUSION_Z_FACEAPI[0]) / FUSION_Z_FACEAPI[1]
    za = (similarity - FUSION_Z_ARCFACE[0]) / FUSION_Z_ARCFACE[1]
    return FUSION_WEIGHT * zf + (1 - FUSION_WEIGHT) * za


def compare(registered, live_faceapi=None, live_arcface=None) -> FaceComparison:
    reg_arc = arcface_vectors(registered)
    live_arc = arcface_vectors(live_arcface)
    sim = max(cosine(live_arc[0], r) for r in reg_arc) if (reg_arc and live_arc) else None

    reg_fa = faceapi_vectors(registered)
    live_fa = faceapi_vectors(live_faceapi)
    dist = None
    if reg_fa and live_fa:
        same_dim = [r for r in reg_fa if len(r) == len(live_fa[0])]
        if same_dim:
            dist = min(l2(live_fa[0], r) for r in same_dim)

    if sim is not None and dist is not None:
        s = fusion_score(dist, sim)
        match = s >= FUSION_THRESHOLD
        # Display only: 0.5 at the threshold, rising/falling with the margin
        conf = 1.0 / (1.0 + math.exp(-(s - FUSION_THRESHOLD)))
        return FaceComparison(match, "fusion", round(s, 4), round(min(0.99, max(0.01, conf)), 4))

    if sim is not None:
        match = sim >= ARCFACE_MIN_SIMILARITY
        conf = min(0.99, 0.6 + 0.4 * sim) if match else max(0.05, sim)
        return FaceComparison(match, "arcface", round(sim, 4), round(conf, 4))

    if dist is not None:
        match = dist < FACEAPI_MAX_DISTANCE
        # Same display formula the endpoints used before
        if match:
            conf = max(65, min(99, (1.0 - dist / 0.70) * 100)) / 100.0
        else:
            conf = max(10, min(45, (1.0 - dist) * 100)) / 100.0
        return FaceComparison(match, "faceapi", round(dist, 4), round(conf, 4))

    return FaceComparison(None, "none", 0.0, 0.0)
