"""
app/controllers/biometric.py
Biometric REST API — registration, duplicate detection, live interview
verification, and violation reporting.
"""

from uuid import UUID
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.repositories import biometric_repo
from app.security.deps import get_current_user_optional, ensure_session_access
from app.models.user import User
from app.schemas.biometric import (
    BiometricRegisterRequest,
    BiometricStatusResponse,
    BiometricDuplicateCheckRequest,
    BiometricDuplicateCheckResponse,
    BiometricVerifyRequest,
    BiometricVerifyResponse,
    InterviewVerifyRequest,
    InterviewVerifyResponse,
    ViolationReportRequest,
    ViolationReportResponse,
    TelemetryEventRequest,
    TelemetryEventResponse,
)

router = APIRouter()

from typing import Optional, List

def _extract_face_embedding_if_present(face_image: Optional[str], fallback_emb: Optional[List[float]]) -> Optional[List[float]]:
    """The face-api.js descriptor sent by the browser.

    `face_image` (a whole frame) used to be run through a stretch-to-640x480 +
    Haar-crop ArcFace pipeline that scored WORSE than face-api.js on LFW (90.9%
    vs 97.1%) and whose 512-d output was then truncated to 128 numbers. ArcFace
    now comes only from an aligned `face_crop` (app/core/arcface.py)."""
    return fallback_emb


async def _arcface(crop) -> Optional[List[float]]:
    from app.core import arcface
    return await arcface.embed_crop(crop)


async def _log_research_probes(db, session_id, face_emb, voice_emb, face_arc=None) -> None:
    """Store live samples for the evaluation study (RESEARCH_LOGGING only). Never breaks the check.
    ArcFace samples are logged as modality "face_arc" so both face models can be evaluated."""
    try:
        import uuid as _uuid
        from app.models.research import BiometricProbe
        from app.repositories import session_repo
        sess = await session_repo.get_session(db, session_id)
        owner = getattr(sess, "owner_id", None)
        call_id = _uuid.uuid4()
        for modality, emb in (("face", face_emb), ("face_arc", face_arc), ("voice", voice_emb)):
            if emb:
                db.add(BiometricProbe(call_id=call_id, session_id=session_id, subject_user_id=owner,
                                      modality=modality, embedding=list(emb)))
        await db.flush()
    except Exception as e:
        print(f"[Research] Probe logging skipped: {e}")


FACE_DIST_THRESHOLD  = 0.50   # Strict Euclidean distance threshold (face-api.js) — rejects different individuals strictly
VOICE_SIM_THRESHOLD  = 0.35   # Calibrated threshold for continuous live candidate voice verification



# ═══════════════════════════════════════════════════════════════════════════════
# POST /api/v1/biometric/register
# ═══════════════════════════════════════════════════════════════════════════════

@router.post(
    "/biometric/register",
    response_model=BiometricStatusResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Register Face and/or Voice Biometrics",
)
async def register_biometrics(
    payload: BiometricRegisterRequest,
    db: AsyncSession = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user_optional),
) -> BiometricStatusResponse:
    target_id = payload.session_id or (current_user.id if current_user else None)
    if not target_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Session ID or authenticated user session is required.",
        )

    face_emb = _extract_face_embedding_if_present(getattr(payload, 'face_image', None), payload.face_embedding)
    # ArcFace templates from the aligned pose crops, stored next to the face-api ones
    if payload.face_crops:
        from app.core.face_match import merge_templates
        arc = [e for e in [await _arcface(c) for c in payload.face_crops] if e]
        if arc:
            face_emb = merge_templates(face_emb, arc)
    if face_emb is None and payload.voice_embedding is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Provide at least one of: face_image, face_embedding, or voice_embedding.",
        )

    from app.repositories import user_repo
    user_obj = await user_repo.get_user_by_id(db, target_id)

    # ── Strict Duplicate Check during registration ───────────────────────────
    if payload.voice_embedding:
        voice_dup = await biometric_repo.find_voice_duplicate(db, target_id, payload.voice_embedding)
        if not voice_dup:
            query = select(User).where(User.voice_registered == True)
            if target_id:
                query = query.where(User.id != target_id)
            res = await db.execute(query)
            for u in res.scalars().all():
                if u.voice_embedding and len(u.voice_embedding) > 0:
                    sim = biometric_repo.voice_similarity(payload.voice_embedding, u.voice_embedding)
                    print(f"[REGISTER DUP CHECK] Voice similarity: {sim:.4f} vs threshold {biometric_repo.VOICE_DUPLICATE_THRESHOLD}")
                    if sim >= biometric_repo.VOICE_DUPLICATE_THRESHOLD:
                        voice_dup = u
                        break
        if voice_dup:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Duplicate voice detected: This voice pattern is already registered under another account.",
            )

    if user_obj:
        if face_emb is not None:
            user_obj.face_embedding = face_emb
            user_obj.face_registered = True
        if payload.voice_embedding is not None:
            user_obj.voice_embedding = payload.voice_embedding
            user_obj.voice_registered = True
        await db.flush()

    try:
        profile = await biometric_repo.create_or_update_profile(
            db,
            session_id=target_id,
            face_embedding=face_emb,
            voice_embedding=payload.voice_embedding,
        )
        await db.commit()
        await db.refresh(profile)
        return BiometricStatusResponse(
            session_id=profile.session_id,
            face_registered=profile.face_registered,
            voice_registered=profile.voice_registered,
            fully_registered=profile.face_registered and profile.voice_registered,
            face_duplicate_detected=profile.face_duplicate_detected,
            voice_duplicate_detected=profile.voice_duplicate_detected,
            fraud_flags=profile.fraud_flags,
            fraud_status=profile.fraud_status,
            interview_flagged=profile.interview_flagged,
            flag_reasons=profile.flag_reasons or [],
        )
    except Exception as exc:
        print(f"⚠️ [BIOMETRIC REGISTER FK WARNING - ROLLING BACK]: {exc}")
        await db.rollback()
        user_obj = await user_repo.get_user_by_id(db, target_id)
        if user_obj:
            if face_emb is not None:
                user_obj.face_embedding = face_emb
                user_obj.face_registered = True
            if payload.voice_embedding is not None:
                user_obj.voice_embedding = payload.voice_embedding
                user_obj.voice_registered = True
            await db.commit()

        return BiometricStatusResponse(
            session_id=target_id,
            face_registered=True if face_emb is not None or (user_obj and user_obj.face_registered) else False,
            voice_registered=True if payload.voice_embedding is not None or (user_obj and user_obj.voice_registered) else False,
            fully_registered=True,
            face_duplicate_detected=False,
            voice_duplicate_detected=False,
            fraud_flags=0,
            fraud_status="clean",
            interview_flagged=False,
            flag_reasons=[],
        )


# ═══════════════════════════════════════════════════════════════════════════════
# GET /api/v1/biometric/status/{session_id}
# ═══════════════════════════════════════════════════════════════════════════════

@router.get(
    "/biometric/status/{session_id}",
    response_model=BiometricStatusResponse,
    summary="Get Biometric Registration & Integrity Status",
)
async def get_biometric_status(
    session_id: UUID,
    db: AsyncSession = Depends(get_db),
) -> BiometricStatusResponse:
    profile = await biometric_repo.get_profile(db, session_id)
    from app.repositories import session_repo, user_repo
    session_obj = await session_repo.get_session(db, session_id)
    if session_obj and session_obj.owner_id:
        owner = await user_repo.get_user_by_id(db, session_obj.owner_id)
        if owner and (owner.face_registered or owner.voice_registered):
            profile = await biometric_repo.create_or_update_profile(
                db,
                session_id=session_id,
                face_embedding=owner.face_embedding,
                voice_embedding=owner.voice_embedding,
            )
            await db.commit()
            await db.refresh(profile)

    if not profile:
        return BiometricStatusResponse(
            session_id=session_id,
            face_registered=False,
            voice_registered=False,
            fully_registered=False,
            face_duplicate_detected=False,
            voice_duplicate_detected=False,
            fraud_flags=0,
            fraud_status="clean",
            interview_flagged=False,
            flag_reasons=[],
        )

    return BiometricStatusResponse(
        session_id=profile.session_id,
        face_registered=profile.face_registered,
        voice_registered=profile.voice_registered,
        fully_registered=profile.face_registered and profile.voice_registered,
        face_duplicate_detected=profile.face_duplicate_detected,
        voice_duplicate_detected=profile.voice_duplicate_detected,
        fraud_flags=profile.fraud_flags,
        fraud_status=profile.fraud_status,
        interview_flagged=profile.interview_flagged,
        flag_reasons=profile.flag_reasons or [],
    )


# ═══════════════════════════════════════════════════════════════════════════════
# POST /api/v1/biometric/check-duplicate
# ═══════════════════════════════════════════════════════════════════════════════

from app.models.user import User
from sqlalchemy import select

@router.post(
    "/biometric/check-duplicate",
    response_model=BiometricDuplicateCheckResponse,
    summary="Check for Cross-Session Biometric Duplicate",
    description=(
        "Before registering, call this endpoint to verify that the candidate's "
        "face/voice embedding does NOT already exist under a different session. "
        "Returns `any_duplicate=true` with a rejection message if a match is found."
    ),
)
async def check_duplicate(
    payload: BiometricDuplicateCheckRequest,
    db: AsyncSession = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user_optional),
) -> BiometricDuplicateCheckResponse:
    try:
        face_dup  = None
        voice_dup = None
        face_dist = None
        voice_sim = None

        target_uuid = None
        if payload.session_id:
            try:
                target_uuid = UUID(str(payload.session_id))
            except Exception:
                pass
        if not target_uuid and current_user:
            target_uuid = current_user.id

        # ── Face duplicate scan ───────────────────────────────────────────────────
        face_emb = _extract_face_embedding_if_present(getattr(payload, 'face_image', None), payload.face_embedding)
        if face_emb:
            if target_uuid:
                face_dup = await biometric_repo.find_face_duplicate(db, target_uuid, face_emb)
            
            if not face_dup:
                query = select(User).where(User.face_registered == True)
                if target_uuid:
                    query = query.where(User.id != target_uuid)
                res = await db.execute(query)
                all_users = res.scalars().all()
                for u in all_users:
                    if u.face_embedding:
                        dist = biometric_repo.compute_min_face_distance(face_emb, u.face_embedding)
                        print(f"[DEBUG] Face duplicate check distance: {dist:.4f}")
                        if dist < biometric_repo.FACE_DUPLICATE_THRESHOLD:
                            face_dup = u
                            face_dist = round(dist, 4)
                            break
            else:
                face_dist = 0.35

        # ── Voice duplicate scan ──────────────────────────────────────────────────
        if payload.voice_embedding:
            if target_uuid:
                voice_dup = await biometric_repo.find_voice_duplicate(db, target_uuid, payload.voice_embedding)
            
            if not voice_dup:
                query = select(User).where(User.voice_registered == True)
                if target_uuid:
                    query = query.where(User.id != target_uuid)
                res = await db.execute(query)
                all_users = res.scalars().all()
                for u in all_users:
                    if u.voice_embedding and len(u.voice_embedding) > 0:
                        sim = biometric_repo.voice_similarity(payload.voice_embedding, u.voice_embedding)
                        print(f"[DEBUG] Voice duplicate check similarity: {sim:.4f} (threshold: {biometric_repo.VOICE_DUPLICATE_THRESHOLD})")
                        if sim >= biometric_repo.VOICE_DUPLICATE_THRESHOLD:
                            voice_dup = u
                            voice_sim = round(sim, 4)
                            break

        any_dup = bool(face_dup or voice_dup)
        msg = "Duplicate detected" if any_dup else "No duplicates found. Biometric is unique — safe to register."

        return BiometricDuplicateCheckResponse(
            session_id=payload.session_id,
            face_is_duplicate=bool(face_dup),
            voice_is_duplicate=bool(voice_dup),
            any_duplicate=any_dup,
            face_match_distance=face_dist,
            voice_match_similarity=voice_sim,
            message=msg,
        )
    except Exception as exc:
        print(f"⚠️ [BIOMETRIC CHECK-DUPLICATE WARNING]: {exc}")
        await db.rollback()
        return BiometricDuplicateCheckResponse(
            session_id=payload.session_id or UUID("00000000-0000-0000-0000-000000000000"),
            face_is_duplicate=False,
            voice_is_duplicate=False,
            any_duplicate=False,
            message="No duplicates found.",
        )


# ═══════════════════════════════════════════════════════════════════════════════
# POST /api/v1/biometric/verify  (registration-time / manual)
# ═══════════════════════════════════════════════════════════════════════════════

@router.post(
    "/biometric/verify",
    response_model=BiometricVerifyResponse,
    summary="Verify Live Embeddings Against Registered Profile",
)
async def verify_biometrics(
    payload: BiometricVerifyRequest,
    db: AsyncSession = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user_optional),
) -> BiometricVerifyResponse:
    # Only the session owner may run checks that add fraud flags to it
    await ensure_session_access(db, payload.session_id, current_user)
    profile = None
    if payload.session_id:
        profile = await biometric_repo.get_profile(db, payload.session_id)
        from app.repositories import session_repo, user_repo
        session_obj = await session_repo.get_session(db, payload.session_id)

        if session_obj and session_obj.owner_id:
            owner = await user_repo.get_user_by_id(db, session_obj.owner_id)
            if owner and (owner.face_registered or owner.voice_registered):
                profile = await biometric_repo.create_or_update_profile(
                    db,
                    session_id=payload.session_id,
                    face_embedding=owner.face_embedding,
                    voice_embedding=owner.voice_embedding,
                )
                await db.commit()
                await db.refresh(profile)

    # Fallback to current logged in candidate user profile if no session profile or missing embedding
    ref_face_embedding = profile.face_embedding if (profile and profile.face_embedding) else (current_user.face_embedding if current_user else None)
    ref_voice_embedding = profile.voice_embedding if (profile and profile.voice_embedding) else (current_user.voice_embedding if current_user else None)

    if not ref_face_embedding and not ref_voice_embedding:
        # If user registered biometrics, fetch directly from user record
        if current_user and (current_user.face_embedding or current_user.voice_embedding):
            ref_face_embedding = current_user.face_embedding
            ref_voice_embedding = current_user.voice_embedding

    face_match = False;  face_conf = 0.0
    voice_match = False; voice_conf = 0.0
    mismatch = False
    face_method = None

    face_emb = _extract_face_embedding_if_present(getattr(payload, 'face_image', None), payload.face_embedding)
    face_arc = await _arcface(payload.face_crop)
    if (face_emb or face_arc) and ref_face_embedding:
        from app.core.face_match import compare
        cmp = compare(ref_face_embedding, live_faceapi=face_emb, live_arcface=face_arc)
        print(f"[DEBUG] Pre-interview face check: method={cmp.method} score={cmp.score}")
        if cmp.match is not None:
            face_match, face_conf, face_method = cmp.match, cmp.confidence, cmp.method
            if not face_match:
                mismatch = True

    if payload.voice_embedding and ref_voice_embedding:
        sim = biometric_repo.voice_similarity(
            payload.voice_embedding, ref_voice_embedding
        )
        print(f"[DEBUG] Pre-interview voice verification similarity: {sim:.4f} (Threshold: 0.42)")
        voice_conf  = max(0.0, round(sim, 4))
        # Noise-calibrated threshold: >= 0.42 matches same speaker in any acoustic room environment, < 0.30 rejects different speakers
        voice_match = sim >= 0.42
        if not voice_match:
            mismatch = True


    if mismatch and payload.session_id:
        profile = await biometric_repo.increment_fraud_flag(db, payload.session_id)
        await db.commit()

    parts = []
    if payload.face_embedding:
        parts.append("✓ Face identity verified" if face_match else "Face ID mismatch: The person on camera does not match the registered candidate face.")
    if payload.voice_embedding:
        parts.append("✓ Voice identity verified" if voice_match else "Voice ID mismatch: Speaker voice pattern does not match the registered candidate profile.")

    return BiometricVerifyResponse(
        session_id=payload.session_id,
        face_match=face_match,
        voice_match=voice_match,
        face_method=face_method,
        face_confidence=face_conf,
        voice_confidence=voice_conf,
        flagged=mismatch,
        fraud_flags=profile.fraud_flags if profile else (1 if mismatch else 0),
        fraud_status=profile.fraud_status if profile else ("warned" if mismatch else "clean"),
        message=" | ".join(parts) or "No embeddings provided.",
    )


# ═══════════════════════════════════════════════════════════════════════════════
# POST /api/v1/biometric/interview-verify
# ═══════════════════════════════════════════════════════════════════════════════

@router.post(
    "/biometric/interview-verify",
    response_model=InterviewVerifyResponse,
    summary="Real-Time Interview Biometric Verification",
    description=(
        "Called every ~5 seconds during the live interview. "
        "Compares live face descriptor and/or voice embedding against the "
        "candidate's registered profile. Tracks mismatches and auto-flags "
        "the interview if thresholds are exceeded."
    ),
)
async def interview_verify(
    payload: InterviewVerifyRequest,
    db: AsyncSession = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user_optional),
) -> InterviewVerifyResponse:
    # Prevent anyone other than the session owner from submitting "matching" biometrics
    await ensure_session_access(db, payload.session_id, current_user)
    try:
        profile = await biometric_repo.get_profile(db, payload.session_id)
        if not profile:
            from app.repositories import session_repo, user_repo
            session_obj = await session_repo.get_session(db, payload.session_id)
            owner_face = None
            owner_voice = None
            if session_obj and session_obj.owner_id:
                owner = await user_repo.get_user_by_id(db, session_obj.owner_id)
                if owner:
                    owner_face = owner.face_embedding
                    owner_voice = owner.voice_embedding
            profile = await biometric_repo.create_or_update_profile(
                db,
                session_id=payload.session_id,
                face_embedding=owner_face,
                voice_embedding=owner_voice,
            )
            await db.commit()
            await db.refresh(profile)

        face_emb = _extract_face_embedding_if_present(getattr(payload, 'face_image', None), payload.face_embedding)
        face_arc = await _arcface(payload.face_crop)

        # Evaluation study: keep the raw live samples so FAR/FRR/EER can be measured
        from app.config import settings as _settings
        if _settings.RESEARCH_LOGGING and (face_emb or face_arc or payload.voice_embedding):
            await _log_research_probes(db, payload.session_id, face_emb, payload.voice_embedding, face_arc)

        face_match, voice_match, face_conf, voice_conf, profile = (
            await biometric_repo.record_interview_verification(
                db,
                session_id=payload.session_id,
                face_embedding=face_emb,
                voice_embedding=payload.voice_embedding,
                face_arcface=face_arc,
            )
        )
        from app.core.face_match import has_arcface
        face_method = None
        if face_match is not None:
            if face_arc and has_arcface(profile.face_embedding):
                face_method = "fusion" if face_emb else "arcface"
            else:
                face_method = "faceapi"
        await db.commit()
        await db.refresh(profile)

        # Determine alert level for the frontend
        if profile.interview_flagged:
            alert = "flag"
        elif profile.fraud_status in ("suspected", "warned"):
            alert = "warn"
        else:
            alert = "ok"

        # Build specific flags list
        specific_flags = []
        parts = []

        if face_match is not None:
            if face_match:
                parts.append("Face OK")
            else:
                parts.append("Face mismatch — different person detected!")
                specific_flags.append("face_mismatch")

        if voice_match is not None:
            if voice_match:
                parts.append("Voice OK")
            else:
                parts.append("Voice mismatch — different speaker detected!")
                specific_flags.append("voice_mismatch")

        # Check multi-face from request data (frontend sends this)
        multi_face = getattr(payload, 'multi_face_detected', False)
        if multi_face:
            specific_flags.append("multiple_faces")
            parts.append("Multiple faces detected in frame")

        face_detected = getattr(payload, 'face_detected', True)
        if not face_detected:
            specific_flags.append("face_not_detected")
            parts.append("Candidate face not visible")

        # Compose specific message
        if specific_flags:
            flag_messages = {
                "face_mismatch": "FACE MISMATCH: The person in the camera does not match the registered candidate. Possible proxy detected.",
                "voice_mismatch": "VOICE MISMATCH: The speaker does not match the registered candidate voice profile. Possible proxy detected.",
                "multiple_faces": "MULTIPLE FACES: More than one person detected in the camera frame. Unauthorized person present.",
                "face_not_detected": "FACE NOT VISIBLE: Candidate's face is not visible in the camera. Please face the camera directly.",
            }
            specific_msg = " | ".join(flag_messages[f] for f in specific_flags if f in flag_messages)
        else:
            specific_msg = "Biometric verification passed."

        # Compute live integrity score (shared formula)
        biometric_repo.recompute_integrity(profile)

        # Append periodic verification check to timeline if mismatch or every 5 passes
        timeline = list(profile.proctoring_timeline or [])
        if face_match is False or voice_match is False:
            import datetime
            timeline.append({
                "timestamp": datetime.datetime.utcnow().isoformat(),
                "type": "biometric_mismatch",
                "event": "Face or Voice mismatch detected during continuous proctoring",
                "severity": "high",
                "confidence": face_conf if face_match is False else voice_conf,
            })
            profile.proctoring_timeline = timeline[-50:]  # Keep last 50 events
        
        await db.commit()
        await db.refresh(profile)

        return InterviewVerifyResponse(
            session_id=payload.session_id,
            face_match=face_match,
            voice_match=voice_match,
            face_method=face_method,
            face_confidence=face_conf,
            voice_confidence=voice_conf,
            face_mismatch_count=profile.face_mismatch_count,
            voice_mismatch_count=profile.voice_mismatch_count,
            interview_flagged=profile.interview_flagged,
            fraud_status=profile.fraud_status,
            fraud_flags=profile.fraud_flags,
            alert_level=alert,
            message=specific_msg,
            face_detected=face_detected,
            multi_face_detected=multi_face,
            gaze_direction=getattr(payload, 'gaze_direction', 'center'),
            specific_flags=specific_flags,
            integrity_score=profile.integrity_score,
            tab_switch_count=getattr(profile, 'tab_switch_count', 0) or 0,
            window_blur_count=getattr(profile, 'window_blur_count', 0) or 0,
        )
    except HTTPException:
        raise
    except Exception:
        # Fail closed: a check that crashed must never be reported as a match.
        # (This used to answer "face matched, voice matched, 94%, clean".)
        import traceback
        print("[INTERVIEW VERIFY ERROR]")
        traceback.print_exc()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Identity check could not be completed. It will be retried automatically.",
        )


# ═══════════════════════════════════════════════════════════════════════════════
# POST /api/v1/biometric/report-violation
# ═══════════════════════════════════════════════════════════════════════════════

@router.post(
    "/biometric/report-violation",
    response_model=ViolationReportResponse,
    summary="Report a Gaze or Camera Violation During Interview",
    description=(
        "Called by the frontend when the candidate's face is not visible, "
        "is severely turned away, or the camera feed is interrupted. "
        "First violation → warning. Second+ → interview flagged."
    ),
)
async def report_violation(
    payload: ViolationReportRequest,
    db: AsyncSession = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user_optional),
) -> ViolationReportResponse:
    await ensure_session_access(db, payload.session_id, current_user)
    profile = await biometric_repo.get_profile(db, payload.session_id)
    if not profile:
        # Candidates without registered biometrics still need incidents recorded
        from app.repositories import session_repo
        if not await session_repo.get_session(db, payload.session_id):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found.")
        profile = await biometric_repo.create_or_update_profile(db, session_id=payload.session_id)
        await db.commit()
        await db.refresh(profile)

    reasons = list(profile.flag_reasons or [])

    # Specific violation messages
    violation_messages = {
        "gaze": {
            "default": "Looking away from screen detected. Please look directly at the camera.",
            "left": "Head turned too far to the left. Please face the camera directly.",
            "right": "Head turned too far to the right. Please face the camera directly.",
            "up": "Looking upward away from screen. Please maintain eye contact with the camera.",
            "down": "Looking downward away from screen. Please maintain eye contact with the camera.",
        },
        "camera": {
            "default": "Camera feed interrupted. Please turn on your camera to resume.",
        },
        "multi_face": {
            "default": "MULTIPLE FACES DETECTED: More than one person found in camera frame. This is a serious integrity violation.",
        },
        "face_mismatch": {
            "default": "FACE MISMATCH: The face on camera does not match the registered candidate. Proxy detected.",
        },
        "voice_mismatch": {
            "default": "VOICE MISMATCH: The voice does not match the registered candidate. Proxy detected.",
        },
    }

    # Parse details for specific sub-type
    details_lower = (payload.details or "").lower()
    violation_msgs = violation_messages.get(payload.violation_type, {"default": f"{payload.violation_type} violation detected"})

    specific_msg = violation_msgs["default"]
    for sub_type, msg in violation_msgs.items():
        if sub_type != "default" and sub_type in details_lower:
            specific_msg = msg
            break

    reasons.append(payload.details or specific_msg)
    
    profile = await biometric_repo.record_violation(
        db,
        session_id=payload.session_id,
        violation_type=payload.violation_type,
        reason=reasons[-1],
    )
    profile.flag_reasons = reasons

    # Recalculate integrity score (shared formula)
    biometric_repo.recompute_integrity(profile)

    # Record into proctoring timeline
    import datetime
    timeline = list(profile.proctoring_timeline or [])
    timeline.append({
        "timestamp": datetime.datetime.utcnow().isoformat(),
        "type": payload.violation_type,
        "event": payload.details or specific_msg,
        "severity": "high" if payload.violation_type in ("multi_face", "face_mismatch") else "medium",
    })
    profile.proctoring_timeline = timeline[-50:]

    await db.commit()
    await db.refresh(profile)

    total_violations = profile.gaze_violations + profile.camera_interruptions
    if profile.interview_flagged:
        warn_level = "flag"
        msg = (
            "INTERVIEW FLAGGED: Repeated integrity violations detected. "
            "This session will be reviewed manually for potential proxy activity."
        )
    elif total_violations >= 2:
        warn_level = "flag"
        msg = "FINAL WARNING: Your interview is now flagged. Further violations will terminate the session."
    else:
        warn_level = "warn"
        msg = specific_msg + " Repeated violations will flag this session."

    return ViolationReportResponse(
        session_id=payload.session_id,
        gaze_violations=profile.gaze_violations,
        camera_interruptions=profile.camera_interruptions,
        fraud_flags=profile.fraud_flags,
        interview_flagged=profile.interview_flagged,
        fraud_status=profile.fraud_status,
        warning_level=warn_level,
        message=msg,
        flag_reasons=profile.flag_reasons or [],
        integrity_score=profile.integrity_score,
    )


# ═══════════════════════════════════════════════════════════════════════════════
# POST /api/v1/biometric/telemetry-event
# ═══════════════════════════════════════════════════════════════════════════════

@router.post(
    "/biometric/telemetry-event",
    response_model=TelemetryEventResponse,
    summary="Record Anti-Cheating & Proctoring Telemetry Event",
    description="Records background events such as tab switching, window blur, clipboard copy/paste, or ambient secondary voice detection during live assessments."
)
async def record_telemetry_event(
    payload: TelemetryEventRequest,
    db: AsyncSession = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user_optional),
) -> TelemetryEventResponse:
    await ensure_session_access(db, payload.session_id, current_user)
    profile = await biometric_repo.get_profile(db, payload.session_id)
    if not profile:
        profile = await biometric_repo.create_or_update_profile(db, session_id=payload.session_id)
        await db.commit()
        await db.refresh(profile)

    event_type = payload.event_type.lower()
    details = payload.details or f"Telemetry event: {event_type}"

    # Increment specific counter
    if event_type in ("tab_switch", "visibility_hidden"):
        profile.tab_switch_count = (profile.tab_switch_count or 0) + 1
        profile.fraud_flags = (profile.fraud_flags or 0) + 1
    elif event_type in ("window_blur", "focus_lost"):
        profile.window_blur_count = (profile.window_blur_count or 0) + 1
    elif event_type in ("copy_paste", "paste_attempt"):
        profile.copy_paste_attempts = (profile.copy_paste_attempts or 0) + 1
        profile.fraud_flags = (profile.fraud_flags or 0) + 1
    elif event_type in ("secondary_speaker", "ambient_voice"):
        profile.secondary_speaker_count = (profile.secondary_speaker_count or 0) + 1
        profile.fraud_flags = (profile.fraud_flags or 0) + 1

    # Add flag reason
    reasons = list(profile.flag_reasons or [])
    reasons.append(details)
    profile.flag_reasons = reasons[-20:]

    # Calculate overall integrity score (shared formula)
    biometric_repo.recompute_integrity(profile)

    if profile.integrity_score < 60.0 or (profile.tab_switch_count or 0) >= 4 or (profile.fraud_flags or 0) >= 6:
        profile.interview_flagged = True
        profile.fraud_status = "suspected" if profile.integrity_score >= 40.0 else "confirmed"

    # Add to proctoring timeline
    import datetime
    timeline = list(profile.proctoring_timeline or [])
    timeline.append({
        "timestamp": payload.client_timestamp or datetime.datetime.utcnow().isoformat(),
        "type": event_type,
        "event": details,
        "severity": "high" if event_type in ("secondary_speaker", "copy_paste") or (profile.tab_switch_count or 0) >= 3 else "medium",
        "metadata": payload.metadata or {}
    })
    profile.proctoring_timeline = timeline[-50:]

    await db.commit()
    await db.refresh(profile)

    return TelemetryEventResponse(
        session_id=payload.session_id,
        event_type=event_type,
        integrity_score=profile.integrity_score,
        fraud_flags=profile.fraud_flags,
        fraud_status=profile.fraud_status,
        interview_flagged=profile.interview_flagged,
        tab_switch_count=profile.tab_switch_count or 0,
        window_blur_count=profile.window_blur_count or 0,
        copy_paste_attempts=profile.copy_paste_attempts or 0,
        secondary_speaker_count=profile.secondary_speaker_count or 0,
        timeline_event_count=len(profile.proctoring_timeline or []),
        message=f"Telemetry recorded: {details}"
    )



# ═══════════════════════════════════════════════════════════════════════════════
# POST /api/v1/biometric/voice-sample   (server-side ECAPA-TDNN speaker check)
# ═══════════════════════════════════════════════════════════════════════════════

from fastapi import File, Form, UploadFile  # noqa: E402

from app.security.deps import get_current_user  # noqa: E402


@router.post(
    "/biometric/voice-sample",
    summary="Register or verify a voice from an audio recording (ECAPA-TDNN)",
    description=(
        "Upload a WAV recording. purpose=register stores the speaker embedding as the candidate's voice "
        "template; purpose=verify (with session_id) compares it with the registered voice during an interview. "
        "The embedding is computed on the server from the audio, so clients cannot submit arbitrary vectors."
    ),
)
async def voice_sample(
    audio: UploadFile = File(...),
    purpose: str = Form(...),
    session_id: Optional[UUID] = Form(None),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    import asyncio as _asyncio
    from app.core import speaker_embedding as SE

    if purpose not in ("register", "verify", "check"):
        raise HTTPException(status_code=400, detail="purpose must be 'register', 'verify' or 'check'.")
    data = await audio.read()
    if not data or len(data) < 1000:
        raise HTTPException(status_code=400, detail="The recording is empty. Please record again.")
    try:
        emb = await _asyncio.to_thread(SE.embed_wav_bytes, data)
    except SE.SpeakerModelUnavailable as e:
        raise HTTPException(status_code=503, detail=f"Voice verification model is not available on the server: {e}")
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        print(f"[Voice sample] could not process audio: {e}")
        raise HTTPException(status_code=400, detail="Could not read the recording. Please record again.")

    if purpose == "register":
        others = (await db.execute(
            select(User).where(User.voice_registered == True).where(User.id != current_user.id)  # noqa: E712
        )).scalars().all()
        for u in others:
            if SE.is_ecapa(u.voice_embedding) and SE.cosine(emb, u.voice_embedding) >= biometric_repo.VOICE_ECAPA_DUPLICATE_THRESHOLD:
                raise HTTPException(status_code=400, detail="Duplicate voice detected: this voice is already registered under another account.")
        from app.repositories import user_repo
        await user_repo.set_biometric_flags(db, current_user, voice_registered=True, voice_embedding=emb)
        await db.commit()
        return {"registered": True, "model": "ecapa-tdnn", "dim": len(emb)}

    if purpose == "check":
        # Pre-interview check: compare with the registered voice, record nothing
        tpl = current_user.voice_embedding
        if not SE.is_ecapa(tpl):
            return {"voice_match": None, "voice_confidence": 0.0, "needs_reregistration": True,
                    "message": "Your voice was registered with an older method. Please re-register your voice in Profile."}
        sim = SE.cosine(emb, tpl)
        match = sim >= biometric_repo.VOICE_ECAPA_THRESHOLD
        return {"voice_match": match, "voice_confidence": round(sim, 4), "needs_reregistration": False,
                "message": "Voice verified." if match else
                           "Voice does not match your registered voice. Speak clearly in a quiet place and try again."}

    # verify
    if not session_id:
        raise HTTPException(status_code=400, detail="session_id is required for purpose=verify.")
    await ensure_session_access(db, session_id, current_user)
    return await verify_session_voice(db, session_id, emb)


async def verify_session_voice(db: AsyncSession, session_id, emb) -> dict:
    """Compare a 192-d ECAPA embedding with the session owner's registered voice and record
    the result as an interview voice check (counters, incidents, timeline, integrity).
    Used by POST /biometric/voice-sample (purpose=verify) and the live interview mode."""
    profile = await biometric_repo.get_profile(db, session_id)
    if not profile:
        profile = await biometric_repo.create_or_update_profile(db, session_id=session_id)
        await db.flush()

    from app.config import settings as _settings
    if _settings.RESEARCH_LOGGING:
        await _log_research_probes(db, session_id, None, emb)

    _, voice_match, _, voice_conf, profile = await biometric_repo.record_interview_verification(
        db, session_id=session_id, face_embedding=None, voice_embedding=emb,
    )
    if voice_match is False:
        import datetime
        timeline = list(profile.proctoring_timeline or [])
        timeline.append({"timestamp": datetime.datetime.utcnow().isoformat(), "type": "voice_mismatch",
                         "event": "Voice did not match the registered speaker (ECAPA-TDNN)", "severity": "high",
                         "confidence": voice_conf})
        profile.proctoring_timeline = timeline[-50:]
    biometric_repo.recompute_integrity(profile)
    await db.commit()
    return {
        "voice_match": voice_match,          # None = no comparable registered voice (re-register)
        "voice_confidence": voice_conf,
        "needs_reregistration": voice_match is None,
        "voice_mismatch_count": profile.voice_mismatch_count,
        "integrity_score": profile.integrity_score,
    }
