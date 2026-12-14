from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "app"


def test_demo_login_requires_server_mode_and_issues_restricted_cookie() -> None:
    route = (APP / "api" / "demo-login" / "route.ts").read_text(encoding="utf-8")

    assert 'process.env.DEMO_MODE !== "true"' in route
    assert "hasSameOrigin(request)" in route
    assert "httpOnly: true" in route
    assert 'sameSite: "lax"' in route
    assert 'secure: process.env.NODE_ENV === "production"' in route
    assert "maxAge: DEMO_SESSION_MAX_AGE_SECONDS" in route
    assert "console." not in route
    assert "DEMO_SESSION_COOKIE, \"\"" in route


def test_demo_middleware_verifies_cookie_and_backend_proxy_stays_offline() -> None:
    middleware = (ROOT / "middleware.ts").read_text(encoding="utf-8")
    proxy = (APP / "api" / "backend" / "[...path]" / "route.ts").read_text(encoding="utf-8")

    assert 'process.env.DEMO_MODE === "true"' in middleware
    assert "verifyDemoSessionToken(demoSession, getDemoSessionSecret())" in middleware
    assert "DEMO_SESSION_COOKIE" in middleware
    assert 'process.env.DEMO_MODE === "true"' in proxy
    assert proxy.index('process.env.DEMO_MODE === "true"') < proxy.index("fetch(target, init)")


def test_demo_fixture_contract_covers_both_sample_reviews_and_sample_reads() -> None:
    fixtures = (APP / "demo" / "fixtures.ts").read_text(encoding="utf-8")
    api = (APP / "lib" / "api.ts").read_text(encoding="utf-8")

    assert "Home-service ad" in fixtures
    assert "demoMetaFindings" in fixtures
    assert "demoBrandJob" in fixtures
    assert "awaiting_creative_director" in fixtures
    assert "demoRubrics" in fixtures
    assert "demoRightsByProject" in fixtures
    assert "demoVersionHistories" in fixtures
    assert "demoUser" in fixtures
    assert "getDemoProject(projectId)" in api
    assert "demoFixtures.demoProjects" in api
    assert "demoFixtures.demoProjectSummary" in api
    assert "demoFixtures.demoJobs[jobId]" in api
    assert "demoFixtures.demoFindingsByJob[jobId]" in api
    assert "demoFixtures.getDemoRights(projectId)" in api
    assert "demoFixtures.getDemoVersions(projectId)" in api
