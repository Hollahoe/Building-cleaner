"""환경 변수로 바꾸는 설정.

브랜드 이름, 연락처, 관리자 비밀번호처럼 운영하면서 바뀌는 값은 코드가 아니라
환경 변수로 넣습니다. 값의 의미는 `.env.example`에 정리돼 있습니다.
"""

from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    # 2026-12-15 '빌딩모아관리'에서 '빌딩매치'로 이름을 바꿨습니다(영문 BuildingMatch).
    brand_name: str = "빌딩매치"
    brand_name_en: str = "BuildingMatch"
    service_area: str = "서울"
    contact_phone: str = ""
    contact_email: str = ""
    kakao_url: str = ""
    business_info: str = "사업자 정보는 사업자등록 후 기재합니다."
    fee_text: str = "정해진 월 요금으로 받습니다. 가격표는 정해지는 대로 이 화면에 공개합니다."
    privacy_officer: str = ""
    admin_password: str = ""
    # Supabase 등 Postgres 연결 주소. 있으면 SQLite 대신 이걸 씁니다.
    database_url: str = ""
    database_path: str = "data/app.db"
    cookie_secure: bool = False
    # 저장소를 쓸 수 없을 때 그 이유. 비어 있으면 정상입니다.
    # 앱은 이 값이 있어도 기동하고, 저장이 필요한 화면에서만 안내문을 보여 줍니다.
    storage_error: str = ""
    # 건물 자가진단(/check)이 읽는 자료 폴더. 비어 있으면 앱에 들어 있는 app/checkdata 를 씁니다.
    check_data_dir: str = ""


# 예전 이름. 호스팅 환경 변수에 옛 이름이 남아 있어도 화면에는 새 이름이 나오게 바꿔 씁니다.
LEGACY_BRAND_NAMES = {"빌딩모아관리": "빌딩매치", "빌딩모아": "빌딩매치"}


def _brand_name(default: str) -> str:
    raw = os.getenv("BRAND_NAME", "").strip()
    if not raw:
        return default
    return LEGACY_BRAND_NAMES.get(raw, raw)


DATABASE_URL_MISSING = (
    "DATABASE_URL(데이터베이스 연결 주소) 환경 변수가 없습니다. "
    "Vercel 프로젝트 설정의 Environment Variables에 Supabase 연결 주소를 넣고 다시 배포하세요."
)


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def load_settings() -> Settings:
    d = Settings()
    # Vercel 함수의 파일은 저장이 유지되지 않으므로 SQLite로 돌리면 신청 기록이 사라집니다.
    # 그래서 Vercel에서는 Postgres 주소가 필수인데, 없다고 시작을 포기하지는 않습니다.
    # (시작을 포기하면 첫 화면·개인정보·이용 안내까지 모두 500이 됩니다.)
    missing_db_url = bool(os.getenv("VERCEL")) and not os.getenv("DATABASE_URL", "").strip()
    return Settings(
        brand_name=_brand_name(d.brand_name),
        brand_name_en=os.getenv("BRAND_NAME_EN", d.brand_name_en).strip() or d.brand_name_en,
        service_area=os.getenv("SERVICE_AREA", d.service_area),
        contact_phone=os.getenv("CONTACT_PHONE", d.contact_phone),
        contact_email=os.getenv("CONTACT_EMAIL", d.contact_email),
        kakao_url=os.getenv("KAKAO_URL", d.kakao_url),
        business_info=os.getenv("BUSINESS_INFO", d.business_info),
        fee_text=os.getenv("FEE_TEXT", d.fee_text),
        privacy_officer=os.getenv("PRIVACY_OFFICER", d.privacy_officer),
        admin_password=os.getenv("ADMIN_PASSWORD", d.admin_password),
        database_url=os.getenv("DATABASE_URL", d.database_url),
        database_path=os.getenv("DATABASE_PATH", d.database_path),
        cookie_secure=_env_bool("COOKIE_SECURE", d.cookie_secure),
        storage_error=DATABASE_URL_MISSING if missing_db_url else "",
    )
