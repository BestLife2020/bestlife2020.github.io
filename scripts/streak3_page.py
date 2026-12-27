"""홈페이지용 3일 연속 신호 (yfinance, 주문 없음) -> data/streak3.js"""
import json, datetime as dt
from zoneinfo import ZoneInfo
import yfinance as yf

S = "AAPL,GOOGL,MSFT,NVDA,AMZN,SPCX,ANT,AVGO,META,TSLA,WMT,MU,AMD,CSCO,ASML,PLTR,COST,PANW,INTC,NFLX".split(",")
now = dt.datetime.now(ZoneInfo("America/New_York"))
last = now.date() if now.hour >= 17 else now.date() - dt.timedelta(days=1)
px = yf.download(S, period="1mo", auto_adjust=False, progress=False)["Close"]
rows = []
for s in S:
    c = px[s].dropna()
    c = c[c.index.date <= last].tail(4)
    v = [round(float(x), 2) for x in c.values]
    up = len(v) == 4 and all(b > a for a, b in zip(v, v[1:]))
    down = len(v) == 4 and all(b < a for a, b in zip(v, v[1:]))
    rows.append(dict(s=s, date=str(c.index[-1].date()) if v else "-", closes=v,
                     signal="매도" if up else "매수" if down else "대기"))
if sum(bool(r["closes"]) for r in rows) < len(S) // 2:
    raise SystemExit("주가를 충분히 받지 못해 기존 데이터를 유지합니다.")
stamp = dt.datetime.now(ZoneInfo("Asia/Seoul")).strftime("%Y-%m-%d %H:%M")
open("data/streak3.js", "w", encoding="utf-8").write("window.STREAK3=" + json.dumps(dict(updated=stamp, rows=rows), ensure_ascii=False) + ";\n")
print("저장", stamp)
