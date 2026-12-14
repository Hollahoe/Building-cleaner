"""전문 업종 입점 분석과 임차 이득 계산(/check/tenant). 건물 건강검진(/check)의 2단계.

- 주변 업소 수는 `app/checkdata/`에 가공해 둔 상가(상권)정보에서 읽습니다(DB도 바깥 API도 쓰지 않습니다).
- 개설 조건은 '공개 자료로 확인된 것'과 '현장에서 확인할 것'을 나눠 보여 줍니다.
  입점이 된다/안 된다를 판정하지 않습니다.
- 법령 문장은 2026-12-10에 국가법령정보센터 원문으로 확인한 것만 씁니다.
- 임차 이득 계산은 건물주가 넣은 값으로 하는 단순 계산입니다. 예상 임대료를 지어내지 않습니다.

기준과 한계는 `docs/location-health-spec.md` 2단계에 적혀 있습니다.
"""

from __future__ import annotations

from datetime import date
from typing import Any, Mapping

from . import check

CATEGORIES: dict[str, dict[str, Any]] = {
    "clinic": {"emoji": "🏥", "label": "병·의원/약국", "hint": "의원·치과·한의원·약국",
               "groups": ("clinic", "dental", "oriental", "hospital", "pharmacy")},
    "academy": {"emoji": "🎓", "label": "전문학원/스터디카페", "hint": "입시·외국어·예능 학원, 독서실",
                "groups": ("cram", "language", "arts", "study")},
    "special": {"emoji": "🐾", "label": "특수근생", "hint": "동물병원·필라테스·미용",
                "groups": ("vet", "pilates", "hair", "skin")},
    # 틈새 공실 수익화는 주변 업종을 세지 않습니다(같은 업종 밀도로 보는 업종이 아님).
    # 대신 모델별 세팅 항목과 확인할 것을 보여 주고, 아래 계산기로 수익을 견줍니다.
    "niche": {"emoji": "🧩", "label": "틈새 공실 수익화", "hint": "상층부 쪼개기·지하 무인 인프라",
              "groups": ()},
}

# 틈새 공실 수익화 모델. 금액이나 수익 배수는 보장이 아니라 '이런 구조로 계산해 본다'는 예시입니다.
NICHE_MODELS: list[dict[str, Any]] = [
    {"group": "상층부 공실 쪼개기(3~6층)",
     "models": [
         {"emoji": "🏢", "name": "무인 공유오피스",
          "what": "한 층을 작은 사무실 여러 칸으로 나눠 월 단위로 빌려 주고, 출입·청소·비품은 무인 시스템과 위탁 운영으로 돌립니다.",
          "setup": ["칸별 분전·인터넷 배선", "출입 카드·도어락, CCTV", "공용 회의실·탕비실", "층별 소방 감지기와 피난 안내"],
          "check": ["입점할 층의 건물 용도(건축물대장)", "임대업 등록과 부가세 과세 여부", "무인 운영에 맞는 소방시설"]},
         {"emoji": "💇", "name": "1인 샵인샵(공유미용실·네일)",
          "what": "미용사·네일아티스트가 한 칸씩 들어와 각자 손님을 받는 구조입니다. 샴푸대·배수·전기를 한 번에 공사하고 칸 단위로 임대합니다.",
          "setup": ["칸마다 급수·배수", "온수 용량과 계약전력", "환기·냄새 배출", "칸별 잠금과 공용 대기 공간"],
          "check": ["미용업 신고는 업소마다 필요(공중위생관리법)", "위생교육·시설 기준", "배관 위치와 층 방수"]},
         {"emoji": "🎬", "name": "촬영·크리에이터 스튜디오",
          "what": "배경지·조명·방음 세팅을 갖춰 시간 단위로 빌려 줍니다. 촬영·라이브 방송 수요가 있는 상권에서 층 하나를 통으로 쓰기 좋습니다.",
          "setup": ["방음·흡음 마감", "층고와 조명용 전기 용량", "장비 반입 동선", "주차·하역 공간"],
          "check": ["방음·진동 민원 가능성", "조명·전선에 맞는 소방", "입점할 층의 건물 용도"]},
     ]},
    {"group": "지하·저층 무인 인프라",
     "models": [
         {"emoji": "📦", "name": "도심 셀프스토리지(공유창고)",
          "what": "지하나 1층을 칸막이 창고로 나눠 월 단위로 빌려 주는 무인 운영 모델입니다. 주거 밀집지에서 수요가 있습니다.",
          "setup": ["제습·환기", "출입 통제와 CCTV", "칸막이·방화 구획", "화물 반입 동선"],
          "check": ["창고 용도로 쓸 수 있는지(건축물대장·구청)", "무인 운영에 맞는 소방시설", "침수·배수 위험"]},
         {"emoji": "🖥️", "name": "소형 에지 AI·GPU 서버실",
          "what": "소규모 추론 서버를 두는 임차인에게 전력·냉각·보안·방음까지 갖춰 빌려 주는 모델입니다. 전기 증설이 관건입니다.",
          "setup": ["계약전력 증설(한전)", "항온항습·냉각", "무정전 전원(UPS)", "소음·진동과 출입 보안"],
          "check": ["증설할 수 있는 전기 용량", "서버실에 맞는 소방시설", "바닥 하중과 냉각 배관"]},
     ]},
]

# 어느 모델이든 공통으로 먼저 말하는 것: 우리는 중개하지 않습니다.
NICHE_LINE = ("저희는 임대차 계약을 중개·알선하지 않습니다. 데이터로 입점 타당성과 시설 적합성을 살피고 "
              "운영·관리 세팅을 돕는 컨설팅이며, 실제 임대차 계약은 제휴 공인중개사를 통해 건물주님 명의로 맺습니다.")

# 사람이 타는 승강기 종류에 들어 있는 낱말(승강기 설치 현황의 '승강기종류': 승객용, 장애인용, 소방구조/장애인용,
# 승객화물용, 병원용 …). 에스컬레이터·무빙워크·덤웨이터·휠체어리프트·자동차용·화물용은 여기에 걸리지 않습니다.
_FOR_PEOPLE = ("승객", "장애", "전망", "소방구조", "병원")

USE_LAW = {
    "clinic": "의원·치과의원·한의원과 약국(의약품 소매점, 바닥면적 합계 1천㎡ 미만)은 제1종 근린생활시설이고, "
              "병원은 의료시설입니다(건축법 시행령 별표 1 제3호·제9호).",
    "academy": "학원은 같은 건물의 학원 바닥면적 합계가 500㎡ 미만이면 제2종 근린생활시설, 그 이상이면 교육연구시설입니다. "
               "독서실은 제2종 근린생활시설입니다(건축법 시행령 별표 1 제4호·제10호).",
    "special": "미용원은 제1종 근린생활시설입니다. 동물병원·동물미용실은 바닥면적 합계 300㎡ 미만이면 제1종, 그 이상이면 "
               "제2종 근린생활시설입니다. 체력단련장 같은 체육 시설은 500㎡ 미만이면 제2종 근린생활시설인데, 필라테스·요가는 "
               "별표에 이름이 따로 없어 관할 구청에 확인해야 합니다(건축법 시행령 별표 1 제3호·제4호).",
    "niche": "공유오피스·스튜디오는 업무시설이나 근린생활시설로, 셀프스토리지는 창고시설로 쓰는 경우가 많습니다. "
             "지금 용도와 다른 용도로 쓰려면 건축물대장의 용도와 관할 구청의 용도변경 가능 여부를 먼저 확인해야 합니다.",
}
ACCESS_LAW = {
    "clinic": "의원·치과의원·한의원은 면적과 관계없이, 약국(의약품 소매점)은 바닥면적 50㎡ 이상이면 편의시설 설치 대상시설입니다"
              "(장애인등편의법 시행령 별표 1).",
    "academy": "학원과 독서실은 편의시설 설치 대상시설입니다(장애인등편의법 시행령 별표 1).",
    "special": "미용원은 바닥면적 50㎡ 이상이면, 동물병원은 제2종 근린생활시설에 해당하면 편의시설 설치 대상시설입니다"
               "(장애인등편의법 시행령 별표 1).",
    "niche": "공유오피스처럼 여러 사람이 드나드는 업무시설은 편의시설 설치 대상이 될 수 있습니다"
             "(장애인등편의법 시행령 별표 1). 대상 여부는 관할 구청에서 확인해야 합니다.",
}
ACCESS_TAIL = " 갖춰야 할 시설의 종류와 적용 여부는 관할 구청에서 확인해야 합니다."
HARM_LAW = ("학교교과교습학원은 유해업소와 같은 건물에 둘 수 없습니다. 연면적 1,650㎡ 이상인 건물은 같은 층 수평 20m 이내이거나 "
            "바로 위·아래층 수평 6m 이내일 때만 해당합니다(학원법 제5조제2항·제5항, 유해업소의 범위는 교육환경법 제9조). "
            "상가 자료의 업종 이름은 영업 허가 종류와 다를 수 있으니 교육지원청에 확인하세요.")
MULTI_LAW = ("학원은 수용인원이 300명 이상이면 다중이용업입니다. 100명 이상 300명 미만이라도 같은 건물에 기숙사가 있거나, "
             "학원이 둘 이상이면서 학원 수용인원이 300명 이상이거나, 음식점·노래연습장 같은 다른 다중이용업과 함께 있으면 "
             "해당합니다(방화구획으로 나뉘면 제외). 해당하면 안전시설등을 설치하고 소방서에서 완비증명서를 받아야 합니다"
             "(다중이용업소법 시행령 제2조제3호, 법 제9조). 독서실·스터디카페는 이 시행령과 시행규칙의 업종 목록에 없습니다.")
TOILET_LAW = ("근린생활시설·업무시설로 쓰는 바닥면적 합계가 2천㎡ 이상인 건물의 화장실은 남녀를 구분해야 합니다"
              "(공중화장실법 제7조제1항, 시행령 제3조제2항). 예외가 있어 관할 구청 확인이 필요합니다.")
ON_SITE = " 공개 자료에 없어 현장 진단에서 확인합니다."


def _item(state: str, title: str, text: str, law: str = "") -> dict[str, str]:
    """state: ok 확인됨 / warn 걸리는 항목 / check 현장·기관 확인 / info 참고."""
    return {"state": state, "title": title, "text": text, "law": law}


def _named(names: list[str], counts: list[int]) -> str:
    return ", ".join(f"{n} {c}곳" for n, c in zip(names, counts) if c)


# ---------------------------------------------------------------- 주변 분포
def market_view(data: check.CheckData, b: check.Building | None, gu: str, dong: str, cat: str) -> dict[str, Any]:
    """반경 300m·500m 안 같은 업종 수. 건물 좌표가 없으면 동(없으면 구) 통계로 대신합니다."""
    groups = data.meta.get("tenant_groups", [])
    keys = [k for k, _ in groups]
    names = dict(groups)
    quart = data.meta.get("tenant_quartiles", {}).get(gu, [])
    t300, t500 = (check._ints(b.raw_t300), check._ints(b.raw_t500)) if b else ([], [])
    inside = check._ints(b.raw_tin) if b and b.raw_tin else []
    view: dict[str, Any] = {"radius": bool(t500), "rows": [], "label": "", "level": "",
                            "inside_known": bool(inside), "inside": "", "asof": data.meta.get("asof", {}).get("stores", ""),
                            "models": []}
    if not CATEGORIES[cat]["groups"]:
        # 틈새 공실 수익화: 업종 밀도 대신 모델별 세팅·확인 항목을 보여 줍니다.
        view["models"] = NICHE_MODELS
        view["inside_known"] = False
        return view
    area: list[int] = []
    if not t500:
        level = (gu, dong) if dong and (gu, dong) in data.areas else (gu, "")
        area = data.areas.get(level, {}).get("tenants", [])
        view.update(label=f"{gu} {level[1]}".strip(), level="동" if level[1] else "구")
    in_names, in_counts = [], []
    for key in CATEGORIES[cat]["groups"]:
        if key not in keys:
            continue
        i = keys.index(key)
        row: dict[str, Any] = {"key": key, "name": names[key]}
        if t500:
            n = t500[i]
            q = quart[i] if i < len(quart) else None
            row.update(n300=t300[i], n500=n, median=q[1] if q else None,
                       compare="" if not q else "많은 편" if n > q[2] else "적은 편" if n < q[0] else "중간")
        elif area:
            row["total"] = area[i]
        if inside:
            in_names.append(names[key])
            in_counts.append(inside[i])
        view["rows"].append(row)
    view["inside"] = _named(in_names, in_counts)
    return view


# ---------------------------------------------------------------- 개설 조건
def _lift_items(b: check.Building | None, health: dict[str, Any], cat: str) -> list[dict[str, str]]:
    items = []
    running = [e for e in (b.elevators if b else []) if e.running]
    people = [e for e in running if any(w in e.kind for w in _FOR_PEOPLE)]
    accessible = [e for e in people if "장애" in e.kind]
    if people:
        floors = f", 지상 {b.floors}층까지" if b and b.floors else ""
        items.append(_item("ok", "승강기", f"사람이 타는 승강기가 {len(people)}대 운행 중입니다(공개 자료 기준{floors})."))
        if accessible:
            items.append(_item("ok", "장애인용 승강기", f"'장애인용'으로 등록된 승강기가 {len(accessible)}대 있습니다.",
                               ACCESS_LAW[cat] + ACCESS_TAIL))
        else:
            items.append(_item("check", "장애인용 승강기", "'장애인용'으로 등록된 승강기는 공개 자료에 없습니다.",
                               ACCESS_LAW[cat] + ACCESS_TAIL))
    elif running:
        items.append(_item("warn", "승강기", "공개 자료에 사람이 타는 승강기가 없습니다(화물용·자동차용 등만 있습니다).",
                           ACCESS_LAW[cat] + ACCESS_TAIL))
    else:
        items.append(_item("warn", "승강기", "공개 자료에 이 주소의 승강기가 없습니다. 승강기가 없는 건물이거나, "
                           "주소 표기가 달라 찾지 못했을 수 있습니다.", ACCESS_LAW[cat] + ACCESS_TAIL))
    facts = health["facts"]
    if running and facts.get("expiry"):
        expiry, days = facts["expiry"], facts["days_left"]
        age = facts.get("elevator_age")
        tail = f" 가장 오래된 승강기는 설치 {age}년째입니다." if age is not None and age >= 15 else ""
        if days < 0 and health["answers"]["lift"] == "y":
            items.append(_item("ok", "승강기 검사", "자료에 적힌 만료일 뒤에 검사를 받으셨다고 답하셨습니다." + tail))
        elif days < 0:
            items.append(_item("warn", "승강기 검사", f"공개 자료에 적힌 검사 만료일({expiry:%Y-%m-%d})이 지났습니다. "
                               "입점 협의 전에 검사를 받았는지 확인하세요." + tail))
        elif days <= 90:
            items.append(_item("warn", "승강기 검사", f"검사 유효기간이 {days}일 남았습니다({expiry:%Y-%m-%d}). "
                               "입점 협의 전에 검사 일정을 잡으세요." + tail))
        else:
            items.append(_item("ok", "승강기 검사", f"검사 유효기간은 {expiry:%Y-%m-%d}까지입니다." + tail))
    return items


def _use_item(b: check.Building | None, cat: str) -> dict[str, str]:
    known = f"승강기 자료에 적힌 건물 용도는 '{b.use}'입니다." if b and b.use else "공개 자료에 건물 용도가 없습니다."
    return _item("check", "건물 용도", known + " 입점할 층의 용도는 건축물대장으로 확인해야 합니다.", USE_LAW[cat])


def _niche_items(b: check.Building | None, health: dict[str, Any]) -> list[dict[str, str]]:
    """틈새 공실 수익화 모델에 공통으로 걸리는 시설 항목. 공개 자료로 아는 것만 확인됨으로 적습니다."""
    items = _lift_items(b, health, "niche")
    items.append(_use_item(b, "niche"))
    items.append(_item("check", "계약전력·분전반", "층마다 쓰는 전기를 합쳐 계약전력에 여유가 있는지 봅니다. "
                       "오피스 냉난방, 미용 온수·드라이어, 촬영 조명, 서버는 전기를 많이 씁니다. 증설은 한전 신청과 "
                       "건물 수전 용량에 달려 있습니다." + ON_SITE))
    items.append(_item("check", "급수·배수·방수", "샴푸대·세척·제습기 물이 어디로 빠지는지, 지하라면 침수 위험과 "
                       "집수정이 있는지." + ON_SITE))
    items.append(_item("check", "방음·진동", "촬영 음악, 미용기기, 서버 팬 소리가 위아래층에 닿는지." + ON_SITE))
    items.append(_item("check", "무인 운영 소방", "사람이 상주하지 않는 운영이면 감지·경보·출입 통제를 어떻게 묶을지 "
                       "소방서에 확인해야 합니다."))
    items.append(_item("check", "주차·하역", "칸 단위 임대로 세입자 차량과 화물 반입이 늘어납니다. 주차 대수와 "
                       "반입 시간을 미리 정해 두세요." + ON_SITE))
    items.append(_item("check", "출입·보안", "무인 출입 기록, CCTV 보관 기간, 칸별 잠금 방식." + ON_SITE))
    return items


def spec_checks(data: check.CheckData, b: check.Building | None, cat: str, health: dict[str, Any],
                fire: str, market: dict[str, Any]) -> list[dict[str, str]]:
    """개설 조건 점검표. 공개 자료로 아는 것은 ok/warn, 모르는 것은 check로 둡니다."""
    if cat == "niche":
        return _niche_items(b, health)
    items = _lift_items(b, health, cat)
    items.append(_use_item(b, cat))
    inside = market["inside"]
    if cat == "clinic":
        if market["inside_known"]:
            items.append(_item("info", "이 건물 안 의원·약국", f"상가 자료에 이 건물 주소로 {inside}이 있습니다." if inside
                               else "상가 자료에는 이 건물 주소에 의원·약국이 없습니다."))
        items.append(_item("check", "전기·급배수·주차", "진료 장비에 필요한 전기 용량, 급수·배수 배관 위치, 주차 대수." + ON_SITE))
    elif cat == "academy":
        harm_names = [name for _key, name in data.meta.get("harm_groups", [])]
        harm = check._ints(b.raw_harm) if b and b.raw_harm else []
        found = _named(harm_names, harm)
        if not harm:
            items.append(_item("check", "같은 건물의 유해업소", "상가 자료에 이 건물 주소의 업소가 없어 확인하지 못했습니다.", HARM_LAW))
        elif found:
            items.append(_item("warn", "같은 건물의 유해업소", f"상가 자료에 이 건물 주소로 {found}이 있습니다.", HARM_LAW))
        else:
            items.append(_item("ok", "같은 건물의 유해업소", f"상가 자료에는 이 건물 주소에 {'·'.join(harm_names)}이 없습니다.", HARM_LAW))
        together = ", ".join(filter(None, (inside, found)))
        items.append(_item("check", "다중이용업소 해당 여부",
                           (f"상가 자료에는 이 건물 주소에 {together}이 있습니다. " if together else "")
                           + "새 학원의 수용인원과 함께 따져 봐야 합니다.", MULTI_LAW))
        if fire == "y":
            items.append(_item("ok", "소방 자체점검 보고", "최근 1년 안에 하셨다고 답하셨습니다."))
        elif fire == "n":
            items.append(_item("warn", "소방 자체점검 보고", "최근 1년 안에 하지 않으셨다고 답하셨습니다. 학원 입점 협의 전에 정리가 필요합니다."))
        else:
            items.append(_item("check", "소방 자체점검 보고", "건물 건강검진에서 아직 답하지 않으셨습니다."))
        items.append(_item("check", "남녀 화장실 분리", "남녀 화장실이 나뉘어 있는지." + ON_SITE, TOILET_LAW))
    else:
        if market["inside_known"]:
            items.append(_item("info", "이 건물 안 같은 업종", f"상가 자료에 이 건물 주소로 {inside}이 있습니다." if inside
                               else "상가 자료에는 이 건물 주소에 동물병원·필라테스·미용 업소가 없습니다."))
        items.append(_item("check", "급수·배수", "미용실 샴푸대, 동물병원 처치·세척 설비 자리까지 배관이 닿는지." + ON_SITE))
        items.append(_item("check", "전기 용량", "온수기·건조기·진료 장비를 쓸 만큼 계약 전력과 분전반에 여유가 있는지." + ON_SITE))
        items.append(_item("check", "층고와 바닥", "필라테스 기구와 천장 설비를 놓을 층고, 바닥이 견디는 무게." + ON_SITE))
        items.append(_item("check", "소음·냄새 민원", "동물병원의 소리·냄새, 필라테스의 아래층 소음은 다른 임차인과 미리 이야기할 부분입니다."))
    return items


# ---------------------------------------------------------------- 임차 이득 계산
def won(value: float) -> str:
    """만 원 단위 숫자 → '2억 1,000만 원'. 음수는 앞에 -를 붙입니다."""
    n = round(value)
    sign, n = ("-" if n < 0 else ""), abs(n)
    eok, man = divmod(n, 10_000)
    if not n:
        return "0원"
    parts = ([f"{eok:,}억"] if eok else []) + ([f"{man:,}만"] if man else [])
    return sign + " ".join(parts) + " 원"


def _num(raw: Any, low: float, high: float) -> float | None:
    text = str(raw or "").replace(",", "").replace("만원", "").replace("만", "").replace("%", "").strip()
    try:
        value = float(text)
    except ValueError:
        return None
    return value if low <= value <= high else None


SIM_FIELDS = ("cur", "new", "free", "cost", "mg", "years", "cap")


def default_cap(data: check.CheckData) -> tuple[float | None, str]:
    """기본 환원율: 한국부동산원 서울 중대형 상가 소득수익률(분기) × 4. 자료가 없으면 None."""
    seoul = next(iter(data.rents.get("서울", [])), None)
    quarterly = _num((seoul or {}).get("income_return"), 0.01, 10)
    return (round(quarterly * 4, 1), f"{quarterly:.2f}") if quarterly else (None, "")


def simulate(raw: Mapping[str, Any], cap_default: float | None) -> dict[str, Any]:
    """지금 그대로 둘 때와 전문 업종을 들일 때를 견줍니다. 금액은 모두 만 원, 건물주가 넣은 값만 씁니다.

    그대로 둘 때: 매달 (현재 임대료 - 공실 동안 건물주가 내는 관리비)
    들일 때:      처음 `free`개월은 임대료 0, 그 뒤 매달 예상 임대료, 준비 비용은 처음에 한 번
    """
    values = {k: str(raw.get(k) or "").strip()[:12] for k in SIM_FIELDS}
    new = _num(values["new"], 1, 1_000_000)
    cap = _num(values["cap"], 0.5, 20) or cap_default
    out: dict[str, Any] = {"values": values, "done": False, "error": "", "cap": cap, "cap_default": cap_default}
    if not values["new"]:
        return out
    if new is None:
        out["error"] = "유치 후 예상 월 임대료를 숫자로 적어 주세요(만 원 단위, 예: 450)."
        return out
    cur = _num(values["cur"], 0, 1_000_000) or 0
    free = int(_num(values["free"], 0, 36) or 0)
    cost = _num(values["cost"], 0, 10_000_000) or 0
    mg = _num(values["mg"], 0, 100_000) or 0
    years = int(_num(values["years"], 3, 5) or 5)
    keep = cur - mg  # 그대로 둘 때 매달 손에 남는 돈

    def gap(month: int) -> float:
        return new * max(month - free, 0) - cost - keep * month

    months = years * 12
    yearly = [{"year": y, "keep": keep * 12 * y, "bring": new * max(12 * y - free, 0) - cost, "diff": gap(12 * y)}
              for y in range(1, years + 1)]
    gain_year = (new - keep) * 12
    out.update(done=True, cur=cur, new=new, free=free, cost=cost, mg=mg, years=years, keep=keep, vacant=cur == 0,
               yearly=yearly, diff=gap(months), payback=next((m for m in range(1, months + 1) if gap(m) >= 0), None),
               gain_month=new - keep, gain_year=gain_year,
               value_rows=[{"cap": c, "value": gain_year / (c / 100)} for c in (cap, cap + 1, cap + 2)] if cap else [])
    return out


# ---------------------------------------------------------------- 요약과 한 벌
def summary_lines(result: dict[str, Any]) -> list[str]:
    """신청서에 함께 넘기는 요약(입점 분석 한 줄, 임차 이득 한 줄)."""
    t = result.get("tenant")
    if not t:
        return []
    market = t["market"]
    if market.get("models"):
        counts = "모델 5종(공유오피스·샵인샵·스튜디오·셀프스토리지·에지 서버실) 검토"
    elif market["radius"]:
        counts = "반경 500m " + ", ".join(f"{r['name']} {r['n500']}곳" for r in market["rows"])
    else:
        counts = f"{market['label']} " + ", ".join(f"{r['name']} {r.get('total', 0)}곳" for r in market["rows"])
    checked = (f"자료로 확인된 조건: 양호 {t['ok']}개, 걸리는 항목 {t['warn']}개 · 현장 확인 {t['check']}개" if t["checks"]
               else "건물을 찾지 못해 입점 조건은 확인하지 못함")
    lines = [f"[입점 분석] {t['label']} · {counts} · {checked}"]
    sim = t["sim"]
    if sim["done"]:
        now = "공실" if sim["vacant"] else f"월 {won(sim['cur'])}"
        line = (f"[임차 이득 계산] 지금 {now} → 유치 후 월 {won(sim['new'])} · 임대료 없는 기간 {sim['free']}개월 · "
                f"준비 비용 {won(sim['cost'])} · {sim['years']}년 누적 차이 {won(sim['diff'])}")
        if sim["value_rows"]:
            line += f" · 환원율 {sim['cap']:g}% 가정 가치 차이 {won(sim['value_rows'][0]['value'])}"
        lines.append(line + " (건물주 입력값으로 한 단순 계산)")
    return lines


def analyze(data: check.CheckData, query: str, cat: str, raw_sim: Mapping[str, Any], *, today: date | None = None,
            fire: str = "", electric: str = "", lift: str = "") -> dict[str, Any]:
    """화면에 그릴 결과 한 벌: 건강검진 결과에 `tenant`를 얹습니다. 업종을 아직 안 골랐으면 `tenant`는 없습니다."""
    result = check.diagnose(data, query, today=today, fire=fire, electric=electric, lift=lift)
    result["cat"] = cat if cat in CATEGORIES else ""
    if result["kind"] not in ("building", "area") or not result["cat"]:
        return result
    found = check.find(data, query)
    b = found.building
    gu, dong = (b.gu, b.dong) if b else (found.gu, found.dong)
    market = market_view(data, b, gu, dong, cat)
    checks = spec_checks(data, b, cat, result["health"], result["fire"], market) if b else []
    cap, quarterly = default_cap(data)
    result["tenant"] = {
        **{k: CATEGORIES[cat][k] for k in ("emoji", "label", "hint")},
        "market": market, "checks": checks, "niche_line": NICHE_LINE,
        "ok": sum(1 for c in checks if c["state"] == "ok"), "warn": sum(1 for c in checks if c["state"] == "warn"),
        "check": sum(1 for c in checks if c["state"] == "check"),
        "sim": simulate(raw_sim, cap), "cap_quarterly": quarterly, "rent_period": data.meta.get("rent_period", ""),
    }
    return result
