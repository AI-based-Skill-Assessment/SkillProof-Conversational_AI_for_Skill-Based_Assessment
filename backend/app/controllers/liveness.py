"""
app/controllers/liveness.py
Active liveness check before the interview (see app/core/liveness.py).

  POST /api/v1/biometric/liveness/challenge  -> random action order + signed token
  POST /api/v1/biometric/liveness/verify     -> server re-checks the camera trace

Every attempt, pass or fail, is written to the session's proctoring timeline so
the organisation's report shows whether (and how often) the candidate passed.
A failed attempt is NOT a fraud flag: genuine candidates sometimes fail on
lighting or a slow camera and simply try again.
"""

import datetime
from typing import List, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.core import liveness as L
from app.database import get_db
from app.models.user import User
from app.repositories import biometric_repo
from app.security.deps import ensure_session_access, get_current_user_optional

router = APIRouter()


class LivenessChallengeRequest(BaseModel):
    session_id: UUID


class LivenessChallengeResponse(BaseModel):
    challenge_token: str
    steps: List[str]
    expires_in: int


class LivenessSample(BaseModel):
    t: float = Field(..., description="Milliseconds since the check started")
    yaw: float = Field(..., description="Head yaw from 68-point landmarks (0.5 = facing camera)")
    ear: float = Field(..., description="Eye aspect ratio averaged over both eyes")


class LivenessVerifyRequest(BaseModel):
    session_id: UUID
    challenge_token: str
    samples: List[LivenessSample] = Field(..., max_length=L.MAX_SAMPLES)
    descriptors: List[List[float]] = Field(..., min_length=2, max_length=6,
                                           description="face-api.js 128-d descriptors from the start and the end")


class LivenessVerifyResponse(BaseModel):
    session_id: UUID
    passed: bool
    message: str
    completed_steps: List[str]
    same_person: Optional[bool] = None
    registered_match: Optional[bool] = None


async def _registered_face(db: AsyncSession, session_id: UUID, user: Optional[User]):
    profile = await biometric_repo.get_profile(db, session_id)
    if profile and profile.face_embedding:
        return profile.face_embedding
    from app.repositories import session_repo, user_repo
    sess = await session_repo.get_session(db, session_id)
    if sess and sess.owner_id:
        owner = await user_repo.get_user_by_id(db, sess.owner_id)
        if owner and owner.face_embedding:
            return owner.face_embedding
    return user.face_embedding if user and user.face_embedding else None


async def _record_attempt(db: AsyncSession, session_id: UUID, passed: bool, message: str) -> None:
    """Add the attempt to the proctoring timeline. Never breaks the response."""
    try:
        profile = await biometric_repo.get_profile(db, session_id)
        if not profile:
            profile = await biometric_repo.create_or_update_profile(db, session_id=session_id)
        timeline = list(profile.proctoring_timeline or [])
        timeline.append({
            "timestamp": datetime.datetime.utcnow().isoformat(),
            "type": "liveness_passed" if passed else "liveness_failed",
            "event": message,
            "severity": "info" if passed else "medium",
        })
        profile.proctoring_timeline = timeline[-50:]
        await db.commit()
    except Exception as exc:  # pragma: no cover - logging only
        print(f"[Liveness] Could not record attempt: {exc}")
        await db.rollback()


@router.post(
    "/biometric/liveness/challenge",
    response_model=LivenessChallengeResponse,
    summary="Start a liveness check (random head-turn and blink order)",
)
async def liveness_challenge(
    payload: LivenessChallengeRequest,
    db: AsyncSession = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user_optional),
) -> LivenessChallengeResponse:
    await ensure_session_access(db, payload.session_id, current_user)
    data = L.issue_challenge(
        str(payload.session_id),
        str(current_user.id) if current_user else None,
        settings.JWT_SECRET_KEY,
    )
    return LivenessChallengeResponse(**data)


@router.post(
    "/biometric/liveness/verify",
    response_model=LivenessVerifyResponse,
    summary="Verify a liveness check on the server",
    description=(
        "Checks that the challenge token is genuine, fresh and unused, that the camera trace looks "
        "like a live feed, that each requested action happened in order, and that the same "
        "(registered) face was present at the start and the end."
    ),
)
async def liveness_verify(
    payload: LivenessVerifyRequest,
    db: AsyncSession = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user_optional),
) -> LivenessVerifyResponse:
    await ensure_session_access(db, payload.session_id, current_user)

    try:
        steps = L.open_challenge(
            payload.challenge_token,
            str(payload.session_id),
            str(current_user.id) if current_user else None,
            settings.JWT_SECRET_KEY,
        )
    except L.ChallengeError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

    def fail(message: str, done=None, same=None, reg=None) -> LivenessVerifyResponse:
        return LivenessVerifyResponse(
            session_id=payload.session_id, passed=False, message=message,
            completed_steps=done or [], same_person=same, registered_match=reg,
        )

    try:
        samples = L.parse_samples([s.model_dump() for s in payload.samples])
    except ValueError as exc:
        await _record_attempt(db, payload.session_id, False, f"Liveness failed: {exc}")
        return fail(str(exc))

    motion = L.evaluate_trace(steps, samples)
    if not motion.passed:
        await _record_attempt(db, payload.session_id, False, f"Liveness failed: {motion.reason}")
        return fail(motion.reason, motion.completed_steps)

    registered = await _registered_face(db, payload.session_id, current_user)
    identity = L.check_identity(payload.descriptors, registered, biometric_repo.compute_min_face_distance)
    if not identity.passed:
        await _record_attempt(db, payload.session_id, False, f"Liveness failed: {identity.reason}")
        return fail(identity.reason, motion.completed_steps, identity.same_person, identity.registered_match)

    await _record_attempt(db, payload.session_id, True, motion.reason)
    return LivenessVerifyResponse(
        session_id=payload.session_id,
        passed=True,
        message=motion.reason,
        completed_steps=motion.completed_steps,
        same_person=identity.same_person,
        registered_match=identity.registered_match,
    )
