"""미국 섹터·업종(Yahoo Finance) 영문 → 한글 (섹터 탭 표시용, 2026-12-21).
없는 이름은 영문 그대로 두고 로그에 남김 → 여기에 한 줄 추가하면 됨."""

SECTOR = {
    "Technology": "기술", "Healthcare": "헬스케어", "Financial Services": "금융", "Consumer Cyclical": "경기소비재",
    "Consumer Defensive": "필수소비재", "Industrials": "산업재", "Energy": "에너지", "Utilities": "유틸리티",
    "Real Estate": "부동산", "Basic Materials": "소재", "Communication Services": "커뮤니케이션",
    # S&P GICS 이름으로 들어오는 경우 (유니버스 표·야후 자료가 빈 종목)
    "Information Technology": "기술", "Health Care": "헬스케어", "Financials": "금융", "Consumer Discretionary": "경기소비재",
    "Consumer Staples": "필수소비재", "Materials": "소재", "Telecommunication Services": "커뮤니케이션",
}

INDUSTRY = {
    # 기술
    "Semiconductors": "반도체", "Semiconductor Equipment & Materials": "반도체 장비·소재",
    "Software - Application": "응용 소프트웨어", "Software - Infrastructure": "인프라 소프트웨어",
    "Information Technology Services": "IT 서비스", "Communication Equipment": "통신장비",
    "Computer Hardware": "컴퓨터 하드웨어", "Consumer Electronics": "전자기기(소비자)", "Electronic Components": "전자부품",
    "Electronics & Computer Distribution": "전자·컴퓨터 유통", "Scientific & Technical Instruments": "과학·계측기기",
    "Solar": "태양광",
    # 헬스케어
    "Biotechnology": "바이오", "Drug Manufacturers - General": "대형 제약", "Drug Manufacturers - Specialty & Generic": "특수·제네릭 제약",
    "Medical Devices": "의료기기", "Medical Instruments & Supplies": "의료 기구·소모품", "Diagnostics & Research": "진단·연구",
    "Healthcare Plans": "건강보험(관리의료)", "Medical Care Facilities": "병원·의료시설", "Medical Distribution": "의약품 유통",
    "Health Information Services": "헬스케어 IT", "Pharmaceutical Retailers": "약국",
    # 금융
    "Banks - Diversified": "대형 은행", "Banks - Regional": "지방 은행", "Asset Management": "자산운용",
    "Capital Markets": "증권·투자은행", "Credit Services": "카드·결제·여신", "Financial Data & Stock Exchanges": "금융데이터·거래소",
    "Insurance - Diversified": "종합 보험", "Insurance - Life": "생명보험", "Insurance - Property & Casualty": "손해보험",
    "Insurance - Reinsurance": "재보험", "Insurance - Specialty": "특수 보험", "Insurance Brokers": "보험 중개",
    "Mortgage Finance": "모기지 금융", "Financial Conglomerates": "금융 복합기업", "Shell Companies": "스팩",
    # 경기소비재
    "Auto Manufacturers": "자동차", "Auto Parts": "자동차부품", "Auto & Truck Dealerships": "자동차 판매",
    "Internet Retail": "온라인 유통", "Specialty Retail": "전문 소매", "Home Improvement Retail": "주택개량 소매",
    "Apparel Retail": "의류 소매", "Apparel Manufacturing": "의류 제조", "Footwear & Accessories": "신발·액세서리",
    "Department Stores": "백화점", "Restaurants": "외식", "Lodging": "호텔", "Resorts & Casinos": "리조트·카지노",
    "Gambling": "베팅·게이밍", "Leisure": "레저", "Travel Services": "여행 서비스", "Residential Construction": "주택 건설",
    "Furnishings, Fixtures & Appliances": "가구·가전", "Packaging & Containers": "포장재", "Personal Services": "생활 서비스",
    "Luxury Goods": "명품", "Recreational Vehicles": "레저 차량", "Textile Manufacturing": "섬유",
    # 필수소비재
    "Discount Stores": "할인점", "Grocery Stores": "식료품점", "Beverages - Non-Alcoholic": "음료",
    "Beverages - Brewers": "맥주", "Beverages - Wineries & Distilleries": "와인·증류주", "Confectioners": "제과",
    "Packaged Foods": "가공식품", "Farm Products": "농산물", "Household & Personal Products": "생활·개인용품",
    "Tobacco": "담배", "Food Distribution": "식품 유통", "Education & Training Services": "교육",
    # 산업재
    "Aerospace & Defense": "항공우주·방산", "Airlines": "항공사", "Airports & Air Services": "공항·항공 서비스",
    "Building Products & Equipment": "건축자재·설비", "Business Equipment & Supplies": "사무 장비", "Conglomerates": "복합기업",
    "Consulting Services": "컨설팅", "Electrical Equipment & Parts": "전기장비·부품", "Engineering & Construction": "엔지니어링·건설",
    "Farm & Heavy Construction Machinery": "농기계·중장비", "Industrial Distribution": "산업재 유통",
    "Integrated Freight & Logistics": "종합 물류", "Marine Shipping": "해운", "Metal Fabrication": "금속 가공",
    "Pollution & Treatment Controls": "환경 설비", "Railroads": "철도", "Rental & Leasing Services": "렌탈·리스",
    "Security & Protection Services": "보안 서비스", "Specialty Business Services": "전문 비즈니스 서비스",
    "Specialty Industrial Machinery": "산업 기계", "Staffing & Employment Services": "인력·채용", "Tools & Accessories": "공구",
    "Trucking": "트럭 운송", "Waste Management": "폐기물 처리", "Infrastructure Operations": "인프라 운영",
    # 에너지
    "Oil & Gas Integrated": "석유 메이저", "Oil & Gas E&P": "석유·가스 탐사·생산", "Oil & Gas Midstream": "석유·가스 수송·저장",
    "Oil & Gas Refining & Marketing": "정유", "Oil & Gas Equipment & Services": "유전 장비·서비스", "Oil & Gas Drilling": "시추",
    "Thermal Coal": "석탄", "Uranium": "우라늄",
    # 유틸리티
    "Utilities - Regulated Electric": "전력(규제)", "Utilities - Regulated Gas": "가스(규제)", "Utilities - Regulated Water": "수도",
    "Utilities - Diversified": "종합 유틸리티", "Utilities - Independent Power Producers": "독립 발전사",
    "Utilities - Renewable": "신재생 발전",
    # 부동산
    "REIT - Diversified": "리츠(복합)", "REIT - Healthcare Facilities": "리츠(헬스케어)", "REIT - Hotel & Motel": "리츠(호텔)",
    "REIT - Industrial": "리츠(물류·산업)", "REIT - Mortgage": "리츠(모기지)", "REIT - Office": "리츠(오피스)",
    "REIT - Residential": "리츠(주거)", "REIT - Retail": "리츠(상업)", "REIT - Specialty": "리츠(데이터센터·통신탑 등)",
    "Real Estate Services": "부동산 서비스", "Real Estate - Development": "부동산 개발", "Real Estate - Diversified": "부동산 복합",
    # 소재
    "Specialty Chemicals": "특수화학", "Chemicals": "화학", "Agricultural Inputs": "비료·농자재", "Gold": "금", "Silver": "은",
    "Copper": "구리", "Steel": "철강", "Aluminum": "알루미늄", "Other Industrial Metals & Mining": "산업금속·광업",
    "Other Precious Metals & Mining": "귀금속·광업", "Building Materials": "건자재(시멘트·골재)", "Lumber & Wood Production": "목재",
    "Paper & Paper Products": "제지", "Coking Coal": "원료탄",
    # 커뮤니케이션
    "Internet Content & Information": "인터넷 플랫폼", "Entertainment": "엔터테인먼트·미디어", "Telecom Services": "통신 서비스",
    "Advertising Agencies": "광고", "Broadcasting": "방송", "Publishing": "출판", "Electronic Gaming & Multimedia": "게임",
}


def sector(x: str) -> str:
    return SECTOR.get(x, x) if x else x


def industry(x: str) -> str:
    return INDUSTRY.get(x, x) if x else x
