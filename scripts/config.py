"""Quant Desk 전역 설정. 숫자만 바꿔도 전략 민감도를 조절할 수 있게 한 곳에 모았습니다."""
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SITE_DIR = os.path.join(ROOT, "docs")            # GitHub Pages 로 배포되는 폴더
DATA_DIR = os.path.join(SITE_DIR, "data")         # 매 실행마다 새로 생성 (커밋 안 함)
STATE_DIR = os.path.join(ROOT, "state")           # 누적 상태 (신호 로그, 캐시) — 커밋함

OFFLINE = os.environ.get("QD_OFFLINE", "0") == "1"   # 1 이면 합성 데이터로 실행 (테스트용)

# ---------------- 유니버스 ----------------
KR_TOP_KOSPI = int(os.environ.get("QD_KR_KOSPI", 200))   # 코스피 시총 상위 N
KR_TOP_KOSDAQ = int(os.environ.get("QD_KR_KOSDAQ", 150))  # 코스닥 시총 상위 N
KR_FLOW_PAGES = 2            # 네이버 외국인·기관 표 페이지 수 (1페이지=20거래일)
US_INCLUDE_SP500 = True
US_INCLUDE_NDX = True
US_EXTRA = ["TSM", "ASML", "ARM", "PLTR", "COIN", "MSTR", "HOOD", "RKLB", "SMCI", "IONQ", "OKLO", "SMR", "VRT"]
# S&P500·NDX 밖 종목 자동 추가: Nasdaq 스크리너에서 거래소별 (시가총액 하한, 최대 개수) — 시총 큰 순
US_SCREEN = {"nasdaq": (2_000_000_000, 200),   # 나스닥: 20억$ 이상 (소형 성장주 포함)
             "nyse": (10_000_000_000, 120)}    # NYSE: 100억$ 이상 (S&P500 밖 대형 해외 ADR 등)
US_WATCHLIST_FILE = "config/us_watchlist.txt"   # 직접 추가할 미국 티커 (한 줄에 하나, # 뒤는 메모)
PRICE_LOOKBACK_DAYS = 400     # 일봉 조회 기간(달력일) — 120일선 + 52주 계산에 충분
CHART_DAYS = 200              # 상세 차트에 내보낼 일봉 수
MAX_WORKERS = 8

# ---------------- 매크로 ----------------
YF_MACRO = {
    # key: (yahoo ticker, 표시명, 그룹, 단위)
    "KOSPI": ("^KS11", "코스피", "지수", "pt"),
    "KOSDAQ": ("^KQ11", "코스닥", "지수", "pt"),
    "SPX": ("^GSPC", "S&P 500", "지수", "pt"),
    "NDX": ("^NDX", "나스닥100", "지수", "pt"),
    "SOX": ("^SOX", "필라델피아 반도체", "지수", "pt"),
    "N225": ("^N225", "니케이225", "지수", "pt"),
    "SHCOMP": ("000001.SS", "상해종합", "지수", "pt"),
    "USDKRW": ("KRW=X", "원/달러", "환율", "원"),
    "JPYKRW": ("JPYKRW=X", "원/엔(1엔)", "환율", "원"),
    "DXY": ("DX-Y.NYB", "달러인덱스", "환율", "pt"),
    "EURUSD": ("EURUSD=X", "유로/달러", "환율", "$"),
    "WTI": ("CL=F", "WTI 유가", "원자재", "$"),
    "GOLD": ("GC=F", "금", "원자재", "$"),
    "COPPER": ("HG=F", "구리", "원자재", "$"),
    "BTC": ("BTC-USD", "비트코인", "원자재", "$"),
    "VIX": ("^VIX", "VIX", "변동성·심리", "pt"),
    "TLT": ("TLT", "美 장기채 ETF(TLT)", "금리", "$"),
    "HYG": ("HYG", "하이일드 ETF(HYG)", "신용·유동성", "$"),
}
FRED_SERIES = {
    "UST2Y": ("DGS2", "美 국채 2년", "금리", "%"),
    "UST10Y": ("DGS10", "美 국채 10년", "금리", "%"),
    "UST30Y": ("DGS30", "美 국채 30년", "금리", "%"),
    "REAL10Y": ("DFII10", "美 10년 실질금리", "금리", "%"),
    "T10Y2Y": ("T10Y2Y", "장단기차(10Y-2Y)", "금리", "%p"),
    "T10Y3M": ("T10Y3M", "장단기차(10Y-3M)", "금리", "%p"),
    "BEI5Y": ("T5YIE", "5년 기대인플레", "금리", "%"),
    "FEDFUNDS": ("DFF", "美 연방기금금리", "금리", "%"),
    "HYOAS": ("BAMLH0A0HYM2", "하이일드 스프레드", "신용·유동성", "%"),
    "NFCI": ("NFCI", "시카고연준 금융여건", "신용·유동성", "idx"),
    "WALCL": ("WALCL", "연준 총자산", "신용·유동성", "$mn"),
    "RRP": ("RRPONTSYD", "역레포 잔액", "신용·유동성", "$bn"),
    "TGA": ("WTREGEN", "재무부 TGA", "신용·유동성", "$mn"),
    "CPI": ("CPIAUCSL", "美 CPI", "경제지표", "idx"),
    "CORE_PCE": ("PCEPILFE", "美 근원 PCE", "경제지표", "idx"),
    "UNRATE": ("UNRATE", "美 실업률", "경제지표", "%"),
    "PAYEMS": ("PAYEMS", "美 비농업고용", "경제지표", "천명"),
    "ICSA": ("ICSA", "美 신규실업수당청구", "경제지표", "건"),
    "INDPRO": ("INDPRO", "美 산업생산", "경제지표", "idx"),
}
# 한국은행 ECOS (선택) — 환경변수 ECOS_API_KEY 가 있을 때만 수집
ECOS_SERIES = {
    "KTB3Y": ("817Y002", "D", "010200000", "국고채 3년", "금리", "%"),
    "KTB10Y": ("817Y002", "D", "010210000", "국고채 10년", "금리", "%"),
    "BOK_RATE": ("722Y001", "D", "0101000", "한국 기준금리", "금리", "%"),
}

# ---------------- 전략 파라미터 ----------------
MA_SET = [5, 10, 20, 60, 120]
TREND_FRESH_DAYS = 10        # 정배열 완성 후 N일 이내 = '진입 구간'
COST_OF_EQUITY = {"KR": 0.09, "US": 0.085}   # 적정 PBR = ROE / 자기자본비용
MIN_MCAP = {"KR": 3e11, "US": 5e9}          # 가치 스크린 최소 시총 (원 / 달러)
RISK_PER_TRADE = 0.01        # 화면 기본값: 1회 매매 리스크 1%

# ---------------- 13F (SEC EDGAR) ----------------
SEC_USER_AGENT = os.environ.get("SEC_USER_AGENT") or "QuantDesk research quantdesk.research@gmail.com"   # 빈 값 Secret 대비
GURU_13F = {
    # key: (CIK, 운용사, 인물)  ※ CIK 는 EDGAR 에서 한 번 확인 권장
    "buffett": ("0001067983", "Berkshire Hathaway", "워렌 버핏"),
    "marks": ("0000949509", "Oaktree Capital Management", "하워드 막스"),
    "druckenmiller": ("0001536411", "Duquesne Family Office", "스탠리 드러켄밀러"),
    "dalio": ("0001350694", "Bridgewater Associates", "레이 달리오"),
}

# ---------------- 13F 기관 포트폴리오 탭 (멀티매니저·인덱스 운용사 제외, 집중형 위주) ----------------
# key: (CIK, 표시 이름, 이름 확인용 키워드)  ※ CIK 가 틀리면 실행 시 EDGAR 회사 검색으로 다시 찾음(state/inst13f_cik.json)
INST_13F = {
    "hedge": {
        "pershing": ("0001336528", "Pershing Square (빌 애크먼)", "PERSHING SQUARE"),
        "thirdpoint": ("0001040273", "Third Point (댄 로브)", "THIRD POINT"),
        "baupost": ("0001061768", "Baupost (세스 클라만)", "BAUPOST"),
        "appaloosa": ("0001656456", "Appaloosa (데이비드 테퍼)", "APPALOOSA"),
        "tiger": ("0001167483", "Tiger Global", "TIGER GLOBAL"),
        "coatue": ("0001135730", "Coatue", "COATUE"),
        "viking": ("0001103804", "Viking Global", "VIKING GLOBAL"),
        "lonepine": ("0001061165", "Lone Pine", "LONE PINE"),
        "elliott": ("0001791786", "Elliott (폴 싱어)", "ELLIOTT INVESTMENT"),
        "soros": ("0001029160", "Soros Fund", "SOROS FUND"),
        "duquesne": ("0001536411", "Duquesne (드러켄밀러)", "DUQUESNE FAMILY"),
        "greenlight": ("0001489933", "Greenlight (데이비드 아인혼)", "DME CAPITAL"),   # 13F 는 DME Capital Management 명의로 제출
        "valueact": ("0001418814", "ValueAct", "VALUEACT"),
        "trian": ("0001345471", "Trian (넬슨 펠츠)", "TRIAN"),
        "d1": ("0001747057", "D1 Capital", "D1 CAPITAL"),
        "altimeter": ("0001541617", "Altimeter", "ALTIMETER"),
    },
    "longonly": {
        "berkshire": ("0001067983", "Berkshire Hathaway", "BERKSHIRE HATHAWAY"),
        "fmr": ("0000315066", "Fidelity (FMR)", "FMR"),
        "capital_gi": ("0001422848", "Capital Research Global Investors", "CAPITAL RESEARCH"),
        "capital_wi": ("0001422849", "Capital World Investors", "CAPITAL WORLD"),
        "troweprice": ("0000080255", "T. Rowe Price", "PRICE T ROWE"),
        "wellington": ("0000902219", "Wellington Management", "WELLINGTON MANAGEMENT"),
        "dodgecox": ("0000200217", "Dodge & Cox", "DODGE & COX"),
        "bailliegifford": ("0001088875", "Baillie Gifford", "BAILLIE GIFFORD"),
        "primecap": ("0000763212", "PRIMECAP", "PRIMECAP"),
        "harris": ("0000813917", "Harris Associates (Oakmark)", "HARRIS ASSOCIATES"),
        "fundsmith": ("0001569205", "Fundsmith (테리 스미스)", "FUNDSMITH"),
        "akre": ("0001112520", "Akre Capital", "AKRE CAPITAL"),
    },
}
INST_13F_FROM = "2025-01-01"     # 이 날짜 이후 분기말(2025Q1~)부터 보관
INST_13F_PER_RUN = int(os.environ.get("INST13F_BUDGET", "20"))   # 정기 실행에서 새로 받는 공시 최대 수 (첫 채움은 inst13f 워크플로가 담당)

# ---------------- 필터 ----------------
MIN_TRADING_VALUE = {"KR": 3e9, "US": 2e7}   # 20일 평균 거래대금 하한 (30억원 / 2천만달러)
SECTOR_CAP = 0.40                            # 모의매매·백테스트·목표비중 계산 시 업종당 최대 비중
EARNINGS_BLACKOUT = 5                        # 실적 발표 N일 전부터는 '매수' → '관심' 으로 강등
KR_FLOW_HIST_PAGES = 13                      # 수급 이력 최초 수집 페이지 (1페이지=20거래일, 약 1년)
