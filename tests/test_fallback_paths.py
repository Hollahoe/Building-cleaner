"""저장소가 없거나 죽었을 때의 '막다른 길'을 없앤 화면들.

2026-12-14: Vercel에 DATABASE_URL이 없어 모든 신청 화면이 "지금은 온라인 신청을 받을 수
없습니다. 잠시 뒤에 다시 들러 주세요."로 끝났습니다. 쓰레드에서 링크를 타고 온 방문자에게는
그것이 곧 이탈이었습니다. 그래서 저장소가 없어도
- 설정된 카톡·전화·이메일로 바로 이어지고,
- /check·/check/tenant 결과는 자바스크립트 없이(CSP script-src 'none') 한 번에 복사할
  진단 요약을 남깁니다.
"""

import dataclasses

from fastapi.testclient import TestClient

from app.config import Settings
from app.web import create_app

from .test_check import data_dir  # noqa: F401 - 가짜 건물 자료 폴더(다른 시험 파일과 같이 씁니다)
from .test_tenant import tenant_dir  # noqa: F401 - 가짜 입점 분석 자료 폴더

SITE = "https://buildingmoa.vercel.app"
EXAMPLE_QUERY = "%EC%9B%94%EB%93%9C%EC%BB%B5%EB%A1%9C+212"  # 월드컵로 212
DOWN = "DATABASE_URL(데이터베이스 연결 주소) 환경 변수가 없습니다."


def client_without_storage(settings, data_dir, **overrides) -> TestClient:
    return TestClient(create_app(dataclasses.replace(
        settings, check_data_dir=str(data_dir), storage_error=DOWN, **overrides)))


def copy_area(html: str) -> str:
    """복사용 상자의 글자만 꺼냅니다."""
    assert '<textarea class="copy-area" readonly' in html, "복사용 진단 요약 상자가 없습니다"
    rest = html.split('<textarea class="copy-area" readonly', 1)[1].split(">", 1)[1]
    return rest.split("</textarea>", 1)[0]


# ---------------------------------------------------------------- /check
def test_check_result_keeps_a_copyable_summary_instead_of_a_dead_end(settings, data_dir):
    res = client_without_storage(settings, data_dir).get("/check", params={"q": "가나로 10"})
    html = res.text

    assert res.status_code == 200
    assert "지금은 온라인 신청을 받을 수 없습니다" in html
    assert "잠시 뒤에 다시 들러 주세요" not in html
    assert "/diagnosis?src=check" not in html  # 저장 못 할 신청서로 보내지 않는다

    text = copy_area(html)
    assert text.startswith("[빌딩모아관리] 건물 진단 요약")
    assert "건물 주소: 서울 서초구 가나로 10 (서초동)" in text
    assert "건강검진 점수: 100점 · A등급(양호)" in text
    assert "승강기 검사 만료일:" in text
    assert "법정점검 위험:" in text
    assert "반경 300m 많은 업종:" in text and "가까운 지하철역: 가나역" in text
    assert "법정 판정이 아닙니다" in text


def test_check_summary_says_what_still_needs_checking(settings, data_dir):
    """만료일이 지난 건물은 '급한 항목 없음'으로 끝나면 안 되고 확인할 것을 적어야 합니다."""
    html = client_without_storage(settings, data_dir).get("/check", params={"q": "가나로 20"}).text
    text = copy_area(html)
    assert "승강기 검사 만료일:" in text and "자료상 이미 지남" in text
    assert "확인 필요:" in text and "소방" in text


def test_configured_channels_become_buttons_on_the_check_result(settings, data_dir):
    client = client_without_storage(settings, data_dir, contact_phone="02-1234-5678",
                                    contact_email="help@example.com", kakao_url="https://pf.kakao.com/_abc")
    html = client.get("/check", params={"q": "가나로 10"}).text

    assert 'href="https://pf.kakao.com/_abc"' in html and "카톡으로 진단서 받기" in html
    assert 'href="tel:02-1234-5678"' in html and "전화 문의" in html
    assert "이메일로 진단 요약 보내기" in html

    mailto = html.split('href="mailto:help@example.com?', 1)[1].split('"', 1)[0]
    assert "body=" in mailto
    assert "%EA%B0%80%EB%82%98%EB%A1%9C" in mailto  # 가나로 — 주소가 미리 채워진다
    assert "%EA%B1%B4%EA%B0%95%EA%B2%80%EC%A7%84%20%EC%A0%90%EC%88%98%3A%20100%EC%A0%90" in mailto  # 건강검진 점수: 100점
    assert "%20" in mailto and "+" not in mailto.split("body=", 1)[1]  # 칸 띄우기는 %20 (메일 앱에서 +가 글자로 보임)


def test_no_channel_configured_still_leaves_the_copy_box(settings, data_dir):
    html = client_without_storage(settings, data_dir).get("/check", params={"q": "가나로 10"}).text
    assert "카톡으로 진단서 받기" not in html and "전화 문의" not in html
    assert "이메일로 진단 요약 보내기" not in html
    assert copy_area(html)


def test_unfound_address_page_offers_the_channels_it_has(settings, data_dir):
    client = client_without_storage(settings, data_dir, contact_phone="02-1234-5678")
    html = client.get("/check", params={"q": "부산 해운대구 어딘가"}).text
    assert "건물을 찾지 못했습니다" in html
    assert 'href="tel:02-1234-5678"' in html and "전화 문의" in html
    assert '<textarea class="copy-area"' not in html  # 요약할 결과가 없다


# ---------------------------------------------------------------- /check/tenant
def test_tenant_result_keeps_a_copyable_summary(settings, tenant_dir):
    client = client_without_storage(settings, tenant_dir)
    html = client.get("/check/tenant", params={"q": "가나로 10", "cat": "clinic",
                                               "new": "450", "free": "3", "cost": "2,000"}).text

    assert "지금은 온라인 신청을 받을 수 없습니다" in html and "/diagnosis?" not in html
    text = copy_area(html)
    assert text.startswith("[빌딩모아관리] 입점 분석 요약")
    assert "건물 주소: 서울 서초구 가나로 10 (서초동)" in text
    assert "[입점 분석] 병·의원/약국" in text and "[임차 이득 계산]" in text
    assert "인허가 판정이 아닙니다" in text


def test_tenant_has_its_own_contact_labels(settings, tenant_dir):
    client = client_without_storage(settings, tenant_dir, contact_email="help@example.com")
    html = client.get("/check/tenant", params={"q": "가나로 10", "cat": "clinic"}).text
    assert "이메일로 진단 요약 보내기" in html
    assert 'href="mailto:help@example.com?' in html


# ---------------------------------------------------------------- 신청 화면
def test_diagnosis_page_when_storage_is_down_still_carries_the_summary(settings, data_dir):
    client = client_without_storage(settings, data_dir, kakao_url="https://pf.kakao.com/_abc")
    res = client.get("/diagnosis", params={"src": "check", "q": "가나로 10", "want": "visit"})
    html = res.text

    assert res.status_code == 503
    assert "지금은 온라인 신청을 받을 수 없습니다" in html
    assert "카톡으로 진단서 받기" in html and 'href="https://pf.kakao.com/_abc"' in html
    assert 'name="phone"' not in html and 'name="district"' not in html  # 저장 못 할 신청서는 보여 주지 않는다

    text = copy_area(html)
    assert "무료 현장 진단을 받고 싶습니다." in text
    assert "[자가진단]" in text and "건강검진 100점" in text


def test_diagnosis_page_when_storage_is_down_without_history(settings, data_dir):
    client = client_without_storage(settings, data_dir)
    html = client.get("/diagnosis").text
    assert "지금은 온라인 신청을 받을 수 없습니다" in html
    assert "연락 창구를 준비하고 있습니다" in html
    assert '<textarea class="copy-area"' not in html


def test_letter_page_when_storage_is_down_offers_a_way_to_reach_us(settings):
    client = TestClient(create_app(dataclasses.replace(
        settings, storage_error=DOWN, contact_email="help@example.com")))
    res = client.get("/letter", params={"ref": "2612-0012"})

    assert res.status_code == 503
    assert "지금은 온라인 요청을 받을 수 없습니다" in res.text
    assert "이메일로 진단 요약 보내기" in res.text
    assert 'name="phone"' not in res.text
    mailto = res.text.split('href="mailto:help@example.com?', 1)[1].split('"', 1)[0]
    assert "2612-0012" in mailto.split("body=", 1)[1].replace("%28", "(").replace("%29", ")").replace("%2D", "-")


def test_forms_are_unchanged_when_storage_works(client):
    page = client.get("/diagnosis")
    assert page.status_code == 200 and 'name="phone"' in page.text
    assert '<textarea class="copy-area"' not in page.text
    letter = client.get("/letter")
    assert letter.status_code == 200 and 'name="phone"' in letter.text


# ---------------------------------------------------------------- 예시 링크
def test_example_links_sit_under_the_search_box(client):
    for path in ("/", "/check"):
        html = client.get(path).text
        assert f'href="/check/tenant?q={EXAMPLE_QUERY}&amp;cat=clinic"' in html
        assert "예시 바로 보기: 마포구 월드컵로 212" in html
        assert "틈새 공실 수익화" in html and "cat=niche" in html


def test_both_examples_work_on_the_bundled_data(settings):
    """예시 링크는 실제로 입점 계산기와 3초 진단이 열려야 한다."""
    client = TestClient(create_app(dataclasses.replace(settings, storage_error=DOWN)))
    check_html = client.get("/check", params={"q": "월드컵로 212"}).text
    assert "건물 건강검진 점수" in check_html and "월드컵로 212" in check_html
    tenant_html = client.get("/check/tenant", params={"q": "월드컵로 212", "cat": "clinic"}).text
    assert "병·의원/약국: 주변에 얼마나 있나요" in tenant_html
    niche_html = client.get("/check/tenant", params={"q": "종로 1", "cat": "niche"}).text
    assert "틈새 공실 수익화" in niche_html


def test_pages_carry_no_inline_script_or_style(client):
    """CSP가 script-src 'none', style-src 'self'이라 새 화면도 인라인을 쓰면 안 된다."""
    for path in ("/", "/check", f"/check?q={EXAMPLE_QUERY}"):
        html = client.get(path).text
        assert "<script" not in html and " style=" not in html and "onclick" not in html
