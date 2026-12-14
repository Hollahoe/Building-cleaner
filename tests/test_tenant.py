"""전문 업종 입점 분석과 임차 이득 계산(/check/tenant): 가공 → 분포 → 조건 점검 → 계산 → 화면 → 신청서 연결.

아주 작은 가짜 자료를 가공 도구에 넣어 만든 폴더로 시험합니다.
(가나로 10 = 의원·약국이 든 양호한 건물, 가나로 20 = 노래방·주점·학원이 든 건물, 가나로 30 = 승강기 없는 미용실 건물)
"""

import argparse
import dataclasses
from datetime import timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import check, tenant
from app.web import _failure_app, create_app

from .conftest import VALID_PERSON, csrf_from
from .test_check import ELEVATOR_HEADER, TODAY, at, builder, write_csv, write_xlsx, years_ago, zip_of

STORE_HEADER = ["상호명", "상권업종대분류코드", "상권업종대분류명", "상권업종소분류코드", "시군구명", "법정동명", "대지구분명",
                "지번본번지", "지번부번지", "도로명", "건물본번지", "건물부번지", "건물명", "경도", "위도"]
SIM = {"cur": "", "mg": "30", "new": "450", "free": "3", "cost": "2,000", "years": "5"}


@pytest.fixture(scope="module")
def tenant_dir(tmp_path_factory) -> Path:
    src = tmp_path_factory.mktemp("tenant_src")
    out = tmp_path_factory.mktemp("tenantdata")
    soon, past = (TODAY + timedelta(days=200)).isoformat(), (TODAY - timedelta(days=30)).isoformat()
    shop, a, b = "제2종근린생활시설", "서울특별시 서초구 가나로 10 (서초동)", "서울특별시 서초구 가나로 20 (서초동)"
    elevators = zip_of(src / "elev.zip", "설치현황.csv", ELEVATOR_HEADER, [
        ["김철수", a, "서울", "서초구", soon, "승객용", "5", shop, years_ago(10), years_ago(10), "운행중", "100"],
        ["김철수", a, "서울", "서초구", soon, "소방구조/장애인용", "5", shop, years_ago(10), years_ago(10), "운행중", "101"],
        ["김철수", a, "서울", "서초구", soon, "자동차용", "5", shop, years_ago(10), years_ago(10), "운행중", "102"],
        ["상가", b, "서울", "서초구", past, "승객화물용", "4", shop, years_ago(31), years_ago(26), "운행중", "200"],
    ])
    inspections = write_csv(src / "insp.csv", ["검사결과이력조회코드", "검사일자", "검사종류", "검사결과"],
                            [["100", "2026-03-02", "정기", "합격"]])
    coords = write_csv(src / "coords.csv", ["건물명", "건물주소", "경도", "위도"], [["김철수", a, *at(0)], ["상가", b, *at(200)]])
    road, other = "서울특별시 서초구 가나로", "서울특별시 강남구 마바로"

    def store(name, big, big_name, small, gu, dong, lot, street, number, where):
        return [name, big, big_name, small, gu, dong, "대지", lot, "", street, number, "", "가나빌딩", *where]

    stores = zip_of(src / "stores.zip", "상가정보_서울_202609.csv", STORE_HEADER, [
        store("비밀의원", "Q1", "보건의료", "Q10201", "서초구", "서초동", "100", road, "10", at(0)),
        store("비밀약국", "G2", "소매", "G21501", "서초구", "서초동", "100", road, "10", at(0)),
        store("비밀치과", "Q1", "보건의료", "Q10210", "서초구", "서초동", "200", road, "20", at(200)),
        store("비밀노래방", "R1", "예술·스포츠", "R10407", "서초구", "서초동", "200", road, "20", at(200)),
        store("비밀주점", "I2", "음식", "I21101", "서초구", "서초동", "200", road, "20", at(200)),
        store("비밀학원", "P1", "교육", "P10501", "서초구", "서초동", "200", road, "20", at(200)),
        store("비밀미용실", "S2", "수리·개인", "S20701", "서초구", "서초동", "300", road, "30", at(400)),
        store("옆 구 약국", "G2", "소매", "G21501", "강남구", "역삼동", "1", other, "1", at(100, 100)),
        store("옆 구 동물병원", "M1", "과학·기술", "M11101", "강남구", "역삼동", "2", other, "2", at(450)),
        store("옆 구 식당", "I2", "음식", "I20101", "강남구", "역삼동", "3", other, "3", at(50)),
    ])
    near = at(250)
    stations = write_xlsx(src / "stations.xlsx", [["역사명", "노선명", "역위도", "역경도"], ["가나", "2호선", near[1], near[0]]])
    rent = write_csv(src / "rent.csv", ["area", "period", "rent", "vacancy", "avg_floors", "avg_area", "sample"], [
        ["서울", "2026년 2분기", "56.7", "9.7", "4", "669", "1449"],
        ["교대역", "2026년 2분기", "35.9", "3.7", "5", "966", "24"],
    ])
    income = write_csv(src / "income.csv", ["area", "period", "income_return"],
                       [["서울", "2026년 2분기", "0.60"], ["교대역", "2026년 2분기", "0.55"]])
    builder.build(argparse.Namespace(
        gu=["서초구"], elevators=elevators, inspections=inspections, coords=coords, stores=stores, stations=stations,
        ridership=None, rent=rent, income_return=income, out=out, elevators_asof=TODAY.isoformat(),
        stores_asof="2026년 9월", stations_asof="2026년 6월",
    ))
    return out


@pytest.fixture
def tenant_client(settings, tenant_dir):
    return TestClient(create_app(dataclasses.replace(settings, check_data_dir=str(tenant_dir))))


def rows_of(result) -> dict:
    return {r["name"]: r for r in result["tenant"]["market"]["rows"]}


def checks_of(result) -> dict:
    return {c["title"]: c for c in result["tenant"]["checks"]}


# ---------------------------------------------------------------- 가공
def test_builder_counts_fine_categories_around_and_inside_each_building(tenant_dir):
    data = check.load(str(tenant_dir))
    keys = [k for k, _ in data.meta["tenant_groups"]]
    assert len(keys) == 13 and [k for k, _ in data.meta["harm_groups"]] == ["karaoke", "bar", "motel", "arcade", "pc"]
    b10 = check.find(data, "가나로 10").building
    t300, t500, inside = (dict(zip(keys, check._ints(raw))) for raw in (b10.raw_t300, b10.raw_t500, b10.raw_tin))
    # 300m 안: 의원 1(같은 건물), 치과 1(200m), 약국 2(같은 건물, 옆 구 141m), 학원 1(200m). 미용실 400m·동물병원 450m는 500m에만.
    assert (t300["clinic"], t300["dental"], t300["pharmacy"], t300["cram"], t300["hair"], t300["vet"]) == (1, 1, 2, 1, 0, 0)
    assert (t500["hair"], t500["vet"], t500["pharmacy"]) == (1, 1, 2)
    assert (inside["clinic"], inside["pharmacy"], inside["dental"]) == (1, 1, 0)
    assert b10.raw_harm == "0,0,0,0,0"  # 업소는 있지만 해당 업종은 없음
    b20 = check.find(data, "가나로 20").building
    assert b20.raw_harm == "1,1,0,0,0"  # 노래방 1, 유흥주점 1
    assert data.areas[("서초구", "서초동")]["tenants"][keys.index("pharmacy")] == 1  # 구 통계에는 그 구의 업소만
    assert data.rents["서울"][0]["income_return"] == "0.60"
    assert tenant.default_cap(data) == (2.4, "0.60")


# ---------------------------------------------------------------- 분포와 조건
def test_clinic_analysis_reads_counts_and_confirms_only_what_the_data_shows(tenant_dir):
    r = tenant.analyze(check.load(str(tenant_dir)), "가나로 10", "clinic", {}, today=TODAY)
    rows = rows_of(r)
    assert list(rows) == ["의원", "치과의원", "한의원", "병원", "약국"]
    assert (rows["약국"]["n300"], rows["약국"]["n500"], rows["의원"]["n500"], rows["한의원"]["n500"]) == (2, 2, 1, 0)
    assert rows["약국"]["compare"] == "중간"  # 세 건물 모두 2곳이라 많지도 적지도 않다
    assert r["tenant"]["market"]["inside"] == "의원 1곳, 약국 1곳"
    checks = checks_of(r)
    # 자동차용은 사람이 타는 승강기로 세지 않는다. 소방구조/장애인용은 장애인용으로 센다.
    assert checks["승강기"]["state"] == "ok" and "2대" in checks["승강기"]["text"]
    assert checks["장애인용 승강기"]["state"] == "ok" and "별표 1" in checks["장애인용 승강기"]["law"]
    assert checks["승강기 검사"]["state"] == "ok"
    # 층별 용도는 공개 자료에 없으므로 '확인됨'으로 두지 않는다.
    assert checks["건물 용도"]["state"] == "check" and "제1종 근린생활시설" in checks["건물 용도"]["law"]
    assert checks["전기·급배수·주차"]["state"] == "check"
    assert (r["tenant"]["ok"], r["tenant"]["warn"], r["tenant"]["check"]) == (3, 0, 2)
    assert not r["tenant"]["sim"]["done"]


def test_academy_analysis_flags_harmful_businesses_in_the_same_building(tenant_dir):
    data = check.load(str(tenant_dir))
    r = tenant.analyze(data, "가나로 20", "academy", {}, today=TODAY, fire="y")
    checks = checks_of(r)
    harm = checks["같은 건물의 유해업소"]
    assert harm["state"] == "warn" and "노래방 1곳, 유흥주점 1곳" in harm["text"]
    assert "학원법 제5조" in harm["law"] and "1,650㎡" in harm["law"]
    multi = checks["다중이용업소 해당 여부"]
    assert multi["state"] == "check" and "입시·교과학원 1곳" in multi["text"] and "300명" in multi["law"]
    assert checks["소방 자체점검 보고"]["state"] == "ok"
    assert checks["남녀 화장실 분리"]["state"] == "check" and "2천㎡" in checks["남녀 화장실 분리"]["law"]
    # 승객화물용은 사람이 타는 승강기. 자료상 만료일이 지났으니 걸리는 항목.
    assert checks["승강기"]["state"] == "ok" and checks["장애인용 승강기"]["state"] == "check"
    assert checks["승강기 검사"]["state"] == "warn" and "26년째" in checks["승강기 검사"]["text"]
    answered = tenant.analyze(data, "가나로 20", "academy", {}, today=TODAY, lift="y")
    assert checks_of(answered)["승강기 검사"]["state"] == "ok"
    clean = checks_of(tenant.analyze(data, "가나로 10", "academy", {}, today=TODAY))
    assert clean["같은 건물의 유해업소"]["state"] == "ok" and clean["소방 자체점검 보고"]["state"] == "check"


def test_special_analysis_for_a_building_without_a_lift(tenant_dir):
    r = tenant.analyze(check.load(str(tenant_dir)), "가나로 30", "special", {}, today=TODAY)
    checks = checks_of(r)
    assert checks["승강기"]["state"] == "warn" and "승강기 검사" not in checks
    assert "미용실 1곳" in checks["이 건물 안 같은 업종"]["text"]
    for title in ("급수·배수", "전기 용량", "층고와 바닥", "소음·냄새 민원"):
        assert checks[title]["state"] == "check"
    assert "필라테스·요가는" in checks["건물 용도"]["law"]
    assert rows_of(r)["동물병원"]["n300"] == 1  # 400m 지점에서 450m 지점까지 50m


def test_unknown_building_gets_area_counts_and_no_condition_checks(tenant_dir):
    data = check.load(str(tenant_dir))
    r = tenant.analyze(data, "서초동 9999", "clinic", SIM, today=TODAY)
    assert r["kind"] == "area" and not r["tenant"]["checks"]
    market = r["tenant"]["market"]
    assert not market["radius"] and market["label"] == "서초구 서초동" and rows_of(r)["약국"]["total"] == 1
    assert r["tenant"]["sim"]["done"]  # 계산기는 건물을 못 찾아도 쓸 수 있다
    assert "입점 조건은 확인하지 못함" in tenant.summary_lines(r)[0]
    assert "tenant" not in tenant.analyze(data, "가나로 10", "", {}, today=TODAY)
    assert "tenant" not in tenant.analyze(data, "가나로 10", "casino", {}, today=TODAY)
    assert tenant.analyze(data, "부산 어딘가", "clinic", {}, today=TODAY)["kind"] == "none"


# ---------------------------------------------------------------- 계산
def test_simulator_adds_up_exactly_what_the_owner_typed():
    sim = tenant.simulate(SIM, 2.4)
    # 그대로: 공실이라 매달 -30. 들이면: 3개월 뒤부터 450, 처음에 2,000.
    assert sim["done"] and sim["vacant"] and sim["keep"] == -30
    assert [(y["keep"], y["bring"], y["diff"]) for y in sim["yearly"]][0] == (-360, 450 * 9 - 2000, 450 * 9 - 2000 + 360)
    assert sim["diff"] == 450 * 57 - 2000 + 30 * 60 == 25450
    assert sim["payback"] == 7  # 450×4 - 2,000 + 30×7 = 10
    assert sim["gain_year"] == 480 * 12
    assert [(v["cap"], round(v["value"])) for v in sim["value_rows"]] == [(2.4, 240000), (3.4, 169412), (4.4, 130909)]


def test_simulator_shows_a_loss_as_a_loss_and_ignores_bad_input():
    worse = tenant.simulate({"cur": "500", "new": "400", "free": "6", "cost": "1000", "years": "3"}, 2.4)
    assert worse["done"] and not worse["vacant"] and worse["years"] == 3
    assert worse["diff"] == 400 * 30 - 1000 - 500 * 36 == -7000
    assert worse["payback"] is None and worse["gain_year"] == -1200
    assert not tenant.simulate({}, 2.4)["done"]
    bad = tenant.simulate({"new": "많이"}, 2.4)
    assert not bad["done"] and "숫자로" in bad["error"]
    own = tenant.simulate({"new": "300만원", "cap": "5", "years": "9"}, 2.4)
    assert own["new"] == 300 and own["cap"] == 5 and own["years"] == 5  # 범위 밖 연수는 5년으로
    assert not tenant.simulate({"new": "300"}, None)["value_rows"]  # 환원율이 없으면 가치 계산을 하지 않는다


def test_money_is_written_the_way_owners_read_it():
    assert [tenant.won(v) for v in (0, 450, 21000, -7000, 240000, 10000)] == [
        "0원", "450만 원", "2억 1,000만 원", "-7,000만 원", "24억 원", "1억 원"]


# ---------------------------------------------------------------- 화면
def test_tenant_page_asks_for_address_then_category(tenant_client):
    page = tenant_client.get("/check/tenant")
    assert page.status_code == 200 and '<form method="get" action="/check/tenant"' in page.text
    picked = tenant_client.get("/check/tenant", params={"q": "가나로 10", "fire": "y"})
    assert picked.status_code == 200 and "어떤 업종을 들이고 싶으신가요?" in picked.text
    for key, label in (("clinic", "병·의원/약국"), ("academy", "전문학원/스터디카페"), ("special", "특수근생")):
        assert label in picked.text and f"fire=y&amp;cat={key}" in picked.text
    assert "틈새 공실 수익화" in picked.text and "fire=y&amp;cat=niche" in picked.text
    assert "임차 이득 계산" not in picked.text  # 업종을 고르기 전에는 분석을 보여 주지 않는다
    # 건강검진 결과 화면에서 바로 들어올 수 있다.
    result = tenant_client.get("/check", params={"q": "가나로 10"}).text
    assert "병원·전문업종을 들이면 어떨까요?" in result and "/check/tenant?q=%EC%84%9C%EC%9A%B8" in result and "cat=special" in result


def test_category_page_shows_market_conditions_calculator_and_request_link(tenant_client):
    res = tenant_client.get("/check/tenant", params={"q": "가나로 10", "cat": "clinic"})
    html = res.text
    assert res.status_code == 200
    for heading in ("주변에 얼마나 있나요", "입점 조건 점검", "임차 이득 계산", "병원 유치·개원 토탈 프로그램"):
        assert heading in html
    assert "양호 3개, 걸리는 항목 0개" in html and "판정하는 표가 아닙니다" in html
    assert 'name="new"' in html and 'value="2.4"' in html and "소득수익률 0.60%" in html
    assert "100㎡(약 30평)를 계산하면 월 359만 원" in html  # 예상 임대료를 지어내지 않고 통계만 참고로 보여 준다
    assert "5년 동안의 차이" not in html
    assert "want=tenant&amp;cat=clinic" in html
    assert "김철수" not in html and "비밀의원" not in html


def test_calculator_result_and_its_limits_are_shown_together(tenant_client):
    html = tenant_client.get("/check/tenant", params={"q": "가나로 10", "cat": "clinic", **SIM}).text
    assert "5년 동안의 차이" in html and "2억 5,450만 원" in html and "더 남습니다" in html
    assert "7개월째" in html and "24억 원" in html and "16억 9,412만 원" in html
    for limit in ("감정평가가 아닙니다", "이 계산이 보지 않는 것", "세금", "0원으로 놓고 견준 값"):
        assert limit in html
    assert "cat=clinic" in html and "new=450" in html and "cost=2%2C000" in html  # 신청서까지 따라간다
    loss = tenant_client.get("/check/tenant", params={"q": "가나로 10", "cat": "special", "cur": "500", "new": "400"}).text
    assert "덜 남습니다" in loss and "늘어나는 것으로 계산되지 않습니다" in loss
    bad = tenant_client.get("/check/tenant", params={"q": "가나로 10", "cat": "special", "new": "<b>"})
    assert bad.status_code == 200 and "숫자로 적어 주세요" in bad.text and "<b>" not in bad.text


def test_area_fallback_and_not_found_pages_render(tenant_client):
    area = tenant_client.get("/check/tenant", params={"q": "서초동 9999", "cat": "academy"})
    assert area.status_code == 200 and "서초구 서초동 전체" in area.text and "입점 조건 점검" not in area.text
    missing = tenant_client.get("/check/tenant", params={"q": "<script>x</script>", "cat": "clinic"})
    assert missing.status_code == 200 and "건물을 찾지 못했습니다" in missing.text and "<script>x" not in missing.text


def test_tenant_page_works_without_storage(settings, tenant_dir):
    client = TestClient(create_app(dataclasses.replace(
        settings, check_data_dir=str(tenant_dir), storage_error="DATABASE_URL 환경 변수가 없습니다.")))
    res = client.get("/check/tenant", params={"q": "가나로 10", "cat": "clinic", **SIM})
    assert res.status_code == 200 and "2억 5,450만 원" in res.text
    assert "지금은 온라인 신청을 받을 수 없습니다" in res.text and "/diagnosis?" not in res.text
    # 신청이 막혀도 프로그램 설명과 법적 안전선은 그대로 보여 준다.
    assert "병원 유치·개원 토탈 프로그램" in res.text and "개원 준비 의사" in res.text
    assert "중개·알선하지 않습니다" in res.text
    assert "DATABASE_URL" not in res.text


def test_tenant_page_works_in_the_last_resort_app_with_bundled_data():
    client = TestClient(_failure_app(RuntimeError("DATABASE_URL 없음")))
    assert client.get("/check/tenant").status_code == 200
    assert client.get("/check/tenant", params={"q": "아무 데도 없는 주소", "cat": "clinic"}).status_code == 200


def test_bundled_data_has_the_fine_categories():
    data = check.load()
    assert len(data.meta["tenant_groups"]) == 13 and set(data.meta["tenant_quartiles"]) == set(data.meta["gus"])
    assert sum(1 for b in data.buildings if b.raw_t500) > 1000
    cap, quarterly = tenant.default_cap(data)
    assert cap and quarterly


def test_bundled_data_covers_all_of_seoul():
    """서울 25개 구 전체로 늘렸다. 구 하나라도 빠지면 그 구 주소는 찾지 못한다."""
    data = check.load()
    assert len(data.meta["gus"]) == 25
    for gu in ("종로구", "중구", "용산구", "노원구", "강남구", "강서구", "송파구", "강동구"):
        assert gu in data.meta["gus"], gu
    assert len(data.buildings) > 150000
    assert len(data.rents) >= 26  # 구별 상권 + 서울 전체


# ---------------------------------------------------------------- 틈새 공실 수익화
def test_niche_category_replaces_density_with_the_five_models(tenant_client):
    html = tenant_client.get("/check/tenant", params={"q": "가나로 10", "cat": "niche"}).text
    assert "틈새 공실 수익화: 이 건물에서 가능한 구조" in html
    for words in ("상층부 공실 쪼개기(3~6층)", "지하·저층 무인 인프라", "무인 공유오피스", "1인 샵인샵(공유미용실·네일)",
                  "촬영·크리에이터 스튜디오", "도심 셀프스토리지(공유창고)", "소형 에지 AI·GPU 서버실",
                  "계약전력·분전반", "1.5~2배"):
        assert words in html, words
    # 업종 밀도 표는 틈새 모델에 쓰지 않고, 계산기와 신청 연결은 그대로 둔다.
    assert "주변에 얼마나 있나요" not in html
    assert "임차 이득 계산" in html and "병원 유치·개원 토탈 프로그램" in html
    assert "중개·알선하지 않습니다" in html and "제휴 공인중개사" in html


def test_niche_calculator_points_at_one_and_a_half_and_two_times(tenant_client):
    html = tenant_client.get("/check/tenant",
                            params={"q": "가나로 10", "cat": "niche", "cur": "200", "new": "400"}).text
    assert "1.5배는 300만 원" in html and "2배는 400만 원" in html
    assert "5년 동안의 차이" in html and "want=tenant&amp;cat=niche" in html


def test_copy_summary_carries_the_program_and_niche_lines(settings, tenant_dir):
    client = TestClient(create_app(dataclasses.replace(
        settings, check_data_dir=str(tenant_dir), storage_error="DATABASE_URL 환경 변수가 없습니다.")))
    clinic = client.get("/check/tenant", params={"q": "가나로 10", "cat": "clinic"}).text
    assert "[병원 유치·개원 토탈 프로그램]" in clinic and "제휴 공인중개사" in clinic
    niche = client.get("/check/tenant", params={"q": "가나로 10", "cat": "niche"}).text
    assert "[틈새 공실 수익화]" in niche and "모델 5종" in niche


# ---------------------------------------------------------------- 신청서 연결
def test_request_form_receives_category_and_benefit_summary(tenant_client, repo):
    params = {"src": "check", "q": "서울 서초구 가나로 10 (서초동)", "want": "tenant", "cat": "clinic", **SIM}
    page = tenant_client.get("/diagnosis", params=params)
    assert page.status_code == 200 and 'value="서울 서초구 가나로 10 (서초동)"' in page.text
    message = page.text.split('<textarea id="message"')[1].split(">", 1)[1].split("</textarea>")[0]
    assert "병·의원/약국 유치·개원 상담(입점 타당성·시설 적합성·개원 후 정기관리)을 받고 싶습니다." in message
    assert "[자가진단]" in message and "[입점 분석] 병·의원/약국" in message and "약국 2곳" in message
    assert "[임차 이득 계산] 지금 공실 → 유치 후 월 450만 원" in message and "5년 누적 차이 2억 5,450만 원" in message
    assert "환원율 2.4% 가정 가치 차이 24억 원" in message and "단순 계산" in message
    assert len(message) <= 1000

    res = tenant_client.post("/diagnosis", data={
        **VALID_PERSON, "district": "서울 서초구 가나로 10 (서초동)", "message": message, "src": "check",
        "csrf_token": csrf_from(page.text), "consent_collect": "on",
    }, follow_redirects=False)
    assert res.status_code == 303
    [lead] = repo.list_leads()
    assert lead["source"] == "자가진단" and "[입점 분석] 병·의원/약국" in lead["message"]
    # 계산을 하지 않고 신청해도 업종은 따라간다.
    plain = tenant_client.get("/diagnosis", params={"src": "check", "q": "가나로 20", "want": "tenant", "cat": "academy"}).text
    assert "전문학원/스터디카페 유치·개원 상담" in plain and "[임차 이득 계산]" not in plain
