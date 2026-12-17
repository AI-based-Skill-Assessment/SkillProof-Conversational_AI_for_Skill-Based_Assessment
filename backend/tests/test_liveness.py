"""
Liveness (anti-spoofing) challenge: a live person doing the requested actions
passes; a still photo, the wrong order, a reused or forged token, a too-fast or
frozen feed, or a face swap all fail.
"""
import asyncio
import random
import uuid
from types import SimpleNamespace

import pytest

from app.core import liveness as L

SECRET = "test-secret"


# ── Synthetic camera traces ───────────────────────────────────────────────────

def _trace(steps, fps=15, centre=0.50, ear=0.30, hold_frames=6):
    """Frames of a person who faces the camera, then does each step and returns."""
    dt = 1000 / fps
    frames = []

    def add(yaw, e, n):
        for _ in range(n):
            frames.append({"t": round(len(frames) * dt, 1), "yaw": yaw, "ear": e})

    add(centre, ear, 8)                       # settle, facing the camera
    for step in steps:
        if step == "turn_left":
            add(centre + 0.10, ear, 2)
            add(centre + 0.22, ear * 0.9, hold_frames)
            add(centre + 0.05, ear, 2)
        elif step == "turn_right":
            add(centre - 0.10, ear, 2)
            add(centre - 0.22, ear * 0.9, hold_frames)
            add(centre - 0.05, ear, 2)
        elif step == "blink":
            add(centre, ear * 0.5, 2)         # eyes closed for ~130 ms
        add(centre, ear, 6)                   # back to neutral
    return frames


def _samples(frames):
    return L.parse_samples(frames)


ME = [0.1] * 128


# ── Motion analysis ───────────────────────────────────────────────────────────

@pytest.mark.parametrize("steps", [
    ["turn_left", "turn_right", "blink"],
    ["blink", "turn_right", "turn_left"],
    ["turn_right", "blink", "turn_left"],
])
def test_live_person_doing_the_actions_passes(steps):
    res = L.evaluate_trace(steps, _samples(_trace(steps)))
    assert res.passed, res.reason
    assert res.completed_steps == steps


def test_still_photo_fails():
    frames = [{"t": i * 66.0, "yaw": 0.5, "ear": 0.3} for i in range(60)]
    res = L.evaluate_trace(["turn_left", "turn_right", "blink"], _samples(frames))
    assert not res.passed
    assert "turn your head to the left" in res.reason


def test_actions_in_the_wrong_order_fail():
    asked = ["turn_left", "turn_right", "blink"]
    done = ["turn_right", "turn_left", "blink"]
    res = L.evaluate_trace(asked, _samples(_trace(done)))
    assert not res.passed


def test_head_turn_is_not_mistaken_for_a_blink():
    # Eyes look narrow while turned, but there is no real blink
    frames = _trace(["turn_left", "turn_right"])
    for f in frames:
        if abs(f["yaw"] - 0.5) > 0.15:
            f["ear"] = 0.12
    res = L.evaluate_trace(["turn_left", "turn_right", "blink"], _samples(frames))
    assert not res.passed
    assert "blink" in res.reason


def test_long_eye_close_is_not_a_blink():
    frames = _trace(["turn_left", "turn_right"])
    t = frames[-1]["t"]
    for i in range(1, 40):                     # eyes shut for ~2.6 s
        frames.append({"t": t + i * 66.0, "yaw": 0.5, "ear": 0.1})
    frames.append({"t": t + 41 * 66.0, "yaw": 0.5, "ear": 0.3})
    res = L.evaluate_trace(["turn_left", "turn_right", "blink"], _samples(frames))
    assert not res.passed


def _blink_after_turns(blink_frames, fps=15, drift=0.0, ear=0.30, settle=8):
    """Turn left, turn right, settle (optionally drifted), then the given blink frames."""
    frames = _trace(["turn_left", "turn_right"], fps=fps)
    dt = 1000 / fps
    yaw = 0.5 + drift
    for _ in range(settle):
        frames.append({"t": round(frames[-1]["t"] + dt, 1), "yaw": yaw, "ear": ear})
    for e in blink_frames:
        frames.append({"t": round(frames[-1]["t"] + dt, 1), "yaw": yaw, "ear": e})
    for _ in range(6):
        frames.append({"t": round(frames[-1]["t"] + dt, 1), "yaw": yaw, "ear": ear})
    return frames


def test_partly_caught_blink_on_a_slow_camera_passes():
    # 4 fps camera catches only one half-closed frame (eyes at 76 % of open)
    res = L.evaluate_trace(["turn_left", "turn_right", "blink"],
                           _samples(_blink_after_turns([0.30 * 0.76], fps=4)))
    assert res.passed, res.reason


def test_slow_deliberate_blink_passes():
    # Eyes shut for about 1.5 s, as the on-screen hint asks
    res = L.evaluate_trace(["turn_left", "turn_right", "blink"],
                           _samples(_blink_after_turns([0.12] * 22)))
    assert res.passed, res.reason


def test_blink_counts_after_the_candidate_settles_slightly_off_centre():
    # After the turns the candidate rests a little to one side, with eyes
    # looking a bit narrower than at the start; they rest ~1.3 s, then blink
    res = L.evaluate_trace(["turn_left", "turn_right", "blink"],
                           _samples(_blink_after_turns([0.15, 0.15], drift=0.10, ear=0.26, settle=20)))
    assert res.passed, res.reason


def test_jitter_of_a_still_face_is_not_a_blink():
    rng = random.Random(7)
    noisy = [0.30 * (1 + rng.uniform(-0.06, 0.06)) for _ in range(60)]
    res = L.evaluate_trace(["turn_left", "turn_right", "blink"],
                           _samples(_blink_after_turns(noisy)))
    assert not res.passed
    assert "blink" in res.reason


def test_works_relative_to_the_candidates_own_centre():
    # Camera placed off to one side: the candidate's neutral yaw is 0.40
    steps = ["blink", "turn_left", "turn_right"]
    res = L.evaluate_trace(steps, _samples(_trace(steps, centre=0.40)))
    assert res.passed, res.reason


def test_impossibly_fast_sequence_fails():
    steps = ["turn_left", "turn_right", "blink"]
    frames = _trace(steps)
    for i, f in enumerate(frames):
        f["t"] = i * 5.0                       # 200 fps "camera" finishing in <0.3 s
    res = L.evaluate_trace(steps, _samples(frames))
    assert not res.passed
    assert "fast" in res.reason


def test_frozen_feed_fails():
    steps = ["turn_left", "turn_right", "blink"]
    frames = _trace(steps)
    for f in frames[20:]:
        f["t"] += 4000                         # 4-second gap mid-check
    res = L.evaluate_trace(steps, _samples(frames))
    assert not res.passed
    assert "froze" in res.reason


def test_malformed_traces_are_rejected():
    with pytest.raises(ValueError):
        L.parse_samples([{"t": 0, "yaw": 0.5, "ear": 0.3}] * 3)
    with pytest.raises(ValueError):
        L.parse_samples([{"t": i, "yaw": float("nan"), "ear": 0.3} for i in range(20)])
    with pytest.raises(ValueError):
        L.parse_samples([{"t": i, "yaw": 9.0, "ear": 0.3} for i in range(20)])


# ── Challenge tokens ──────────────────────────────────────────────────────────

def test_challenge_order_is_random_and_complete():
    orders = {tuple(L.issue_challenge("s", "u", SECRET, rng=random.Random(i))["steps"]) for i in range(30)}
    assert len(orders) > 1
    assert all(sorted(o) == sorted(L.ACTIONS) for o in orders)
    assert all("blink" not in o for o in orders)   # blink is switched off


def test_token_round_trip_and_single_use():
    used = L._UsedNonces()
    ch = L.issue_challenge("sess", "user", SECRET, now=1000)
    assert L.open_challenge(ch["challenge_token"], "sess", "user", SECRET, now=1010, used=used) == ch["steps"]
    with pytest.raises(L.ChallengeError, match="already used"):
        L.open_challenge(ch["challenge_token"], "sess", "user", SECRET, now=1011, used=used)


def test_expired_token_fails():
    ch = L.issue_challenge("sess", "user", SECRET, now=1000)
    with pytest.raises(L.ChallengeError, match="expired"):
        L.open_challenge(ch["challenge_token"], "sess", "user", SECRET, now=1000 + L.CHALLENGE_TTL_S + 1,
                         used=L._UsedNonces())


def test_token_for_another_session_or_user_fails():
    ch = L.issue_challenge("sess", "user", SECRET, now=1000)
    with pytest.raises(L.ChallengeError, match="another session"):
        L.open_challenge(ch["challenge_token"], "other", "user", SECRET, now=1001, used=L._UsedNonces())
    with pytest.raises(L.ChallengeError, match="another user"):
        L.open_challenge(ch["challenge_token"], "sess", "intruder", SECRET, now=1001, used=L._UsedNonces())


def test_tampered_token_fails():
    ch = L.issue_challenge("sess", "user", SECRET, now=1000)
    body, sig = ch["challenge_token"].split(".")
    forged = L._b64(b'{"sid":"sess","uid":"user","steps":["blink","turn_left","turn_right"],"nonce":"x","iat":1000}')
    with pytest.raises(L.ChallengeError, match="signature"):
        L.open_challenge(f"{forged}.{sig}", "sess", "user", SECRET, now=1001, used=L._UsedNonces())
    with pytest.raises(L.ChallengeError, match="signature"):
        L.open_challenge(ch["challenge_token"], "sess", "user", "wrong-secret", now=1001, used=L._UsedNonces())


# ── Identity across the check ─────────────────────────────────────────────────

def _dist(live, reg):
    return L.descriptor_distance(live, reg)


def test_same_registered_person_passes():
    res = L.check_identity([ME, [0.11] * 128], ME, _dist)
    assert res.passed and res.same_person and res.registered_match


def test_face_swap_mid_check_fails():
    res = L.check_identity([ME, [0.9] * 128], ME, _dist)
    assert not res.passed and res.same_person is False


def test_someone_else_fails_against_registered_face():
    stranger = [0.2] * 128                     # distance ~1.13 from ME
    res = L.check_identity([stranger, stranger], ME, _dist)
    assert not res.passed and res.registered_match is False


def test_missing_descriptors_fail():
    assert not L.check_identity([ME], ME, _dist).passed
    assert not L.check_identity([[0.1] * 10, [0.1] * 10], ME, _dist).passed


# ── API endpoints ─────────────────────────────────────────────────────────────

@pytest.fixture
def liveness_env(monkeypatch, fake_session, user_token):
    """Session owned by the token's user, registered face = ME, in-memory profile."""
    from app.repositories import biometric_repo, user_repo

    user_id, token = user_token
    sess = fake_session(owner_id=user_id)
    profile = SimpleNamespace(face_embedding=ME, proctoring_timeline=[])
    user = SimpleNamespace(id=user_id, face_embedding=ME, is_active=True, role="user")

    async def get_profile(db, sid):
        return profile

    async def get_user(db, uid):
        return user

    monkeypatch.setattr(biometric_repo, "get_profile", get_profile)
    monkeypatch.setattr(user_repo, "get_user_by_id", get_user)

    class FakeDB:
        async def commit(self): pass
        async def rollback(self): pass
        async def flush(self): pass
        async def execute(self, *a, **k):
            return SimpleNamespace(scalar_one_or_none=lambda: user)

    from app.database import get_db
    from app.main import app

    async def _db():
        yield FakeDB()

    app.dependency_overrides[get_db] = _db
    yield SimpleNamespace(sess=sess, profile=profile, headers={"Authorization": f"Bearer {token}"})
    app.dependency_overrides.pop(get_db, None)


def test_api_full_pass_records_timeline(client, liveness_env):
    env = liveness_env
    r = client.post("/api/v1/biometric/liveness/challenge", json={"session_id": str(env.sess.id)}, headers=env.headers)
    assert r.status_code == 200, r.text
    ch = r.json()

    body = {"session_id": str(env.sess.id), "challenge_token": ch["challenge_token"],
            "samples": _trace(ch["steps"]), "descriptors": [ME, [0.11] * 128]}
    r = client.post("/api/v1/biometric/liveness/verify", json=body, headers=env.headers)
    assert r.status_code == 200, r.text
    assert r.json()["passed"] is True
    assert env.profile.proctoring_timeline[-1]["type"] == "liveness_passed"

    # The same token cannot be replayed
    r = client.post("/api/v1/biometric/liveness/verify", json=body, headers=env.headers)
    assert r.status_code == 400


def test_api_photo_attack_fails_and_is_recorded(client, liveness_env):
    env = liveness_env
    ch = client.post("/api/v1/biometric/liveness/challenge", json={"session_id": str(env.sess.id)},
                     headers=env.headers).json()
    photo = [{"t": i * 66.0, "yaw": 0.5, "ear": 0.3} for i in range(60)]
    r = client.post("/api/v1/biometric/liveness/verify", headers=env.headers, json={
        "session_id": str(env.sess.id), "challenge_token": ch["challenge_token"],
        "samples": photo, "descriptors": [ME, ME]})
    assert r.status_code == 200
    assert r.json()["passed"] is False
    assert env.profile.proctoring_timeline[-1]["type"] == "liveness_failed"


def test_api_other_users_session_is_forbidden(client, liveness_env):
    from app.main import app
    from app.security.deps import get_current_user_optional

    stranger = SimpleNamespace(id=uuid.uuid4(), face_embedding=None)
    app.dependency_overrides[get_current_user_optional] = lambda: stranger
    try:
        r = client.post("/api/v1/biometric/liveness/challenge", json={"session_id": str(liveness_env.sess.id)})
        assert r.status_code == 403
    finally:
        app.dependency_overrides.pop(get_current_user_optional, None)


def test_api_anonymous_caller_cannot_use_owned_session(client, liveness_env):
    r = client.post("/api/v1/biometric/liveness/challenge", json={"session_id": str(liveness_env.sess.id)})
    assert r.status_code == 403
