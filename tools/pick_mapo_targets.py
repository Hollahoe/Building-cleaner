"""마포구 꼬마빌딩 중 '이번 달부터 석 달 안에 법정 점검이 도는' 건물 30곳을 고릅니다.

데이터는 저장소의 건축물대장 전수 집계(`research/market/target_mapo_building_list.csv`)와
승강기안전공단 승강기 현황(2026-06-30, 도로명주소 매칭)입니다.

건물별 승강기 검사 만료일·조건부합격 이력은 공개 집계(`research/public-data/`)에 월별·업체별
합계로만 있어 건물 하나에 붙일 수 없습니다. 그래서 만료 '임박'은 다음 두 가지로 대신합니다.

1. 소방: 작동점검이 원칙적으로 **사용승인일이 속한 달**에 돌아옵니다. 이번 달·다음 두 달이
   사용승인월인 건물은 지금 점검을 챙겨야 하는 건물입니다. (실제 대상 여부는 용도·면적·설비에 따라 다름)
2. 승강기: 설치 15년이 지나면 정밀안전검사 대상이 됩니다. 사용승인 15년 이상을 노후 신호로 씁니다.

그 밖에 규모·층수·정화조 유무·밀집 지역을 점수로 더합니다. 점수와 사유는 결과 CSV에 그대로 남깁니다.

사용법:
    python tools/pick_mapo_targets.py --out ../documents/빌딩모아_마포구_우선타깃_30동_2026-12-09.csv
"""

from __future__ import annotations

import argparse
import csv
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SOURCE = ROOT / "research" / "market" / "target_mapo_building_list.csv"

# 홍대권 4개 동. 마포 대상 근생의 절반 이상이 이 네 동에 모여 있어 한 동선에 여러 곳을 돈다.
HONGDAE_DONGS = {"서교동", "동교동", "합정동", "연남동"}

# 법정동 → 행정동. 마포구청 "행정동별 관할 법정동 일람표"(2026-03-09 기준,
# research/market/mapo_haengjeongdong_16_official.csv). 여러 행정동에 걸친 동은 둘 다 적는다.
ADMIN_DONG = {
    "서교동": "서교동", "동교동": "서교동", "노고산동": "서교동·대흥동",
    "합정동": "합정동", "연남동": "연남동",
    "망원동": "망원1동·망원2동", "성산동": "성산1동·성산2동", "중동": "성산2동",
    "상암동": "상암동", "상수동": "서강동", "창전동": "서강동", "하중동": "서강동",
    "당인동": "서강동", "신정동": "서강동·신수동",
    "공덕동": "공덕동·아현동·염리동", "신공덕동": "공덕동", "아현동": "아현동·공덕동·염리동",
    "염리동": "염리동", "도화동": "도화동", "마포동": "도화동·용강동",
    "용강동": "용강동", "토정동": "용강동", "대흥동": "대흥동",
    "신수동": "신수동", "현석동": "신수동", "구수동": "신수동",
}

HEADER = [
    "순위", "건물명", "도로명주소", "지번", "법정동", "행정동", "건물유형(대장 주용도)",
    "지상층수", "연면적(㎡)", "승강기(대장)", "승강기(공단 운행중)", "사용승인일", "건축연수",
    "이번 달 할 일", "선정 사유", "점수", "건축물대장일련번호",
]


def _int(row: dict, key: str) -> int:
    value = (row.get(key) or "").strip().replace(",", "")
    try:
        return int(float(value))
    except ValueError:
        return 0


def _float(row: dict, key: str) -> float:
    value = (row.get(key) or "").strip().replace(",", "")
    try:
        return float(value)
    except ValueError:
        return 0.0


def _dong(row: dict) -> str:
    return (row.get("법정동") or "").strip()


def _approved(row: dict) -> date | None:
    raw = (row.get("사용승인일") or "").strip()
    try:
        return date.fromisoformat(raw)
    except ValueError:
        return None


def _months_between(start: date, end: date) -> int:
    """만 나이(연 단위) 계산. 승인일이 아직 안 지났으면 한 살 뺀다."""
    years = end.year - start.year
    if (end.month, end.day) < (start.month, start.day):
        years -= 1
    return years


@dataclass
class Candidate:
    row: dict
    score: int = 0
    reasons: list[str] = field(default_factory=list)
    todo: list[str] = field(default_factory=list)

    def add(self, points: int, reason: str) -> None:
        self.score += points
        self.reasons.append(f"{reason}(+{points})")


def is_candidate(row: dict, today: date) -> bool:
    """점검을 챙길 수 있는 대상인지: 승강기 있고, 단독 소유(일반), 꼬마빌딩 규모."""
    if _int(row, "공단_운행중엘리베이터(도로명주소매칭)") < 1:
        return False
    if (row.get("대장구분(일반/집합)") or "").strip() != "일반":
        return False
    if not 4 <= _int(row, "지상층수") <= 7:
        return False
    if not 300 <= _float(row, "연면적(㎡)") <= 3000:
        return False
    return _approved(row) is not None


def score(row: dict, today: date) -> Candidate:
    cand = Candidate(row=row)
    approved = _approved(row)
    assert approved is not None
    age = _months_between(approved, today)

    # 1) 이번 달~석 달 안에 소방 작동점검이 도는 달인가 (사용승인월 기준)
    due_months = {(today.month + i - 1) % 12 + 1 for i in range(3)}
    if approved.month in due_months:
        cand.add(30, f"사용승인 {approved.month}월 → 소방 점검 도래월")
        cand.todo.append(f"소방 점검 도래({approved.month}월)")
    elif approved.month == (today.month + 3 - 1) % 12 + 1:
        cand.add(12, f"사용승인 {approved.month}월 → 다음 달 소방 점검")
        cand.todo.append(f"소방 점검 준비({approved.month}월)")

    # 2) 승강기 정밀안전검사 대상(설치 15년 이상) — 승인일을 설치일의 대리값으로 쓴다.
    if age >= 15:
        cand.add(20, f"준공 {age}년 → 승강기 정밀안전검사 대상")
        cand.todo.append("승강기 검사 유효기간 확인")
    if age >= 25:
        cand.add(5, "준공 25년 이상 노후")

    # 3) 관리 요금이 맞고 한 사람이 하루에 돌 수 있는 규모
    area = _float(row, "연면적(㎡)")
    if 500 <= area <= 1500:
        cand.add(10, f"연면적 {area:.0f}㎡ (종합관리 검토 구간)")

    # 4) 층수가 높을수록 점검 항목과 입회 시간이 많다
    floors = _int(row, "지상층수")
    if floors >= 5:
        cand.add(8, f"지상 {floors}층")
    if floors >= 7:
        cand.add(4, "지상 7층(소방 특정대상 가능성)")

    # 5) 승강기 2대 이상 — 점검·입회 시간이 길어 대행 수요가 크다
    elevators = _int(row, "공단_운행중엘리베이터(도로명주소매칭)")
    if elevators >= 2:
        cand.add(5, f"운행 승강기 {elevators}대")

    # 6) 정화조가 있으면 연 1회 청소 의무가 더 붙는다
    if (row.get("오수정화시설형식(대장)") or "").strip():
        cand.add(5, "오수정화시설 있음(정화조 청소 의무)")

    # 7) 근린생활시설 = 상가 건물주. 이 사업의 핵심 고객
    use = (row.get("대장 주용도") or "").strip()
    if "근린생활" in use:
        cand.add(5, use)
    if (row.get("타깃분류") or "").startswith(("a1", "a2")):
        cand.add(3, "근생 타깃")

    # 8) 홍대권 밀집 — 하루 동선에 여러 곳
    if _dong(row) in HONGDAE_DONGS:
        cand.add(5, "홍대권 밀집 지역")

    # 9) 최근 5년 내 신축은 점검 리스크가 낮다
    if age < 5:
        cand.add(-30, f"준공 {age}년 신축")

    return cand


def pick(candidates: list[Candidate], limit: int, per_dong: int) -> list[Candidate]:
    used: dict[str, int] = {}
    picked: list[Candidate] = []
    for cand in sorted(candidates, key=lambda c: (-c.score, c.row.get("도로명주소(대장 기재)") or "")):
        dong = _dong(cand.row)
        if used.get(dong, 0) >= per_dong:
            continue
        used[dong] = used.get(dong, 0) + 1
        picked.append(cand)
        if len(picked) == limit:
            break
    return picked


def to_row(rank: int, cand: Candidate, today: date) -> list[str]:
    row = cand.row
    approved = _approved(row)
    assert approved is not None
    return [
        str(rank),
        "(명칭 미확인)",  # 건축물대장에는 건물명이 없다. 승강기 원자료의 이름은 사람 이름일 수 있어 쓰지 않는다.
        row.get("도로명주소(대장 기재)", ""),
        row.get("대지위치(지번)", ""),
        _dong(row),
        ADMIN_DONG.get(_dong(row), ""),
        row.get("대장 주용도", ""),
        str(_int(row, "지상층수")),
        f"{_float(row, '연면적(㎡)'):.0f}",
        str(_int(row, "대장_승용+비상용승강기수")),
        str(_int(row, "공단_운행중엘리베이터(도로명주소매칭)")),
        approved.isoformat(),
        str(_months_between(approved, today)),
        " / ".join(dict.fromkeys(cand.todo)) or "점검 일정 확인",
        ", ".join(cand.reasons),
        str(cand.score),
        row.get("건축물대장일련번호", ""),
    ]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=DEFAULT_SOURCE)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--limit", type=int, default=30)
    parser.add_argument("--per-dong", type=int, default=4, help="한 법정동에서 고를 최대 수")
    parser.add_argument("--today", type=date.fromisoformat, default=date(2026, 12, 9))
    args = parser.parse_args()

    with args.source.open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))

    candidates = [score(r, args.today) for r in rows if is_candidate(r, args.today)]
    picked = pick(candidates, args.limit, args.per_dong)

    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(HEADER)
        for rank, cand in enumerate(picked, start=1):
            writer.writerow(to_row(rank, cand, args.today))

    print(f"후보 {len(candidates)}곳 중 {len(picked)}곳을 골랐습니다 → {args.out}")
    for rank, cand in enumerate(picked[:5], start=1):
        row = cand.row
        print(f"  {rank}. {row.get('도로명주소(대장 기재)')} ({_dong(row)}, {cand.score}점)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
