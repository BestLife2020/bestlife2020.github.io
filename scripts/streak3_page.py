"""홈페이지용 3일 연속 신호: 나스닥 시총 상위 10 (yfinance, 주문 없음) -> data/streak3.js"""
import json, sys, datetime as dt
from pathlib import Path
from zoneinfo import ZoneInfo
import yfinance as yf

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "bot"))
from top10 import top10

S, caps, live = top10()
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
    rows.append(dict(s=s, cap=round(caps[s] / 1e12, 2) if s in caps else None,
                     date=str(c.index[-1].date()) if v else "-", closes=v,
                     signal="매도" if up else "매수" if down else "대기"))
if sum(len(r["closes"]) == 4 for r in rows) < len(S) // 2:
    raise SystemExit("주가를 충분히 받지 못해 기존 데이터를 유지합니다.")
stamp = dt.datetime.now(ZoneInfo("Asia/Seoul")).strftime("%Y-%m-%d %H:%M")
data = json.dumps(dict(updated=stamp, live=live, rows=rows), ensure_ascii=False)
Path("data/streak3.js").write_text("window.STREAK3=" + data + ";\n", encoding="utf-8")
print("저장", stamp, S)
