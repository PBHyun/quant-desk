import requests
UA={"User-Agent":"Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 Mobile/15E148","Referer":"https://m.stock.naver.com/"}
for u in ("https://m.stock.naver.com/api/index/KOSPI/trend","https://m.stock.naver.com/api/index/KOSDAQ/trend","https://m.stock.naver.com/api/index/KOSPI/trend?pageSize=10&page=1","https://m.stock.naver.com/api/index/KOSPI/integration"):
    try:
        r=requests.get(u,headers=UA,timeout=15); print("RT",u,r.status_code,r.text[:900])
    except Exception as e: print("RT",u,str(e)[:100])
