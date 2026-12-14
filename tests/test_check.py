"""건물 건강검진(/check): 공공 자료 가공 도구 → 주소 찾기 → 점수 → 화면 → 신청서 연결.

실제 자료 대신 아주 작은 가짜 자료를 도구에 넣어 만든 폴더로 시험합니다.
(가나로 10 = 양호한 건물, 가나로 20 = 자료상 만료일이 지난 낡은 승강기, 가나로 30 = 승강기 없는 상가)
"""

import argparse
import csv
import dataclasses
import gzip
import importlib.util
import io
import zipfile
from datetime import date, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import check
from app.config import Settings
from app.web import _failure_app, create_app

from .conftest import VALID_PERSON, csrf_from

TOOLS = Path(__file__).resolve().parent.parent / "tools"
TODAY = date.today()
LON0, LAT0 = 127.0, 37.5


def load_tool(name: str):
    spec = importlib.util.spec_from_file_location(name, TOOLS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


builder = load_tool("build_check_data")


def at(east_m: float, north_m: float = 0.0) -> tuple[str, str]:
    """기준점에서 동쪽·북쪽으로 몇 m 떨어진 곳의 (경도, 위도)."""
    return (f"{LON0 + east_m / builder.M_PER_LON:.7f}", f"{LAT0 + north_m / builder.M_PER_LAT:.7f}")


def years_ago(n: int) -> str:
    return TODAY.replace(year=TODAY.year - n, day=1).isoformat()


def write_csv(path: Path, header: list[str], rows: list[list]) -> Path:
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(header)
        writer.writerows(rows)
    return path


def zip_of(path: Path, name: str, header: list[str], rows: list[list]) -> Path:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(header)
    writer.writerows(rows)
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(name, buf.getvalue().encode("utf-8-sig"))
    return path


def write_xlsx(path: Path, rows: list[list[str]]) -> Path:
    cells = "".join(
        f'<row r="{i}">' + "".join(
            f'<c r="{chr(65 + j)}{i}" t="inlineStr"><is><t>{value}</t></is></c>' for j, value in enumerate(row)
        ) + "</row>" for i, row in enumerate(rows, 1))
    sheet = ('<?xml version="1.0" encoding="UTF-8"?><worksheet xmlns="http://schemas.openxmlformats.org/'
             f'spreadsheetml/2006/main"><sheetData>{cells}</sheetData></worksheet>')
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("xl/worksheets/sheet1.xml", sheet)
    return path


ELEVATOR_HEADER = ["건물명", "건물주소", "시도", "시군구", "검사유효만료일자", "승강기종류", "운행지상층수",
                   "건물용도(대)", "최초설치일자", "설치일자", "승강기상태", "검사결과이력조회코드"]
STORE_HEADER = ["상호명", "상권업종대분류코드", "상권업종대분류명", "시군구명", "법정동명", "대지구분명", "지번본번지",
                "지번부번지", "도로명", "건물본번지", "건물부번지", "건물명", "경도", "위도"]


@pytest.fixture(scope="module")
def data_dir(tmp_path_factory) -> Path:
    src = tmp_path_factory.mktemp("check_src")
    out = tmp_path_factory.mktemp("checkdata")
    soon, past = (TODAY + timedelta(days=200)).isoformat(), (TODAY - timedelta(days=30)).isoformat()
    shop, a, b = "제2종근린생활시설", "서울특별시 서초구 가나로 10 (서초동)", "서울특별시 서초구 가나로 20 (서초동)"
    elevators = zip_of(src / "elev.zip", "설치현황.csv", ELEVATOR_HEADER, [
        ["김철수", a, "서울", "서초구", soon, "승객용", "5", shop, years_ago(10), years_ago(10), "운행중", "100"],
        ["김철수", a, "서울", "서초구", soon, "장애인용", "5", shop, years_ago(10), years_ago(10), "운행중", "101"],
        ["상가", b, "서울", "서초구", past, "승객용", "4", shop, years_ago(31), years_ago(26), "운행중", "200"],
        ["아파트", "서울특별시 송파구 다라길 5 (잠실동)", "서울", "송파구", soon, "승객용", "15", "공동주택", years_ago(5), years_ago(5), "운행중", "300"],
        ["공사장", "서울시 서초구 서초동 99-1 일대", "서울", "서초구", soon, "승객용", "9", "공동주택", years_ago(1), years_ago(1), "운행중", "400"],
        ["남의 구", "서울특별시 강남구 마바로 1 (역삼동)", "서울", "강남구", soon, "승객용", "5", shop, years_ago(3), years_ago(3), "운행중", "500"],
    ])
    inspections = write_csv(src / "insp.csv", ["검사결과이력조회코드", "검사일자", "검사종류", "검사결과"], [
        ["100", "2026-03-02", "정기", "합격"],
        ["200", "2026-02-10", "정기", "조건부합격(1개월/서류검사)"],
        ["200", "2026-03-05", "정기", "조건후합격"],
    ])
    coords = write_csv(src / "coords.csv", ["건물명", "건물주소", "경도", "위도"], [
        ["김철수", a, *at(0)], ["상가", b, *at(200)], ["아파트", "서울특별시 송파구 다라길 5 (잠실동)", *at(5000)],
    ])
    road = "서울특별시 서초구 가나로"
    stores = zip_of(src / "stores.zip", "상가정보_서울_202609.csv", STORE_HEADER, [
        ["비밀상호", "I2", "음식", "서초구", "서초동", "대지", "100", "1", road, "10", "", "가나빌딩", *at(0)],
        ["비밀의원", "Q1", "보건의료", "서초구", "서초동", "대지", "100", "1", road, "10", "", "가나빌딩", *at(0)],
        ["비밀가게", "G2", "소매", "서초구", "서초동", "대지", "300", "", road, "30", "", "홍길동", *at(400)],
        ["옆 구 식당", "I2", "음식", "강남구", "역삼동", "대지", "1", "", "서울특별시 강남구 마바로", "1", "", "", *at(100, 100)],
        ["먼 식당", "I2", "음식", "강남구", "역삼동", "대지", "2", "", "서울특별시 강남구 마바로", "2", "", "", *at(2000)],
    ])
    near, near2, far = at(250), at(260), at(9000)
    stations = write_xlsx(src / "stations.xlsx", [
        ["역사명", "노선명", "역위도", "역경도"],
        ["가나", "2호선", near[1], near[0]],
        ["가나", "수도권 광역철도 신분당선", near2[1], near2[0]],
        ["다라", "8호선", far[1], far[0]],
    ])
    ridership = write_csv(src / "ride.csv", ["사용일자", "노선명", "역명", "승차총승객수", "하차총승객수", "등록일자"], [
        ["20261101", "2호선", "가나(서초)", "1000", "1200", "20261104"],
        ["20261102", "2호선", "가나(서초)", "1000", "1200", "20261105"],
    ])
    rent = write_csv(src / "rent.csv", ["area", "period", "rent", "vacancy", "avg_floors", "avg_area", "sample"], [
        ["서울", "2026년 2분기", "56.7", "9.7", "4", "669", "1449"],
        ["교대역", "2026년 2분기", "35.9", "3.7", "5", "966", "24"],
        ["강남대로", "2026년 2분기", "129.3", "6.9", "5", "1064", "36"],
    ])
    meta = builder.build(argparse.Namespace(
        gu=["서초구", "송파구"], elevators=elevators, inspections=inspections, coords=coords, stores=stores,
        stations=stations, ridership=ridership, rent=rent, out=out, elevators_asof=TODAY.isoformat(),
        stores_asof="2026년 9월", stations_asof="2026년 6월",
    ))
    assert meta["counts"]["skipped"] == {"도로명으로 읽지 못한 주소": 1}
    return out


@pytest.fixture
def check_client(settings, data_dir):
    return TestClient(create_app(dataclasses.replace(settings, check_data_dir=str(data_dir))))


# ---------------------------------------------------------------- 주소 읽기
def test_addresses_are_read_in_the_forms_owners_type():
    assert check.parse_road("서울특별시 서초구 서초대로74길 33 (서초동)") == ("서초구", "서초대로74길", "33")
    assert check.parse_road("서초대로 74길 33") == ("", "서초대로74길", "33")
    assert check.parse_road("서초대로287") == ("", "서초대로", "287")
    assert check.parse_road("올림픽로 240-1, 3층") == ("", "올림픽로", "240-1")
    assert check.parse_road("방배동 123-4") is None
    assert check.parse_jibun("서초구 서초동 1715-9번지") == ("서초구", "서초동", "1715-9")
    assert check.parse_jibun("서초3동 1715-0") == ("", "서초동", "1715")
    assert check.parse_jibun("잠실본동 산 12") == ("", "잠실동", "산12")
    assert check.parse_jibun("가나빌딩") is None


# ---------------------------------------------------------------- 가공 도구
def test_builder_counts_stores_station_and_neighbours(data_dir):
    rows = {(r["road"], r["num"]): r for r in csv.DictReader(gzip.open(data_dir / "buildings.csv.gz", "rt", encoding="utf-8", newline=""))}
    a, b, shop_only = rows[("가나로", "10")], rows[("가나로", "20")], rows[("가나로", "30")]

    # 업종 순서는 코드 순(G2 소매, I2 음식, Q1 보건의료). 옆 구 식당(141m)도 반경에는 들어간다.
    assert a["s300"] == "0,2,1" and a["s500"] == "1,2,1"
    assert a["station"] == "가나|2호선·신분당선|250|2200"
    assert a["jibun"] == "서초동 100-1" and a["name"] == "가나빌딩"
    assert a["peers"] == "1|1" and b["peers"] == "1|0"  # 가나로 20의 승강기가 더 오래됐다
    assert [e.split(",")[5] for e in a["elev"].split(";")] == ["P", ""]
    assert b["elev"].endswith(",운행중,C")
    assert shop_only["elev"] == "" and shop_only["s500"]  # 승강기가 없어도 입지·상권은 본다
    assert ("마바로", "1") not in rows  # 대상 구가 아닌 건물

    areas = {(r["gu"], r["dong"]): r for r in csv.DictReader(open(data_dir / "areas.csv", encoding="utf-8"))}
    assert areas[("서초구", "서초동")]["stores"] == "1,1,1"
    assert (areas[("서초구", "")]["n_bldg"], areas[("서초구", "")]["n_old25"]) == ("2", "1")
    rent = list(csv.DictReader(open(data_dir / "rent.csv", encoding="utf-8")))
    assert [(r["gu"], r["area"]) for r in rent] == [("서초구", "강남대로"), ("서초구", "교대역"), ("서울", "서울")]


def test_builder_keeps_personal_names_and_shop_names_out(data_dir):
    text = gzip.open(data_dir / "buildings.csv.gz", "rt", encoding="utf-8").read()
    for word in ("김철수", "홍길동", "비밀상호", "비밀의원"):
        assert word not in text
    assert "가나빌딩" in text


# ---------------------------------------------------------------- 찾기·점수
def test_good_building_scores_from_public_data_only(data_dir):
    data = check.load(str(data_dir))
    for query in ("가나로 10", "서울특별시 서초구 가나로 10 (서초동)", "서초동 100-1", "가나빌딩"):
        r = check.diagnose(data, query, today=TODAY)
        assert r["kind"] == "building", query
        assert r["address"] == "서울 서초구 가나로 10 (서초동)"
    h = r["health"]
    assert (h["score"], h["grade"], h["confirmed"]) == (100, "A", 4)
    states = {it["key"]: it["state"] for it in h["items"]}
    assert states == {"validity": "ok", "result": "ok", "elevator_age": "ok", "building_age": "ok",
                      "fire": "unknown", "electric": "unknown"}
    assert r["location"]["total300"] == 3 and r["location"]["total500"] == 4
    assert r["location"]["station"] == {"name": "가나", "lines": "2호선·신분당선", "distance": 250, "riders": 2200, "near": True}
    assert "건강검진 100점(A" in r["summary"] and "가까운 역 가나 250m" in r["summary"]


def test_expiry_already_past_in_the_data_is_not_scored_until_the_owner_answers(data_dir):
    data = check.load(str(data_dir))
    r = check.diagnose(data, "가나로 20", today=TODAY)
    items = {it["key"]: it for it in r["health"]["items"]}
    # 자료가 1년에 한 번 갱신되므로, 지난 만료일을 '미검사'로 단정해 깎지 않는다.
    assert items["validity"]["points"] is None and items["validity"]["state"] == "unknown"
    assert (items["result"]["points"], items["elevator_age"]["points"], items["building_age"]["points"]) == (8, 4, 3)
    assert (r["health"]["score"], r["health"]["grade"]) == (38, "D")
    assert r["health"]["can_score"]
    assert r["risks"][0]["title"] == "승강기 정기검사를 받으셨는지 확인하세요"
    assert any("6개월" in x["text"] for x in r["risks"])

    answered = check.diagnose(data, "가나로 20", today=TODAY, lift="y", fire="y", electric="n")
    assert (answered["health"]["score"], answered["health"]["confirmed"]) == (58, 6)  # (28+8+4+3+15+0)/100
    assert all("정기검사를 받으셨는지" not in x["title"] for x in answered["risks"])
    assert [x["level"] for x in answered["risks"] if x["title"] == "전기 안전관리"] == ["bad"]


def test_too_few_confirmed_items_means_no_score(data_dir):
    r = check.diagnose(check.load(str(data_dir)), "가나로 30", today=TODAY)
    assert r["kind"] == "building" and r["health"]["score"] is None
    assert not r["health"]["has_elevator_data"]
    # 소방·전기를 답해도 25점뿐이라 점수가 나오지 않는다. 화면이 '답하면 점수가 나온다'고 하면 안 된다.
    assert not r["health"]["can_score"]
    answered = check.diagnose(check.load(str(data_dir)), "가나로 30", today=TODAY, fire="y", electric="y")
    assert answered["health"]["score"] is None
    assert r["location"]["radius"]  # 입지·상권은 그대로 나온다


def test_unknown_address_falls_back_to_area_statistics(data_dir):
    data = check.load(str(data_dir))
    r = check.diagnose(data, "서초동 9999", today=TODAY)
    assert r["kind"] == "area" and r["location"]["fallback"]["label"] == "서초구 서초동"
    assert r["location"]["fallback"]["level"] == "동" and r["location"]["fallback"]["total"] == 3
    by_gu = check.diagnose(data, "서초구 어딘가", today=TODAY)
    assert by_gu["kind"] == "area" and by_gu["location"]["fallback"]["level"] == "구"
    assert check.diagnose(data, "부산 해운대구 어딘가", today=TODAY)["kind"] == "none"
    assert check.diagnose(data, "홍길동", today=TODAY)["kind"] == "none"  # 사람 이름으로는 찾을 수 없다


# ---------------------------------------------------------------- 화면
def test_check_page_and_home_offer_the_address_box(check_client):
    page = check_client.get("/check")
    assert page.status_code == 200
    assert '<form method="get" action="/check"' in page.text and 'name="q"' in page.text
    assert "서초구" in page.text
    # 첫 화면의 주소 칸은 병원 유치 분석(/check/tenant)으로 간다. 건강검진은 메뉴에서 들어간다.
    home = check_client.get("/").text
    assert '<form method="get" action="/check/tenant"' in home and 'name="q"' in home
    assert 'href="/check"' in home


def test_result_page_shows_three_blocks_and_both_calls_to_action(check_client):
    res = check_client.get("/check", params={"q": "가나로 10"})
    html = res.text
    assert res.status_code == 200
    assert "<strong>100</strong>" in html and "A등급 · 양호" in html
    for heading in ("건물 건강검진 점수", "입지·상권", "법정점검 위험"):
        assert heading in html
    assert "가나역" in html and "직선거리 250m" in html
    assert "반경 300m 안 3곳" in html and "500m 안 4곳" in html
    assert "교대역" in html and "35,900원" in html and "3.7%" in html
    assert "승강기 자체점검은 매달" in html and "별표 13" in html
    assert "이 진단표 카톡/PDF로 받기" in html and "병원 유치·개원 무료 상담" in html
    assert "/diagnosis?src=check&amp;q=%EC%84%9C%EC%9A%B8" in html and "want=report" in html and "want=visit" in html
    assert "김철수" not in html


def test_result_page_asks_about_the_lift_only_when_the_data_is_stale(check_client):
    fresh = check_client.get("/check", params={"q": "가나로 10"}).text
    stale = check_client.get("/check", params={"q": "가나로 20"}).text
    assert 'name="lift"' not in fresh and 'name="lift"' in stale
    assert "확인 필요" in stale and "D등급 · 점검 필요" in stale
    answered = check_client.get("/check", params={"q": "가나로 20", "lift": "y", "fire": "y", "elec": "y"}).text
    assert "<strong>68</strong>" in answered  # (28+8+4+3+15+10)/100
    assert "lift=y" in answered and "fire=y" in answered  # 답이 신청서까지 따라간다


def test_choices_area_fallback_and_not_found_pages_all_render(check_client):
    area = check_client.get("/check", params={"q": "서초동 9999"})
    assert area.status_code == 200
    assert "동네 통계로 대신" in area.text and "점수를 내지 않았습니다" in area.text
    missing = check_client.get("/check", params={"q": "<script>x</script>"})
    assert missing.status_code == 200
    assert "건물을 찾지 못했습니다" in missing.text and "<script>x" not in missing.text


def test_check_works_without_storage(settings, data_dir):
    client = TestClient(create_app(dataclasses.replace(
        settings, check_data_dir=str(data_dir), storage_error="DATABASE_URL 환경 변수가 없습니다.")))
    assert client.get("/check").status_code == 200
    res = client.get("/check", params={"q": "가나로 10"})
    assert res.status_code == 200 and "<strong>100</strong>" in res.text
    # 저장할 수 없는 신청서로 보내지 않는다.
    assert "지금은 온라인 신청을 받을 수 없습니다" in res.text
    assert "/diagnosis?src=check" not in res.text
    assert "DATABASE_URL" not in res.text


def test_check_works_in_the_last_resort_app_with_bundled_data():
    client = TestClient(_failure_app(RuntimeError("DATABASE_URL 없음")))
    page = client.get("/check")
    assert page.status_code == 200 and 'action="/check"' in page.text
    assert client.get("/check", params={"q": "아무 데도 없는 주소"}).status_code == 200


def test_bundled_data_is_loadable():
    data = check.load()
    assert data.meta["gus"] and len(data.buildings) > 1000
    assert len(data.categories) == 10
    assert data.rents["서울"][0]["rent"]
    assert all(gu in data.rents for gu in data.meta["gus"])


def test_call_to_action_carries_address_and_summary_into_the_request_form(check_client, repo):
    page = check_client.get("/diagnosis", params={"src": "check", "q": "서울 서초구 가나로 10 (서초동)", "want": "visit"})
    assert page.status_code == 200
    assert 'value="서울 서초구 가나로 10 (서초동)"' in page.text
    assert "무료 현장 진단을 받고 싶습니다." in page.text and "[자가진단]" in page.text
    assert "건강검진 100점(A" in page.text
    assert '<input type="hidden" name="src" value="check">' in page.text

    message = page.text.split('<textarea id="message"')[1].split(">", 1)[1].split("</textarea>")[0]
    res = check_client.post("/diagnosis", data={
        **VALID_PERSON, "district": "서울 서초구 가나로 10 (서초동)", "message": message, "src": "check",
        "csrf_token": csrf_from(page.text), "consent_collect": "on",
    }, follow_redirects=False)
    assert res.status_code == 303
    [lead] = repo.list_leads()
    assert lead["source"] == "자가진단"
    assert lead["district"] == "서울 서초구 가나로 10 (서초동)"
    assert "건강검진 100점" in lead["message"]


def test_request_form_from_an_unfound_address_keeps_what_was_typed(check_client):
    page = check_client.get("/diagnosis", params={"src": "check", "q": "부산 어딘가 1", "want": "report"}).text
    assert 'value="부산 어딘가 1"' in page
    assert "공개 자료에서 건물을 찾지 못함" in page
