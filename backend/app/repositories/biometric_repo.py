"""
app/repositories/biometric_repo.py
Database operations for biometric profiles.
Includes duplicate detection, interview verification, and violation tracking.
"""

import math
from typing import Optional, List, Tuple
from uuid import UUID
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.biometric import BiometricProfile

# ── Threshold Constants ───────────────────────────────────────────────────────
# Duplicate detection (registration): how close must two embeddings be to flag as same person
FACE_DUPLICATE_THRESHOLD  = 0.45   # Euclidean — same face across accounts (0.35 too strict, 0.55 too loose)
VOICE_DUPLICATE_THRESHOLD = 0.95   # Voice similarity above which a NEW registration is treated as an existing account.
# Measured on LibriSpeech (docs/paper/benchmark): ~1% of DIFFERENT speakers score >= 0.95, but about half
# score >= 0.65 (the previous value), which blocked most genuine new users as "duplicates".
# Live interview match (are you the same person who registered?)
FACE_MATCH_THRESHOLD      = 0.55   # Euclidean — more lenient, allows lighting/angle variation
VOICE_MATCH_THRESHOLD     = 0.55   # Pearson correlation — same speaker verification



def compute_min_face_distance(live_data, reg_data) -> float:
    """
    Computes minimum L2 Euclidean distance between live face descriptor and registered 3-pose face descriptors.
    Recursively unpacks nested lists so frontal, left-profile, and right-profile 128D vectors are each compared individually.
    """
    if not live_data or not reg_data:
        return 1.0

    # Extract all live face-api.js 128D vectors. ArcFace 512D vectors stored in the
    # same template list are skipped here (they used to be cut to their first 128
    # numbers and compared as if they were face-api descriptors); see app/core/face_match.py.
    live_vectors = []
    def _extract_vectors(item, acc):
        if not item: return
        if isinstance(item, list) and len(item) > 0:
            if isinstance(item[0], (int, float)):
                if 64 <= len(item) <= 128:
                    acc.append([float(x) for x in item])
            else:
                for sub in item:
                    _extract_vectors(sub, acc)

    _extract_vectors(live_data, live_vectors)
    reg_vectors = []
    _extract_vectors(reg_data, reg_vectors)

    if not live_vectors or not reg_vectors:
        return 1.0

    min_dist = float("inf")
    live_v = live_vectors[0]

    for reg_v in reg_vectors:
        m_len = min(len(live_v), len(reg_v))
        if m_len >= 64:
            dist = math.sqrt(sum((a - b) ** 2 for a, b in zip(live_v[:m_len], reg_v[:m_len])))
            if dist < min_dist:
                min_dist = dist

    return min_dist if min_dist != float("inf") else 1.0


# ─────────────────────────────────────────────────────────────────────────────
# CRUD — Fetch / Create / Update
# ─────────────────────────────────────────────────────────────────────────────

async def resolve_verification_session_id(db: AsyncSession, session_id: UUID) -> UUID:
    """If session_id is an InterviewSession ID, resolve its parent VerificationSession ID."""
    try:
        from app.models.interview import InterviewSession
        stmt = select(InterviewSession).where(InterviewSession.id == session_id)
        res = await db.execute(stmt)
        interview_obj = res.scalar_one_or_none()
        if interview_obj and interview_obj.session_id:
            return interview_obj.session_id
    except Exception:
        pass
    return session_id


async def get_profile(db: AsyncSession, session_id: UUID) -> Optional[BiometricProfile]:
    """Retrieve biometric profile by session_id."""
    target_id = await resolve_verification_session_id(db, session_id)
    stmt = select(BiometricProfile).where(BiometricProfile.session_id == target_id)
    result = await db.execute(stmt)
    profile = result.scalar_one_or_none()
    if not profile and target_id != session_id:
        stmt2 = select(BiometricProfile).where(BiometricProfile.session_id == session_id)
        res2 = await db.execute(stmt2)
        profile = res2.scalar_one_or_none()
    return profile


async def get_all_registered_face_profiles_except(
    db: AsyncSession,
    exclude_session_id: UUID,
) -> List[BiometricProfile]:
    """Return all profiles that have a face registered, excluding the given session."""
    target_id = await resolve_verification_session_id(db, exclude_session_id)
    stmt = (
        select(BiometricProfile)
        .where(BiometricProfile.face_registered == True)
        .where(BiometricProfile.session_id != target_id)
    )
    result = await db.execute(stmt)
    return list(result.scalars().all())


async def get_all_registered_voice_profiles_except(
    db: AsyncSession,
    exclude_session_id: UUID,
) -> List[BiometricProfile]:
    """Return all profiles that have a voice registered, excluding the given session."""
    target_id = await resolve_verification_session_id(db, exclude_session_id)
    stmt = (
        select(BiometricProfile)
        .where(BiometricProfile.voice_registered == True)
        .where(BiometricProfile.session_id != target_id)
    )
    result = await db.execute(stmt)
    return list(result.scalars().all())


async def create_or_update_profile(
    db: AsyncSession,
    session_id: UUID,
    face_embedding: Optional[List[float]] = None,
    voice_embedding: Optional[List[float]] = None,
) -> BiometricProfile:
    """Create or update a biometric profile with new embeddings."""
    target_id = await resolve_verification_session_id(db, session_id)
    profile = await get_profile(db, target_id)

    if profile is None:
        profile = BiometricProfile(session_id=target_id, flag_reasons=[])
        db.add(profile)

    if face_embedding is not None:
        profile.face_embedding  = face_embedding
        profile.face_registered = True

    if voice_embedding is not None:
        profile.voice_embedding  = voice_embedding
        profile.voice_registered = True

    await db.flush()
    return profile


async def mark_duplicate(
    db: AsyncSession,
    session_id: UUID,
    duplicate_session_id: str,
    biometric_type: str,           # "face" | "voice" | "both"
) -> BiometricProfile:
    """Mark this profile as a duplicate of another session's biometric."""
    profile = await get_profile(db, session_id)
    if not profile:
        raise ValueError(f"No biometric profile for session {session_id}")

    if biometric_type in ("face", "both"):
        profile.face_duplicate_detected = True
    if biometric_type in ("voice", "both"):
        profile.voice_duplicate_detected = True

    profile.duplicate_of_session = duplicate_session_id
    profile.fraud_status = "flagged_duplicate"
    profile.interview_flagged = True

    reasons = list(profile.flag_reasons or [])
    reasons.append(f"Duplicate {biometric_type} biometric matches session {duplicate_session_id[:8]}…")
    profile.flag_reasons = reasons

    await db.flush()
    await db.refresh(profile)
    return profile





async def find_face_duplicate(
    db: AsyncSession,
    session_id: UUID,
    face_embedding: List[float],
) -> Optional[BiometricProfile]:
    """
    Check if this face embedding closely matches any already-registered face.
    Uses compute_min_face_distance which correctly handles nested 3-pose descriptor lists.
    Returns the matching profile if a duplicate is found, else None.
    """
    all_profiles = await get_all_registered_face_profiles_except(db, session_id)
    for profile in all_profiles:
        if not profile.face_embedding:
            continue
        # Use compute_min_face_distance: handles both flat 128-d and nested [[128-d], ...] pose lists
        dist = compute_min_face_distance(face_embedding, profile.face_embedding)
        print(f"[FIND_FACE_DUP] Distance to profile {str(profile.session_id)[:8]}: {dist:.4f} (threshold={FACE_DUPLICATE_THRESHOLD})")
        if dist < FACE_DUPLICATE_THRESHOLD:
            return profile
    return None


async def find_voice_duplicate(
    db: AsyncSession,
    session_id: UUID,
    voice_embedding: List[float],
) -> Optional[BiometricProfile]:
    """
    Check if this voice embedding closely matches any already-registered voice.
    Returns the matching profile if a duplicate is found, else None.
    """
    all_profiles = await get_all_registered_voice_profiles_except(db, session_id)
    for profile in all_profiles:
        if profile.voice_embedding and len(profile.voice_embedding) > 0:
            sim = voice_similarity(voice_embedding, profile.voice_embedding)
            if sim >= VOICE_DUPLICATE_THRESHOLD:
                return profile
    return None



# ─────────────────────────────────────────────────────────────────────────────
# Interview Verification (same-session match check)
# ─────────────────────────────────────────────────────────────────────────────

FLAG_AT_FRAUD_COUNT = 15       # Flag interview after persistent integrity failures during continuous polling


# ─────────────────────────────────────────────────────────────────────────────
# Pre-Check Dedicated Verification (Isolated for InterviewCheck.jsx)
# ─────────────────────────────────────────────────────────────────────────────

async def record_precheck_face_verification(
    db: AsyncSession,
    session_id: UUID,
    face_embedding: List[float],
) -> Tuple[bool, float, BiometricProfile]:
    """
    Dedicated pre-check face verification (InterviewCheck.jsx).
    Completely isolated from live interview logic.
    """
    profile = await get_profile(db, session_id)
    if not profile:
        raise ValueError(f"No biometric profile for session {session_id}")

    face_match = True
    face_conf = 0.95

    if face_embedding and profile.face_embedding:
        emb_a = face_embedding[:128]
        emb_b = profile.face_embedding[:128]
        min_len = min(len(emb_a), len(emb_b))
        if min_len >= 64:
            dist = math.sqrt(sum((a - b) ** 2 for a, b in zip(emb_a[:min_len], emb_b[:min_len])))
            face_match = dist < 0.55
            face_conf = max(0.85, round(1.0 - dist, 4)) if face_match else max(0.15, round(1.0 - (dist / 1.5), 4))

    await db.flush()
    await db.refresh(profile)
    return face_match, face_conf, profile


# ─────────────────────────────────────────────────────────────────────────────
# Live Interview Dedicated Verification (Isolated for InterviewSession.jsx)
# ─────────────────────────────────────────────────────────────────────────────

# A single mismatching check is usually noise (lighting, motion blur), so an
# incident starts only after several in a row; one incident is counted however
# long it lasts.
#   face:  checked every ~2.5 s. Replaying the pilot study's 896 genuine and 85
#          impostor face checks (Dec 2026): 2-in-a-row flagged 8 of 14 genuine
#          sessions (16 false incidents); 3-in-a-row flagged 5 of 14 (8 false
#          incidents) and still caught the impostor session, at its 4th check
#          instead of its 3rd.
#   voice: checked once per answer with ECAPA-TDNN (FRR ~4% per sample), so two
#          in a row is already rare for a genuine speaker.
MISMATCH_INCIDENT_AFTER = {"face": 3, "voice": 2}

# ECAPA-TDNN cosine similarity at or above which a voice sample is accepted as
# the registered speaker. Calibrated on LibriSpeech (docs/paper/benchmark/
# ECAPA_VOICE_RESULTS.md); see eval/benchmark/ecapa_voice.py.
VOICE_ECAPA_THRESHOLD = 0.34   # FAR 1% / FRR 4.1% on LibriSpeech; EER 2.63% at 0.296
# A NEW registration this similar to another account's ECAPA voice is a duplicate.
VOICE_ECAPA_DUPLICATE_THRESHOLD = 0.75


async def _voice_template_for(db, profile, session_id, probe):
    """
    The registered voice template to compare `probe` against, of the SAME kind
    (ECAPA 192-d vs legacy 64-d spectral). A session created before the owner
    re-registered their voice holds an old template, so fall back to the owner's
    current one. Returns None when no comparable template exists.
    """
    if not probe:
        return None
    from app.core import speaker_embedding as SE
    want_ecapa = SE.is_ecapa(probe)
    tpl = profile.voice_embedding
    if tpl and SE.is_ecapa(tpl) == want_ecapa:
        return tpl
    from app.repositories import session_repo, user_repo
    sess = await session_repo.get_session(db, session_id)
    if sess and sess.owner_id:
        owner = await user_repo.get_user_by_id(db, sess.owner_id)
        if owner and owner.voice_embedding and SE.is_ecapa(owner.voice_embedding) == want_ecapa:
            profile.voice_embedding = owner.voice_embedding
            return owner.voice_embedding
    return None


def _apply_check(profile: BiometricProfile, modality: str, matched: bool) -> bool:
    """
    Update streak / pass / incident counters for one face or voice check.
    Returns True when this check starts a NEW mismatch incident.
    Incident totals (`*_mismatch_count`) never reset, so a stand-in's
    mismatches can't be erased by the real candidate returning later.
    """
    streak_attr = f"{modality}_mismatch_streak"
    if matched:
        setattr(profile, f"{modality}_verify_pass", (getattr(profile, f"{modality}_verify_pass") or 0) + 1)
        setattr(profile, streak_attr, 0)
        return False
    streak = (getattr(profile, streak_attr, 0) or 0) + 1
    setattr(profile, streak_attr, streak)
    if streak == MISMATCH_INCIDENT_AFTER[modality]:
        setattr(profile, f"{modality}_mismatch_count", (getattr(profile, f"{modality}_mismatch_count") or 0) + 1)
        return True
    return False


async def record_interview_verification(
    db: AsyncSession,
    session_id: UUID,
    face_embedding: Optional[List[float]],
    voice_embedding: Optional[List[float]],
    face_arcface: Optional[List[float]] = None,
) -> Tuple[bool, bool, float, float, BiometricProfile]:
    """
    Dedicated continuous live interview verification (InterviewSession.jsx).
    Returns (face_match, voice_match, face_conf, voice_conf, updated_profile).
    face_arcface: server-side ArcFace embedding of the same frame (when available);
    used instead of the face-api descriptor if the registered template has ArcFace.
    """
    profile = await get_profile(db, session_id)
    if not profile:
        from app.repositories import session_repo, user_repo
        session_obj = await session_repo.get_session(db, session_id)
        owner_face = None
        owner_voice = None
        if session_obj and session_obj.owner_id:
            owner = await user_repo.get_user_by_id(db, session_obj.owner_id)
            if owner:
                owner_face = owner.face_embedding
                owner_voice = owner.voice_embedding
        profile = await create_or_update_profile(
            db,
            session_id=session_id,
            face_embedding=owner_face,
            voice_embedding=owner_voice,
        )
        await db.flush()

    # None = not checked in this call (e.g. only a face frame was sent). Treating
    # an unchecked modality as a mismatch used to log a false "mismatch" event
    # on every face check.
    face_match  = None
    face_conf   = 0.0
    voice_match = None
    voice_conf  = 0.0
    any_mismatch = False   # True when this call starts a new mismatch incident

    # ── Face check ───────────────────────────────────────────────────────────
    if face_embedding or face_arcface:
        from app.core.face_match import has_arcface
        registered_emb = profile.face_embedding
        # No template yet, or an ArcFace probe but the session copied the owner's
        # template before they re-registered with ArcFace: use the owner's current one.
        if not registered_emb or (face_arcface and not has_arcface(registered_emb)):
            from app.repositories import session_repo, user_repo
            session_obj = await session_repo.get_session(db, session_id)
            if session_obj and session_obj.owner_id:
                owner = await user_repo.get_user_by_id(db, session_obj.owner_id)
                if owner and owner.face_embedding and (not registered_emb or has_arcface(owner.face_embedding)):
                    registered_emb = owner.face_embedding
                    profile.face_embedding = owner.face_embedding
                    profile.face_registered = True

        if registered_emb:
            # ArcFace when both sides have it, else the face-api.js rule (app/core/face_match.py)
            from app.core.face_match import compare
            cmp = compare(registered_emb, live_faceapi=face_embedding, live_arcface=face_arcface)
            face_match, face_conf = cmp.match, cmp.confidence
            print(f"[Face check] method={cmp.method} score={cmp.score} match={cmp.match}")
        else:
            print("⚠️ [BIOMETRIC BACKEND WARNING] No registered face embedding found for candidate!")
            face_match = False
            face_conf = 0.15

        # None = no comparable template (e.g. different model): not a mismatch
        if face_match is not None and _apply_check(profile, "face", face_match):
            any_mismatch = True
            reasons = list(profile.flag_reasons or [])
            face_msg = "Face mismatch: The person on camera does not match the registered candidate."
            if face_msg not in reasons:
                reasons.append(face_msg)
                profile.flag_reasons = reasons

    # ── Voice check ──────────────────────────────────────────────────────────
    voice_template = await _voice_template_for(db, profile, session_id, voice_embedding)
    if voice_embedding and voice_template:
        from app.core import speaker_embedding as SE
        if SE.is_ecapa(voice_embedding):
            sim = SE.cosine(voice_embedding, voice_template)
            voice_match = sim >= VOICE_ECAPA_THRESHOLD
        else:
            # Legacy browser spectral profile (pilot study). Kept only so old
            # sessions still work; it does not discriminate between speakers.
            sim = voice_similarity(voice_embedding, voice_template)
            voice_match = sim >= 0.42
        voice_conf = max(0.0, round(sim, 4))
        if _apply_check(profile, "voice", voice_match):
            any_mismatch = True
            reasons = list(profile.flag_reasons or [])
            voice_msg = "Voice mismatch: The speaker does not match the registered voice profile (voice is altered from the registration)."
            if voice_msg not in reasons:
                reasons.append(voice_msg)
                profile.flag_reasons = reasons


    # ── Update fraud status ───────────────────────────────────────────────────
    if any_mismatch:
        profile.fraud_flags += 1
        _update_fraud_status(profile)

    await db.flush()
    await db.refresh(profile)
    return face_match, voice_match, face_conf, voice_conf, profile


async def record_violation(
    db: AsyncSession,
    session_id: UUID,
    violation_type: str,    # "gaze" | "camera"
    reason: str = "",
) -> BiometricProfile:
    """
    Record a gaze or camera violation and update the fraud status.
    Auto-flags the interview if the combined violation count exceeds the threshold.
    """
    profile = await get_profile(db, session_id)
    if not profile:
        raise ValueError(f"No biometric profile for session {session_id}")

    if violation_type == "gaze":
        profile.gaze_violations = (profile.gaze_violations or 0) + 1
    elif violation_type == "camera":
        profile.camera_interruptions = (profile.camera_interruptions or 0) + 1
    elif violation_type == "multi_face":
        profile.multi_face_count = (profile.multi_face_count or 0) + 1

    profile.fraud_flags += 1

    reasons = list(profile.flag_reasons or [])
    reasons.append(reason or f"{violation_type.title()} violation detected")
    profile.flag_reasons = reasons

    _update_fraud_status(profile)

    await db.flush()
    await db.refresh(profile)
    return profile


async def increment_fraud_flag(db: AsyncSession, session_id: UUID) -> BiometricProfile:
    """Generic fraud flag increment (used by verify endpoint)."""
    profile = await get_profile(db, session_id)
    if not profile:
        raise ValueError(f"No biometric profile found for session {session_id}")

    profile.fraud_flags += 1
    _update_fraud_status(profile)

    await db.flush()
    await db.refresh(profile)
    return profile


# Points deducted from 100 per recorded incident. One shared formula, used by
# every endpoint that changes a counter, so the score can't disagree with itself.
INTEGRITY_PENALTIES = {
    "face_mismatch_count": 15.0,
    "multi_face_count": 15.0,
    "voice_mismatch_count": 12.0,
    "tab_switch_count": 6.0,
    "secondary_speaker_count": 6.0,
    "copy_paste_attempts": 5.0,
    "camera_interruptions": 4.0,
    "window_blur_count": 3.0,
    "gaze_violations": 2.0,
}


def recompute_integrity(profile: BiometricProfile) -> float:
    deductions = sum((getattr(profile, field, 0) or 0) * pts for field, pts in INTEGRITY_PENALTIES.items())
    profile.integrity_score = max(0.0, min(100.0, round(100.0 - deductions, 1)))
    return profile.integrity_score


def _update_fraud_status(profile: BiometricProfile) -> None:
    """Internal: update fraud_status and interview_flagged based on counters."""
    if profile.fraud_flags >= FLAG_AT_FRAUD_COUNT:
        profile.interview_flagged = True
        profile.fraud_status = "confirmed"
    elif profile.fraud_flags >= 2:
        profile.fraud_status = "suspected"
    elif profile.fraud_flags >= 1:
        profile.fraud_status = "warned"


# ─────────────────────────────────────────────────────────────────────────────
# Math Helpers
# ─────────────────────────────────────────────────────────────────────────────

def voice_similarity(vec_a: List[float], vec_b: List[float]) -> float:
    """
    Computes speaker similarity between two voice embeddings.
    Supports both 192-dim SpeechBrain ECAPA-TDNN deep embeddings and 64-band spectral formants.
    """
    from app.core.voice_verifier import BackendVoiceVerifier
    verifier = BackendVoiceVerifier()
    return verifier.compute_voice_similarity(vec_a, vec_b)


def cosine_similarity(vec_a: List[float], vec_b: List[float]) -> float:
    """Standard Cosine Similarity for ArcFace descriptors."""
    if not vec_a or not vec_b or len(vec_a) != len(vec_b):
        return 0.0
    dot   = sum(a * b for a, b in zip(vec_a, vec_b))
    mag_a = math.sqrt(sum(a * a for a in vec_a))
    mag_b = math.sqrt(sum(b * b for b in vec_b))
    if mag_a == 0 or mag_b == 0:
        return 0.0
    return dot / (mag_a * mag_b)


def euclidean_distance(vec_a: List[float], vec_b: List[float]) -> float:
    """
    Euclidean distance — used by face-api.js descriptors.
    Supports single 128-d vectors and nested pose list matrices.
    """
    if not vec_a or not vec_b:
        return float("inf")
    
    # Flatten if vec_a or vec_b are 2D lists (multi-pose descriptors)
    v_a = vec_a[0] if (isinstance(vec_a, list) and len(vec_a) > 0 and isinstance(vec_a[0], list)) else vec_a
    v_b = vec_b[0] if (isinstance(vec_b, list) and len(vec_b) > 0 and isinstance(vec_b[0], list)) else vec_b

    if not isinstance(v_a, list) or not isinstance(v_b, list):
        return float("inf")

    m_len = min(len(v_a), len(v_b))
    if m_len == 0:
        return float("inf")

    return math.sqrt(sum((float(a) - float(b)) ** 2 for a, b in zip(v_a[:m_len], v_b[:m_len])))
