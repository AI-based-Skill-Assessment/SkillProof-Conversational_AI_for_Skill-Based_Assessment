"""
app/core/liveness.py
Active liveness check (challenge-response) against photo and replay attacks.

How it works
------------
1. The server picks a random order of three actions — turn left, turn right,
   blink — and hands it out as a short-lived signed token (no database or
   Redis needed).
2. The browser shows each action, measures the head pose and eye openness on
   every camera frame with face-api.js landmarks, and sends back that trace plus
   face descriptors captured at the start and the end.
3. This module re-checks everything on the server: the token is genuine,
   fresh and unused, the trace looks like a live camera, every action happened
   in the requested order, and the face stayed the same person throughout.

A printed photo or a still image cannot turn or blink, and a pre-recorded video
is unlikely to perform the random order in time. This does NOT stop deepfakes,
masks or a modified browser that fabricates the trace; it is one layer, and the
continuous face/voice matching during the interview still applies.

Head-pose conventions (same as frontend/src/utils/faceProctor.js):
  yaw = (nose.x - jaw_left.x) / face_width on the raw, un-mirrored camera frame.
  Landmark 0 (jaw_left) sits on the image's left, which is the candidate's
  RIGHT cheek. When the candidate turns to THEIR left, the nose moves toward the
  image's right, so yaw goes UP. Turning to their right makes yaw go DOWN.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import math
import random
import secrets
import statistics
import threading
import time
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence

# ── Tunable thresholds ─────────────────────────────────────────────────────────
# Blink is switched off: face-api.js landmarks did not track eye closure
# reliably enough on real webcams. The blink rule below is kept, so it can
# be switched back on by setting BLINK_ENABLED = True.
BLINK_ENABLED = False
ACTIONS = ("turn_left", "turn_right") + (("blink",) if BLINK_ENABLED else ())

CHALLENGE_TTL_S = 90          # token must be used within 90 s of issue
MIN_SAMPLES = 10              # fewer frames than this is not a live camera feed
MAX_SAMPLES = 3000
MIN_DURATION_MS = 1200        # three actions cannot genuinely happen faster
MAX_DURATION_MS = 60_000
MAX_MEAN_GAP_MS = 400         # camera must deliver at least ~2.5 frames/second
MAX_GAP_MS = 2500             # one long freeze suggests a spliced/paused feed

BASELINE_SAMPLES = 5          # first frames define the candidate's own "centre"
TURN_DELTA = 0.14             # yaw change (relative to centre) that counts as a turn
CENTRE_DELTA = 0.08           # back within this of centre = facing the camera again
TURN_HOLD = 2                 # consecutive frames needed to accept a turn
BLINK_DROP = 0.80             # eye openness must fall to 80 % of how open the eyes just were...
BLINK_RECOVER = 0.90          # ...and come back above 90 % of it
BLINK_MAX_MS = 2000           # within this time (a slow blink counts; a long eye-close does not)
BLINK_WINDOW = 10             # recent steady frames that define "eyes open"
BLINK_STEADY = 0.05           # head must stay this still (yaw) for a frame to count

SAME_PERSON_MAX_DIST = 0.55   # start vs end descriptor (face-api.js Euclidean)
REGISTERED_MAX_DIST = 0.48    # same threshold the pre-interview face check uses

ACTION_LABELS = {
    "turn_left": "turn your head to the left",
    "turn_right": "turn your head to the right",
    "blink": "blink",
}


# ── Challenge tokens ───────────────────────────────────────────────────────────

def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _sign(body: str, secret: str) -> str:
    return hmac.new(secret.encode(), body.encode(), hashlib.sha256).hexdigest()


def issue_challenge(session_id: str, user_id: Optional[str], secret: str,
                    now: Optional[float] = None, rng: Optional[random.Random] = None) -> Dict:
    """Create a random action order and a signed token that encodes it."""
    rng = rng or random.SystemRandom()
    steps = list(ACTIONS)
    rng.shuffle(steps)
    issued = int(now if now is not None else time.time())
    payload = {
        "sid": str(session_id),
        "uid": str(user_id) if user_id else None,
        "steps": steps,
        "nonce": secrets.token_hex(12),
        "iat": issued,
    }
    body = _b64(json.dumps(payload, separators=(",", ":")).encode())
    return {
        "challenge_token": f"{body}.{_sign(body, secret)}",
        "steps": steps,
        "expires_in": CHALLENGE_TTL_S,
    }


class ChallengeError(ValueError):
    """The token is forged, expired, reused or for another session."""


class _UsedNonces:
    """Single-use guard for challenge tokens (in-memory; fine for one API process)."""

    def __init__(self) -> None:
        self._seen: Dict[str, float] = {}
        self._lock = threading.Lock()

    def claim(self, nonce: str, expires_at: float, now: float) -> bool:
        with self._lock:
            for n, exp in list(self._seen.items()):
                if exp < now:
                    del self._seen[n]
            if nonce in self._seen:
                return False
            self._seen[nonce] = expires_at
            return True


USED_NONCES = _UsedNonces()


def open_challenge(token: str, session_id: str, user_id: Optional[str], secret: str,
                   now: Optional[float] = None, used: _UsedNonces = USED_NONCES) -> List[str]:
    """Validate a challenge token and burn it. Returns the required step order."""
    now = now if now is not None else time.time()
    try:
        body, sig = token.split(".", 1)
    except (AttributeError, ValueError):
        raise ChallengeError("Malformed liveness challenge.")
    if not hmac.compare_digest(sig, _sign(body, secret)):
        raise ChallengeError("Liveness challenge signature is invalid.")
    try:
        payload = json.loads(_unb64(body))
    except Exception:
        raise ChallengeError("Malformed liveness challenge.")

    if payload.get("sid") != str(session_id):
        raise ChallengeError("This liveness challenge belongs to another session.")
    if payload.get("uid") and payload.get("uid") != (str(user_id) if user_id else None):
        raise ChallengeError("This liveness challenge belongs to another user.")
    issued = payload.get("iat", 0)
    if now - issued > CHALLENGE_TTL_S:
        raise ChallengeError("The liveness challenge expired. Please start the check again.")
    if not used.claim(payload.get("nonce", ""), issued + CHALLENGE_TTL_S, now):
        raise ChallengeError("This liveness challenge was already used. Please start the check again.")

    steps = payload.get("steps") or []
    if sorted(steps) != sorted(ACTIONS):
        raise ChallengeError("Malformed liveness challenge.")
    return steps


# ── Trace analysis ─────────────────────────────────────────────────────────────

@dataclass
class Sample:
    t: float      # ms since the check started
    yaw: float    # see module docstring
    ear: float    # eye aspect ratio, averaged over both eyes


@dataclass
class LivenessResult:
    passed: bool
    reason: str
    completed_steps: List[str]
    same_person: Optional[bool] = None
    registered_match: Optional[bool] = None


def _finite(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def parse_samples(raw: Sequence[dict]) -> List[Sample]:
    if not isinstance(raw, (list, tuple)):
        raise ValueError("Camera trace is missing.")
    if len(raw) < MIN_SAMPLES:
        raise ValueError("Too few camera frames were recorded. Keep your face in view and try again.")
    if len(raw) > MAX_SAMPLES:
        raise ValueError("Camera trace is too long.")
    out = []
    for item in raw:
        if not isinstance(item, dict):
            raise ValueError("Camera trace is malformed.")
        t, yaw, ear = item.get("t"), item.get("yaw"), item.get("ear")
        if not (_finite(t) and _finite(yaw) and _finite(ear)):
            raise ValueError("Camera trace is malformed.")
        if not (-0.5 <= yaw <= 1.5 and 0.0 <= ear <= 1.0):
            raise ValueError("Camera trace contains impossible values.")
        out.append(Sample(float(t), float(yaw), float(ear)))
    return out


def _check_timing(samples: List[Sample]) -> Optional[str]:
    gaps = [b.t - a.t for a, b in zip(samples, samples[1:])]
    if any(g <= 0 for g in gaps):
        return "Camera frames arrived out of order."
    duration = samples[-1].t - samples[0].t
    if duration < MIN_DURATION_MS:
        return "The actions were completed impossibly fast."
    if duration > MAX_DURATION_MS:
        return "The check took too long. Please try again."
    if statistics.mean(gaps) > MAX_MEAN_GAP_MS:
        return "The camera feed was too slow or choppy. Check your lighting and try again."
    if max(gaps) > MAX_GAP_MS:
        return "The camera feed froze during the check. Please try again."
    return None


def _find_turn(samples: List[Sample], start: int, centre: float, direction: int) -> Optional[int]:
    """Index just after a held turn (direction +1 = candidate's left, -1 = right) that returns to centre."""
    run = 0
    i = start
    while i < len(samples):
        if direction * (samples[i].yaw - centre) >= TURN_DELTA:
            run += 1
            if run >= TURN_HOLD:
                # Must come back to face the camera before the next action
                for j in range(i + 1, len(samples)):
                    if abs(samples[j].yaw - centre) <= CENTRE_DELTA:
                        return j + 1
                return None
        else:
            run = 0
        i += 1
    return None


def _find_blink(samples: List[Sample], start: int, baseline_ear: float, centre: float) -> Optional[int]:
    """Index just after a quick close-and-reopen of the eyes while the head is still.

    "Open" is measured from the candidate's own recent frames rather than the
    first frames of the check, so a change of posture or lighting after the
    head turns does not hide a blink. Eyes look narrower while the head moves,
    so only frames where the head is steady count; a head turn is therefore
    not mistaken for a blink. Mirrored in frontend/src/utils/liveness.js.
    """
    recent_ear: List[float] = [s.ear for s in samples[:BASELINE_SAMPLES]] or [baseline_ear]
    recent_yaw: List[float] = [s.yaw for s in samples[:BASELINE_SAMPLES]] or [centre]
    closed_at: Optional[float] = None
    shut_too_long = False
    open_level = 0.0
    for i in range(max(start, 1), len(samples)):
        s = samples[i]
        steady = abs(s.yaw - statistics.median(recent_yaw)) <= BLINK_STEADY
        if closed_at is not None:
            if s.t - closed_at > BLINK_MAX_MS:
                closed_at = None               # eyes shut too long: not a blink...
                shut_too_long = True           # ...and the eyes must open before a new try
            elif s.ear >= open_level * BLINK_RECOVER:
                return i + 1
            continue
        if shut_too_long:
            if s.ear < open_level * BLINK_RECOVER:
                continue
            shut_too_long = False
        if not steady:
            # Head moving: follow the new position, never count it as a blink
            recent_yaw = (recent_yaw + [s.yaw])[-BLINK_WINDOW:]
            continue
        open_level = statistics.median(recent_ear)
        if s.ear <= open_level * BLINK_DROP:
            closed_at = s.t
            continue
        recent_ear = (recent_ear + [s.ear])[-BLINK_WINDOW:]
        recent_yaw = (recent_yaw + [s.yaw])[-BLINK_WINDOW:]
    return None


def evaluate_trace(steps: Sequence[str], samples: List[Sample]) -> LivenessResult:
    """Did every requested action happen, in order, in a plausible live feed?"""
    problem = _check_timing(samples)
    if problem:
        return LivenessResult(False, problem, [])

    head = samples[:BASELINE_SAMPLES]
    centre = statistics.median(s.yaw for s in head)
    baseline_ear = statistics.median(s.ear for s in head)
    if baseline_ear < 0.12:
        return LivenessResult(False, "Your eyes were not clearly visible at the start. Face the camera with good lighting.", [])

    done: List[str] = []
    cursor = BASELINE_SAMPLES
    for step in steps:
        if step == "turn_left":
            nxt = _find_turn(samples, cursor, centre, +1)
        elif step == "turn_right":
            nxt = _find_turn(samples, cursor, centre, -1)
        elif step == "blink":
            nxt = _find_blink(samples, cursor, baseline_ear, centre)
        else:
            return LivenessResult(False, "Unknown liveness action.", done)
        if nxt is None:
            return LivenessResult(
                False,
                f"We didn't see you {ACTION_LABELS[step]} when asked. Please try again.",
                done,
            )
        done.append(step)
        cursor = nxt

    return LivenessResult(True, "Liveness confirmed: head turns and blink detected in the requested order.", done)


# ── Identity consistency ───────────────────────────────────────────────────────

def descriptor_distance(a: Sequence[float], b: Sequence[float]) -> float:
    if not a or not b or len(a) != len(b):
        return float("inf")
    return math.sqrt(sum((float(x) - float(y)) ** 2 for x, y in zip(a, b)))


def check_identity(descriptors: Sequence[Sequence[float]], registered, min_distance_fn) -> LivenessResult:
    """
    The face at the start and at the end must be the same person, and (when a
    face is registered) must match it. `min_distance_fn(live, registered)` is
    biometric_repo.compute_min_face_distance.
    """
    usable = [d for d in (descriptors or []) if isinstance(d, (list, tuple)) and len(d) == 128
              and all(_finite(v) for v in d)]
    if len(usable) < 2:
        return LivenessResult(False, "Your face could not be captured clearly. Please try again.", [])

    worst = max(descriptor_distance(usable[0], d) for d in usable[1:])
    if worst > SAME_PERSON_MAX_DIST:
        return LivenessResult(False, "A different face appeared during the check.", [], same_person=False)

    if registered:
        dist = min(min_distance_fn(d, registered) for d in usable)
        if dist >= REGISTERED_MAX_DIST:
            return LivenessResult(False, "Face does not match your registered profile.", [],
                                  same_person=True, registered_match=False)
        return LivenessResult(True, "Same registered person throughout.", [], same_person=True, registered_match=True)

    return LivenessResult(True, "Same person throughout.", [], same_person=True, registered_match=None)
