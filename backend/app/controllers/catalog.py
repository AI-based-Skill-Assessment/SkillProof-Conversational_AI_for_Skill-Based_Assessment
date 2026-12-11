"""
app/controllers/catalog.py
GET /api/v1/catalog/skills — the skills and target roles a candidate may declare.

Public and static (~250 short entries), so the browser fetches it once and
filters as the candidate types.
"""

from fastapi import APIRouter, Response

from app.core.skills_catalog import catalog

router = APIRouter()


@router.get("/catalog/skills", summary="Skills and target roles a candidate can choose from")
async def get_skill_catalog(response: Response) -> dict:
    response.headers["Cache-Control"] = "public, max-age=3600"
    return catalog()
