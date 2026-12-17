import sys
import asyncio
import os

# Ensure safe UTF-8 logging on Windows terminals without UnicodeEncodeError
if sys.stdout and hasattr(sys.stdout, 'reconfigure'):
    try:
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    except Exception:
        pass
if sys.stderr and hasattr(sys.stderr, 'reconfigure'):
    try:
        sys.stderr.reconfigure(encoding='utf-8', errors='replace')
    except Exception:
        pass

from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import settings
from app.database import init_redis, close_redis
from app.controllers.ingest import router as ingest_router
from app.controllers.verify import router as verify_router
from app.controllers.interview import router as interview_router
from app.controllers.score import router as score_router
from app.controllers.voice_interview import router as voice_router
from app.controllers.biometric import router as biometric_router
from app.controllers.liveness import router as liveness_router
from app.controllers.catalog import router as catalog_router
from app.controllers.auth import router as auth_router
from app.controllers.admin_mgmt import router as admin_mgmt_router
from app.controllers.org_portal import router as org_portal_router
from app.controllers.drives import router as drives_router
from app.controllers.live_voice import router as live_router


@asynccontextmanager
async def lifespan(app: FastAPI):
    # ── Startup ──────────────────────────────────────────────────────────────
    print(f"Starting {settings.APP_NAME} in environment: {settings.APP_ENV}")
    await init_redis()

    # Run auto migrations to ensure tables and all columns exist
    try:
        from app.database_migration import run_auto_migrations
        await run_auto_migrations()
    except Exception as e:
        print(f"[Startup] DB migration warning: {e}")

    # Seed default admin account (no-op if already exists)
    try:
        from app.database import async_session_factory
        from app.repositories.admin_repo import ensure_default_admin
        async with async_session_factory() as db:
            await ensure_default_admin(db)
            await db.commit()
        print(f"[Auth] Admin account ready: {settings.ADMIN_EMAIL}")
    except Exception as e:
        print(f"[Auth] Admin seed skipped: {e}")

    # Biometric retention: purge expired data now and then once a day
    async def _retention_loop():
        from app.database import async_session_factory
        from app.services.retention_service import purge_expired_biometrics
        while True:
            try:
                async with async_session_factory() as db:
                    result = await purge_expired_biometrics(db)
                    await db.commit()
                if result.get("profiles_cleared") or result.get("research_samples_deleted"):
                    print(f"[Retention] {result}")
            except Exception as e:
                print(f"[Retention] Skipped: {e}")
            await asyncio.sleep(24 * 3600)

    retention_task = asyncio.create_task(_retention_loop())

    # Load the speaker model (~40 s on CPU) in the background at startup, so the
    # first voice check doesn't make a candidate wait for it.
    async def _preload_speaker_model():
        from app.core import speaker_embedding
        ok = await asyncio.to_thread(speaker_embedding.is_available)
        print(f"[Voice] Speaker model {'ready' if ok else 'unavailable'}")

    asyncio.create_task(_preload_speaker_model())

    # Same for ArcFace (TensorFlow load + model build, ~10 s), so the first face
    # check doesn't stall. Without deepface installed this just logs "unavailable".
    async def _preload_face_model():
        from app.core import arcface
        ok = await asyncio.to_thread(arcface.is_available)
        print(f"[Face] ArcFace {'ready' if ok else 'unavailable (using face-api.js descriptors)'}")

    asyncio.create_task(_preload_face_model())

    yield

    # ── Shutdown ─────────────────────────────────────────────────────────────
    retention_task.cancel()
    print("Shutting down resources...")
    await close_redis()


app = FastAPI(
    title=settings.APP_NAME,
    description=(
        "SkillProof — Conversational AI for Skill-Based Assessment.\n\n"
        "**Real-Time Interview**: Connect via WebSocket at `/api/v1/interview/{session_id}/ws`\n\n"
        "**Auth**: Use `/api/v1/auth/user/login`, `/api/v1/auth/org/login`, or `/api/v1/auth/admin/login`"
    ),
    version="2.0.0",
    lifespan=lifespan
)

# ── CORS ──────────────────────────────────────────────────────────────────────
_cors_origins = [o.strip() for o in settings.CORS_ORIGINS.split(",") if o.strip()]
# Private-network addresses (10.x, 172.16-31.x, 192.168.x) on the Vite port, for QR / LAN access
_lan_origin_regex = (
    r"^https?://(10\.\d+\.\d+\.\d+|172\.(1[6-9]|2\d|3[01])\.\d+\.\d+|192\.168\.\d+\.\d+)(:\d+)?$"
    if settings.CORS_ALLOW_LAN else None
)

# Rate limiting is added BEFORE CORS so CORS stays the outer layer and a
# 429 "too many requests" reply still carries CORS headers the browser can read.
from app.security.rate_limit import RateLimitMiddleware  # noqa: E402

app.add_middleware(
    RateLimitMiddleware,
    enabled=settings.RATE_LIMIT_ENABLED,
    trust_proxy=settings.TRUST_PROXY_HEADERS,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_origin_regex=_lan_origin_regex,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ── API Routers ───────────────────────────────────────────────────────────────
# Auth
app.include_router(auth_router,       prefix="/api/v1", tags=["Authentication"])
app.include_router(admin_mgmt_router, prefix="/api/v1", tags=["Admin Management"])
app.include_router(org_portal_router, prefix="/api/v1", tags=["Organisation Portal"])
app.include_router(drives_router,     prefix="/api/v1", tags=["Placement Drives"])

# Assessment pipeline (existing)
app.include_router(ingest_router,     prefix="/api/v1", tags=["Ingest"])
app.include_router(verify_router,     prefix="/api/v1", tags=["Verification"])
app.include_router(voice_router,      prefix="/api/v1", tags=["Voice Interview"])
app.include_router(interview_router,  prefix="/api/v1", tags=["Interview"])
app.include_router(score_router,      prefix="/api/v1", tags=["Scores"])
app.include_router(biometric_router,  prefix="/api/v1", tags=["Biometrics"])
app.include_router(liveness_router,   prefix="/api/v1", tags=["Biometrics"])
app.include_router(catalog_router,    prefix="/api/v1", tags=["Ingest"])
app.include_router(live_router,       prefix="/api/v1", tags=["Live Interview (Pipecat)"])


@app.get("/health", tags=["Health"])
async def health_check():
    return {
        "status": "healthy",
        "app_name": settings.APP_NAME,
        "version": "2.0.0",
        "environment": settings.APP_ENV,
        "auth": "JWT (Bearer)",
    }


@app.get("/server-info", tags=["Health"])
async def server_info():
    """Returns the server's LAN IP so the frontend can generate correct QR codes."""
    import socket
    lan_ip = "localhost"
    try:
        # Connect to external address to discover which local interface is used for LAN
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        lan_ip = s.getsockname()[0]
        s.close()
    except Exception:
        try:
            lan_ip = socket.gethostbyname(socket.gethostname())
        except Exception:
            lan_ip = "localhost"
    return {"lan_ip": lan_ip, "port": settings.PORT, "frontend_port": 5173}


# The legacy standalone HTML pages (biometric_enroll.html, score_card.html,
# interview_room.html) and their /enroll, /score-card and /interview routes were
# removed: the React frontend replaced them, and they could not authenticate
# against owned sessions. They remain available in git history.
