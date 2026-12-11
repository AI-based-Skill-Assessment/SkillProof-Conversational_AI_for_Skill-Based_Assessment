"""
Rate limiting: login guessing, upload floods and AI-quota abuse get 429s;
normal use (including the interview's frequent face checks) does not.
"""
from starlette.requests import Request

from app.security import rate_limit as RL


def test_sliding_window_allows_up_to_the_limit_then_blocks():
    lim = RL.SlidingWindowLimiter()
    key = ("auth", "1.2.3.4")
    assert all(lim.hit(key, 3, 60, now=100 + i) is None for i in range(3))
    retry = lim.hit(key, 3, 60, now=103)
    assert retry is not None and 1 <= retry <= 60


def test_window_slides_so_old_requests_expire():
    lim = RL.SlidingWindowLimiter()
    key = ("auth", "1.2.3.4")
    for i in range(3):
        lim.hit(key, 3, 60, now=100 + i)
    assert lim.hit(key, 3, 60, now=161) is None       # the first request is now >60 s old


def test_clients_and_groups_are_counted_separately():
    lim = RL.SlidingWindowLimiter()
    for i in range(3):
        lim.hit(("auth", "1.1.1.1"), 3, 60, now=100)
    assert lim.hit(("auth", "2.2.2.2"), 3, 60, now=100) is None
    assert lim.hit(("upload", "1.1.1.1"), 3, 60, now=100) is None


def test_rule_matching():
    names = lambda p, m="POST": [r.name for r in RL.rules_for(p, m)]
    assert names("/api/v1/auth/user/login") == ["auth", "default"]
    assert names("/api/v1/auth/org/register") == ["auth", "default"]
    assert names("/api/v1/auth/user/refresh") == ["refresh", "default"]
    assert names("/api/v1/ingest") == ["upload", "default"]
    assert names("/api/v1/interview/transcribe") == ["ai", "default"]
    assert names("/api/v1/score/abc") == ["ai", "default"]
    assert names("/api/v1/biometric/interview-verify") == ["default"]
    assert names("/api/v1/catalog/skills", "GET") == ["default"]
    assert names("/docs", "GET") == []


def _request(ip, headers=None):
    scope = {"type": "http", "method": "GET", "path": "/", "headers": [(k.lower().encode(), v.encode()) for k, v in (headers or {}).items()],
             "client": (ip, 1234)}
    return Request(scope)


def test_forwarded_header_is_ignored_unless_trusted():
    req = _request("10.0.0.1", {"X-Forwarded-For": "203.0.113.9, 10.0.0.1"})
    assert RL.client_ip(req, trust_proxy=False) == "10.0.0.1"
    assert RL.client_ip(req, trust_proxy=True) == "203.0.113.9"


# These use /ingest with an invalid declaration: it is rejected (400) before any
# database access, so the tests never touch a real database.
_BAD_DECLARATION = {"role": "Not A Role", "skill_text": "asdf"}


def test_flooding_an_endpoint_gets_429_with_retry_after(client):
    codes = [client.post("/api/v1/ingest", data=_BAD_DECLARATION).status_code for _ in range(11)]
    assert codes[:10] == [400] * 10          # normal handling up to the limit
    assert codes[10] == 429
    r = client.post("/api/v1/ingest", data=_BAD_DECLARATION)
    assert r.status_code == 429
    assert int(r.headers["Retry-After"]) >= 1
    assert "Too many requests" in r.json()["detail"]


def test_login_paths_are_in_the_strict_group():
    auth = next(r for r in RL.RULES if r.name == "auth")
    assert auth.limit == 10 and auth.window_s == 60
    for path in ("/api/v1/auth/user/login", "/api/v1/auth/org/login", "/api/v1/auth/admin/login",
                 "/api/v1/auth/admin/2fa", "/api/v1/auth/user/register", "/api/v1/auth/me/change-password"):
        assert auth.pattern.match(path), path


def test_429_still_has_cors_headers_for_the_browser(client):
    for _ in range(11):
        r = client.post("/api/v1/ingest", data=_BAD_DECLARATION, headers={"Origin": "http://localhost:5173"})
    assert r.status_code == 429
    assert r.headers.get("access-control-allow-origin") == "http://localhost:5173"


def test_interview_face_check_rate_is_well_within_the_default_limit():
    # The interview checks the face every ~2.5 s (24/min); the default allows 300/min.
    assert RL.DEFAULT.limit / (RL.DEFAULT.window_s / 60) >= 24 * 5
