"""우편 안내문(진단서)을 받고 들어오는 짧은 신청과 유입 경로 기록."""

import sqlite3

from fastapi.testclient import TestClient

from app.config import Settings
from app.forms import lead_source
from app.web import create_app

from .conftest import ADMIN_PASSWORD, VALID_PERSON, csrf_from

AUTH = ("admin", ADMIN_PASSWORD)
LETTER = {"district": "서초구 서초동 123-4", "name": "김건물", "phone": "01012345678", "consent_collect": "on"}


def test_letter_page_asks_only_for_address_name_and_phone(client):
    res = client.get("/letter?ref=2612-0012")
    assert res.status_code == 200
    assert 'value="2612-0012"' in res.text  # QR로 들어오면 진단서 번호가 채워져 있다
    for field in ("district", "name", "phone"):
        assert f'name="{field}"' in res.text
    assert 'name="building_type"' not in res.text
    # 다른 구에 보내는 우편이므로 이 화면의 제목에는 서비스 지역을 넣지 않는다.
    assert "마포구" not in res.text.split("</title>")[0]


def test_letter_request_is_saved_with_its_source(client, repo):
    token = csrf_from(client.get("/letter").text)
    res = client.post("/letter", data={**LETTER, "ref": "2612-0012", "csrf_token": token},
                      follow_redirects=False)
    assert res.status_code == 303

    lead = repo.list_leads()[0]
    assert (lead["district"], lead["phone"], lead["source"]) == ("서초구 서초동 123-4", "010-1234-5678", "우편 2612-0012")
    assert "유입: 우편 2612-0012" in client.get("/admin/leads", auth=AUTH).text
    csv_text = client.get("/admin/export/leads.csv", auth=AUTH).text
    assert "유입 경로" in csv_text and "우편 2612-0012" in csv_text


def test_letter_request_needs_consent_and_a_sane_number(client, repo):
    token = csrf_from(client.get("/letter").text)
    res = client.post("/letter", data={"district": "서초구", "name": "김건물", "phone": "01012345678",
                                       "ref": "<script>", "csrf_token": token})
    assert res.status_code == 400
    assert "동의해야" in res.text and "진단서 번호를 확인" in res.text
    assert "<script>" not in res.text
    assert repo.list_leads() == []


def test_diagnosis_form_carries_the_source_from_the_link(client, repo):
    form = client.get("/diagnosis?src=kakao")
    assert 'name="src" value="kakao"' in form.text
    client.post("/diagnosis", data={**VALID_PERSON, "src": "kakao", "consent_collect": "on",
                                    "csrf_token": csrf_from(form.text)})
    assert repo.list_leads()[0]["source"] == "카톡"
    # 링크 없이 들어온 신청에는 표시가 없다.
    assert 'name="src"' not in client.get("/diagnosis").text


def test_lead_source_ignores_unknown_values():
    assert lead_source("mail", "2612-0012") == "우편 2612-0012"
    assert lead_source("MAIL") == "우편"
    assert lead_source("mail", "x' OR 1=1") == "우편"
    assert lead_source("evil", "2612-0012") == ""


def test_existing_database_gets_the_source_column(tmp_path):
    # 유입 경로 열이 생기기 전에 만들어진 DB
    db = tmp_path / "old.db"
    with sqlite3.connect(db) as conn:
        conn.execute("""CREATE TABLE leads (id INTEGER PRIMARY KEY AUTOINCREMENT, created_at TEXT NOT NULL,
            name TEXT NOT NULL, phone TEXT NOT NULL, district TEXT NOT NULL, building_type TEXT NOT NULL,
            floor_area TEXT NOT NULL DEFAULT '', floors INTEGER, has_elevator INTEGER, monthly_cost BIGINT,
            concerns TEXT NOT NULL DEFAULT '', message TEXT NOT NULL DEFAULT '', consent_collect_at TEXT NOT NULL,
            consent_marketing INTEGER NOT NULL DEFAULT 0, status TEXT NOT NULL DEFAULT '신규',
            admin_memo TEXT NOT NULL DEFAULT '')""")
        conn.execute("INSERT INTO leads (created_at, name, phone, district, building_type, consent_collect_at) "
                     "VALUES ('2026-12-01T10:00:00+09:00', '옛신청', '010-0000-0000', '마포구', '기타', '2026-12-01')")

    client = TestClient(create_app(Settings(database_path=str(db), admin_password=ADMIN_PASSWORD)))
    token = csrf_from(client.get("/letter").text)
    assert client.post("/letter", data={**LETTER, "csrf_token": token}, follow_redirects=False).status_code == 303

    page = client.get("/admin/leads", auth=AUTH).text
    assert "옛신청" in page and "유입: 우편" in page
