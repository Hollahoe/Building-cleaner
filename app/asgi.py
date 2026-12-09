"""서버 실행 진입점.

- 로컬·Docker: `uvicorn app.asgi:app`
- Vercel: `app/` 폴더의 `asgi.py`에 있는 `app`을 자동으로 찾아 실행합니다.

환경 변수에서 설정을 읽어 앱을 만듭니다. 테스트는 `create_app(settings)`를 직접 씁니다.

DB 주소가 없거나 DB가 죽은 경우는 `app/web.py`가 받아서 화면마다 안내문을 보여 줍니다.
그마저 실패해 앱을 아예 만들지 못하면 Vercel은 모든 경로에
`500 FUNCTION_INVOCATION_FAILED`만 돌려주고 이유는 로그에만 남깁니다. 그래서 마지막
안전망으로, 정적 파일과 첫 화면·개인정보·이용 안내를 그대로 보여 주는 앱으로 시작합니다.
"""

from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from .config import Settings, load_settings
from .web import create_app, describe_storage_error

BASE_DIR = Path(__file__).resolve().parent


def _failure_app(exc: BaseException) -> FastAPI:
    reason = describe_storage_error(exc)
    app = FastAPI(title="빌딩모아관리", docs_url=None, redoc_url=None, openapi_url=None)

    try:
        settings = load_settings()
    except Exception:  # noqa: BLE001 - 설정을 못 읽어도 화면은 떠야 합니다.
        settings = Settings()

    try:
        app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")
        templates = Jinja2Templates(directory=BASE_DIR / "templates")
    except Exception:  # noqa: BLE001 - 템플릿까지 없으면 글자만이라도 보여 줍니다.
        templates = None

    pages = {"/": "index.html", "/privacy": "privacy.html", "/terms": "terms.html"}
    # 신청·등록 화면은 저장이 안 되므로 안내문으로 보낸다.
    notice = {"/diagnosis", "/partners", "/thanks"}

    @app.get("/{path:path}", response_class=HTMLResponse)
    def unavailable(request: Request, path: str = ""):
        if path == "healthz":
            return PlainTextResponse(f"fail: {reason}", status_code=503)
        if path.startswith("static/"):
            return PlainTextResponse("정적 파일을 찾지 못했습니다.", status_code=404)
        key = "/" if not path else "/" + path.rstrip("/")
        if templates is not None and key in pages:
            return templates.TemplateResponse(
                request, pages[key], {"s": settings, "reason": reason},
                status_code=503, headers={"X-Site-Mode": "read-only"},
            )
        if templates is not None and key in notice:
            return templates.TemplateResponse(
                request, "unavailable.html", {"s": settings, "reason": reason},
                status_code=503, headers={"X-Site-Mode": "read-only"},
            )
        return PlainTextResponse(
            f"서버가 저장소에 연결하지 못했습니다.\n{reason}\n", status_code=503,
        )

    return app


try:
    app: FastAPI = create_app()
except Exception as exc:  # noqa: BLE001 - 어떤 오류든 500 화면 대신 이유를 보여 줍니다.
    app = _failure_app(exc)
