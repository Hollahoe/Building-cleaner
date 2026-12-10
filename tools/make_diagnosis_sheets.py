"""대상 CSV로 A4 1장 '법정점검 무료 진단서'와 답장 문구를 만듭니다.

입력은 `tools/pick_expiring_targets.py`가 만든 CSV(승강기 한 대가 한 줄)입니다.
건물마다 한 장씩, 승강기 검사 유효기간과 기한을 넘겼을 때의 법령상 불이익을 적습니다.

만드는 것 (--out 폴더):
    진단서_전체.html / .pdf   우편 인쇄용. 건물 한 곳이 한 쪽입니다.
    낱장/번호.html            한 곳만 다시 뽑거나 카톡으로 보낼 때 (--pdf-each를 주면 .pdf도)
    문구.csv                  먼저 연락 주신 분께 보낼 건물별 카톡 답장
    문구_공통.txt             봉투 겉면, 전화 첫마디

- 날짜는 공개 자료 기준입니다. 기준일 뒤의 검사는 반영되지 않으므로 진단서에도 그렇게 적습니다.
- 법령 문장은 tools/diagnosis_sheet.html에 있습니다. 2026-12-10에 국가법령정보센터 원문으로 확인했고,
  법이 바뀌면 그 파일과 아래 LAW_CHECKED를 함께 고칩니다.
- 카톡·문자는 먼저 연락을 주셨거나 수신에 동의하신 분께만 보냅니다. 모르는 번호로 보내지 않습니다.
- PDF는 이 컴퓨터의 Edge나 Chrome으로 만듭니다. 없으면 HTML을 브라우저에서 열어 인쇄하면 됩니다.

사용법:
    python tools/make_diagnosis_sheets.py --targets ../documents/진단서_대상.csv \
        --out ../documents/진단서_2701 --phone 02-000-0000 --sender "사업자등록번호 ..."
"""

from __future__ import annotations

import argparse
import csv
import shutil
import subprocess
from datetime import date
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

TOOLS = Path(__file__).resolve().parent
LAW_CHECKED = "2026년 12월 10일"
MAX_ROWS = 6  # 한 장에 들어가는 승강기 줄 수. 넘으면 '이 밖에 N대'로 적습니다.

BROWSERS = (
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "msedge", "google-chrome", "chromium", "chrome",
)

COMMON_COPY = """[봉투 겉면]
{brand} · 이 건물 승강기 검사 유효기간 안내 (무료 진단서 동봉)

[전화를 받았을 때 첫마디]
네, {brand}입니다. 진단서 받고 전화 주셨지요? 오른쪽 위 진단서 번호나 건물 주소를 알려 주시면
지금 검사 상태부터 다시 확인해 드리겠습니다. 비용은 없습니다.

[카톡 채널로 먼저 문의가 왔을 때]
안녕하세요, {brand}입니다. 진단서 번호나 건물 주소를 알려 주시면 지금 상태를 확인해서 답드리겠습니다.
확인은 무료이고, 문의만으로 계약되지 않습니다.

※ 카톡·문자는 먼저 연락을 주셨거나 수신에 동의하신 분께만 보냅니다.
"""


def parse_date(text: str) -> date | None:
    try:
        return date.fromisoformat(text.strip()[:10])
    except ValueError:
        return None


def korean_date(day: date) -> str:
    return f"{day.year}년 {day.month}월 {day.day}일"


def load_buildings(path: Path) -> list[list[dict]]:
    """번호가 같은 줄끼리 묶습니다. 파일에 적힌 순서를 지킵니다."""
    groups: dict[str, list[dict]] = {}
    with path.open(encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            groups.setdefault(row["번호"], []).append(row)
    return list(groups.values())


def elevator_view(row: dict, today: date) -> dict:
    expiry = parse_date(row.get("검사유효만료일자", ""))
    installed = parse_date(row.get("최초설치일자", ""))
    age = today.year - installed.year - ((today.month, today.day) < (installed.month, installed.day)) if installed else None
    if age is not None and age >= 25:
        note = "25년 지남: 6개월마다 정기검사"
    elif age is not None and age >= 15:
        note = "15년 지남: 정밀안전검사 대상"
    else:
        note = ""
    return {
        "unit": row.get("호기", ""),
        "kind": row.get("승강기종류", ""),
        "expiry": expiry,
        "expiry_text": korean_date(expiry) if expiry else "자료 없음",
        "installed_text": f"{installed.year}년 ({age}년)" if installed else "자료 없음",
        "note": note,
        "due": row.get("대상월만료", "") == "Y",
    }


def building_view(rows: list[dict], today: date, site_url: str) -> dict | None:
    """진단서 한 장에 들어갈 값. 대상 달에 끝나는 승강기가 없으면 만들지 않습니다."""
    elevators = [elevator_view(r, today) for r in rows]
    due = sorted(e["expiry"] for e in elevators if e["due"] and e["expiry"])
    if not due:
        return None
    first = rows[0]
    code = first["번호"]
    elevators.sort(key=lambda e: (not e["due"], e["expiry"] or date.max))
    url = f"{site_url.rstrip('/')}/letter?ref={code}"
    return {
        "code": code,
        "address": first["건물주소"],
        "as_of": first.get("자료기준일", ""),
        "due_date": due[0],
        "due_text": korean_date(due[0]),
        "due_count": len(due),
        "days_left": (due[0] - today).days,
        "count": len(elevators),
        "shown": elevators[:MAX_ROWS],
        "more": max(0, len(elevators) - MAX_ROWS),
        "url": url,
        "short_url": url.split("://", 1)[-1],
        "qr": qr_data_uri(url),
    }


def qr_data_uri(url: str) -> str:
    """QR 그림. segno가 없으면 빈 값을 돌려주고 진단서에는 주소 글자만 남습니다."""
    try:
        import segno
    except ImportError:
        return ""
    return segno.make(url, error="m").svg_data_uri(scale=4, border=1)


def kakao_reply(b: dict, brand: str, phone: str) -> str:
    contact = f"이 채팅이나 {phone}" if phone else "이 채팅"
    return (
        f"[{brand}] {b['address']} 진단서 보내 드립니다. 공개 자료({b['as_of']}) 기준으로 "
        f"승강기 {b['count']}대 중 {b['due_count']}대의 검사 유효기간이 {b['due_text']}에 끝납니다. "
        f"이미 검사를 받으셨다면 해결된 항목입니다. 궁금하신 점은 {contact}으로 편하게 물어봐 주세요. 비용은 없습니다."
    )


def find_browser() -> str | None:
    for candidate in BROWSERS:
        if Path(candidate).is_file():
            return candidate
        found = shutil.which(candidate)
        if found:
            return found
    return None


def to_pdf(browser: str, html: Path) -> Path:
    pdf = html.with_suffix(".pdf")
    subprocess.run(
        [browser, "--headless=new", "--disable-gpu", "--no-pdf-header-footer",
         f"--print-to-pdf={pdf}", html.resolve().as_uri()],
        check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=300,
    )
    return pdf


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--targets", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--brand", default="빌딩모아관리")
    parser.add_argument("--phone", default="", help="진단서에 크게 찍을 전화번호")
    parser.add_argument("--sender", default="", help="발신인 표시(사업자 정보, 주소 등)")
    parser.add_argument("--site-url", default="https://buildingmoa.vercel.app")
    parser.add_argument("--today", type=date.fromisoformat, default=date.today())
    parser.add_argument("--pdf-each", action="store_true", help="낱장도 PDF로 만듭니다")
    parser.add_argument("--no-pdf", action="store_true")
    args = parser.parse_args()

    buildings = [b for rows in load_buildings(args.targets) if (b := building_view(rows, args.today, args.site_url))]
    if not buildings:
        print("진단서를 만들 건물이 없습니다. 대상 CSV의 '대상월만료' 열을 확인하세요.")
        return 1

    env = Environment(loader=FileSystemLoader(TOOLS), autoescape=select_autoescape(["html"]))
    template = env.get_template("diagnosis_sheet.html")
    common = {"brand": args.brand, "phone": args.phone, "sender": args.sender,
              "today_text": korean_date(args.today), "law_checked": LAW_CHECKED}

    each_dir = args.out / "낱장"
    each_dir.mkdir(parents=True, exist_ok=True)
    whole = args.out / "진단서_전체.html"
    whole.write_text(template.render(buildings=buildings, **common), encoding="utf-8")
    singles = []
    for b in buildings:
        single = each_dir / f"{b['code']}.html"
        single.write_text(template.render(buildings=[b], **common), encoding="utf-8")
        singles.append(single)

    with (args.out / "문구.csv").open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["번호", "건물주소", "검사 유효기간 만료일", "카톡 답장 문구"])
        for b in buildings:
            writer.writerow([b["code"], b["address"], b["due_date"].isoformat(), kakao_reply(b, args.brand, args.phone)])
    (args.out / "문구_공통.txt").write_text(COMMON_COPY.format(brand=args.brand), encoding="utf-8")

    print(f"진단서 {len(buildings)}장 → {whole}")
    if not args.phone:
        print("전화번호(--phone) 없이 만들었습니다. 진단서에는 웹 주소와 QR만 찍힙니다.")
    if not buildings[0]["qr"]:
        print("segno가 없어 QR 없이 만들었습니다. (pip install -r requirements-dev.txt)")

    browser = None if args.no_pdf else find_browser()
    if browser:
        print(f"PDF → {to_pdf(browser, whole)}")
        if args.pdf_each:
            for single in singles:
                to_pdf(browser, single)
            print(f"낱장 PDF {len(singles)}개 → {each_dir}")
    elif not args.no_pdf:
        print("Edge나 Chrome을 찾지 못했습니다. 진단서_전체.html을 브라우저에서 열어 PDF로 인쇄하세요.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
