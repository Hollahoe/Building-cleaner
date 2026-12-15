# 빌딩매치 BuildingMatch (저장소: Building-cleaner)

**서울 25개 구 3~7층 꼬마빌딩 건물주 편에서, 건물 스펙으로 병원·학원·틈새 임차인을 역으로 매칭해 주는 플랫폼.**

> 2026-12-15 '빌딩모아관리'에서 **빌딩매치(BuildingMatch)**로 이름을 바꿨습니다. 화면에 보이는 이름은 `BRAND_NAME` 환경 변수로 바꾸고, 저장소 이름(`Building-cleaner`)과 배포 주소는 그대로 둡니다.
> 아래 1~11번 문서는 이름을 바꾸기 전에 쓴 전략·운영 자료라 옛 이름이 남아 있습니다.

건물 주소와 스펙을 넣으면 주변 상권·경쟁 밀도·승강기·전기 같은 공개 자료로 병·의원·전문학원·틈새 업종 가운데
맞는 임차인 후보와 입점 조건을 보여 주고, 들어왔을 때 월세·건물값이 얼마나 달라지는지 계산합니다.
2026-12-15 정면 피벗으로 첫 화면은 **'병원·임차인 역매칭 분석'(`/check/tenant`)**이고,
법정점검 확인(`/check`)은 개원 전 시설 점검용 보조 화면으로 내려갔습니다.

> 이 레포에는 두 가지가 들어 있습니다.
> 1. **웹 창구(`app/`)**: 건물주가 상담을 신청하고, 업체가 협력 업체로 등록하는 사이트. 운영자용 관리자 화면 포함. 결제는 아직 없습니다. 공동구매 화면과 기능은 2026-11-22에 제거했습니다.
> 2. **운영 키트**: 카톡·엑셀·노션으로 건물을 직접 관리할 때 쓰는 문서, 템플릿, 계산기.
>
> 직접 뛰면서 같은 일이 반복되는 게 확인되면, 그 업무만 다음 단계에서 자동화합니다.

---

## 바로 시작하기

1. [`docs/30-day-plan.md`](docs/30-day-plan.md): 오늘부터 할 일 체크리스트. 항목마다 쓸 템플릿이 연결돼 있습니다.
2. [`ops/kakao-templates.md`](ops/kakao-templates.md): 멘토님께 보낼 메시지와 인터뷰 섭외 문구.
3. [`interview/guide.md`](interview/guide.md): 건물주 인터뷰 질문 5개와 진행 방법.
4. [`docs/legal-checklist.md`](docs/legal-checklist.md): **돈 받기 전에 꼭 읽기.** 보험·세무·법률 알선 수수료는 법적으로 막혀 있을 수 있습니다.
5. [`docs/strategy.md`](docs/strategy.md)와 [`docs/investment.md`](docs/investment.md): 포지셔닝, 쐐기, 밀도 전략, 중단 기준, 그리고 VC 투자를 받을 수 있는지에 대한 판단.
6. [`docs/platform.md`](docs/platform.md): 웹 창구를 어디까지 만들었고 언제 무엇을 더 만들지, 출시 체크리스트.
7. [`docs/deploy-guide.md`](docs/deploy-guide.md): **도메인 · GitHub · Supabase · Vercel로 사이트를 공개하는 방법**(단계별).
8. [`docs/빌딩모아관리_전략보고서_2026-11-10.docx`](docs/빌딩모아관리_전략보고서_2026-11-10.docx): **한 권으로 읽는 워드 보고서(21쪽)**. 시장, 고객, 경쟁, 규제, 경제성, 사업구조, 기업가치, 돌파 전략, 브랜딩, 로드맵을 한 파일에 담았습니다. 먼저 이것부터 보세요.
   [`docs/strategy-report.md`](docs/strategy-report.md): **전략 보고서 요약 v4**(보강한 근거, 사업구조, 기업가치, 경쟁 지도, 90일 검증). 재무 모델 [`tools/financial-model-60m-v4.xlsx`](tools/financial-model-60m-v4.xlsx), 원자료 [`research/`](research/README.md).
9. [`docs/brand-strategy.md`](docs/brand-strategy.md): **브랜딩 전략 요약**(약속 문장, 이름 후보와 상표 확인 절차, 메시지, 접점 다섯 개, 90일 실행).
10. [`docs/execution-plan.md`](docs/execution-plan.md): **36개월 실행계획 요약**(조사로 바뀐 결론, 재무 모델 결과, 게이트). 재무 모델은 [`tools/financial-model-36m.xlsx`](tools/financial-model-36m.xlsx).
11. [`docs/benchmark.md`](docs/benchmark.md): **경쟁사 17곳 벤치마킹, 차별화, 단계별 로드맵, 300억까지의 숫자**. 액션 아이템 200개는 [`ops/action-items.csv`](ops/action-items.csv).

## 웹 창구 실행하기

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
ADMIN_PASSWORD=원하는비밀번호 uvicorn app.asgi:app --reload --port 8000
```

- 브라우저에서 `http://localhost:8000` (건물주 화면), `http://localhost:8000/admin` (관리자, 아이디 `admin`)
- **Visual Studio · VS Code에서 열기:** [`docs/visual-studio-guide.md`](docs/visual-studio-guide.md). Windows에서는 `python run_web.py`로 실행합니다(같은 폴더의 `.env`를 읽습니다). VS Code 실행 구성은 `.vscode/`에 있습니다.
- 테스트: `python -m pytest` (Postgres로도 돌리려면 `TEST_DATABASE_URL=postgresql://… python -m pytest`)
- 설정(브랜드 이름, 지역, 연락처, 카톡 링크, 비밀번호 등)은 환경 변수로 바꿉니다. 목록과 설명은 [`.env.example`](.env.example)에 있습니다.
- 저장소: `DATABASE_URL`(Supabase Postgres)이 있으면 Postgres, 없으면 SQLite 파일(`DATABASE_PATH`)을 씁니다. 표는 처음 켜질 때 자동으로 만들어집니다.
- 배포: [배포 가이드](docs/deploy-guide.md) (Vercel + Supabase). Docker + 디스크로도 올릴 수 있습니다(`Dockerfile`).

| 경로 | 화면 |
|---|---|
| `/` | 첫 화면: 소개, 맡기실 수 있는 일(관리·수익 진단·공간 기획), 진행 방식, 비용, 하지 않는 일, 협력 업체 안내, 자주 묻는 질문 |
| `/check` | 건물 건강검진. 주소(또는 건물 이름)를 넣으면 입지·상권, 건강검진 점수, 법정점검 위험을 바로 보여 줍니다. DB 없이 동작하고, 자료는 `tools/build_check_data.py`로 만듭니다([기획 스펙](docs/location-health-spec.md)) |
| `/check/tenant` | 전문 업종 입점 분석(2단계). 병·의원/약국, 전문학원/스터디카페, 특수근생(동물병원·필라테스·미용) 가운데 고르면 주변 같은 업종 수와 입점 조건 점검표를 보여 주고, 건물주가 넣은 숫자로 임차 이득과 건물 가치 차이를 계산합니다. DB 없이 동작합니다 |
| `/diagnosis` | 무료 1장 진단 신청. `/diagnosis?src=kakao`처럼 열면 유입 경로가 함께 저장됩니다 |
| `/letter` | 우편 진단서를 받은 분이 들어오는 짧은 신청(건물 주소·성함·전화번호). 진단서의 QR이 `/letter?ref=번호`로 옵니다 |
| `/partners` | 협력 업체 등록 |
| `/privacy`, `/terms` | 개인정보처리방침, 이용 안내 |
| `/admin` | 관리자: 상담 신청·협력 업체 관리, CSV 내보내기 |

## 레포 구조

| 폴더 | 내용 | 쓰는 시점 |
|---|---|---|
| `app/`, `tests/` | 웹 창구(FastAPI + Supabase Postgres 또는 SQLite)와 테스트 | 지금부터 |
| `docs/` | [전략](docs/strategy.md), [플랫폼 전략](docs/platform.md), [배포 가이드](docs/deploy-guide.md), [투자 가능성·자금 조달](docs/investment.md), [벤치마킹과 청사진](docs/benchmark.md), [36개월 실행계획](docs/execution-plan.md), [30일 플랜](docs/30-day-plan.md), [법률 체크리스트](docs/legal-checklist.md), [건물 건강검진 기획 스펙](docs/location-health-spec.md) | 처음, 그리고 단계 바꿀 때 |
| `interview/` | [인터뷰 가이드](interview/guide.md), [기록지](interview/note-template.md), [고통 TOP 3 뽑는 법](interview/synthesis.md), [후보 리스트 CSV](interview/candidates.csv) | Week 1–2 |
| `service/` | [서비스 범위](service/scope.md), [가격 모델](service/pricing.md), [1장 계약서 초안](service/contract-draft.md) | Week 3–4 |
| `sourcing/` | [업체 견적 요청서](sourcing/rfq-template.md), [업체 DB CSV](sourcing/vendors.csv) | Week 3–4 |
| `pilot/` | [건물 건강진단 리포트](pilot/building-health-report-template.md), [케이스 스터디](pilot/case-study-template.md) | Month 2–3 |
| `ops/` | [건물 대장 CSV](ops/buildings.csv), [민원·이슈 로그 CSV](ops/issue-log.csv), [액션 아이템 200개 CSV](ops/action-items.csv), [법정 점검 캘린더](ops/compliance-calendar.md), [카톡 문구](ops/kakao-templates.md), [월간 보고서](ops/monthly-report-template.md) | 파일럿부터 매일 |
| `research/` | [원자료](research/README.md): 항목별 가격(조례·고시·시장 사례), 경쟁사 DART 재무 요약 | 숫자를 확인할 때 |
| `tools/` | [`savings-calculator.xlsx`](tools/savings-calculator.xlsx): 고통 집계, 견적 비교, 절감액·수수료 계산, 24개월 사업계획과 VC 규모 역산. [`financial-model-36m.xlsx`](tools/financial-model-36m.xlsx): 36개월 월별 재무 모델 v1. [`financial-model-60m-v2.xlsx`](tools/financial-model-60m-v2.xlsx): 60개월 모델 v2(가치 과대평가, 기록용). [`financial-model-60m-v3.xlsx`](tools/financial-model-60m-v3.xlsx): v3 모델(점검관리 중심, 기록용). [`financial-model-60m-v4.xlsx`](tools/financial-model-60m-v4.xlsx): v4 모델. 점검관리·종합관리·인수·공사관리, 단위경제와 역산, 자금·지분, 근거 시트. 진단서 도구: [`pick_expiring_targets.py`](tools/pick_expiring_targets.py)로 승강기 검사 유효기간이 곧 끝나는 건물을 공개 자료에서 고르고, [`make_diagnosis_sheets.py`](tools/make_diagnosis_sheets.py)로 건물마다 A4 1장 진단서(HTML·PDF)와 답장 문구를 만듭니다. [`build_check_data.py`](tools/build_check_data.py)는 내려받은 공공 자료를 건물 건강검진(`/check`)이 읽는 `app/checkdata/`로 가공합니다. 사용법은 각 파일 첫머리에 있습니다 | Week 2부터 |

## 노션으로 옮기기

노션에서 **가져오기(Import) → Markdown & CSV**를 고르고 이 레포 파일을 올리면 됩니다.

- `.md` 파일은 페이지로 들어갑니다. 체크리스트(`- [ ]`)는 노션 할 일 블록이 됩니다.
- `.csv` 파일은 데이터베이스로 들어갑니다. 첫 줄의 `예시` 행은 형식을 보여주려고 넣은 가짜 데이터라서, 가져온 뒤 지우면 됩니다.
- CSV를 엑셀에서 바로 열면 한글이 깨질 수 있습니다. 엑셀에서는 **데이터 → 텍스트/CSV에서 가져오기 → UTF-8**로 여세요.

## 표기 규칙

- **`[가설]`**: 조언에서 나왔거나 예시로 넣은 숫자입니다. 아직 검증되지 않았습니다(예: "월 200만 원 → 130만 원", "고통 1위는 청소").
  인터뷰나 실제 견적으로 확인한 뒤 실제 값으로 바꾸세요.
- **`[확인 필요]`**: 법령이나 행정 기준처럼 관할 기관이나 전문가에게 최종 확인해야 하는 항목입니다.

## 청진기와의 분리 원칙

이 사업은 기존 청약 진단·안전마진 앱(청진기)과 **코드가 전혀 겹치지 않도록** 따로 운영합니다.

1. **코드를 새로 작성.** 웹 창구(`app/`)는 이 레포에서 처음부터 새로 쓴 코드입니다. 청진기 코드를 복사하거나 import하거나 fork한 부분이 없습니다.
2. **공유하는 것 없음.** 라이브러리, DB, API 키, 배포 설정, 패키지 이름을 함께 쓰지 않습니다.
3. **안전마진 계산은 다시 만들지 않음.** 건물 건강진단 리포트에 안전마진이 필요하면 청진기에서 나온 **결과값만 사람이 옮겨 적는 칸**을 씁니다.
   이 레포는 그 값을 계산하지 않습니다.
4. **2단계에서 연결할 때도 데이터만 주고받음.** "청진기 출력(리포트·CSV) → 이 레포의 입력"처럼 한 방향 데이터 경계로만 연결하고,
   코드나 모듈은 함께 쓰지 않습니다.

## 고지

이 레포의 계약서·법률 메모는 법률 자문이 아닙니다. 돈을 받고 서비스를 시작하기 전에 변호사·세무사에게
계약서와 수익 구조(특히 수수료 구조)를 검토받으세요. 자세한 내용은 [`docs/legal-checklist.md`](docs/legal-checklist.md)에 있습니다.
