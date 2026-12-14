"""웹 앱: 공개 페이지(창구·상담 신청·업체 등록)와 관리자 화면."""

from __future__ import annotations

import csv
import io
import mimetypes
import sqlite3
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlencode

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse, Response
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from . import check, forms, tenant
from .config import DATABASE_URL_MISSING, Settings, load_settings
from .db import LEAD_STATUSES, PARTNER_STATUSES, Repo
from .security import (
    CSRF_COOKIE,
    CSRF_FIELD,
    SECURITY_HEADERS,
    check_admin,
    check_csrf,
    csv_safe,
    new_csrf_token,
)

BASE_DIR = Path(__file__).resolve().parent

# 윈도우·일부 파이썬에는 woff2 형식이 등록돼 있지 않아 글꼴이 text/plain으로 나갑니다.
# 브라우저가 글꼴로 받아들이도록 형식을 알려 줍니다.
mimetypes.add_type("font/woff2", ".woff2")
mimetypes.add_type("font/woff", ".woff")


class StaticFilesWithFontCache(StaticFiles):
    """정적 파일. 글꼴은 한 번 받으면 오래 두고 씁니다(파일 이름이 바뀌면 새로 받습니다)."""

    async def get_response(self, path: str, scope):  # type: ignore[override]
        response = await super().get_response(path, scope)
        if path.replace("\\", "/").startswith("fonts/") and response.status_code == 200:
            response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        return response


class StorageUnavailable(RuntimeError):
    """저장소(DB)를 쓸 수 없을 때. 500 대신 이유를 적은 안내 화면을 보여 줍니다."""


# DB가 죽었을 때 나는 오류들. 이 오류만 안내 화면으로 바꾸고, 나머지는 그대로 둡니다.
_DB_ERRORS: tuple[type[BaseException], ...] = (sqlite3.Error,)
try:  # psycopg는 Postgres를 쓸 때만 필요합니다.
    import psycopg  # type: ignore[import-not-found]
except Exception:  # noqa: BLE001 - 설치돼 있지 않아도 SQLite로 돌 수 있습니다.
    pass
else:
    _DB_ERRORS = (*_DB_ERRORS, psycopg.Error)


def won(value: int | None) -> str:
    return "-" if value is None else f"{value:,}원"


def describe_storage_error(exc: BaseException) -> str:
    """화면에 보여 줄, 사람이 읽을 수 있는 실패 이유."""
    if isinstance(exc, RuntimeError) and "DATABASE_URL" in str(exc):
        return DATABASE_URL_MISSING
    if isinstance(exc, StorageUnavailable):
        return str(exc)
    return (
        f"데이터베이스에 연결하지 못했습니다({type(exc).__name__}). "
        "연결 주소·비밀번호와 Supabase 프로젝트 상태를 확인하세요."
    )


def contact_mailto(settings: Settings, subject: str, body: str) -> str:
    """이메일 앱을 열어 그대로 보낼 수 있는 mailto 주소. 연락 이메일이 없으면 빈 글자."""
    email = settings.contact_email.strip()
    if not email:
        return ""
    # mailto의 본문은 %20과 %0A로 인코딩합니다('+'는 메일 앱에 따라 글자 그대로 보입니다).
    return f"mailto:{email}?subject={quote(subject, safe='')}&body={quote(body, safe='')}"


COPY_FOOTNOTE = "공개 자료(승강기·상가·지하철·임대료 통계)로 만든 참고 요약이며, 법정 판정이 아닙니다."

# 모든 결과 화면과 복사 요약에 같은 문구로 들어가는 프로그램 설명(중개가 아니라는 선을 함께 적습니다).
PROGRAM_LINE = ("[병원 유치·개원 토탈 프로그램] 건물주는 빈 층을 병·의원 장기 임차(5~10년)로 바꾸는 검토를, "
                "개원 준비 의사는 경쟁 밀도·전기승압·배수·주차·용도 확인과 개원 후 정기관리까지 한 번에 상담받습니다. "
                "직접 중개·알선이 아니라 데이터 기반 타당성·시설 적합성 컨설팅이며, 임대차 계약은 제휴 공인중개사를 통해 맺습니다.")
NICHE_COPY_LINE = ("[틈새 공실 수익화] 상층부(3~6층) 무인 공유오피스·1인 샵인샵·촬영 스튜디오, "
                   "지하·저층 셀프스토리지·소형 에지 서버실 세팅과 위탁 운영 상담도 같은 창구에서 받습니다.")


def area_label(gus: list[str]) -> str:
    """화면에 보여 줄 자료 범위. 서울 25개 구를 다 갖췄으면 그렇게 적습니다."""
    if len(gus) == 25 and all(g.endswith("구") for g in gus):
        return "서울 25개 구"
    return "·".join(gus)


def check_copy_text(settings: Settings, result: dict[str, Any] | None) -> str:
    """결과 화면에서 한 번에 복사해 카톡·문자로 보낼 수 있는 진단 요약."""
    if not result or result.get("kind") not in ("building", "area"):
        return ""
    health = result["health"]
    facts = health["facts"]
    lines = [f"[{settings.brand_name}] 건물 진단 요약", f"건물 주소: {result['address']}"]
    if health["score"] is not None:
        lines.append(f"건강검진 점수: {health['score']}점 · {health['grade']}등급({health['word']}) "
                     f"· 공개 자료로 확인된 {health['confirmed']}개 항목 기준")
    else:
        lines.append("건강검진 점수: 공개 자료로 확인된 항목이 적어 내지 않음 · 현장 확인 필요")
    if facts.get("expiry"):
        days = facts.get("days_left")
        when = f"{days}일 남음" if days is not None and days >= 0 else "자료상 이미 지남, 검사 여부 확인 필요"
        lines.append(f"승강기 검사 만료일: {facts['expiry']:%Y-%m-%d} ({when})")
    urgent = [risk["title"] for risk in result["risks"] if risk["level"] in ("soon", "bad")]
    past = facts.get("days_left") is not None and facts["days_left"] < 0
    if urgent:
        lines.append("법정점검 위험: " + " / ".join(urgent))
    elif not past:
        # 만료일이 이미 지난 건물은 위의 만료일 줄이 이미 말합니다(급한 항목 없음으로 끝내지 않음).
        lines.append("법정점검 위험: 만료됐거나 곧 만료되는 항목은 없음")
    checks = [risk["title"] for risk in result["risks"] if risk["level"] == "check"]
    if checks:
        lines.append("확인 필요: " + ", ".join(checks))
    location = result["location"]
    if location.get("top300"):
        lines.append("반경 300m 많은 업종: " + ", ".join(f"{name} {n}곳" for name, n in location["top300"][:3] if n))
        lines.append("이 건물에 병·의원·전문업종을 들이면 임대수익이 어떻게 달라지는지는 첫 화면에서 주소만 다시 넣으면 볼 수 있습니다.")
    if location.get("station"):
        station = location["station"]
        lines.append(f"가까운 지하철역: {station['name']}역 {station['distance']:,}m")
    lines.append(COPY_FOOTNOTE)
    return "\n".join(lines)


def tenant_copy_text(settings: Settings, result: dict[str, Any] | None) -> str:
    """입점 분석 화면에서 한 번에 복사할 수 있는 요약(신청서에 적히는 줄과 같은 내용)."""
    if not result or result.get("kind") not in ("building", "area") or not result.get("tenant"):
        return ""
    lines = [f"[{settings.brand_name}] 입점 분석 요약", f"건물 주소: {result['address']}", *tenant.summary_lines(result),
             NICHE_COPY_LINE if result["tenant"]["market"].get("models") else PROGRAM_LINE]
    lines.append("공개 자료와 건물주님이 적어 주신 숫자로 만든 참고 요약이며, 인허가 판정이 아닙니다.")
    return "\n".join(lines)


def check_context(settings: Settings, q: str, fire: str, elec: str, lift: str, storage_ok: bool) -> dict[str, Any]:
    """건물 자가진단 화면에 넘길 값. 가공해 둔 공공 자료만 읽고 저장소는 쓰지 않습니다."""
    data = check.load(settings.check_data_dir)
    result = check.diagnose(data, q, fire=fire, electric=elec, lift=lift) if q.strip() else None
    cta = {"src": "check"}
    if result:
        cta["q"] = result["address"] if result["kind"] == "building" else result["query"]
        cta.update({k: result[v] for k, v in (("fire", "fire"), ("elec", "electric"), ("lift", "lift")) if result[v]})
    copy_text = check_copy_text(settings, result)
    address = result["address"] if copy_text else ""
    return {"r": result, "gus": data.meta["gus"], "area_label": area_label(data.meta["gus"]),
            "storage_ok": storage_ok, "cta_query": urlencode(cta),
            "tenant_categories": tenant.CATEGORIES,
            "keep_query": urlencode({k: v for k, v in cta.items() if k != "src"}),
            "copy_text": copy_text,
            "mailto": contact_mailto(settings, f"[{settings.brand_name}] 건물 진단 문의" + (f" — {address}" if address else ""),
                                     (copy_text + "\n\n" if copy_text else "")
                                     + "위 진단 요약을 받아 정리해 주시면 감사하겠습니다.\n연락받으실 번호: "),
            "mailto_plain": contact_mailto(settings, f"[{settings.brand_name}] 건물 진단 문의",
                                           "안녕하세요. 건물 진단을 요청드립니다.\n건물 주소: \n연락받으실 번호: ")}


def tenant_context(settings: Settings, params: Any, storage_ok: bool) -> dict[str, Any]:
    """전문 업종 입점 분석 화면에 넘길 값. 건물 자가진단과 같이 저장소를 쓰지 않습니다."""
    data = check.load(settings.check_data_dir)
    q = params.get("q", "")
    answers = {k: params.get(k, "") for k in ("fire", "elec", "lift")}
    result = tenant.analyze(data, q, params.get("cat", ""), params, fire=answers["fire"], electric=answers["elec"],
                            lift=answers["lift"]) if q.strip() else None
    keep: dict[str, str] = {}  # 화면을 옮겨 다녀도 들고 다닐 값(주소와 건물주 답)
    if result:
        keep["q"] = result["address"] if result["kind"] == "building" else result["query"]
        keep.update({k: result[v] for k, v in (("fire", "fire"), ("elec", "electric"), ("lift", "lift")) if result[v]})
    cta = {"src": "check", **keep, "want": "tenant"}
    if result and result.get("tenant"):
        cta["cat"] = result["cat"]
        sim = result["tenant"]["sim"]
        if sim["done"]:
            cta.update({k: v for k, v in sim["values"].items() if v})
    copy_text = tenant_copy_text(settings, result)
    address = result["address"] if copy_text else ""
    label = result["tenant"]["label"] if copy_text else "업종 입점"
    return {"r": result, "gus": data.meta["gus"], "area_label": area_label(data.meta["gus"]),
            "storage_ok": storage_ok, "tenant_categories": tenant.CATEGORIES, "won": tenant.won,
            "keep": keep, "keep_query": urlencode(keep), "cta_query": urlencode(cta),
            "copy_text": copy_text,
            "mailto": contact_mailto(settings, f"[{settings.brand_name}] {label} 입점 진단 문의" + (f" — {address}" if address else ""),
                                     (copy_text + "\n\n" if copy_text else "")
                                     + "위 요약을 받아 입점 준비 진단을 정리해 주시면 감사하겠습니다.\n연락받으실 번호: "),
            "mailto_plain": contact_mailto(settings, f"[{settings.brand_name}] 건물 진단 문의",
                                           "안녕하세요. 건물 진단을 요청드립니다.\n건물 주소: \n연락받으실 번호: ")}


def check_prefill(settings: Settings, q: str, want: str, fire: str, elec: str, lift: str,
                  params: Any = None) -> dict[str, str]:
    """자가진단에서 넘어온 신청서에 건물 주소와 진단 요약을 미리 적어 둡니다."""
    data = check.load(settings.check_data_dir)
    extra: list[str] = []
    ask = {"report": "이 진단표를 카톡이나 PDF로 받고 싶습니다.", "visit": "무료 현장 진단을 받고 싶습니다."}.get(want, "")
    if want == "tenant" and params is not None:
        result = tenant.analyze(data, q, params.get("cat", ""), params, fire=fire, electric=elec, lift=lift)
        extra = tenant.summary_lines(result)
        label = result["tenant"]["label"] if result.get("tenant") else "전문 업종"
        ask = f"{label} 유치·개원 상담(입점 타당성·시설 적합성·개원 후 정기관리)을 받고 싶습니다."
    else:
        result = check.diagnose(data, q, fire=fire, electric=elec, lift=lift)
    found = result["kind"] == "building"
    address = result["address"] if found else result["query"]
    summary = result["summary"] if found else f"[자가진단] {address} · 공개 자료에서 건물을 찾지 못함"
    return {"district": address[:100], "message": "\n".join(filter(None, (ask, summary, *extra)))[:1000]}


def create_app(settings: Settings | None = None) -> FastAPI:
    """앱을 만듭니다. 만드는 도중에 무엇이 실패해도 예외를 밖으로 보내지 않습니다.

    Vercel은 이 모듈을 읽는 순간 실패하면 모든 경로에 `500 FUNCTION_INVOCATION_FAILED`만
    돌려주고 이유는 로그에만 남깁니다. 그래서 마지막 안전망으로, 정적 파일과 첫 화면·
    개인정보·이용 안내를 그대로 보여 주는 앱으로 대신 시작합니다.
    """
    try:
        return _create_app(settings)
    except Exception as exc:  # noqa: BLE001 - 어떤 오류든 500 화면 대신 이유를 보여 줍니다.
        return _failure_app(exc)


def _failure_app(exc: BaseException) -> FastAPI:
    reason = describe_storage_error(exc)
    app = FastAPI(title="빌딩모아관리", docs_url=None, redoc_url=None, openapi_url=None)

    try:
        settings = load_settings()
    except Exception:  # noqa: BLE001 - 설정을 못 읽어도 화면은 떠야 합니다.
        settings = Settings()

    try:
        app.mount("/static", StaticFilesWithFontCache(directory=BASE_DIR / "static"), name="static")
        templates = Jinja2Templates(directory=BASE_DIR / "templates")
    except Exception:  # noqa: BLE001 - 템플릿까지 없으면 글자만이라도 보여 줍니다.
        templates = None

    pages = {"/": "index.html", "/privacy": "privacy.html", "/terms": "terms.html"}
    # 신청·등록 화면은 저장이 안 되므로 안내문으로 보낸다.
    notice = {"/diagnosis", "/letter", "/partners", "/thanks"}

    if templates is not None:
        # 건물 자가진단은 저장소를 쓰지 않으므로 이 상태에서도 그대로 보여 줍니다.
        @app.get("/check", response_class=HTMLResponse)
        def building_check(request: Request, q: str = "", fire: str = "", elec: str = "", lift: str = ""):
            ctx = check_context(settings, q, fire, elec, lift, storage_ok=False)
            return templates.TemplateResponse(request, "check.html", {"s": settings, **ctx})

        @app.get("/check/tenant", response_class=HTMLResponse)
        def tenant_check(request: Request):
            ctx = tenant_context(settings, request.query_params, storage_ok=False)
            return templates.TemplateResponse(request, "tenant.html", {"s": settings, **ctx})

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


def _create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or load_settings()
    # 저장소를 못 만들더라도 앱은 뜹니다. DB를 쓰지 않는 화면(첫 화면·개인정보·이용 안내·
    # /healthz·정적 파일)은 그대로 보이고, 저장이 필요한 화면만 안내문으로 바꿉니다.
    storage_error = settings.storage_error
    repo: Repo | None = None
    if not storage_error:
        try:
            repo = Repo(settings.database_path, settings.database_url)
        except Exception as exc:  # noqa: BLE001 - 어떤 오류든 500 대신 이유를 보여 줍니다.
            storage_error = describe_storage_error(exc)
    app = FastAPI(title=settings.brand_name, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.settings = settings
    app.state.repo = repo
    app.state.storage_error = storage_error
    app.mount("/static", StaticFilesWithFontCache(directory=BASE_DIR / "static"), name="static")

    templates = Jinja2Templates(directory=BASE_DIR / "templates")
    templates.env.filters["won"] = won
    basic = HTTPBasic(auto_error=False)

    @app.middleware("http")
    async def csrf_cookie_and_headers(request: Request, call_next):
        token = request.cookies.get(CSRF_COOKIE, "")
        fresh = None
        if len(token) < 20:
            fresh = token = new_csrf_token()
        request.state.csrf_token = token
        response = await call_next(request)
        if fresh:
            response.set_cookie(
                CSRF_COOKIE, fresh, httponly=True, samesite="lax",
                secure=settings.cookie_secure, max_age=60 * 60 * 24 * 7,
            )
        for name, value in SECURITY_HEADERS.items():
            response.headers.setdefault(name, value)
        if request.url.path.startswith("/admin"):
            response.headers["X-Robots-Tag"] = "noindex, nofollow"
            response.headers["Cache-Control"] = "no-store"
        return response

    def render(request: Request, name: str, context: dict[str, Any] | None = None,
               status_code: int = 200) -> HTMLResponse:
        ctx = {
            "s": settings,
            "csrf_field": CSRF_FIELD,
            "csrf_token": request.state.csrf_token,
            "honeypot": forms.HONEYPOT_FIELD,
            "categories": forms.PARTNER_CATEGORIES,
            "building_types": forms.BUILDING_TYPES,
        }
        ctx.update(context or {})
        return templates.TemplateResponse(request, name, ctx, status_code=status_code)

    def store() -> Repo:
        """저장소를 쓰는 화면에서 부릅니다. 없으면 안내 화면(503)으로 넘깁니다."""
        if repo is None:
            raise StorageUnavailable(storage_error)
        return repo

    def unavailable(request: Request, reason: str, status_code: int = 503) -> HTMLResponse:
        return render(request, "unavailable.html", {"reason": reason}, status_code=status_code)

    @app.exception_handler(StorageUnavailable)
    async def storage_unavailable(request: Request, exc: StorageUnavailable):
        return unavailable(request, str(exc))

    @app.middleware("http")
    async def storage_guard(request: Request, call_next):
        """앱이 뜬 뒤에 DB가 죽어도 500 대신 안내 화면을 보여 줍니다."""
        try:
            return await call_next(request)
        except _DB_ERRORS as exc:
            return unavailable(request, describe_storage_error(exc))

    # ------------------------------------------------------------------ 공개 페이지
    @app.get("/", response_class=HTMLResponse)
    def home(request: Request):
        return render(request, "index.html")

    # 건물 자가진단. 주소만 받아 공공 자료로 바로 결과를 보여 줍니다(저장소를 쓰지 않습니다).
    @app.get("/check", response_class=HTMLResponse)
    def building_check(request: Request, q: str = "", fire: str = "", elec: str = "", lift: str = ""):
        return render(request, "check.html", check_context(settings, q, fire, elec, lift, not storage_error))

    # 전문 업종 입점 분석과 임차 이득 계산(2단계). 자가진단과 같이 저장소를 쓰지 않습니다.
    @app.get("/check/tenant", response_class=HTMLResponse)
    def tenant_check(request: Request):
        return render(request, "tenant.html", tenant_context(settings, request.query_params, not storage_error))

    @app.get("/partners", response_class=HTMLResponse)
    def partner_form(request: Request):
        if storage_error:
            return unavailable(request, storage_error)
        return render(request, "partners.html", {
            "values": {}, "errors": {}, "bulk_choices": forms.BULK_DISCOUNT_CHOICES,
        })

    @app.post("/partners", response_class=HTMLResponse)
    async def partner_submit(request: Request):
        form = await request.form()
        check_csrf(request, form)
        if forms.is_spam(form):
            return RedirectResponse("/thanks?kind=partner", status_code=303)
        data, errors = forms.validate_partner(form)
        if errors:
            return render(request, "partners.html", {
                "values": data, "errors": errors, "bulk_choices": forms.BULK_DISCOUNT_CHOICES,
            }, status_code=400)
        store().add_partner(data)
        return RedirectResponse("/thanks?kind=partner", status_code=303)

    @app.get("/diagnosis", response_class=HTMLResponse)
    def diagnosis_form(request: Request, src: str = "", ref: str = "", q: str = "", want: str = "",
                       fire: str = "", elec: str = "", lift: str = ""):
        values = {"src": src[:10], "ref": ref[:16]}
        copy_text = ""
        if src == "check" and q.strip():
            values.update(check_prefill(settings, q, want, fire, elec, lift, request.query_params))
            copy_text = values["message"]
        mailto = contact_mailto(
            settings, f"[{settings.brand_name}] 건물 진단 문의",
            (copy_text + "\n\n" if copy_text else "")
            + "위 내용으로 진단서를 정리해 받고 싶습니다.\n연락받으실 번호: ",
        )
        # 저장소가 없으면 신청서 대신 연락 창구와 복사해 둘 요약을 보여 줍니다(다 쓰고 나서 알게 하지 않음).
        return render(request, "diagnosis.html", {
            "values": values, "errors": {}, "concerns": forms.CONCERNS, "selected": [],
            "storage_ok": not storage_error, "copy_text": copy_text if storage_error else "", "mailto": mailto,
        }, status_code=503 if storage_error else 200)

    @app.post("/diagnosis", response_class=HTMLResponse)
    async def diagnosis_submit(request: Request):
        form = await request.form()
        check_csrf(request, form)
        if forms.is_spam(form):
            return RedirectResponse("/thanks?kind=diagnosis", status_code=303)
        data, errors = forms.validate_diagnosis(form)
        if errors:
            return render(request, "diagnosis.html", {
                "values": data, "errors": errors, "concerns": forms.CONCERNS,
                "selected": form.getlist("concerns"), "storage_ok": True, "copy_text": "", "mailto": "",
            }, status_code=400)
        store().add_lead(data)
        return RedirectResponse("/thanks?kind=diagnosis", status_code=303)

    # 우편 안내문(진단서)을 받은 분이 들어오는 짧은 화면. 진단서의 QR과 주소가 여기로 옵니다.
    @app.get("/letter", response_class=HTMLResponse)
    def letter_form(request: Request, ref: str = ""):
        ref = ref[:16].upper()
        mailto = contact_mailto(
            settings, f"[{settings.brand_name}] 우편 안내문 문의",
            f"우편으로 받은 진단서({ref or '번호 모름'})를 전화로 설명받고 싶습니다.\n건물 주소: \n연락받으실 번호: ",
        )
        # 저장소가 없어도 전화·카톡·이메일로 이어질 수 있게 합니다.
        return render(request, "letter.html", {
            "values": {"ref": ref}, "errors": {}, "storage_ok": not storage_error, "mailto": mailto,
        }, status_code=503 if storage_error else 200)

    @app.post("/letter", response_class=HTMLResponse)
    async def letter_submit(request: Request):
        form = await request.form()
        check_csrf(request, form)
        if forms.is_spam(form):
            return RedirectResponse("/thanks?kind=diagnosis", status_code=303)
        data, errors = forms.validate_letter(form)
        if errors:
            return render(request, "letter.html", {"values": data, "errors": errors, "storage_ok": True, "mailto": ""}, status_code=400)
        store().add_lead(data)
        return RedirectResponse("/thanks?kind=diagnosis", status_code=303)

    @app.get("/thanks", response_class=HTMLResponse)
    def thanks(request: Request, kind: str = "diagnosis"):
        return render(request, "thanks.html", {"kind": kind})

    @app.get("/privacy", response_class=HTMLResponse)
    def privacy(request: Request):
        return render(request, "privacy.html")

    @app.get("/terms", response_class=HTMLResponse)
    def terms(request: Request):
        return render(request, "terms.html")

    @app.get("/healthz", response_class=PlainTextResponse)
    def healthz():
        # 화면은 떠 있어도 저장소가 죽었으면 '정상'이라고 답하지 않습니다.
        if storage_error:
            return PlainTextResponse(f"fail: {storage_error}", status_code=503)
        return "ok"

    # ------------------------------------------------------------------ 관리자
    def require_admin(credentials: HTTPBasicCredentials | None = Depends(basic)) -> None:
        check_admin(credentials, settings.admin_password)

    admin = [Depends(require_admin)]

    @app.get("/admin", response_class=HTMLResponse, dependencies=admin)
    def admin_home(request: Request):
        return render(request, "admin/home.html", {
            "lead_counts": store().lead_status_counts(), "partner_count": len(store().list_partners()),
        })

    async def _status_update(request: Request, table: str, row_id: int,
                             statuses: tuple[str, ...]) -> None:
        form = await request.form()
        check_csrf(request, form)
        status, memo, errors = forms.validate_status_update(form, statuses)
        if errors or not store().update_status(table, row_id, status, memo):
            raise HTTPException(400, "저장하지 못했습니다. 입력값을 확인해 주세요.")

    @app.get("/admin/leads", response_class=HTMLResponse, dependencies=admin)
    def admin_leads(request: Request):
        return render(request, "admin/leads.html", {
            "leads": store().list_leads(), "statuses": LEAD_STATUSES,
        })

    @app.post("/admin/leads/{lead_id}", dependencies=admin)
    async def admin_lead_update(request: Request, lead_id: int):
        await _status_update(request, "leads", lead_id, LEAD_STATUSES)
        return RedirectResponse(f"/admin/leads#lead-{lead_id}", status_code=303)

    @app.get("/admin/partners", response_class=HTMLResponse, dependencies=admin)
    def admin_partners(request: Request):
        return render(request, "admin/partners.html", {
            "partners": store().list_partners(), "statuses": PARTNER_STATUSES,
        })

    @app.post("/admin/partners/{partner_id}", dependencies=admin)
    async def admin_partner_update(request: Request, partner_id: int):
        await _status_update(request, "partners", partner_id, PARTNER_STATUSES)
        return RedirectResponse(f"/admin/partners#pt-{partner_id}", status_code=303)

    # ---- CSV 내보내기 ------------------------------------------------------
    def csv_response(filename: str, header: list[str], rows: list[list[Any]]) -> Response:
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(header)
        for r in rows:
            writer.writerow([csv_safe(v) for v in r])
        # 엑셀에서 한글이 깨지지 않도록 UTF-8 BOM을 붙입니다.
        return Response(
            "﻿" + buf.getvalue(),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    def yes_no(v: int | None) -> str:
        return "예" if v else "아니오"

    @app.get("/admin/export/leads.csv", dependencies=admin)
    def export_leads():
        header = ["id", "신청일시", "이름", "연락처", "건물 주소", "건물 유형", "연면적", "층수",
                  "승강기", "월 관리비(원)", "고민 항목", "남긴 말", "소식 수신 동의", "상태", "메모",
                  "유입 경로"]
        rows = [[
            r["id"], r["created_at"], r["name"], r["phone"], r["district"], r["building_type"],
            r["floor_area"], r["floors"],
            {1: "있음", 0: "없음"}.get(r["has_elevator"], ""), r["monthly_cost"], r["concerns"],
            r["message"], yes_no(r["consent_marketing"]), r["status"], r["admin_memo"], r["source"],
        ] for r in store().list_leads()]
        return csv_response("leads.csv", header, rows)

    @app.get("/admin/export/partners.csv", dependencies=admin)
    def export_partners():
        header = ["id", "등록일시", "상호", "담당자", "연락처", "이메일", "용역 항목", "작업 지역",
                  "등록·신고 정보", "묶음 할인", "남긴 말", "상태", "메모"]
        rows = [[
            p["id"], p["created_at"], p["company"], p["contact_name"], p["phone"], p["email"],
            p["categories"], p["service_area"], p["license_info"], p["bulk_discount"],
            p["message"], p["status"], p["admin_memo"],
        ] for p in store().list_partners()]
        return csv_response("partners.csv", header, rows)

    return app
