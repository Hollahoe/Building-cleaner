import re

from .conftest import VALID_PERSON, csrf_from


def test_home_is_consultation_first_and_has_security_headers(client):
    res = client.get("/")
    assert res.status_code == 200
    assert "빌딩매치" in res.text
    assert 'href="/diagnosis">병원 유치·개원 무료 상담</a>' in res.text
    assert "공동구매" not in res.text
    assert res.headers["X-Frame-Options"] == "DENY"
    assert "script-src 'none'" in res.headers["Content-Security-Policy"]


def test_brand_is_buildingmatch_with_english_name(client):
    """2026-12-15 '빌딩모아관리'에서 '빌딩매치(BuildingMatch)'로 이름을 바꿨다."""
    html = client.get("/").text
    assert "빌딩매치" in html
    assert "빌딩모아관리" not in html
    assert 'og:site_name" content="빌딩매치 BuildingMatch"' in html
    assert "<title>빌딩매치 · " in html
    assert "공동구매" not in html


def test_home_states_the_reverse_matching_moat(client):
    """해자: 건물 스펙으로 병원·학원·틈새 임차인을 역으로 매칭한다는 점이 첫 화면에 보인다."""
    html = client.get("/").text
    assert "빌딩매치는 건물주 편에 섭니다" in html
    assert "역으로 찾는" in html
    assert "3~7층 꼬마빌딩" in html
    tenant = client.get("/check/tenant").text
    assert "역으로 찾아" in tenant
    assert "역매칭" in tenant


def test_home_leads_with_the_tenant_pivot(client):
    """정면 피벗: 법정점검 1장이 아니라 병원·고수익 업종 유치로 월세·건물값이 오르는지가 첫 화면이다."""
    html = client.get("/")
    assert "내 건물에 병원 들이면" in html.text and "월세와 건물값" in html.text
    assert 'action="/check/tenant"' in html.text  # 주소를 넣으면 바로 병원 유치 분석으로 간다
    assert 'action="/check"' not in html.text
    assert "승강기·소방·전기 점검,<br>언제 끝나는지 아세요?" not in html.text
    # 솔루션 카드: 3개 전문 업종 + 틈새 공실 수익화
    for cat in ("clinic", "academy", "special", "niche"):
        assert f'href="/check/tenant?cat={cat}"' in html.text
    for words in ("병원 유치·개원 토탈 프로그램", "틈새 공실 수익화", "1.5~2배", "상층부 공실 쪼개기",
                  "셀프스토리지", "에지 AI·GPU 서버실", "샵인샵"):
        assert words in html.text, words
    # 법적 안전선을 첫 화면에서 밝힌다.
    assert "중개·알선하지 않습니다" in html.text and "제휴 공인중개사" in html.text


def test_home_is_readable_for_seniors(client):
    """P1: 큰 글씨 CTA와 전화·카톡 동선, 주소+연락처 중심 신청 안내."""
    html = client.get("/").text
    assert "btn-xl" in html
    assert "52.3%" in html
    assert "휴대폰이 어려우셔도 됩니다" in html
    assert "건물 주소와 연락처만 있으면" in html


def test_home_links_only_to_pages_that_exist(client):
    links = set(re.findall(r'href="(/[^"#]*)"', client.get("/").text))
    assert {"/diagnosis", "/partners", "/privacy", "/terms"} <= links
    for link in links:
        assert client.get(link).status_code == 200, link


def test_group_buying_pages_are_gone(client):
    for path in ("/rounds", "/rounds/test-1", "/demand", "/admin/demand", "/admin/rounds/new",
                 "/admin/export/demand.csv"):
        assert client.get(path, auth=("admin", "test-admin-pw")).status_code == 404, path


def _diagnosis(client, **fields):
    token = csrf_from(client.get("/diagnosis").text)
    data = {"csrf_token": token, **fields}
    return client.post("/diagnosis", data=data, follow_redirects=False)


def test_consultation_form_asks_for_address(client):
    page = client.get("/diagnosis").text
    assert "<h1>무료 상담 신청</h1>" in page
    assert "병원 유치·개원 토탈 프로그램" in page
    assert '1. 건물 정보' in page
    assert '<label for="district">건물 주소' in page
    assert page.index('id="district"') < page.index('id="name"'), "주소를 연락처보다 먼저 물어야 합니다"
    assert "공동구매" not in page


def test_diagnosis_requires_collect_consent(client, repo):
    res = _diagnosis(client, **VALID_PERSON)
    assert res.status_code == 400
    assert "개인정보 수집·이용에 동의해야" in res.text
    assert 'value="김건물"' in res.text  # 입력값이 유지됨
    assert repo.list_leads() == []


def test_diagnosis_success_normalizes_values(client, repo):
    res = _diagnosis(client, **VALID_PERSON, consent_collect="on", monthly_cost="120만",
                     has_elevator="no", concerns=["청소", "소방 점검", "없는항목"])
    assert res.status_code == 303
    assert res.headers["location"] == "/thanks?kind=diagnosis"
    [lead] = repo.list_leads()
    assert lead["phone"] == "010-1234-5678"
    assert lead["district"] == "마포구 망원동 123-4"
    assert lead["monthly_cost"] == 1200000
    assert lead["has_elevator"] == 0
    assert lead["concerns"] == "청소, 소방 점검"
    assert lead["consent_marketing"] == 0
    assert lead["status"] == "신규"


def test_diagnosis_validation_errors(client, repo):
    res = _diagnosis(client, name="", phone="123", district="", building_type="성", consent_collect="on")
    assert res.status_code == 400
    for msg in ("이름을(를) 입력", "전화번호를 확인", "건물 주소을(를) 입력", "건물 유형을(를) 골라"):
        assert msg in res.text
    assert repo.list_leads() == []


def test_post_without_csrf_is_rejected(client, repo):
    client.get("/diagnosis")
    res = client.post("/diagnosis", data={**VALID_PERSON, "consent_collect": "on"})
    assert res.status_code == 403
    assert repo.list_leads() == []


def test_post_with_wrong_csrf_is_rejected(client, repo):
    client.get("/diagnosis")
    res = client.post("/diagnosis", data={**VALID_PERSON, "consent_collect": "on", "csrf_token": "x" * 40})
    assert res.status_code == 403


def test_honeypot_submission_is_dropped(client, repo):
    res = _diagnosis(client, **VALID_PERSON, consent_collect="on", website="http://spam")
    assert res.status_code == 303
    assert repo.list_leads() == []


def test_user_input_is_escaped(client, repo, app):
    app.state.settings  # noqa: B018
    _diagnosis(client, **{**VALID_PERSON, "name": "<script>x</script>"}, consent_collect="on")
    res = client.get("/admin/leads", auth=("admin", "test-admin-pw"))
    assert "<script>x</script>" not in res.text
    assert "&lt;script&gt;" in res.text


def test_thanks_pages(client):
    assert "진단 신청이 접수됐습니다" in client.get("/thanks").text
    assert "업체 등록이 접수됐습니다" in client.get("/thanks?kind=partner").text


def test_static_pages(client):
    for path in ("/privacy", "/terms", "/partners", "/thanks"):
        res = client.get(path)
        assert res.status_code == 200
        assert "공동구매" not in res.text, path
    assert client.get("/healthz").text == "ok"
