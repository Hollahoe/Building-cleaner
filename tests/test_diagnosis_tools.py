"""진단서 도구: 공개 자료에서 대상 고르기 → A4 1장 진단서."""

import csv
import importlib.util
import io
import zipfile
from datetime import date
from pathlib import Path

TOOLS = Path(__file__).resolve().parent.parent / "tools"


def load(name: str):
    spec = importlib.util.spec_from_file_location(name, TOOLS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


picker = load("pick_expiring_targets")
maker = load("make_diagnosis_sheets")

COLUMNS = ["건물명", "건물주소", "시도", "시군구", "호기", "검사유효만료일자", "승강기종류",
           "운행지상층수", "건물용도(대)", "최초설치일자", "승강기상태"]
ELEVATORS = [
    # 서초 A: 12월 만료 1대 + 내년 만료 1대 (둘 다 진단서에 나와야 한다)
    ["홍길동", "서울특별시 서초구 가로 1", "서울특별시", "서초구", "1", "2026-12-23", "승객용", "5", "제2종근린생활시설", "1999-03-02", "운행중"],
    ["홍길동", "서울특별시 서초구 가로 1", "서울특별시", "서초구", "2", "2027-05-10", "장애인용", "5", "제2종근린생활시설", "2010-08-20", "운행중"],
    # 송파 B: 12월 만료지만 공동주택 → 빠짐
    ["아파트", "서울특별시 송파구 나로 2", "서울특별시", "송파구", "1", "2026-12-05", "승객용", "15", "공동주택", "2005-01-01", "운행중"],
    # 송파 C: 근생이지만 1월 만료 → 빠짐
    ["상가", "서울특별시 송파구 다로 3", "서울특별시", "송파구", "1", "2027-01-15", "승객용", "4", "제1종근린생활시설", "2015-01-01", "운행중"],
    # 송파 D: 12월 만료 근생이지만 쉬는 승강기 → 빠짐
    ["상가", "서울특별시 송파구 라로 4", "서울특별시", "송파구", "1", "2026-12-15", "승객용", "4", "제1종근린생활시설", "2015-01-01", "휴지"],
    # 마포: 대상 구가 아님
    ["상가", "서울특별시 마포구 마로 5", "서울특별시", "마포구", "1", "2026-12-15", "승객용", "4", "제1종근린생활시설", "2015-01-01", "운행중"],
]


def make_zip(path: Path) -> Path:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(COLUMNS)
    writer.writerows(ELEVATORS)
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("승강기 설치 현황.csv", "﻿" + buf.getvalue())
    return path


def pick_rows(tmp_path) -> list[list[str]]:
    months = {"2026-12"}
    rows = picker.read_rows(make_zip(tmp_path / "e.zip"), {"서초구", "송파구"}, "서울")
    return picker.to_rows(picker.pick(rows, months, "근린생활시설", None), months, "2612", "2026-06-30")


def test_picker_keeps_only_running_target_buildings_and_drops_names(tmp_path):
    rows = pick_rows(tmp_path)
    assert [r[0] for r in rows] == ["2612-0001", "2612-0001"]
    assert {r[2] for r in rows} == {"서울특별시 서초구 가로 1"}
    assert [r[picker.HEADER.index("대상월만료")] for r in rows] == ["Y", ""]
    # 건물명은 사람 이름일 수 있어 결과에 넣지 않는다.
    assert "홍길동" not in str(rows) and "건물명" not in picker.HEADER


def test_floor_filter_uses_the_tallest_elevator(tmp_path):
    rows = picker.read_rows(make_zip(tmp_path / "e.zip"), {"서초구", "송파구"}, "서울")
    assert picker.pick(rows, {"2026-12"}, "", (10, 20))[0][0]["건물주소"] == "서울특별시 송파구 나로 2"


def write_targets(tmp_path) -> Path:
    path = tmp_path / "targets.csv"
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(picker.HEADER)
        writer.writerows(pick_rows(tmp_path))
    return path


def test_sheet_states_dates_as_public_data_and_cites_the_law(tmp_path):
    building = maker.building_view(maker.load_buildings(write_targets(tmp_path))[0], date(2026, 12, 10),
                                   "https://example.test/")
    assert (building["due_text"], building["days_left"], building["count"]) == ("2026년 12월 23일", 13, 2)
    assert building["url"] == "https://example.test/letter?ref=2612-0001"
    assert building["shown"][0]["note"] == "25년 지남: 6개월마다 정기검사"
    assert building["shown"][1]["note"] == "15년 지남: 정밀안전검사 대상"

    html = (TOOLS / "diagnosis_sheet.html").read_text(encoding="utf-8")
    for citation in ("승강기 안전관리법 제32조제2항", "시행규칙 제54조", "시행령 별표 13", "시행령 별표 10"):
        assert citation in html
    # 공개 자료 기준이라는 말과, 이미 받았으면 해결된 항목이라는 말이 반드시 들어간다.
    assert "공개 자료(" in html and "해결된 항목" in html
    # 브랜드 문서가 금지한 약속은 쓰지 않는다.
    assert "보장" not in html and "과태료 0원" not in html


def test_overdue_by_data_is_worded_as_data_not_as_a_violation(tmp_path):
    building = maker.building_view(maker.load_buildings(write_targets(tmp_path))[0], date(2027, 1, 5), "https://x.test")
    assert building["days_left"] < 0
    reply = maker.kakao_reply(building, "빌딩모아관리", "")
    assert "이미 검사를 받으셨다면 해결된 항목" in reply and "위반" not in reply


def test_generator_writes_one_sheet_per_building(tmp_path, monkeypatch):
    out = tmp_path / "out"
    monkeypatch.setattr("sys.argv", ["make", "--targets", str(write_targets(tmp_path)), "--out", str(out),
                                     "--today", "2026-12-10", "--phone", "02-000-0000", "--no-pdf"])
    assert maker.main() == 0
    whole = (out / "진단서_전체.html").read_text(encoding="utf-8")
    assert whole.count('<section class="sheet">') == 1
    assert "서울특별시 서초구 가로 1 건물주님께" in whole and "02-000-0000" in whole
    assert (out / "낱장" / "2612-0001.html").is_file()
    assert "2612-0001" in (out / "문구.csv").read_text(encoding="utf-8-sig")
