"""
Declare Skills: only roles and skills from the catalogue are accepted.
"""
import pytest

from app.core import skills_catalog as C


def test_catalogue_has_clean_unique_names():
    names = [s["name"] for s in C.SKILLS]
    assert len(names) == len(set(n.lower() for n in names))
    for expected in ("Python", "PHP", "PyTorch", "GraphQL", "SQL", "Data Structures and Algorithms", "CI/CD"):
        assert expected in names
    assert "Php" not in names and "Graphql" not in names


def test_every_ocr_vocabulary_skill_is_selectable():
    from app.core.skills_vocab import ALL_SKILLS_SET
    missing = [s for s in ALL_SKILLS_SET if C.match_skill(s) is None]
    assert missing == []


@pytest.mark.parametrize("typed,expected", [
    ("python", "Python"), ("  PYTHON ", "Python"), ("reactjs", "React"), ("dsa", "Data Structures and Algorithms"),
    ("oops", "Object-Oriented Programming"), ("golang", "Go"), ("k8s", "Kubernetes"), ("sql", "SQL"),
])
def test_known_skills_and_short_forms_match(typed, expected):
    assert C.match_skill(typed) == expected


@pytest.mark.parametrize("typed", ["asdf", "p", "pyth", "being awesome", "python; drop table", ""])
def test_unknown_or_partial_skills_are_rejected(typed):
    assert C.match_skill(typed) is None


def test_valid_declaration_is_normalised_and_deduplicated():
    role, skills = C.validate_declaration("python developer", "python, Python, reactjs, SQL")
    assert role == "Python Developer"
    assert skills == ["Python", "React", "SQL"]


def test_unknown_role_is_rejected():
    with pytest.raises(ValueError, match="not a recognised role"):
        C.validate_declaration("Chief Vibes Officer", "Python")


def test_unknown_skills_are_listed_in_the_error():
    with pytest.raises(ValueError, match="'asdf'.*'qwerty'"):
        C.validate_declaration("Python Developer", "Python, asdf, qwerty")


def test_empty_and_too_many_skills_are_rejected():
    with pytest.raises(ValueError, match="at least one"):
        C.validate_declaration("Python Developer", " , ,")
    too_many = ", ".join(s["name"] for s in C.SKILLS[: C.MAX_DECLARED_SKILLS + 1])
    with pytest.raises(ValueError, match="at most"):
        C.validate_declaration("Python Developer", too_many)


# ── API ───────────────────────────────────────────────────────────────────────

def test_catalog_endpoint_is_public(client):
    r = client.get("/api/v1/catalog/skills")
    assert r.status_code == 200
    data = r.json()
    assert "Python Developer" in data["roles"]
    assert any(s["name"] == "Python" for s in data["skills"])
    assert data["max_skills"] == C.MAX_DECLARED_SKILLS


@pytest.mark.parametrize("role,skills,needle", [
    ("Python Developer", "asdf", "Not recognised"),
    ("Being Awesome", "Python", "not a recognised role"),
])
def test_ingest_rejects_free_text_before_creating_a_session(client, monkeypatch, role, skills, needle):
    from app.repositories import session_repo

    async def must_not_create(*a, **k):
        raise AssertionError("session created for invalid input")

    monkeypatch.setattr(session_repo, "create_session", must_not_create)
    r = client.post("/api/v1/ingest", data={"role": role, "skill_text": skills})
    assert r.status_code == 400
    assert needle in r.json()["detail"]
