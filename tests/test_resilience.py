"""저장소가 없거나 죽어도 첫 화면·안내 페이지가 500 없이 뜨는지.

2026-12-04에 Vercel 환경 변수(DATABASE_URL)가 빠진 상태에서 앱이 시작하자마자 실패해
`/`부터 `/healthz`까지 모두 500 FUNCTION_INVOCATION_FAILED가 났습니다. 그 재발 방지입니다.
"""

import importlib

from fastapi.testclient import TestClient

from app.config import Settings
from app.web import create_app

from .conftest import csrf_from

# 저장소 없이도 보여야 하는 화면 (첫 화면·약관·정적 파일).
ALWAYS_ON = ("/", "/privacy", "/terms", "/thanks")
# 저장이 필요한 신청 화면. 다 쓰고 나서야 실패를 알게 하지 않고, 열 때부터 안내문을 보여 준다.
NEEDS_STORAGE = ("/diagnosis", "/letter", "/partners")


def test_pages_render_when_database_url_is_missing(tmp_path):
    app = create_app(Settings(
        database_path=str(tmp_path / "x.db"),
        storage_error="DATABASE_URL(데이터베이스 연결 주소) 환경 변수가 없습니다.",
    ))
    client = TestClient(app)

    for path in ALWAYS_ON:
        res = client.get(path)
        assert res.status_code == 200, path
        assert "빌딩모아관리" in res.text

    for path in NEEDS_STORAGE:
        res = client.get(path)
        assert res.status_code == 503, path
        assert "받을 수 없습니다" in res.text
        assert "DATABASE_URL" not in res.text
        assert 'name="phone"' not in res.text  # 저장 못 할 신청서는 보여 주지 않는다

    css = client.get("/static/style.css")
    assert css.status_code == 200
    assert "btn-xl" in css.text

    # 건강 상태는 정직하게 알린다. (500이 아니라 503 + 이유)
    health = client.get("/healthz")
    assert health.status_code == 503
    assert "DATABASE_URL" in health.text


def test_submitting_a_lead_without_storage_is_a_friendly_503(tmp_path):
    app = create_app(Settings(
        database_path=str(tmp_path / "x.db"),
        storage_error="데이터베이스에 연결하지 못했습니다.",
    ))
    client = TestClient(app)
    client.get("/")  # 신청서는 안 보이지만, 열어 둔 화면에서 보내는 경우를 흉내 낸다
    token = client.cookies["csrftoken"]

    res = client.post("/diagnosis", data={
        "csrf_token": token, "name": "김건물", "phone": "01012345678",
        "district": "마포구 망원동 123-4", "building_type": "상가주택", "consent_collect": "on",
    }, follow_redirects=False)

    assert res.status_code == 503
    assert "받을 수 없습니다" in res.text
    # 저장되지 않았다는 사실을 숨기지 않는다.
    assert "저장되지 않았습니다" in res.text
    assert "사라진 것은 아닙니다" not in res.text
    assert "FUNCTION_INVOCATION_FAILED" not in res.text
    # 건물주에게 기술 용어를 그대로 보여 주지 않는다.
    assert "DATABASE_URL" not in res.text


def test_unusable_sqlite_path_does_not_stop_the_app(tmp_path):
    # 파일 자리에 디렉터리가 있어 SQLite 파일을 만들 수 없는 경우
    blocker = tmp_path / "blocked"
    blocker.write_text("not a directory")
    app = create_app(Settings(database_path=str(blocker / "app.db")))
    client = TestClient(app)

    assert app.state.storage_error
    assert client.get("/").status_code == 200
    assert client.get("/healthz").status_code == 503


def test_database_failure_at_request_time_returns_503_not_500(tmp_path):
    db = tmp_path / "live.db"
    app = create_app(Settings(database_path=str(db), admin_password="pw"))
    client = TestClient(app)
    token = csrf_from(client.get("/diagnosis").text)

    # 앱을 띄운 뒤에 DB 파일이 망가진 상황 (연결 자체가 실패)
    db.parent.mkdir(parents=True, exist_ok=True)
    db.mkdir()

    res = client.post("/diagnosis", data={
        "csrf_token": token, "name": "김건물", "phone": "01012345678",
        "district": "마포구 망원동 123-4", "building_type": "상가주택", "consent_collect": "on",
    }, follow_redirects=False)

    assert res.status_code == 503
    assert "받을 수 없습니다" in res.text


def test_font_is_served_as_a_font_with_long_cache(tmp_path):
    """글꼴은 font/woff2로 나가야 브라우저가 받아 씁니다(파이썬 mimetypes에 없어 text/plain이던 문제)."""
    app = create_app(Settings(database_path=str(tmp_path / "x.db")))
    res = TestClient(app).get("/static/fonts/PretendardVariable.woff2")
    assert res.status_code == 200
    assert res.headers["content-type"].startswith("font/woff2")
    assert "immutable" in res.headers.get("cache-control", "")


def test_asgi_boots_on_vercel_without_database_url(monkeypatch, tmp_path):
    monkeypatch.setenv("VERCEL", "1")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "app.db"))

    asgi = importlib.reload(importlib.import_module("app.asgi"))
    client = TestClient(asgi.app)

    for path in ("/", "/privacy", "/terms"):
        assert client.get(path).status_code == 200, path
    assert client.get("/static/style.css").status_code == 200
    assert client.get("/healthz").status_code == 503
    assert "DATABASE_URL" in client.get("/healthz").text


def test_last_resort_app_still_serves_pages_when_startup_fails():
    from app.web import _failure_app

    client = TestClient(_failure_app(RuntimeError("DATABASE_URL 없음")))
    root = client.get("/")
    assert root.status_code == 503
    assert "빌딩모아관리" in root.text  # 안내문이 아니라 진짜 첫 화면
    assert client.get("/privacy").status_code == 503
    assert client.get("/static/style.css").status_code == 200
    assert client.get("/healthz").status_code == 503


def test_admin_without_storage_is_503_not_500(tmp_path):
    app = create_app(Settings(
        admin_password="pw", database_path=str(tmp_path / "x.db"),
        storage_error="데이터베이스에 연결하지 못했습니다.",
    ))
    res = TestClient(app).get("/admin", auth=("admin", "pw"))
    assert res.status_code == 503
    assert "DATABASE_URL" not in res.text
