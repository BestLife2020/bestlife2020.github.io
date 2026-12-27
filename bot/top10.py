"""나스닥 시총 상위 10 선정. 후보군의 시총을 yfinance 로 조회해 큰 순서로 10개."""
# 2026-12 하순 기준 나스닥 대형주 후보. 새 대형 상장주는 여기에 추가
CANDIDATES = "AAPL,NVDA,GOOGL,MSFT,AMZN,ANT,SPCX,TSLA,META,AVGO,WMT,MU,AMD,ASML,CSCO,COST,PLTR,NFLX,INTC,PANW".split(",")
FALLBACK = CANDIDATES[:10]

def top10():
    """(종목 리스트, {종목: 시총}, 실시간 조회 성공 여부)"""
    caps = {}
    try:
        import yfinance as yf
        for s in CANDIDATES:
            for get in (lambda: yf.Ticker(s).fast_info["marketCap"], lambda: yf.Ticker(s).info["marketCap"]):
                try:
                    v = float(get())
                    if v > 0: caps[s] = v; break
                except Exception:
                    pass
    except ImportError:
        pass
    # 기존 상위 10개 중 하나라도 조회에 실패하면 순위가 틀어지므로 고정 목록 사용
    if not all(s in caps for s in FALLBACK):
        return list(FALLBACK), {}, False
    return sorted(caps, key=caps.get, reverse=True)[:10], caps, True
