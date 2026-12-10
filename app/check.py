"""건물 자가진단(/check): 주소 한 줄 → 입지·상권, 건물 건강검진 점수, 법정 리스크 요약.

읽는 것은 `app/checkdata/`의 파일뿐입니다. 공공 자료를 `tools/build_check_data.py`로 미리
가공해 둔 것이라, DB도 바깥 API도 쓰지 않습니다(저장소가 죽어도 이 화면은 뜹니다).

점수 기준과 자료의 한계는 `docs/location-health-spec.md`에 적혀 있습니다. 요점만:
- 공개 자료로 확인되지 않은 항목은 점수에 넣지 않습니다(추정으로 깎지 않습니다).
- 승강기 자료는 1년에 한 번 갱신됩니다. 자료에 적힌 만료일이 이미 지났으면
  그 뒤에 검사를 받았는지 알 수 없으므로 '확인 필요'로만 표시합니다.
- 법령 문장은 2026-12-10에 국가법령정보센터 원문으로 확인한 것만 씁니다.
"""

from __future__ import annotations

import csv
import gzip
import json
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any

DATA_DIR = Path(__file__).resolve().parent / "checkdata"
KST = timezone(timedelta(hours=9))
LAW_CHECKED = "2026년 12월 10일"

# 점수 배점(합 100). 확인된 항목만 더해 100점으로 환산합니다.
WEIGHTS = {"validity": 35, "result": 15, "elevator_age": 15, "building_age": 10, "fire": 15, "electric": 10}
MIN_CONFIRMED = 40  # 확인된 배점이 이보다 적으면 점수를 내지 않습니다.
GRADES = ((85, "A", "양호"), (70, "B", "보통"), (55, "C", "주의"), (0, "D", "점검 필요"))
ANSWERS = {"y": "예", "n": "아니오"}
MAX_CHOICES = 8


def today_kst() -> date:
    return datetime.now(KST).date()


# ---------------------------------------------------------------- 주소 읽기
_CITY_RE = re.compile(r"^(대한민국\s*)?(서울특별시|서울시|서울)\s*")
_PAREN_RE = re.compile(r"[(（][^)）]*[)）]?")
_ROAD_TOKEN_RE = re.compile(r"(.*[가-힣\d](?:로|길))(\d+(?:-\d+)?)?(?:번지?)?")
_NUM_TOKEN_RE = re.compile(r"(?:지하)?(\d+(?:-\d+)?)(?:번지?|호)?")
_DONG_TOKEN_RE = re.compile(r"([가-힣]+?)(?:제?\d+|본)?(동|\d가)(산?\d+(?:-\d+)?)?(?:번지?)?")
_BUNJI_TOKEN_RE = re.compile(r"(산?)\s*(\d+(?:-\d+)?)(?:번지?)?")


def clean(text: str) -> str:
    text = _PAREN_RE.sub(" ", str(text or "")[:120])
    text = re.sub(r"[,，·]", " ", text)
    text = _CITY_RE.sub("", text.strip())
    # '서초대로 74길 33'처럼 띄어 쓴 길 이름을 붙입니다.
    text = re.sub(r"(로)\s+(\d+[가-힣]?길)", r"\1\2", text)
    return re.sub(r"\s+", " ", text).strip()


def _bunji(raw: str) -> str:
    """'12-0' → '12'. 번지 표기를 하나로 맞춥니다."""
    main, _, sub = raw.partition("-")
    return main if sub in ("", "0") else f"{main}-{sub}"


def parse_road(text: str) -> tuple[str, str, str] | None:
    """도로명주소 → (구, 도로명, 건물번호). 구는 없을 수 있습니다."""
    tokens = clean(text).split()
    for i, token in enumerate(tokens):
        m = _ROAD_TOKEN_RE.fullmatch(token)
        if not m or not re.search(r"[가-힣]", m.group(1)):
            continue
        number = m.group(2)
        if not number and i + 1 < len(tokens):
            nxt = _NUM_TOKEN_RE.fullmatch(tokens[i + 1])
            number = nxt.group(1) if nxt else None
        if number:
            gu = next((t for t in tokens[:i] if t.endswith("구")), "")
            return gu, m.group(1), _bunji(number)
    return None


def parse_jibun(text: str) -> tuple[str, str, str] | None:
    """지번주소 → (구, 법정동, 번지). '서초3동'처럼 행정동으로 적어도 법정동 이름으로 바꿉니다."""
    tokens = clean(text).split()
    for i, token in enumerate(tokens):
        m = _DONG_TOKEN_RE.fullmatch(token)
        if not m:
            continue
        dong, number = m.group(1) + m.group(2), m.group(3)
        if not number and i + 1 < len(tokens):
            nxt = _BUNJI_TOKEN_RE.fullmatch(" ".join(tokens[i + 1:i + 3])) or _BUNJI_TOKEN_RE.fullmatch(tokens[i + 1])
            number = (nxt.group(1) + nxt.group(2)) if nxt else None
        if number:
            gu = next((t for t in tokens[:i] if t.endswith("구")), "")
            prefix = "산" if number.startswith("산") else ""
            return gu, dong, prefix + _bunji(number.removeprefix("산"))
    return None


def area_words(text: str) -> tuple[str, str]:
    """글에서 구·동 이름만 뽑습니다(통계 폴백용)."""
    gu = dong = ""
    for token in clean(text).split():
        if token.endswith("구") and len(token) >= 3:
            gu = gu or token
        m = _DONG_TOKEN_RE.fullmatch(token)
        if m:
            dong = dong or m.group(1) + m.group(2)
    return gu, dong


def name_key(text: str) -> str:
    return re.sub(r"[\s\-·.,()]", "", text).lower()


# ---------------------------------------------------------------- 자료
@dataclass(frozen=True)
class Elevator:
    kind: str
    expiry: date | None
    installed: date | None
    first_installed: date | None
    status: str
    result: str  # P 합격만 / C 조건부합격·보완 있음 / F 불합격 있음 / '' 기록 없음

    @property
    def running(self) -> bool:
        return self.status == "운행중"


def _date(raw: str) -> date | None:
    try:
        return date.fromisoformat(raw)
    except ValueError:
        return None


@dataclass(frozen=True)
class Building:
    gu: str
    road: str
    number: str
    dong: str
    jibun: tuple[str, ...]
    name: str
    use: str
    floors: int
    raw_elevators: str
    raw_s300: str
    raw_s500: str
    raw_station: str
    raw_peers: str
    raw_t300: str = ""   # 반경 300m 안 세부 업종별 업소 수(전문 업종 입점 분석)
    raw_t500: str = ""
    raw_tin: str = ""    # 이 건물 주소의 세부 업종별 업소 수. ''이면 상가 자료에 이 주소가 없음
    raw_harm: str = ""   # 이 건물 주소의 노래방·유흥주점 등(학원과 같은 건물에 있으면 확인이 필요한 업종)

    @property
    def address(self) -> str:
        tail = f" ({self.dong})" if self.dong else ""
        if self.road:
            return f"서울 {self.gu} {self.road} {self.number}{tail}"
        return f"서울 {self.gu} {self.jibun[0]}" if self.jibun else f"서울 {self.gu}"

    @property
    def elevators(self) -> list[Elevator]:
        out = []
        for chunk in filter(None, self.raw_elevators.split(";")):
            kind, expiry, installed, first, status, result = (chunk.split(",") + [""] * 6)[:6]
            out.append(Elevator(kind, _date(expiry), _date(installed), _date(first), status, result))
        return out


@dataclass
class CheckData:
    meta: dict[str, Any]
    buildings: list[Building]
    by_road: dict[tuple[str, str], list[int]] = field(default_factory=dict)
    by_jibun: dict[tuple[str, str], list[int]] = field(default_factory=dict)
    names: list[tuple[str, int]] = field(default_factory=list)
    road_gus: dict[str, set[str]] = field(default_factory=dict)
    areas: dict[tuple[str, str], dict[str, Any]] = field(default_factory=dict)
    rents: dict[str, list[dict[str, str]]] = field(default_factory=dict)

    @property
    def categories(self) -> list[str]:
        return [name for _code, name in self.meta.get("categories", [])]


def _ints(raw: str) -> list[int]:
    return [int(x) for x in raw.split(",")] if raw else []


@lru_cache(maxsize=4)
def load(data_dir: str = "") -> CheckData:
    """가공해 둔 자료를 읽습니다. 처음 한 번만 읽고 그 뒤로는 메모리에 둡니다."""
    base = Path(data_dir) if data_dir else DATA_DIR
    meta = json.loads((base / "meta.json").read_text(encoding="utf-8"))
    data = CheckData(meta=meta, buildings=[])
    with gzip.open(base / "buildings.csv.gz", "rt", encoding="utf-8", newline="") as f:
        for i, r in enumerate(csv.DictReader(f)):
            b = Building(
                gu=r["gu"], road=r["road"], number=r["num"], dong=r["dong"],
                jibun=tuple(filter(None, r["jibun"].split("|"))), name=r["name"], use=r["use"],
                floors=int(r["floors"] or 0), raw_elevators=r["elev"], raw_s300=r["s300"],
                raw_s500=r["s500"], raw_station=r["station"], raw_peers=r["peers"],
                raw_t300=r.get("t300", ""), raw_t500=r.get("t500", ""), raw_tin=r.get("tin", ""),
                raw_harm=r.get("harm", ""),
            )
            data.buildings.append(b)
            if b.road:
                data.by_road.setdefault((b.road, b.number), []).append(i)
                data.road_gus.setdefault(b.road, set()).add(b.gu)
            for lot in b.jibun:
                dong, _, bunji = lot.rpartition(" ")
                data.by_jibun.setdefault((dong, bunji), []).append(i)
            if b.name:
                data.names.append((name_key(b.name), i))
    with open(base / "areas.csv", encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            data.areas[(r["gu"], r["dong"])] = {
                "stores": _ints(r["stores"]), "buildings": int(r["n_bldg"]),
                "old15": int(r["n_old15"]), "old25": int(r["n_old25"]), "tenants": _ints(r.get("tenants", "")),
            }
    with open(base / "rent.csv", encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            data.rents.setdefault(r["gu"], []).append(r)
    return data


# ---------------------------------------------------------------- 찾기
@dataclass
class Found:
    kind: str  # building / choices / area / none
    building: Building | None = None
    choices: list[Building] = field(default_factory=list)
    more: bool = False
    gu: str = ""
    dong: str = ""


def _pick(data: CheckData, ids: list[int], gu: str) -> Found | None:
    hits = [data.buildings[i] for i in dict.fromkeys(ids)]
    if gu and any(b.gu == gu for b in hits):
        hits = [b for b in hits if b.gu == gu]
    if not hits:
        return None
    if len(hits) == 1:
        return Found("building", building=hits[0])
    return Found("choices", choices=hits[:MAX_CHOICES], more=len(hits) > MAX_CHOICES)


def find(data: CheckData, query: str) -> Found:
    q = clean(query)
    if not q:
        return Found("none")
    gu, dong = area_words(q)

    road = parse_road(q)
    if road:
        found = _pick(data, data.by_road.get((road[1], road[2]), []), road[0])
        if found:
            return found
        gus = data.road_gus.get(road[1], set())
        gu = gu or (next(iter(gus)) if len(gus) == 1 else "")
    jibun = parse_jibun(q)
    if jibun:
        found = _pick(data, data.by_jibun.get((jibun[1], jibun[2]), []), jibun[0])
        if found:
            return found

    if not road and not jibun:
        words = [t for t in q.split() if not (t.endswith("구") and len(t) >= 3) and not _DONG_TOKEN_RE.fullmatch(t)]
        key = name_key("".join(words))
        if len(key) >= 2:
            exact = [i for n, i in data.names if n == key]
            ids = exact or [i for n, i in data.names if key in n]
            ids = [i for i in ids if (not gu or data.buildings[i].gu == gu)
                   and (not dong or data.buildings[i].dong == dong)]
            found = _pick(data, ids, gu)
            if found:
                return found

    if dong and not gu:
        gus = {g for (g, d) in data.areas if d == dong}
        gu = next(iter(gus)) if len(gus) == 1 else ""
    if gu and (gu, dong) in data.areas and dong:
        return Found("area", gu=gu, dong=dong)
    if (gu, "") in data.areas:
        return Found("area", gu=gu)
    return Found("none")


# ---------------------------------------------------------------- 진단
def years_between(start: date, end: date) -> int:
    return end.year - start.year - ((end.month, end.day) < (start.month, start.day))


def _top(categories: list[str], counts: list[int], limit: int = 5) -> list[tuple[str, int]]:
    pairs = sorted(zip(categories, counts), key=lambda p: -p[1])
    return [(name, n) for name, n in pairs[:limit] if n > 0]


def _rent_view(data: CheckData, gu: str) -> dict[str, Any]:
    rows = data.rents.get(gu, [])
    seoul = next(iter(data.rents.get("서울", [])), None)
    values = [float(r["rent"]) for r in rows if r["rent"]]
    return {
        "rows": rows, "seoul": seoul, "period": data.meta.get("rent_period", ""),
        # 통계 임대료(천원/㎡·월) × 100㎡ = 만 원 단위로는 값 × 10.
        "loss_low": round(min(values) * 10) if values else None,
        "loss_high": round(max(values) * 10) if values else None,
    }


def location_view(data: CheckData, b: Building | None, gu: str, dong: str) -> dict[str, Any]:
    """① 입지·상권. 건물 좌표가 있으면 반경 통계, 없으면 동·구 통계로 대신합니다."""
    view: dict[str, Any] = {"radius": False, "station": None, "rent": _rent_view(data, gu),
                            "fallback": None, "asof": data.meta.get("asof", {})}
    cats = data.categories
    if b and b.raw_s500:
        s300, s500 = _ints(b.raw_s300), _ints(b.raw_s500)
        view.update(radius=True, top300=_top(cats, s300), total300=sum(s300),
                    top500=_top(cats, s500), total500=sum(s500))
    if b and b.raw_station:
        name, lines, dist, riders = (b.raw_station.split("|") + [""] * 4)[:4]
        view["station"] = {"name": name, "lines": lines, "distance": int(dist),
                           "riders": int(riders) if riders else None, "near": int(dist) <= 500}
    if not view["radius"]:
        level = (gu, dong) if (gu, dong) in data.areas and dong else (gu, "")
        area = data.areas.get(level)
        if area:
            view["fallback"] = {"label": f"{gu} {dong}".strip() if level[1] else gu,
                                "level": "동" if level[1] else "구",
                                "top": _top(cats, area["stores"]), "total": sum(area["stores"]),
                                "buildings": area["buildings"], "old15": area["old15"], "old25": area["old25"]}
    return view


def _item(key: str, label: str, points: int | None, state: str, text: str, note: str = "") -> dict[str, Any]:
    return {"key": key, "label": label, "points": points, "max": WEIGHTS[key], "state": state,
            "text": text, "note": note}


def health_view(b: Building | None, today: date, fire: str, electric: str, asof: str, lift: str = "") -> dict[str, Any]:
    """② 건물 건강검진 점수. 확인된 항목만으로 100점 환산.

    lift: 자료에 적힌 만료일이 지났을 때, 그 뒤 승강기 검사를 받았는지에 대한 건물주님의 답(y/n).
    """
    items: list[dict[str, Any]] = []
    running = [e for e in (b.elevators if b else []) if e.running]
    facts: dict[str, Any] = {"elevators": len(running)}

    if running:
        expiries = [e.expiry for e in running if e.expiry]
        if expiries:
            soonest = min(expiries)
            days = (soonest - today).days
            facts.update(expiry=soonest, days_left=days)
            if days < 0:
                facts["stale"] = True
                note = f"공개 자료 기준일은 {asof}이고 1년에 한 번 갱신됩니다. 정기검사 주기는 보통 1년입니다(설치 25년이 지난 승강기는 6개월, 화물용·자동차용은 2년)."
                if lift == "y":
                    items.append(_item("validity", "승강기 검사 유효기간", 28, "ok",
                                       f"자료에 적힌 만료일({soonest:%Y-%m-%d})은 지났지만, 그 뒤 검사를 받으셨다고 답하셨습니다.", note))
                elif lift == "n":
                    items.append(_item("validity", "승강기 검사 유효기간", 0, "bad",
                                       f"자료에 적힌 만료일({soonest:%Y-%m-%d})이 지났고, 그 뒤 검사를 받지 않으셨다고 답하셨습니다.", note))
                else:
                    items.append(_item(
                        "validity", "승강기 검사 유효기간", None, "unknown",
                        f"자료에 적힌 만료일은 {soonest:%Y-%m-%d}입니다. 그 뒤에 검사를 받으셨는지는 이 자료로 알 수 없습니다.", note))
            else:
                points, state = (35, "ok") if days > 90 else (28, "ok") if days > 30 else (15, "warn")
                items.append(_item(
                    "validity", "승강기 검사 유효기간", points, state,
                    f"{soonest:%Y-%m-%d}까지입니다. {days}일 남았습니다." if days else f"{soonest:%Y-%m-%d}, 오늘까지입니다.",
                    "정기검사는 검사 주기가 돌아오는 날의 앞뒤 30일 안에 받습니다." if days <= 30 else "",
                ))
        results = [e.result for e in running if e.result]
        if results:
            flagged = sum(1 for r in results if r in ("C", "F"))
            facts["flagged"] = flagged
            if "F" in results:
                items.append(_item("result", "최근 검사 결과", 0, "bad",
                                   f"2026년 상반기 검사를 받은 승강기 {len(results)}대 중 불합격 기록이 있습니다."))
            elif flagged:
                items.append(_item("result", "최근 검사 결과", 8, "warn",
                                   f"2026년 상반기 검사를 받은 승강기 {len(results)}대 중 {flagged}대가 조건부합격·보완 판정을 받았습니다.",
                                   "지적 사항을 고친 뒤 합격한 경우도 여기에 들어갑니다."))
            else:
                items.append(_item("result", "최근 검사 결과", 15, "ok",
                                   f"2026년 상반기 검사를 받은 승강기 {len(results)}대가 모두 한 번에 합격했습니다."))
        else:
            items.append(_item("result", "최근 검사 결과", None, "unknown",
                               "2026년 상반기 검사 기록이 공개 자료에 없습니다."))
        installs = [e.installed for e in running if e.installed]
        if installs:
            age = years_between(min(installs), today)
            facts["elevator_age"] = age
            if age >= 25:
                items.append(_item("elevator_age", "승강기 연식", 4, "bad", f"가장 오래된 승강기가 설치 {age}년째입니다.",
                                   "설치 25년이 지난 승강기는 정기검사를 6개월마다 받습니다. 공개 자료의 설치일자 기준입니다."))
            elif age >= 15:
                items.append(_item("elevator_age", "승강기 연식", 9, "warn", f"가장 오래된 승강기가 설치 {age}년째입니다.",
                                   "설치 15년이 지나면 정밀안전검사를 받고, 그 뒤 3년마다 다시 받습니다. 공개 자료의 설치일자 기준입니다."))
            else:
                items.append(_item("elevator_age", "승강기 연식", 15, "ok", f"가장 오래된 승강기가 설치 {age}년째입니다.",
                                   "공개 자료의 설치일자 기준입니다."))
    firsts = [e.first_installed for e in (b.elevators if b else []) if e.first_installed]
    if firsts:
        year = min(firsts).year
        age = today.year - year
        facts["building_age"] = age
        points, state = (10, "ok") if age < 20 else (6, "warn") if age < 30 else (3, "bad")
        items.append(_item("building_age", "건물 연식(추정)", points, state,
                           f"승강기를 처음 설치한 해가 {year}년이므로 건물은 적어도 {age}년 됐습니다.",
                           "건축물대장의 사용승인일이 아니라 승강기 최초 설치일로 추정한 값입니다."))

    for key, label, answer, weight in (("fire", "소방 자체점검 보고", fire, 15), ("electric", "전기 안전점검", electric, 10)):
        if answer == "y":
            items.append(_item(key, label, weight, "ok", "최근 1년 안에 하셨다고 답하셨습니다."))
        elif answer == "n":
            items.append(_item(key, label, 0, "bad", "최근 1년 안에 하지 않으셨다고 답하셨습니다."))
        else:
            items.append(_item(key, label, None, "unknown", "주소만으로는 알 수 없습니다. 아래 질문에 답해 주세요."))

    order = list(WEIGHTS)
    items.sort(key=lambda it: order.index(it["key"]))
    confirmed = [it for it in items if it["points"] is not None]
    available = sum(it["max"] for it in confirmed)
    score = grade = word = None
    if available >= MIN_CONFIRMED:
        score = round(100 * sum(it["points"] for it in confirmed) / available)
        grade, word = next((g, w) for cut, g, w in GRADES if score >= cut)
    # 건물주가 질문에 다 답했을 때 닿는 배점. 이것이 모자라면 답해도 점수가 나오지 않습니다.
    reachable = available + sum(it["max"] for it in items if it["points"] is None
                                and (it["key"] in ("fire", "electric") or (it["key"] == "validity" and facts.get("stale"))))
    return {"score": score, "grade": grade, "word": word, "items": items,
            "confirmed": len(confirmed), "total": len(WEIGHTS), "facts": facts,
            "answers": {"lift": lift if facts.get("stale") else "", "fire": fire, "electric": electric},
            "has_elevator_data": bool(b and b.raw_elevators), "can_score": reachable >= MIN_CONFIRMED}


def risk_view(b: Building | None, health: dict[str, Any], rent: dict[str, Any], fire: str, electric: str,
              lift: str = "") -> dict[str, Any]:
    """③ 법정 리스크와 임대 경쟁력. 법령 문장은 원문으로 확인한 것만 씁니다."""
    facts = health["facts"]
    risks: list[dict[str, str]] = []
    if facts.get("elevators"):
        days = facts.get("days_left")
        if days is not None and days < 0 and lift != "y":
            risks.append({"level": "bad" if lift == "n" else "check", "title": "승강기 정기검사를 받으셨는지 확인하세요",
                          "text": f"자료에 적힌 만료일({facts['expiry']:%Y-%m-%d})이 지났습니다. 이미 받으셨다면 해결된 항목입니다.",
                          "law": "검사를 받지 않은 승강기는 운행할 수 없고, 받지 않고 운행하면 1년 이하 징역 또는 1천만 원 이하 벌금입니다(승강기 안전관리법 제32조제2항·제80조제2항)."})
        elif days is not None and 0 <= days <= 90:
            risks.append({"level": "soon" if days <= 30 else "check",
                          "title": f"승강기 검사 유효기간이 {days}일 남았습니다",
                          "text": f"만료일은 {facts['expiry']:%Y-%m-%d}입니다. 검사 일정을 잡으실 때입니다.",
                          "law": "검사를 받지 않은 승강기는 운행할 수 없고, 받지 않고 운행하면 1년 이하 징역 또는 1천만 원 이하 벌금입니다(승강기 안전관리법 제32조제2항·제80조제2항)."})
        age = facts.get("elevator_age")
        if age is not None and age >= 25:
            risks.append({"level": "check", "title": "설치 25년이 지난 승강기가 있습니다",
                          "text": f"설치 {age}년째입니다. 정기검사 주기가 1년에서 6개월로 짧아집니다.",
                          "law": "설치검사 뒤 25년이 지난 승강기의 정기검사 주기는 6개월입니다. 화물용·자동차용 승강기는 주기가 다릅니다(승강기 안전관리법 시행규칙 제54조)."})
        elif age is not None and age >= 15:
            risks.append({"level": "check", "title": "설치 15년이 지난 승강기가 있습니다",
                          "text": f"설치 {age}년째입니다. 정밀안전검사 대상입니다.",
                          "law": "설치검사 뒤 15년이 지나면 정밀안전검사를 받고, 그 뒤 3년마다 다시 받습니다(승강기 안전관리법 제32조제1항)."})
        risks.append({"level": "info", "title": "승강기 자체점검은 매달 해야 합니다",
                      "text": "유지관리업체가 매달 점검하고 결과를 입력했는지 확인하세요.",
                      "law": "자체점검을 하지 않으면 과태료가 1차 100만 원, 2차 200만 원, 3차 400만 원입니다(승강기 안전관리법 제31조, 시행령 별표 13)."})
    if fire != "y":
        risks.append({"level": "bad" if fire == "n" else "check", "title": "소방 자체점검과 결과 보고",
                      "text": "소방안전관리자를 두어야 하는 건물이면 해마다 점검하고, 끝난 날부터 15일 안에 소방서에 보고해야 합니다. 대상인지부터 확인이 필요합니다.",
                      "law": "보고가 늦으면 과태료 50만~200만 원, 거짓으로 보고하면 300만 원입니다(소방시설법 시행규칙 제23조, 시행령 별표 10)."})
    if electric != "y":
        risks.append({"level": "bad" if electric == "n" else "check", "title": "전기 안전관리",
                      "text": "전기 설비 규모가 큰 건물(자가용전기설비)은 전기안전관리자를 두고 정기검사를 받아야 합니다. 작은 건물(일반용전기설비)은 한국전기안전공사가 정기적으로 점검합니다.",
                      "law": "전기안전관리자를 선임하지 않으면 500만 원 이하 벌금입니다(전기안전관리법 제22조·제48조)."})

    edge: list[str] = []
    if b and b.raw_peers:
        total, older = (int(x) for x in b.raw_peers.split("|"))
        if total:
            edge.append(f"반경 500m 안에 승강기가 있는 근린생활시설 건물이 {total}곳 있습니다. "
                        f"그중 {older}곳은 이 건물보다 승강기가 오래됐고, {total - older}곳은 같거나 새것입니다.")
    if rent.get("loss_low") is not None:
        low, high = rent["loss_low"], rent["loss_high"]
        span = f"{low:,}만 원" if low == high else f"{low:,}만~{high:,}만 원"
        edge.append(f"이 구 상권의 통계 임대료로 단순 계산하면, 100㎡(약 30평)가 한 달 비어 있을 때 받지 못하는 임대료는 약 {span}입니다.")
    return {"risks": risks, "edge": edge}


def summary_line(address: str, health: dict[str, Any], location: dict[str, Any]) -> str:
    """신청서에 함께 넘기는 한 줄 요약."""
    parts = [f"[자가진단] {address}"]
    if health["score"] is not None:
        parts.append(f"건강검진 {health['score']}점({health['grade']}, 확인 항목 {health['confirmed']}개 기준)")
    facts = health["facts"]
    if facts.get("expiry"):
        days = facts["days_left"]
        parts.append(f"승강기 검사 만료 {facts['expiry']:%Y-%m-%d}" + (f"({days}일 남음)" if days >= 0 else "(자료상 지남, 확인 필요)"))
    answers = [f"{label} {ANSWERS[a]}" for label, a in (("승강기 검사", health["answers"]["lift"]), ("소방 점검", health["answers"]["fire"]),
                                                       ("전기 점검", health["answers"]["electric"])) if a]
    if answers:
        parts.append("건물주 답: " + ", ".join(answers))
    elif not health["has_elevator_data"]:
        parts.append("공개 자료에 승강기 없음")
    if location.get("station"):
        parts.append(f"가까운 역 {location['station']['name']} {location['station']['distance']}m")
    return " · ".join(parts)


def diagnose(data: CheckData, query: str, *, today: date | None = None, fire: str = "", electric: str = "",
             lift: str = "") -> dict[str, Any]:
    """화면에 그릴 결과 한 벌."""
    today = today or today_kst()
    fire, electric, lift = (a if a in ANSWERS else "" for a in (fire, electric, lift))
    found = find(data, query)
    out: dict[str, Any] = {"kind": found.kind, "query": clean(query), "fire": fire, "electric": electric,
                           "lift": lift, "today": today, "meta": data.meta, "law_checked": LAW_CHECKED}
    if found.kind == "choices":
        out["choices"] = [{"address": b.address, "name": b.name} for b in found.choices]
        out["more"] = found.more
        return out
    if found.kind == "none":
        return out
    b = found.building
    gu, dong = (b.gu, b.dong) if b else (found.gu, found.dong)
    asof = data.meta.get("asof", {}).get("elevators", "")
    out["address"] = b.address if b else f"서울 {gu} {dong}".strip()
    out["name"] = b.name if b else ""
    out["use"] = b.use if b else ""
    out["floors"] = b.floors if b else 0
    out["location"] = location_view(data, b, gu, dong)
    out["health"] = health_view(b, today, fire, electric, asof, lift)
    out.update(risk_view(b, out["health"], out["location"]["rent"], fire, electric, lift))
    out["summary"] = summary_line(out["address"], out["health"], out["location"])
    return out
