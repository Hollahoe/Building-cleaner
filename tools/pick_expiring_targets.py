"""승강기 검사 유효기간이 곧 끝나는 건물을 공개 자료에서 고릅니다.

자료: 한국승강기안전공단 "승강기 설치 현황"(공공데이터포털 15112638, 이용허락범위 제한 없음).
      https://www.data.go.kr/data/15112638/fileData.do 에서 받은 zip을 그대로 넣습니다.

결과는 승강기 한 대가 한 줄인 CSV이고, `tools/make_diagnosis_sheets.py`의 입력입니다.
건물에 번호를 붙이고, 그 건물에서 운행 중인 승강기를 모두 적습니다(대상 달에 끝나는 것은 Y 표시).

- 자료의 '건물명'은 사람 이름일 수 있어 결과에 넣지 않습니다. 소유자 정보는 원래 없습니다.
- 자료는 1년에 한 번 갱신됩니다. 기준일 뒤에 받은 검사는 반영되지 않으므로 보내기 전에 다시 확인하세요.
- 결과 파일에는 건물 주소가 들어 있습니다. 저장소 밖에 두세요.

사용법:
    python tools/pick_expiring_targets.py --zip 승강기설치현황.zip --gu 서초구 송파구 \
        --months 2027-01 2027-02 --out ../documents/진단서_대상.csv
"""

from __future__ import annotations

import argparse
import csv
import io
import zipfile
from collections import defaultdict
from pathlib import Path

HEADER = [
    "번호", "시군구", "건물주소", "건물용도", "운행지상층수", "호기", "승강기종류",
    "검사유효만료일자", "최초설치일자", "대상월만료", "자료기준일",
]


def read_rows(zip_path: Path, gus: set[str], sido: str):
    """zip 안의 CSV들에서 해당 시군구의 '운행중' 승강기만 읽습니다."""
    with zipfile.ZipFile(zip_path) as z:
        for info in z.infolist():
            if not info.filename.lower().endswith(".csv"):
                continue
            with z.open(info) as f:
                for row in csv.DictReader(io.TextIOWrapper(f, encoding="utf-8-sig", newline="")):
                    if (row.get("시도") or "").startswith(sido) and row.get("시군구") in gus \
                            and row.get("승강기상태") == "운행중":
                        yield row


def pick(rows, months: set[str], use: str, floors: tuple[int, int] | None) -> list[list[dict]]:
    """건물(시군구+주소)로 묶고, 대상 달에 끝나는 승강기가 하나라도 있는 건물만 남깁니다."""
    buildings: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for row in rows:
        address = (row.get("건물주소") or "").strip()
        if address:
            buildings[(row["시군구"], address)].append(row)

    picked = []
    for elevators in buildings.values():
        due = [e for e in elevators if (e.get("검사유효만료일자") or "")[:7] in months]
        if not due:
            continue
        if use and not any(use in (e.get("건물용도(대)") or "") for e in elevators):
            continue
        if floors:
            top = max((_int(e.get("운행지상층수")) for e in elevators), default=0)
            if not floors[0] <= top <= floors[1]:
                continue
        elevators.sort(key=lambda e: (e.get("검사유효만료일자") or "9999", e.get("호기") or ""))
        picked.append(elevators)
    # 같은 구끼리, 빨리 끝나는 건물부터. 우편 묶음과 방문 동선을 맞추기 쉽습니다.
    picked.sort(key=lambda es: (es[0]["시군구"], es[0].get("검사유효만료일자") or "", es[0]["건물주소"]))
    return picked


def _int(value: str | None) -> int:
    try:
        return int(float((value or "").strip()))
    except ValueError:
        return 0


def to_rows(picked: list[list[dict]], months: set[str], batch: str, as_of: str) -> list[list[str]]:
    out = []
    for number, elevators in enumerate(picked, start=1):
        code = f"{batch}-{number:04d}"
        top = max((_int(e.get("운행지상층수")) for e in elevators), default=0)
        for e in elevators:
            out.append([
                code, e["시군구"], e["건물주소"].strip(), (e.get("건물용도(대)") or "").strip(),
                str(top or ""), (e.get("호기") or "").strip(), (e.get("승강기종류") or "").strip(),
                (e.get("검사유효만료일자") or "").strip(), (e.get("최초설치일자") or "").strip(),
                "Y" if (e.get("검사유효만료일자") or "")[:7] in months else "", as_of,
            ])
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--zip", type=Path, required=True, help="공단 '승강기 설치 현황' zip")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--sido", default="서울")
    parser.add_argument("--gu", nargs="+", required=True, help="예: 서초구 송파구")
    parser.add_argument("--months", nargs="+", required=True, help="검사 유효기간이 끝나는 달. 예: 2027-01 2027-02")
    parser.add_argument("--use", default="근린생활시설", help="건물용도에 들어 있어야 하는 말. 빈 값이면 전부")
    parser.add_argument("--floors", default="", help="운행 지상층수 범위. 예: 4-7 (자료에 층수가 빈 건물은 빠집니다)")
    parser.add_argument("--limit", type=int, default=0, help="건물 수 상한. 0이면 전부")
    parser.add_argument("--as-of", default="2026-06-30", help="자료 기준일 (진단서에 그대로 찍힙니다)")
    args = parser.parse_args()

    months = set(args.months)
    floors = tuple(int(x) for x in args.floors.split("-")) if args.floors else None
    picked = pick(read_rows(args.zip, set(args.gu), args.sido), months, args.use, floors)
    if args.limit:
        picked = picked[:args.limit]

    batch = min(months).replace("-", "")[2:]  # 2027-01 → 2701
    rows = to_rows(picked, months, batch, args.as_of)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(HEADER)
        writer.writerows(rows)

    by_gu: dict[str, int] = defaultdict(int)
    for elevators in picked:
        by_gu[elevators[0]["시군구"]] += 1
    summary = ", ".join(f"{gu} {n}곳" for gu, n in sorted(by_gu.items()))
    print(f"건물 {len(picked)}곳({summary}), 승강기 {len(rows)}대 → {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
