# Quant Desk — 매크로 퀀트 매매 대시보드

매크로 시황(금리·환율·지수·원자재·유동성·심리)을 하루 2번 자동 수집하고, 국내(코스피 200 + 코스닥 150)·미국(S&P500 + 나스닥100) 종목에
**추세추종 / 가치투자 / 수급단타 / 투자거장(13F + 원칙 스크리닝)** 점수와 **진입가·손절가·목표가·손익비**를 붙여 보여주는 정적 웹 대시보드입니다.
서버 없이 GitHub Actions(무료)로 돌고 GitHub Pages로 폰·PC에서 봅니다.

```
quant-desk/
├─ .github/workflows/update.yml   ← 하루 2회 자동 실행 (07:50 / 18:20 KST, 평일)
├─ scripts/
│  ├─ build.py                    ← 전체 실행 진입점
│  ├─ config.py                   ← 유니버스 크기·지표 목록·전략 파라미터
│  ├─ data_macro.py  data_kr.py  data_us.py  data_13f.py
│  ├─ indicators.py  tracker.py  synthetic.py(테스트용)
│  └─ strategies/ regime.py trend.py value.py flow.py gurus.py levels.py
├─ docs/                          ← 웹페이지 (index.html, assets/) + 실행 시 data/ 생성
└─ state/                         ← 신호 성과 로그·캐시 (Actions가 자동 커밋)
```

## 1. 설치 (10분, 한 번만)

1. GitHub 가입 → 우측 상단 **+ → New repository** → 이름 `quant-desk`, **Public** 선택 → Create
   (무료 계정에서 Pages를 쓰려면 Public 이어야 합니다)
2. 새 저장소 화면에서 **uploading an existing file** → 이 zip을 푼 폴더 안의 파일·폴더를 전부 끌어다 놓기 → Commit
   - `.github` 폴더는 숨김이라 안 보일 수 있습니다. 탐색기 **보기 → 숨긴 항목** 체크 후 같이 올리세요.
3. **Settings → Pages → Build and deployment → Source: GitHub Actions** 선택
4. **Settings → Secrets and variables → Actions → New repository secret**
   - `SEC_USER_AGENT` = `본인이름 본인이메일` (예: `Jehyun Lee you@mail.com`) — SEC 13F 수집에 필수 예절
   - `ECOS_API_KEY` = 한국은행 ECOS 인증키 (선택, 없으면 국고채 금리만 빠짐). ecos.bok.or.kr → 인증키 신청
   - `DART_API_KEY` = 금융감독원 DART 오픈API 인증키 (권장, 무료). opendart.fss.or.kr → 인증키 신청. 없으면 국내 재무는 네이버로 대체
   - `ANTHROPIC_API_KEY` = (선택) AI 위원회 LLM 모드. 없으면 무료 규칙 엔진으로 동작
5. **Actions 탭 → update-dashboard → Run workflow** 로 첫 실행 (15~30분)
6. 완료되면 `https://<내아이디>.github.io/quant-desk/` 접속 → 폰 홈 화면에 추가

## 2. 로컬 테스트 (선택, Windows)

```bash
pip install -r requirements.txt
set QD_OFFLINE=1 && python scripts/build.py      # 합성 데이터로 화면만 확인
python scripts/build.py                           # 실제 데이터
cd docs && python -m http.server 8000             # http://localhost:8000
```

## 3. 전략 요약

| 탭 | 핵심 로직 | 진입 / 손절 / 목표 | 보유 |
|---|---|---|---|
| 매크로 | 한·미 레짐 점수(0~100) → 권장 주식비중, 막스 진자, 드러켄밀러 유동성, 달리오 4계절 | – | – |
| 추세추종 | 5>10>20>60>120 정배열 **완성 후 10일 이내**·임박 종목, 기울기·이격·RSI·거래량·상대강도 | 10일선 근처면 현재가, 아니면 10일선 눌림 / 20일선−0.5ATR·10일 저점 / 52주 고점 or 2.5R | 2~8주 |
| 가치투자 | 시장 내 저PER·저PBR·고ROE 백분위 + 적정가(ROE÷자기자본비용×BPS) 여력, 가치함정 감점 | 현재가 or 20일선 / −2.5ATR / 적정가(최대 +60%) | 3~12개월 |
| 수급단타 | (KR) 외국인·기관 동반 순매수 연속·강도·보유율·거래량·종가강도 (US) OBV·매집일 프록시 | 종가 / 당일 저가 or 1.2ATR / 2R | 1~5일 |
| 투자거장 | 버핏·막스·드러켄밀러·달리오 13F 변동 + 7인 원칙 스크리닝(오닐 CAN SLIM, 린치 PEG 등) | 거장별 규칙 (오닐: 피벗 돌파, −8% 손절, +22%) | 거장별 |
| AI 위원회 | 버핏·멍거·그레이엄·린치·드러켄밀러 5명이 재무 스냅샷(4개 기간+)으로 사자/팔자/중립·확신도·근거·'의견이 바뀌는 조건'을 냄 → 딥밸류/펀더멘털 롱숏/인플렉션 전략으로 블렌드 → 종목당 25% 상한, 나머지 현금 | 목표 비중 계산기 (종목 체크) | 1년 (드러켄밀러 6개월) |
| 신호성과 | '매수' 신호 자동 기록 → 목표/손절/만기 판정, 전략별 승률·평균 R | – | – |

파라미터는 `scripts/config.py` 와 각 `strategies/*.py` 상단에서 조정합니다.

## 4. 주의

- 하루 2회 스냅샷이며 실시간이 아닙니다. 네이버·야후 비공식 경로는 사이트 개편 시 깨질 수 있어 **방법론 탭 → 수집 경고**에서 확인하세요.
- 국내 PBR은 PER×ROE로 추정합니다. 미국 '수급'은 투자자별 데이터가 아닌 거래량 프록시입니다.
- 13F CIK(`config.py` → `GURU_13F`)는 EDGAR에서 한 번 확인을 권장합니다. 린치·오닐·보글은 13F가 없어 원칙 스크리닝만 제공합니다.
- 모든 값은 규칙 기반 계산이며 투자 권유가 아닙니다. 수수료·세금·슬리피지 미반영.

## 5. AI 위원회 (월가 투자 스킬 이식)

- 구조 출처: [virattt/ai-hedge-fund](https://github.com/virattt/ai-hedge-fund) (MIT) — 5인 페르소나, 전략 3종, conviction-weighted 블렌드, 종목당 25% 한도.
- 원 저장소는 LLM이 판단하지만, 여기서는 각 페르소나 체크리스트를 **숫자 규칙**으로 옮겨 무료로 전 종목을 매일 평가합니다 (`scripts/strategies/committee.py`).
- `ANTHROPIC_API_KEY` Secret을 넣으면 상위 40종목(`QD_LLM_MAX`)은 Claude가 페르소나로 판단해 덮어씁니다 (`llm_committee.py`). 재무 스냅샷이 바뀔 때만 호출하도록 캐시하므로 분기 실적 시즌에만 비용이 생깁니다. 모델은 저장소 Variables 의 `QD_LLM_MODEL`.
- 재무 데이터: 미국 = Yahoo 연간 4개년 + TTM. 국내 = **DART** 최신 사업보고서(3개 연도) + 올해 최신 분기·반기보고서 TTM(직전 연간 + 올해 누적 − 전년 동기 누적), 지배주주 기준 ROE·BPS·EPS, 영업현금흐름−유형자산취득 = FCF. DART 실패 시 네이버 기업실적으로 폴백. 4개 기간 미만이면 5명 모두 '기권'.
- 국내 부채는 부채비율(총부채/자본) 기준이라 미국 D/E 와 기준을 다르게 둡니다 (국내 ≤100%). 유동비율은 DART 면 1.5, 네이버 폴백(당좌비율)이면 1.0 기준.
- DART 호출량: 종목당 2~4회, 7일 캐시 + 실행당 최대 400종목 갱신 → 일일 한도(약 2만 회) 안쪽.
- 첫 실행 때 재무 캐시를 채우느라 미국 200 / 국내 400종목씩만 갱신합니다 → 2~3회 실행 후 전 종목 채워짐.

## 6. AI 위원회 모의매매 (성과·모의매매 탭)

- 가상 펀드 6개 = 전략 3 (딥밸류·펀더멘털 롱숏·인플렉션) × 시장 2 (국내 1억원 / 미국 $10만). LIVE 첫 실행 주부터 시작.
- 원 저장소 기본 규칙: 주 1회 리밸런싱(그 주 첫 실행), 전략별 확신 상위 10종목 (롱숏은 하위 10종목 숏), 종목당 25%, 고점 대비 −10% 절반 운용, −20% 전액 현금 후 정지, 체결 ±5bp, 0.5% 미만 추가매수 보류.
- 국내: 수수료 0.015% + 매도 증권거래세 0.20% (`QD_KR_SELL_TAX` 로 변경), 공매도 대신 롱 온리. 미국: 실제 숏으로 계산.
- 모든 체결은 `state/paper_ledger.jsonl` 에 해시 체인으로 기록 → 과거 기록을 고치면 화면에 '장부 변조 감지' 표시.
- 다시 시작하려면 `state/paper.json` 과 `state/paper_ledger.jsonl` 을 삭제.

## 7. 국내 백테스트 (DART 과거공시, 시점 기준)

- 매주 첫 실행에서 1회 계산 (`QD_BACKTEST=1` 이면 강제 실행). 기간은 최근 3년 (`QD_BT_YEARS`).
- 각 리밸런싱 날짜에 **그날까지 접수된** 사업·분기보고서만으로 5명이 판단 → 모의매매와 같은 규칙으로 운용 → 코스피 대비 수익 곡선, 연도별 수익률, 직원별 성적표(판단 후 1년/6개월 초과수익·적중률·IC).
- 과거공시는 `state/dart_hist/` 에 영구 캐시. 실행당 80종목(`QD_BT_FETCH`, 종목당 약 20회 호출)씩 모아 국내 350종목 전체는 약 5회 실행(2~3일) 후 완성. 20종목 이상 모이면 계산 시작.
- 한계: 유니버스가 현재 시총 상위 종목이라 생존자 편향이 있고, 정정공시 이전 원본 수치는 반영하지 못합니다. 미국은 과거 시점 재무를 무료로 받을 수 없어 국내만 지원합니다.

## 8. 알림 (메일)

모의매매 펀드의 상태가 바뀌거나(정상 → 절반 운용 → 정지) 주간 리밸런싱으로 매매가 생기면 `state/alerts.jsonl` 에 기록하고, 대시보드 상단에 🔔 표시, 메일 설정 시 메일 발송.

Gmail 기준 설정:
1. Google 계정 → 보안 → 2단계 인증 켜기 → '앱 비밀번호' 생성 (16자리)
2. GitHub Secrets: `SMTP_USER`=Gmail 주소, `SMTP_PASS`=앱 비밀번호, `ALERT_TO`=받을 주소(쉼표로 여러 개, 생략 시 SMTP_USER)
3. (선택) Variables: `DASHBOARD_URL`=대시보드 주소 → 메일에 링크 포함. 네이버 메일은 `SMTP_HOST`=smtp.naver.com
휴대폰 Gmail 앱 알림을 켜두면 문자처럼 바로 받습니다.

## 9. 내 종목 점검

AI 위원회 탭 맨 위 입력창에 `삼성전자, 000660, AAPL` 처럼 적으면 5명의 판단과 지난주 대비 바뀐 판단을 바로 보여줍니다 (입력은 브라우저에 기억).
