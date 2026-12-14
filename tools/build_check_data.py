"""건물 자가진단(/check)이 읽는 자료를 공공 자료에서 만들어 `app/checkdata/`에 씁니다.

넣는 자료(모두 인증키 없이 받는 파일):
  --elevators   한국승강기안전공단 승강기 설치 현황 zip   (공공데이터포털 15112638)
  --inspections 한국승강기안전공단 승강기 검사 결과 csv   (15112639, 설치 현황과 이력조회코드로 연결)
  --coords      한국승강기안전공단 승강기 설치 건물 좌표 csv (15156424)
  --stores      소상공인시장진흥공단 상가(상권)정보 zip   (15083033)
  --stations    역 좌표 파일. 둘 다 받습니다.
                  · 서울교통공사 역사 좌표 csv (15099316 1~8호선, 15099317 9호선) — 지금 쓰는 자료
                  · 국가철도공단 역사정보 xlsx (data.kric.go.kr, 15093755) — 예전 자료(시험용)
  --ridership   역별 승하차 인원 csv
                  · 서울교통공사 월별 승하차인원 (15044249) — 지금 쓰는 자료
                  · 서울시 호선별 역별 승하차 (OA-12914 한 달치) — 예전 자료(시험용)
  --rent        research/official-stats/rent_vacancy_seoul_2026Q2.csv (KOSIS 임대동향조사에서 옮긴 값)
  --income-return research/official-stats/income_return_seoul_2026Q2.csv (같은 조사의 소득수익률)

만드는 파일:
  buildings.csv.gz  건물 한 곳이 한 줄. 승강기, 반경 300m·500m 업종별 업소 수, 가까운 역, 주변 건물 비교,
                    세부 업종(의원·약국·학원·동물병원 등) 수와 이 건물 안 업소(전문 업종 입점 분석용)
  areas.csv         구·법정동 통계(주소를 찾지 못했을 때 대신 보여 줌)
  rent.csv          구 안 상권의 임대료·공실률·소득수익률
  meta.json         자료 기준일, 업종 이름, 건수

지키는 것:
- 승강기 자료의 '건물명'은 사람 이름일 수 있어 쓰지 않습니다. 건물 이름은 상가정보의 건물명 중
  '빌딩·타워·상가'처럼 건물임이 드러나는 낱말이 든 것만 싣습니다.
- 상호명, 전화번호, 소유자 정보는 싣지 않습니다(원자료에도 소유자 정보는 없습니다).

사용법(서울 25개 구 전체):
    python tools/build_check_data.py --gu <25개 구> \
        --elevators 승강기설치현황.zip --inspections 검사결과.csv --coords 좌표.csv \
        --stores 상가정보.zip --stations 역사좌표_1-8호선.csv 역사좌표_9호선.csv \
        --ridership 월별승하차.csv

서울 밖 주소는 이 자료에 없습니다. 구 이름을 하나라도 빠뜨리면 그 구는 화면에서 "자료 없음"이 됩니다.
"""

from __future__ import annotations

import argparse
import calendar
import csv
import gzip
import io
import json
import math
import re
import sys
import zipfile
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from app import check  # noqa: E402 - 주소 읽는 규칙을 화면과 똑같이 씁니다.

BUILDING_HEADER = ["gu", "road", "num", "dong", "jibun", "name", "use", "floors", "elev",
                   "s300", "s500", "station", "peers", "t300", "t500", "tin", "harm"]
AREA_HEADER = ["gu", "dong", "stores", "n_bldg", "n_old15", "n_old25", "tenants"]
RENT_HEADER = ["gu", "area", "rent", "vacancy", "avg_floors", "avg_area", "sample", "income_return"]

# 구 → 한국부동산원 임대동향조사 상권(중대형 상가). 상권 경계는 공표되지 않아 건물이 어느 상권인지는
# 가리지 않고, 그 구에 걸친 상권을 모두 보여 줍니다. 강남대로는 강남구·서초구 경계 도로입니다.
# 상권 이름은 research/official-stats/rent_vacancy_seoul_2026Q2.csv에 있는 것만 씁니다(임대료가 있는 상권).
RENT_AREAS = {
    "종로구": ["광화문", "북촌", "서촌", "종로", "혜화동"],
    "중구": ["남대문", "동대문", "명동", "방산시장", "시청", "을지로", "충무로", "약수역"],
    "용산구": ["숙명여대", "용산역", "이태원"],
    "성동구": ["뚝섬", "왕십리"],
    "광진구": ["건대입구", "구의역", "군자"],
    "동대문구": ["경희대", "장안동", "청량리"],
    "중랑구": ["상봉역"],
    "성북구": ["성신여대"],
    "강북구": ["미아사거리", "수유"],
    "도봉구": ["쌍문역"],
    "노원구": ["상계역"],
    "은평구": ["불광역", "연신내"],
    "서대문구": ["신촌/이대"],
    "마포구": ["공덕역", "동교/연남", "망원역", "홍대/합정"],
    "양천구": ["목동"],
    "강서구": ["까치산역", "화곡"],
    "구로구": ["구로디지털단지역", "오류동역"],
    "금천구": ["독산/시흥"],
    "영등포구": ["당산역", "영등포역"],
    "동작구": ["노량진", "사당"],
    "관악구": ["낙성대", "서울대입구역", "신림역"],
    "서초구": ["강남대로", "교대역", "남부터미널", "방배역/내방역", "서래마을", "양재말죽거리", "양재역"],
    "강남구": ["강남대로", "논현역", "도산대로", "신사역", "압구정", "청담", "테헤란로", "학동/강남구청역"],
    "송파구": ["가락시장", "잠실/송파", "잠실새내역"],
    "강동구": ["천호"],
    "서울": ["서울"],
}

# 서울 25개 구. --gu를 하나라도 빠뜨리면 그 구 주소는 화면에서 찾지 못합니다.
SEOUL_GUS = ["강남구", "강동구", "강북구", "강서구", "관악구", "광진구", "구로구", "금천구", "노원구", "도봉구",
             "동대문구", "동작구", "마포구", "서대문구", "서초구", "성동구", "성북구", "송파구", "양천구", "영등포구",
             "용산구", "은평구", "종로구", "중구", "중랑구"]

# 전문 업종 입점 분석(/check/tenant)에서 세는 세부 업종: (이름표, 화면 이름, 상가정보 소분류 코드)
TENANT_GROUPS = [
    ("clinic", "의원", ("Q10201", "Q10202", "Q10203", "Q10204", "Q10205", "Q10206", "Q10207", "Q10208", "Q10209", "Q10212")),
    ("dental", "치과의원", ("Q10210",)),
    ("oriental", "한의원", ("Q10211",)),
    ("hospital", "병원", ("Q10101", "Q10102", "Q10103", "Q10104", "Q10105")),
    ("pharmacy", "약국", ("G21501",)),
    ("cram", "입시·교과학원", ("P10501",)),
    ("language", "외국어학원", ("P10615",)),
    ("arts", "음악·미술학원", ("P10609", "P10611")),
    ("study", "독서실·스터디카페", ("R10202",)),
    ("vet", "동물병원", ("M11101",)),
    ("pilates", "요가·필라테스", ("P10603",)),
    ("hair", "미용실", ("S20701",)),
    ("skin", "피부관리·네일", ("S20702", "S20703")),
]
# 학원과 같은 건물에 있으면 등록이 막힐 수 있는 업종(학원법 제5조, 교육환경법 제9조).
# 상가정보의 업종 분류이지 영업 허가 종류가 아니므로 화면에서는 '확인 필요'로만 씁니다.
HARM_GROUPS = [
    ("karaoke", "노래방", ("R10407",)),
    ("bar", "유흥주점", ("I21101", "I21102")),
    ("motel", "여관·모텔", ("I10102",)),
    ("arcade", "전자 게임장", ("R10404",)),
    ("pc", "PC방", ("R10406",)),
]
SUB_INDEX = {code: i for i, (_k, _n, codes) in enumerate(TENANT_GROUPS + HARM_GROUPS) for code in codes}
N_TENANT = len(TENANT_GROUPS)

NAME_WORDS = ("빌딩", "타워", "프라자", "플라자", "센터", "상가", "오피스텔", "아파트", "빌라", "맨션",
              "하우스", "타운", "스퀘어", "백화점", "시장", "병원", "교회", "성당", "호텔", "사옥", "회관")
M_PER_LON, M_PER_LAT = 88_317.0, 110_950.0  # 서울 위도(37.5°) 근처에서 1도가 몇 m인지
CELL = 250.0
RESULT_RANK = {"": 0, "P": 1, "C": 2, "F": 3}


def encoding_of(head: bytes) -> str:
    for cut in range(4):
        try:
            head[:len(head) - cut].decode("utf-8")
            return "utf-8-sig"
        except UnicodeDecodeError:
            continue
    return "cp949"


def open_csv(path: Path):
    with open(path, "rb") as f:
        enc = encoding_of(f.read(4000))
    return open(path, encoding=enc, errors="replace", newline="")


def zip_csvs(path: Path, only: str = ""):
    """zip 안의 CSV를 한 줄씩 dict로 내놓습니다."""
    with zipfile.ZipFile(path) as z:
        for info in z.infolist():
            if not info.filename.lower().endswith(".csv") or (only and only not in info.filename):
                continue
            with z.open(info) as raw:
                enc = encoding_of(raw.read(4000))
            with z.open(info) as raw:
                yield from csv.DictReader(io.TextIOWrapper(raw, encoding=enc, errors="replace", newline=""))


def xy(lon: float, lat: float) -> tuple[float, float]:
    return lon * M_PER_LON, lat * M_PER_LAT


def split_address(address: str) -> tuple[str, str, str, str] | None:
    """'서울특별시 마포구 대흥로 24 (용강동)' → (구, 도로명, 건물번호, 법정동)."""
    road = check.parse_road(address)
    if not road or not road[0]:
        return None
    m = re.search(r"[(（]\s*([가-힣0-9]+(?:동|가))", address)
    return road[0], road[1], road[2], m.group(1) if m else ""


# ---------------------------------------------------------------- 읽기
def read_inspections(path: Path) -> dict[str, str]:
    """이력조회코드 → 2026 상반기 검사에서 가장 나빴던 판정(P/C/F)."""
    worst: dict[str, str] = {}
    with open_csv(path) as f:
        for r in csv.DictReader(f):
            result = r.get("검사결과") or ""
            if "불합격" in result:
                code = "F"
            elif "조건" in result or "보완" in result:
                code = "C"
            elif result == "합격":
                code = "P"
            else:
                continue
            key = r.get("검사결과이력조회코드") or ""
            if RESULT_RANK[code] > RESULT_RANK[worst.get(key, "")]:
                worst[key] = code
    return worst


def read_elevators(path: Path, gus: set[str], results: dict[str, str]):
    """(구, 도로명, 번호) → 승강기 목록. 도로명으로 읽히지 않는 주소는 따로 셉니다."""
    buildings: dict[tuple[str, str, str], dict] = {}
    skipped = Counter()
    for r in zip_csvs(path):
        if not (r.get("시도") or "").startswith("서울") or r.get("시군구") not in gus:
            continue
        status = r.get("승강기상태") or ""
        parts = split_address(r.get("건물주소") or "")
        if not parts or parts[0] != r["시군구"]:
            skipped["도로명으로 읽지 못한 주소"] += 1
            continue
        b = buildings.setdefault(parts[:3], {"dong": Counter(), "use": Counter(), "floors": 0,
                                             "elev": [], "raw": Counter()})
        b["raw"][(r.get("건물주소") or "").strip()] += 1
        if parts[3]:
            b["dong"][parts[3]] += 1
        if r.get("건물용도(대)"):
            b["use"][r["건물용도(대)"]] += 1
        try:
            b["floors"] = max(b["floors"], int(r.get("운행지상층수") or 0))
        except ValueError:
            pass
        b["elev"].append((r.get("승강기종류") or "", r.get("검사유효만료일자") or "", r.get("설치일자") or "",
                          r.get("최초설치일자") or "", status, results.get(r.get("검사결과이력조회코드") or "", "")))
    return buildings, skipped


def read_coords(path: Path, gus: set[str]) -> dict[tuple[str, str, str], tuple[float, float]]:
    out = {}
    with open_csv(path) as f:
        for r in csv.DictReader(f):
            address = r.get("건물주소") or ""
            if not address.startswith("서울"):
                continue
            parts = split_address(address)
            if parts and parts[0] in gus:
                try:
                    out[parts[:3]] = (float(r["경도"]), float(r["위도"]))
                except (KeyError, ValueError):
                    pass
    return out


def read_stores(path: Path, gus: set[str]):
    """서울·경기 업소를 읽어 (업소 점 목록, 대상 구의 건물별 정보, 업종 이름)."""
    points: list[tuple[float, float, str, int]] = []
    places: dict[tuple[str, str, str], dict] = {}
    categories: dict[str, str] = {}
    for region in ("서울", "경기"):
        for r in zip_csvs(path, only=f"_{region}_"):
            try:
                lon, lat = float(r["경도"]), float(r["위도"])
            except (KeyError, ValueError):
                continue
            code = r.get("상권업종대분류코드") or ""
            if not code:
                continue
            categories.setdefault(code, r.get("상권업종대분류명") or code)
            # 반경 500m 계산에 닿지 않는 먼 경기 업소는 버립니다(자료가 커서 메모리를 아깁니다).
            if not (37.30 < lat < 37.80 and 126.55 < lon < 127.45):
                continue
            sub = SUB_INDEX.get(r.get("상권업종소분류코드") or "", -1)
            points.append((lon, lat, code, sub))
            gu = r.get("시군구명") or ""
            if region != "서울" or gu not in gus or not r.get("도로명") or not r.get("건물본번지"):
                continue
            road = (r["도로명"].split() or [""])[-1]
            number = r["건물본번지"] + (f"-{r['건물부번지']}" if (r.get("건물부번지") or "").strip("0") else "")
            p = places.setdefault((gu, road, number), {"lon": 0.0, "lat": 0.0, "n": 0, "dong": Counter(),
                                                       "jibun": Counter(), "name": Counter(), "cats": Counter(),
                                                       "sub": Counter()})
            p["lon"] += lon
            p["lat"] += lat
            p["n"] += 1
            p["cats"][code] += 1
            if sub >= 0:
                p["sub"][sub] += 1
            dong = r.get("법정동명") or ""
            if dong:
                p["dong"][dong] += 1
                if r.get("지번본번지"):
                    lot = ("산" if r.get("대지구분명") == "산" else "") + r["지번본번지"]
                    if (r.get("지번부번지") or "").strip("0"):
                        lot += f"-{r['지번부번지']}"
                    p["jibun"][f"{dong} {lot}"] += 1
            name = (r.get("건물명") or "").strip()
            if name and any(w in name for w in NAME_WORDS):
                p["name"][name] += 1
    return points, places, categories


def read_xlsx(path: Path):
    """표준 라이브러리만으로 xlsx 첫 시트를 읽습니다(첫 줄이 열 이름)."""
    ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    with zipfile.ZipFile(path) as z:
        shared = []
        if "xl/sharedStrings.xml" in z.namelist():
            for si in ET.parse(z.open("xl/sharedStrings.xml")).getroot().findall(f"{ns}si"):
                shared.append("".join(t.text or "" for t in si.iter(f"{ns}t")))
        sheet = sorted(n for n in z.namelist() if n.startswith("xl/worksheets/sheet"))[0]
        header: dict[str, str] = {}
        for row in ET.parse(z.open(sheet)).getroot().iter(f"{ns}row"):
            cells = {}
            for c in row.findall(f"{ns}c"):
                col = re.match(r"[A-Z]+", c.get("r")).group(0)
                v = c.find(f"{ns}v")
                if c.get("t") == "s" and v is not None:
                    cells[col] = shared[int(v.text)]
                elif c.get("t") == "inlineStr":
                    cells[col] = "".join(t.text or "" for t in c.iter(f"{ns}t"))
                else:
                    cells[col] = v.text if v is not None else ""
            if not header:
                header = cells
            else:
                yield {header[k]: v for k, v in cells.items() if k in header}


def station_name(raw: str) -> str:
    name = re.sub(r"[(（].*?[)）]", "", raw).strip()
    return name[:-1] if name.endswith("역") and len(name) > 2 else name


def line_name(raw: str) -> str:
    raw = (raw or "").strip()
    if raw.isdigit():  # 서울교통공사 역사 좌표 csv는 호선을 숫자로 적습니다.
        return f"{int(raw)}호선"
    m = re.search(r"\d+호선", raw)
    if m and "부산" not in raw and "대구" not in raw and "인천" not in raw and "대전" not in raw and "광주" not in raw:
        return m.group(0)
    return re.sub(r"^(수도권|서울)\s*(광역철도|도시철도|경량도시철도)\s*", "", raw).strip()


def read_stations(sources, ridership: Path | None):
    """역 이름별 (좌표 목록, 노선, 하루 평균 승하차). 수도권 밖 역은 거리가 멀어 저절로 빠집니다.

    `sources`는 파일 하나이거나 목록입니다.
    - 서울교통공사 역사 좌표 csv(역명·호선·위도·경도): `--stations`
    - 국가철도공단 역사정보 xlsx(역사명·노선명·역위도·역경도): 예전 자료
    """
    if isinstance(sources, (str, Path)):
        sources = [sources]
    stations: dict[str, dict] = {}

    def add(name: str, lon: float, lat: float, line: str) -> None:
        s = stations.setdefault(name, {"points": [], "lines": [], "riders": 0})
        s["points"].append((lon, lat))
        if line and line not in s["lines"]:
            s["lines"].append(line)

    for source in sources:
        path = Path(source)
        if path.suffix.lower() == ".csv":
            with open_csv(path) as f:
                for r in csv.DictReader(f):
                    try:
                        lat, lon = float(r["위도"]), float(r["경도"])
                    except (KeyError, ValueError):
                        continue
                    add(station_name(r.get("역명") or ""), lon, lat, line_name(r.get("호선") or ""))
            continue
        for r in read_xlsx(path):
            try:
                lat, lon = float(r["역위도"]), float(r["역경도"])
            except (KeyError, ValueError):
                continue
            if not (37.2 < lat < 37.8 and 126.6 < lon < 127.4):
                continue
            add(station_name(r.get("역사명") or ""), lon, lat, line_name(r.get("노선명") or ""))

    period = add_riders(path_ridership=ridership, stations=stations) if ridership else ""
    return stations, period


def add_riders(path_ridership: Path, stations: dict[str, dict]) -> str:
    """역별 승하차 인원을 하루 평균으로 바꿔 넣습니다. 돌려주는 값은 '2025년 12월' 같은 기준 시점 글자."""
    with open_csv(Path(path_ridership)) as f:
        rows = list(csv.reader(f))
    if not rows:
        return ""
    header = rows[0]
    body = rows[1:]
    if "수송연월" in header:
        # 서울교통공사 월별 승하차인원: 역명, 수송연월, 승하차인원수(한 달 합계)
        name_col, month_col, total_col = header.index("역명"), header.index("수송연월"), header.index("승하차인원수")
        best: dict[str, tuple[str, int]] = {}
        for row in body:
            if len(row) <= max(name_col, month_col, total_col):
                continue
            month = row[month_col]
            try:
                total = int(float(row[total_col] or 0))
            except ValueError:
                continue
            name = station_name(row[name_col])
            if name not in stations:
                continue
            if name not in best or month > best[name][0]:
                best[name] = (month, total)
        for name, (month, total) in best.items():
            year, _, mon = month.partition("-")
            if not mon.isdigit():
                continue
            stations[name]["riders"] = round(total / calendar.monthrange(int(year), int(mon))[1])
        months = sorted({m for m, _ in best.values() if m})
        if months:
            year, _, mon = months[-1].partition("-")
            return f"{year}년 {int(mon)}월" if mon.isdigit() else ""
        return ""
    # 서울 열린데이터광장 OA-12914: 수송일자, 호선, 역명, 승차, 하차 (한 달치)
    totals: Counter[str] = Counter()
    days: set[str] = set()
    for row in body:
        if len(row) < 5 or not row[0].isdigit():
            continue
        days.add(row[0])
        totals[station_name(row[2])] += int(float(row[3] or 0)) + int(float(row[4] or 0))
    for name, total in totals.items():
        if name in stations and days:
            stations[name]["riders"] = round(total / len(days))
    return f"{min(days)[:4]}년 {int(min(days)[4:6])}월" if days else ""


# ---------------------------------------------------------------- 계산
class Grid:
    """반경 안의 점을 빨리 찾기 위한 격자."""

    def __init__(self):
        self.cells: dict[tuple[int, int], list] = defaultdict(list)

    def add(self, lon: float, lat: float, item) -> None:
        x, y = xy(lon, lat)
        self.cells[(int(x // CELL), int(y // CELL))].append((x, y, item))

    def near(self, lon: float, lat: float, radius: float):
        x, y = xy(lon, lat)
        cx, cy, reach = int(x // CELL), int(y // CELL), int(radius // CELL) + 1
        r2 = radius * radius
        for i in range(cx - reach, cx + reach + 1):
            for j in range(cy - reach, cy + reach + 1):
                for px, py, item in self.cells.get((i, j), ()):
                    d2 = (px - x) ** 2 + (py - y) ** 2
                    if d2 <= r2:
                        yield d2, item


def is_shop_building(use: str) -> bool:
    return "근린생활시설" in use


def oldest_running(elevators) -> str:
    """운행 중인 승강기의 가장 이른 설치일(YYYY-MM-DD). 없으면 ''."""
    days = [e[2] for e in elevators if e[4] == "운행중" and e[2]]
    return min(days) if days else ""


def build(args) -> dict:
    gus = set(args.gu)
    asof = date.fromisoformat(args.elevators_asof)
    results = read_inspections(args.inspections)
    elevators, skipped = read_elevators(args.elevators, gus, results)
    coords = read_coords(args.coords, gus)
    points, places, categories = read_stores(args.stores, gus)
    stations, ride_period = read_stations(args.stations, args.ridership)
    codes = sorted(categories)

    store_grid = Grid()
    for lon, lat, code, sub in points:
        if 37.3 < lat < 37.75 and 126.75 < lon < 127.3:
            store_grid.add(lon, lat, (codes.index(code), sub))
    station_grid = Grid()
    for name, s in stations.items():
        for lon, lat in s["points"]:
            station_grid.add(lon, lat, name)

    keys = sorted(set(elevators) | set(places))
    position: dict[tuple[str, str, str], tuple[float, float]] = {}
    for key in keys:
        p = places.get(key)
        if key in coords:
            position[key] = coords[key]
        elif p:
            position[key] = (p["lon"] / p["n"], p["lat"] / p["n"])

    # 주변 비교 대상: 운행 중인 승강기가 있는 근린생활시설 건물
    peer_grid = Grid()
    for key, b in elevators.items():
        use = b["use"].most_common(1)[0][0] if b["use"] else ""
        first = oldest_running(b["elev"])
        if key in position and first and is_shop_building(use):
            peer_grid.add(*position[key], (key, first))

    rows = []
    area_stores: dict[tuple[str, str], Counter] = defaultdict(Counter)
    area_tenants: dict[tuple[str, str], Counter] = defaultdict(Counter)
    near_by_gu: dict[str, list[list[int]]] = defaultdict(list)
    area_bldg: dict[tuple[str, str], list[int]] = defaultdict(lambda: [0, 0, 0])
    for key in keys:
        gu, road, number = key
        e, p = elevators.get(key), places.get(key)
        dong = ""
        if p and p["dong"]:
            dong = p["dong"].most_common(1)[0][0]
        elif e and e["dong"]:
            dong = e["dong"].most_common(1)[0][0]
        use = e["use"].most_common(1)[0][0] if e and e["use"] else ""
        row = {"gu": gu, "road": road, "num": number, "dong": dong, "use": use,
               "jibun": "|".join(lot for lot, _ in p["jibun"].most_common(3)) if p else "",
               "name": p["name"].most_common(1)[0][0] if p and p["name"] else "",
               "floors": e["floors"] if e else "", "elev": "", "s300": "", "s500": "", "station": "", "peers": "",
               "t300": "", "t500": "", "tin": "", "harm": ""}
        if e:
            row["elev"] = ";".join(",".join(x) for x in sorted(e["elev"], key=lambda x: (x[4] != "운행중", x[1])))
        if p:
            for area in {(gu, dong), (gu, "")}:
                area_stores[area].update(p["cats"])
                area_tenants[area].update(p["sub"])
            row["tin"] = ",".join(str(p["sub"].get(i, 0)) for i in range(N_TENANT))
            row["harm"] = ",".join(str(p["sub"].get(N_TENANT + i, 0)) for i in range(len(HARM_GROUPS)))
        if key in position:
            lon, lat = position[key]
            c300, c500 = [0] * len(codes), [0] * len(codes)
            t300, t500 = [0] * N_TENANT, [0] * N_TENANT
            for d2, (idx, sub) in store_grid.near(lon, lat, 500):
                c500[idx] += 1
                if d2 <= 300 * 300:
                    c300[idx] += 1
                if 0 <= sub < N_TENANT:
                    t500[sub] += 1
                    if d2 <= 300 * 300:
                        t300[sub] += 1
            row["s300"], row["s500"] = ",".join(map(str, c300)), ",".join(map(str, c500))
            row["t300"], row["t500"] = ",".join(map(str, t300)), ",".join(map(str, t500))
            near_by_gu[gu].append(t500)
            near = min(station_grid.near(lon, lat, 3000), default=None, key=lambda t: t[0])
            if near:
                s = stations[near[1]]
                row["station"] = f"{near[1]}|{'·'.join(s['lines'])}|{round(math.sqrt(near[0]))}|{s['riders'] or ''}"
            first = oldest_running(e["elev"]) if e else ""
            if first:
                peers = [f for _, (k, f) in peer_grid.near(lon, lat, 500) if k != key]
                row["peers"] = f"{len(peers)}|{sum(1 for f in peers if f < first)}"
        first = oldest_running(e["elev"]) if e else ""
        if first and is_shop_building(use):
            years = check.years_between(date.fromisoformat(first), asof)
            for area in {(gu, dong), (gu, "")}:
                area_bldg[area][0] += 1
                area_bldg[area][1] += years >= 15
                area_bldg[area][2] += years >= 25
        rows.append(row)

    out = args.out
    out.mkdir(parents=True, exist_ok=True)
    with gzip.open(out / "buildings.csv.gz", "wt", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=BUILDING_HEADER)
        writer.writeheader()
        writer.writerows(rows)
    with open(out / "areas.csv", "w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(AREA_HEADER)
        for (gu, dong) in sorted(set(area_stores) | set(area_bldg)):
            counts = area_stores.get((gu, dong), Counter())
            tenants = area_tenants.get((gu, dong), Counter())
            writer.writerow([gu, dong, ",".join(str(counts.get(c, 0)) for c in codes), *area_bldg[(gu, dong)],
                             ",".join(str(tenants.get(i, 0)) for i in range(N_TENANT))])
    rent_period = write_rent(args.rent, out / "rent.csv", gus, getattr(args, "income_return", None))
    meta = {
        "built": date.today().isoformat(),
        "gus": sorted(gus),
        "categories": [[c, categories[c]] for c in codes],
        "tenant_groups": [[key, name] for key, name, _codes in TENANT_GROUPS],
        "harm_groups": [[key, name] for key, name, _codes in HARM_GROUPS],
        # 구 안 건물들의 '반경 500m 안 업소 수' 사분위(아래 25%, 중간, 위 25%). 많고 적음을 견줄 때 씁니다.
        "tenant_quartiles": {gu: [quartiles([t[i] for t in rows_]) for i in range(N_TENANT)]
                             for gu, rows_ in sorted(near_by_gu.items())},
        "rent_period": rent_period,
        "asof": {"elevators": args.elevators_asof, "inspections": "2026년 상반기", "stores": args.stores_asof,
                 "stations": args.stations_asof, "ridership": ride_period},
        "counts": {"buildings": len(rows), "with_elevators": sum(1 for r in rows if r["elev"]),
                   "with_radius": sum(1 for r in rows if r["s500"]), "with_name": sum(1 for r in rows if r["name"]),
                   "with_jibun": sum(1 for r in rows if r["jibun"]), "skipped": dict(skipped)},
    }
    (out / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return meta


def quartiles(values: list[int]) -> list[int]:
    """정렬해서 1/4, 1/2, 3/4 자리의 값."""
    ordered = sorted(values)
    return [ordered[(len(ordered) - 1) * k // 4] for k in (1, 2, 3)] if ordered else [0, 0, 0]


def write_rent(source: Path, target: Path, gus: set[str], returns: Path | None = None) -> str:
    """KOSIS에서 옮겨 둔 표에서 대상 구의 상권만 골라 씁니다."""
    table = {r["area"]: r for r in csv.DictReader(open(source, encoding="utf-8-sig", newline=""))}
    income = {}
    if returns and Path(returns).exists():
        income = {r["area"]: r["income_return"] for r in csv.DictReader(open(returns, encoding="utf-8-sig", newline=""))}
    period = next(iter(table.values()))["period"] if table else ""
    with open(target, "w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(RENT_HEADER)
        for gu, areas in RENT_AREAS.items():
            if gu != "서울" and gu not in gus:
                continue
            for area in areas:
                r = table.get(area)
                if r:
                    writer.writerow([gu, area, r["rent"], r["vacancy"], r["avg_floors"], r["avg_area"], r["sample"],
                                     income.get(area, "")])
    return period


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--gu", nargs="+", required=True)
    for name in ("elevators", "inspections", "coords", "stores"):
        p.add_argument(f"--{name}", type=Path, required=True)
    p.add_argument("--stations", type=Path, nargs="+", required=True)
    p.add_argument("--ridership", type=Path)
    p.add_argument("--rent", type=Path, default=ROOT / "research/official-stats/rent_vacancy_seoul_2026Q2.csv")
    p.add_argument("--income-return", type=Path, default=ROOT / "research/official-stats/income_return_seoul_2026Q2.csv")
    p.add_argument("--out", type=Path, default=ROOT / "app/checkdata")
    p.add_argument("--elevators-asof", default="2026-06-30", help="승강기 설치 현황 기준일")
    p.add_argument("--stores-asof", default="2026년 9월", help="상가정보 기준 시점")
    p.add_argument("--stations-asof", default="2026년 6월", help="역사정보 기준 시점")
    meta = build(p.parse_args())
    print(json.dumps(meta["counts"], ensure_ascii=False))


if __name__ == "__main__":
    main()
