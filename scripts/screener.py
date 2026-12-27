#!/usr/bin/env python3
"""나스닥 일일 Top10: 거래량·거래대금 급증 + 당일 상승. 분기 매출·이익, RSI·볼린저밴드는 참고 표시용(선정 조건 아님).
사용: python scripts/screener.py          (실데이터: nasdaqtrader + yfinance)
      python scripts/screener.py --demo   (합성 데이터로 로직/화면 테스트)
"""
import argparse, io, json, os, sys, datetime as dt
import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "data", "screener.js")
HIST = os.path.join(ROOT, "data", "screener_history.json")

CFG = dict(min_price=2.0, min_avg_dollar_vol=1_000_000, vol_ratio=1.5, dv_ratio=1.5,
           min_ret=1.0,          # 당일 상승률 하한(%)
           lookback=20, top_n=10)


def universe():
    import requests
    t = requests.get("https://www.nasdaqtrader.com/dynamic/SymDir/nasdaqlisted.txt", timeout=30).text
    df = pd.read_csv(io.StringIO(t), sep="|")
    df = df[df["Symbol"].astype(str).str.fullmatch(r"[A-Z]{1,5}")]
    df = df[(df["Test Issue"] == "N") & (df.get("ETF", "N") == "N")]
    return dict(zip(df["Symbol"], df["Security Name"].str.replace(r" - .*$", "", regex=True)))


def prices(tickers):
    import yfinance as yf
    cl, vo = [], []
    for i in range(0, len(tickers), 400):
        ch = tickers[i:i + 400]
        d = yf.download(ch, period="3mo", group_by="column", threads=True, progress=False, auto_adjust=False)
        cl.append(d["Close"]); vo.append(d["Volume"])
    return pd.concat(cl, axis=1), pd.concat(vo, axis=1)


def quarter_fin(tk):
    """최근 분기 매출·순이익(백만$)과 전년 동기 대비. 참고용. 실패 시 None"""
    import yfinance as yf
    try:
        q = yf.Ticker(tk).quarterly_income_stmt
        rev = q.loc["Total Revenue"].dropna()
        ni = q.loc["Net Income"].dropna() if "Net Income" in q.index else pd.Series(dtype=float)
        o = dict(quarter=rev.index[0].strftime("%Y-%m"), rev_m=round(float(rev.iloc[0]) / 1e6, 1),
                 rev_yoy=round(float(rev.iloc[0] / rev.iloc[4] - 1) * 100, 1) if len(rev) >= 5 and rev.iloc[4] > 0 else None,
                 ni_m=None, ni_yoy=None)
        if len(ni):
            o["ni_m"] = round(float(ni.iloc[0]) / 1e6, 1)
            if len(ni) >= 5 and ni.iloc[4] > 0:
                o["ni_yoy"] = round(float(ni.iloc[0] / ni.iloc[4] - 1) * 100, 1)
        return o
    except Exception:
        return None


def news(tk, days=30, k=3):
    """최근 한 달 뉴스 헤드라인 k개 (제목·날짜·출처·링크). yfinance 버전별 구조 모두 대응"""
    import yfinance as yf
    try:
        items = yf.Ticker(tk).news or []
    except Exception:
        return []
    cut = pd.Timestamp.now(tz="UTC") - pd.Timedelta(days=days)
    out = []
    for it in items:
        c = it.get("content", it)
        title = c.get("title")
        ts = c.get("pubDate") or it.get("providerPublishTime")
        try:
            t = pd.Timestamp(ts, unit="s", tz="UTC") if isinstance(ts, (int, float)) else pd.Timestamp(ts)
            t = t.tz_localize("UTC") if t.tzinfo is None else t
        except Exception:
            continue
        url = (c.get("canonicalUrl") or {}).get("url") or (c.get("clickThroughUrl") or {}).get("url") or it.get("link")
        src = (c.get("provider") or {}).get("displayName") or it.get("publisher") or ""
        if title and url and t >= cut:
            out.append(dict(title=title, date=t.strftime("%Y-%m-%d"), src=src, url=url))
    out.sort(key=lambda x: x["date"], reverse=True)
    return out[:k]


def rsi14(s, n=14):
    d = s.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    return float(100 - 100 / (1 + up.iloc[-1] / dn.iloc[-1])) if dn.iloc[-1] else 100.0


def tech(series):
    s = series.dropna()
    m, sd = s.rolling(20).mean().iloc[-1], s.rolling(20).std(ddof=0).iloc[-1]
    up, lo = m + 2 * sd, m - 2 * sd
    pb = (s.iloc[-1] - lo) / (up - lo) * 100 if up > lo else 50
    state = "상단 돌파" if s.iloc[-1] > up else ("하단 이탈" if s.iloc[-1] < lo else "밴드 내")
    return dict(rsi=round(rsi14(s), 1), bb_up=round(float(up), 2), bb_mid=round(float(m), 2), bb_lo=round(float(lo), 2),
                bb_pct=round(float(pb), 0), bb_state=state)


def screen(close, vol, names, fin_fn, news_fn=lambda t: [], cfg=CFG):
    lb = cfg["lookback"]
    c, v = close.iloc[-1], vol.iloc[-1]
    prev = close.iloc[-2]
    dvol = close * vol
    avg_v = vol.iloc[-lb - 1:-1].mean()
    avg_dv = dvol.iloc[-lb - 1:-1].mean()
    df = pd.DataFrame(dict(close=c, ret=(c / prev - 1) * 100, vol_ratio=v / avg_v, dv_ratio=dvol.iloc[-1] / avg_dv,
                           dv_m=dvol.iloc[-1] / 1e6, avg_dv=avg_dv)).replace([np.inf, -np.inf], np.nan).dropna()
    df = df[(df.close >= cfg["min_price"]) & (df.avg_dv >= cfg["min_avg_dollar_vol"]) & (df.vol_ratio >= cfg["vol_ratio"])
            & (df.dv_ratio >= cfg["dv_ratio"]) & (df.ret >= cfg["min_ret"])]
    n_pre = len(df)
    if df.empty:
        return [], n_pre
    # 거래량·거래대금 증가배수와 당일 상승률의 백분위 평균 (재무는 선정에 쓰지 않음)
    df["score"] = df[["vol_ratio", "dv_ratio", "ret"]].rank(pct=True).mean(axis=1) * 100
    df = df.sort_values("score", ascending=False).head(cfg["top_n"])
    out = []
    for t, r in df.iterrows():
        out.append(dict(ticker=t, name=names.get(t, ""), close=round(r.close, 2), ret=round(r.ret, 2),
                        vol_ratio=round(r.vol_ratio, 2), dv_ratio=round(r.dv_ratio, 2), dv_m=round(r.dv_m, 1),
                        score=round(r.score, 1), fin=fin_fn(t), news=news_fn(t), **tech(close[t])))
    return out, n_pre


def demo_data():
    rng = np.random.default_rng(5)
    idx = pd.bdate_range(end=pd.Timestamp(dt.date.today()), periods=63)
    tk = [f"DEMO{i:03d}" for i in range(300)]
    base = rng.uniform(5, 200, 300)
    close = pd.DataFrame(base * np.cumprod(1 + rng.normal(0, .02, (63, 300)), axis=0), idx, tk)
    vol = pd.DataFrame(rng.uniform(2e5, 5e6, 300) * rng.uniform(.7, 1.3, (63, 300)), idx, tk)
    hot = rng.choice(300, 40, replace=False)
    close.iloc[-1, hot] *= rng.uniform(1.01, 1.12, 40); vol.iloc[-1, hot] *= rng.uniform(1.8, 5, 40)
    def fin(t):
        r = float(rng.normal(8, 25)); n = float(rng.normal(20, 60))
        return dict(quarter="2026-09", rev_m=round(abs(r) * 40, 1), rev_yoy=round(r, 1), ni_m=round(n, 1), ni_yoy=round(n, 1) if n > 0 else None)
    return close, vol, {t: f"Demo Company {t[-3:]}" for t in tk}, fin


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--demo", action="store_true"); a = ap.parse_args()
    if a.demo:
        close, vol, names, fin_fn = demo_data(); mode = "demo"
    else:
        names = universe(); close, vol = prices(list(names)); fin_fn = quarter_fin; mode = "live"
    close, vol = close.dropna(how="all"), vol.dropna(how="all")
    date = close.index[-1].strftime("%Y-%m-%d")
    picks, n_pre = screen(close, vol, names, fin_fn, (lambda t: [dict(title=f"[데모] {t} 관련 뉴스 {i+1}", date=date, src="Demo", url="#") for i in range(3)]) if mode == "demo" else news)
    hist = []
    if os.path.exists(HIST) and mode == "live":
        hist = json.load(open(HIST, encoding="utf-8"))
    hist = [h for h in hist if h["date"] != date]
    hist.append(dict(date=date, picks=[p["ticker"] for p in picks]))
    hist = hist[-60:]
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    if mode == "live":
        json.dump(hist, open(HIST, "w", encoding="utf-8"), ensure_ascii=False)
    res = dict(mode=mode, date=date, generated=dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
               n_universe=int(close.shape[1]), n_pass_price_volume=n_pre, cfg=CFG, picks=picks, history=hist[::-1][:20])
    open(OUT, "w", encoding="utf-8").write("window.SCREENER = " + json.dumps(res, ensure_ascii=False) + ";\n")
    print(mode, date, "universe", close.shape[1], "pre-filter", n_pre, "picks", len(picks))


if __name__ == "__main__":
    main()
