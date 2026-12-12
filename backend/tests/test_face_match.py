"""
Face matching with mixed templates: face-api.js (128-d, browser) + ArcFace
(512-d, server) fused when both are available, a single model otherwise;
accounts registered before ArcFace keep working.
"""
import asyncio
import math
import uuid
from types import SimpleNamespace

from app.core import face_match as FM
from app.repositories import biometric_repo


def unit(seed, dim):
    v = [math.sin(seed * 7.1 + k * 1.3) for k in range(dim)]
    n = math.sqrt(sum(x * x for x in v))
    return [x / n for x in v]


def at_distance(base, d, seed=3):
    """A vector exactly L2 distance d from base."""
    u = unit(seed, len(base))
    return [b + d * x for b, x in zip(base, u)]


def at_cosine(base, c, seed=5):
    """A unit vector with cosine similarity c to the unit vector base."""
    o = unit(seed, len(base))
    dot = sum(a * b for a, b in zip(o, base))
    o = [x - dot * b for x, b in zip(o, base)]                 # orthogonal to base
    n = math.sqrt(sum(x * x for x in o))
    o = [x / n for x in o]
    s = math.sqrt(1 - c * c)
    return [c * b + s * x for b, x in zip(base, o)]


FA_ME = [0.05 * math.sin(k) for k in range(128)]             # face-api descriptor (L2 space)
ARC_ME = unit(1, 512)
BOTH = FM.merge_templates([FA_ME], [ARC_ME])


def test_helpers_produce_the_requested_scores():
    assert abs(FM.l2(at_distance(FA_ME, 0.45), FA_ME) - 0.45) < 1e-9
    assert abs(FM.cosine(at_cosine(ARC_ME, 0.6), ARC_ME) - 0.6) < 1e-9


def test_vectors_are_separated_by_kind():
    assert len(FM.faceapi_vectors(BOTH)) == 1 and len(FM.arcface_vectors(BOTH)) == 1
    assert FM.has_arcface(BOTH) and not FM.has_arcface([FA_ME])


def test_fusion_accepts_a_typical_genuine_check():
    r = FM.compare(BOTH, live_faceapi=at_distance(FA_ME, 0.45), live_arcface=at_cosine(ARC_ME, 0.5))
    assert r.method == "fusion" and r.match is True


def test_fusion_rejects_a_typical_impostor():
    # Impostor averages on LFW: face-api distance ~0.82, ArcFace cosine ~0.04
    r = FM.compare(BOTH, live_faceapi=at_distance(FA_ME, 0.82), live_arcface=at_cosine(ARC_ME, 0.04))
    assert r.method == "fusion" and r.match is False


def test_fusion_rescues_a_genuine_face_api_alone_would_reject():
    # Bad lighting: face-api distance 0.52 (> 0.48 alone = reject), ArcFace clearly the same person
    assert FM.compare([FA_ME], live_faceapi=at_distance(FA_ME, 0.52)).match is False
    r = FM.compare(BOTH, live_faceapi=at_distance(FA_ME, 0.52), live_arcface=at_cosine(ARC_ME, 0.6))
    assert r.method == "fusion" and r.match is True


def test_fusion_vetoes_a_lookalike_face_api_alone_would_accept():
    # Lookalike: face-api distance 0.47 (< 0.48 alone = accept), ArcFace says different person
    assert FM.compare([FA_ME], live_faceapi=at_distance(FA_ME, 0.47)).match is True
    r = FM.compare(BOTH, live_faceapi=at_distance(FA_ME, 0.47), live_arcface=at_cosine(ARC_ME, 0.0))
    assert r.method == "fusion" and r.match is False


def test_fusion_constants_reproduce_the_lfw_threshold():
    # At the impostor means both z-scores are 0; the threshold sits ~2.9 SD above
    assert abs(FM.fusion_score(0.820292, 0.040987)) < 1e-6
    assert 2.5 < FM.FUSION_THRESHOLD < 3.5


def test_arcface_only_when_face_api_is_missing():
    r = FM.compare([ARC_ME], live_arcface=at_cosine(ARC_ME, 0.6))
    assert r.method == "arcface" and r.match is True


def test_old_faceapi_only_account_still_works():
    same = FM.compare([FA_ME], live_faceapi=at_distance(FA_ME, 0.3), live_arcface=ARC_ME)
    assert same.method == "faceapi" and same.match is True
    assert FM.compare([FA_ME], live_faceapi=at_distance(FA_ME, 0.9)).match is False


def test_nothing_comparable_is_not_a_mismatch():
    res = FM.compare([ARC_ME], live_faceapi=FA_ME)              # ArcFace-only template, face-api probe
    assert res.match is None and res.method == "none"


def test_old_distance_function_no_longer_truncates_arcface_vectors():
    # A 512-d vector used to be cut to its first 128 numbers and compared as face-api.
    assert biometric_repo.compute_min_face_distance(FA_ME, [ARC_ME]) == 1.0
    assert biometric_repo.compute_min_face_distance(FA_ME, [ARC_ME, FA_ME]) < 1e-9


def _profile(face_embedding):
    return SimpleNamespace(face_embedding=face_embedding, face_registered=True, voice_embedding=None,
                           face_verify_pass=0, voice_verify_pass=0, face_mismatch_count=0, voice_mismatch_count=0,
                           face_mismatch_streak=0, voice_mismatch_streak=0, fraud_flags=0, flag_reasons=[],
                           fraud_status="clean", interview_flagged=False)


def _run(monkeypatch, profile, owner_face=None, **kw):
    async def get_profile(db, sid):
        return profile

    async def get_session(db, sid):
        return SimpleNamespace(owner_id=uuid.uuid4())

    async def get_user(db, uid):
        return SimpleNamespace(face_embedding=owner_face, voice_embedding=None)

    from app.repositories import session_repo, user_repo
    monkeypatch.setattr(biometric_repo, "get_profile", get_profile)
    monkeypatch.setattr(session_repo, "get_session", get_session)
    monkeypatch.setattr(user_repo, "get_user_by_id", get_user)

    class DB:
        async def flush(self): pass
        async def refresh(self, o): pass

    return asyncio.run(biometric_repo.record_interview_verification(DB(), uuid.uuid4(), voice_embedding=None, **kw))


def test_interview_check_uses_fusion(monkeypatch):
    p = _profile(BOTH)
    face_match, *_ = _run(monkeypatch, p, face_embedding=at_distance(FA_ME, 0.47), face_arcface=at_cosine(ARC_ME, 0.0))
    assert face_match is False and p.face_mismatch_streak == 1


def test_session_picks_up_owner_reregistered_with_arcface(monkeypatch):
    p = _profile([FA_ME])                                       # copied before re-registration
    face_match, *_ = _run(monkeypatch, p, owner_face=BOTH, face_embedding=at_distance(FA_ME, 0.45),
                          face_arcface=at_cosine(ARC_ME, 0.5))
    assert face_match is True and FM.has_arcface(p.face_embedding)


def test_uncomparable_check_does_not_count_as_mismatch(monkeypatch):
    p = _profile([ARC_ME])
    face_match, *_ = _run(monkeypatch, p, owner_face=None, face_embedding=FA_ME, face_arcface=None)
    assert face_match is None and p.face_mismatch_streak == 0 and p.fraud_flags == 0


def test_arcface_unavailable_falls_back_quietly():
    from app.core import arcface
    crop = SimpleNamespace(image="data:image/jpeg;base64,AAAA", landmarks=[[0, 0]] * 5)
    original = arcface._available
    try:
        arcface._available = False
        assert asyncio.run(arcface.embed_crop(crop)) is None
    finally:
        arcface._available = original
