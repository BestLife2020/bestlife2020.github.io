#!/usr/bin/env python3
"""데이터 수집 → RSI/볼린저밴드 → SOXL/SOXS 백테스트 → 향후 1년 몬테카를로 → data/results.js

사용:
  python scripts/update.py          # 실제 데이터(yfinance + FRED). GitHub Actions에서 매일 실행
  python scripts/update.py --demo   # 네트워크 없이 합성 데모 데이터 (모드가 'demo'로 표기됨)
"""
import argparse, io, json, os, sys, datetime as dt
import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "data", "results.js")

# ---- 전략 파라미터 (SOXX = 반도체 지수 ETF 기준 신호, 매매는 SOXL/SOXS) ----
P = dict(rsi_n=14, bb_n=20, bb_k=2.0,
         buy_long_rsi=35,     # RSI < 35 또는 종가 < 하단밴드 → SOXL 매수
         buy_inv_rsi=70,      # RSI > 70 또는 종가 > 상단밴드 → SOXS 매수
         exit_long_rsi=55,    # SOXL 보유 중 RSI > 55 → 전량 매도(현금)
         exit_inv_rsi=45,     # SOXS 보유 중 RSI < 45 → 전량 매도(현금)
         fee=0.0005,          # 편도 수수료+슬리피지 0.05%
         lag=1)               # 신호 다음 거래일 종가 체결
TD = 252
EXPENSE = 0.0095              # 3배 ETF 연 운용보수(예측용)


def rsi(s, n=14):
    d = s.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    rs = up / dn.replace(0, np.nan)
    return (100 - 100 / (1 + rs)).fillna(50)


def bollinger(s, n=20, k=2.0):
    m = s.rolling(n).mean()
    sd = s.rolling(n).std(ddof=0)
    return m, m + k * sd, m - k * sd


def targets(close, regime=None, p=P):
    """종가 → 일별 목표 포지션 (+1 SOXL, -1 SOXS, 0 현금).
    regime: +1 위험선호(SOXS 금지) / 0 중립 / -1 위험회피(SOXL 금지). None이면 RSI·BB만 사용."""
    r = rsi(close, p["rsi_n"]).values
    _, up, lo = bollinger(close, p["bb_n"], p["bb_k"])
    up, lo, c = up.values, lo.values, close.values
    rg = np.zeros(len(c), dtype=int) if regime is None else np.asarray(regime, dtype=int)
    st, out = 0, np.zeros(len(c), dtype=int)
    for i in range(len(c)):
        if np.isnan(up[i]):
            continue
        oversold = (r[i] < p["buy_long_rsi"] or c[i] < lo[i]) and rg[i] >= 0
        overbought = (r[i] > p["buy_inv_rsi"] or c[i] > up[i]) and rg[i] <= 0
        if st == 0:
            st = 1 if oversold else (-1 if overbought else 0)
        elif st == 1:
            if overbought: st = -1
            elif r[i] > p["exit_long_rsi"] or rg[i] < 0: st = 0
        elif st == -1:
            if oversold: st = 1
            elif r[i] < p["exit_inv_rsi"] or rg[i] > 0: st = 0
        out[i] = st
    return out


def regime_series(macro, index):
    """거시 점수(-4~+4) → 레짐. 월간 지표는 발표 지연(CPI 45일, 실업률 35일)을 반영해 미래정보 누수 방지."""
    def al(s, lag):
        s = s.copy(); s.index = s.index + pd.Timedelta(days=lag)
        return s.reindex(s.index.union(index)).ffill().reindex(index)
    dff, spr, cpi, un = al(macro["dff"], 0), al(macro["spr"], 0).fillna(0), al(macro["cpi"], 45), al(macro["un"], 35)
    k = 63
    d = dff.diff(k).values; a = np.where(d <= -0.1, 1, np.where(d >= 0.1, -1, 0))
    b = np.where(spr.values > 0, 1, np.where(spr.values < 0, -1, 0))
    d = cpi.diff(k).values; c = np.where(d < -0.05, 1, np.where(d > 0.05, -1, 0))
    d = un.diff(k).values; e = np.where(d >= 0.2, -1, np.where(d <= -0.1, 1, 0))
    sc = a + b + c + e
    reg = np.where(sc >= 2, 1, np.where(sc <= -2, -1, 0))
    return reg, sc, dict(금리추세=int(a[-1]), 장단기스프레드=int(b[-1]), 물가추세=int(c[-1]), 실업률=int(e[-1]))


def backtest(tgt, ret_l, ret_s, p=P, dates=None, px_l=None, px_s=None, log=False):
    """tgt[t]: t일 종가 기준 신호 → t+lag일 종가 체결 → 그 다음날 수익률부터 반영"""
    n = len(tgt)
    pos = np.zeros(n, dtype=int)
    lag = p["lag"]
    pos[lag + 1:] = tgt[: n - lag - 1]          # i일 수익률에 적용되는 포지션
    eq = np.ones(n)
    trades, cur = [], None
    for i in range(1, n):
        prev = pos[i - 1] if i > 1 else 0
        r = ret_l[i] if pos[i] == 1 else (ret_s[i] if pos[i] == -1 else 0.0)
        cost = 0.0
        if pos[i] != prev:
            sides = (1 if prev != 0 else 0) + (1 if pos[i] != 0 else 0)
            cost = sides * p["fee"]
        eq[i] = eq[i - 1] * (1 + r) * (1 - cost)
        if log and pos[i] != prev:
            # 체결가 = i-1일 종가 (i일 수익률은 i-1 종가 대비)
            if cur is not None:
                cur["exit"] = dates[i - 1]; cur["exit_px"] = round(float(cur["_px"](i - 1)), 2)
                cur["ret"] = round(float(eq[i - 1] / cur["_eq"] - 1) * 100, 2)
                trades.append({k: v for k, v in cur.items() if not k.startswith("_")}); cur = None
            if pos[i] != 0:
                arr = px_l if pos[i] == 1 else px_s
                cur = dict(inst="SOXL" if pos[i] == 1 else "SOXS", entry=dates[i - 1],
                           entry_px=round(float(arr[i - 1]), 2), _eq=eq[i - 1], _px=(lambda j, a=arr: a[j]))
    if log and cur is not None:
        cur["exit"] = dates[-1] + "*"; cur["exit_px"] = round(float(cur["_px"](n - 1)), 2)
        cur["ret"] = round(float(eq[-1] / cur["_eq"] - 1) * 100, 2)
        trades.append({k: v for k, v in cur.items() if not k.startswith("_")})
    return eq, trades


def mdd(eq):
    pk = np.maximum.accumulate(eq)
    return float((eq / pk - 1).min())


def stats(eq):
    n = len(eq) - 1
    ret = eq[-1] / eq[0] - 1
    dr = np.diff(eq) / eq[:-1]
    vol = dr.std(ddof=1) * np.sqrt(TD) if len(dr) > 2 else 0
    cagr = (eq[-1] / eq[0]) ** (TD / max(n, 1)) - 1
    return dict(total_return=round(ret * 100, 2), cagr=round(cagr * 100, 2), mdd=round(mdd(eq) * 100, 2),
                vol=round(vol * 100, 2), sharpe=round((dr.mean() * TD) / (vol + 1e-12), 2) if vol else 0)


# ------------------------------ 데이터 ------------------------------
def demo_prices(end):
    rng = np.random.default_rng(7)
    idx = pd.bdate_range(end=end, periods=TD * 3 + 40)
    # 레짐 전환이 있는 합성 반도체 지수 (데모용)
    mu = np.where(np.arange(len(idx)) % 300 < 190, 0.0009, -0.0008)
    r = rng.normal(mu, 0.016)
    soxx = pd.Series(200 * np.cumprod(1 + r), idx)
    rl = (3 * soxx.pct_change() - EXPENSE / TD).fillna(0).clip(lower=-0.95)
    rs = (-3 * soxx.pct_change() - EXPENSE / TD).fillna(0).clip(lower=-0.95)
    soxl, soxs = 30 * (1 + rl).cumprod(), 30 * (1 + rs).cumprod()
    return pd.DataFrame({"SOXX": soxx, "SOXL": soxl, "SOXS": soxs})


def live_prices():
    import yfinance as yf
    df = yf.download(["SOXX", "SOXL", "SOXS"], period="4y", auto_adjust=True, progress=False)["Close"]
    return df.dropna()


def fred(sid):
    import requests
    t = requests.get(f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={sid}", timeout=30).text
    s = pd.read_csv(io.StringIO(t), index_col=0, parse_dates=True).iloc[:, 0]
    return pd.to_numeric(s, errors="coerce").dropna()


def monthly(s, last=36):
    s = s.resample("MS").last().dropna().tail(last)
    return [d.strftime("%Y-%m") for d in s.index], [round(float(v), 2) for v in s.values]


def macro_live():
    dff, d10, d2 = fred("DFF"), fred("DGS10"), fred("DGS2")
    cpi, core, un = fred("CPIAUCSL"), fred("PCEPILFE"), fred("UNRATE")
    spr = (d10 - d2).dropna()
    cpi_y, core_y = (cpi.pct_change(12) * 100).dropna(), (core.pct_change(12) * 100).dropna()
    return dict(dff=dff, d10=d10, spr=spr, cpi=cpi_y, core=core_y, un=un)


def macro_demo(end):
    rng = np.random.default_rng(3)
    d = pd.date_range(end=end, periods=40 * 31, freq="D")
    f = lambda base, vol: pd.Series(base + np.cumsum(rng.normal(0, vol, len(d))), d)
    dff = pd.Series(np.linspace(5.3, 3.6, len(d)), d); d10 = f(4.2, 0.02).clip(3, 5.5)
    d2 = (d10 - 0.3 + f(0, 0.01)); spr = d10 - d2
    cpi = pd.Series(np.linspace(3.2, 2.7, len(d)) + rng.normal(0, .05, len(d)), d)
    core = pd.Series(np.linspace(3.0, 2.6, len(d)) + rng.normal(0, .04, len(d)), d)
    un = pd.Series(np.linspace(3.9, 4.5, len(d)) + rng.normal(0, .03, len(d)), d)
    return dict(dff=dff, d10=d10, spr=spr, cpi=cpi, core=core, un=un)


def macro_pack(m):
    names = dict(dff="기준금리(실효 FFR, %)", d10="미 10년물(%)", spr="10Y-2Y 스프레드(%p)",
                 cpi="CPI 전년비(%)", core="근원 PCE 전년비(%)", un="실업률(%)")
    out = {}
    for k, s in m.items():
        dates, vals = monthly(s)
        out[k] = dict(name=names[k], dates=dates, values=vals, last=vals[-1],
                      chg3m=round(vals[-1] - vals[-4], 2) if len(vals) > 4 else 0)
    return out


# ------------------------------ 예측 ------------------------------
HOR = 2 * TD


def simulate(hist_soxx, rets, mu_ann, reg_const, n_paths=200, seed=11):
    rng = np.random.default_rng(seed)
    rets = rets - rets.mean()
    mu_d = (1 + mu_ann) ** (1 / TD) - 1
    block, nb = 5, HOR // 5 + 1
    warm = hist_soxx.values[-60:]
    res = {"plain": [], "macro": [], "bh": []}
    rgfull = np.full(60 + HOR, reg_const)
    for _ in range(n_paths):
        starts = rng.integers(0, len(rets) - block, nb)
        rr = np.concatenate([rets[s:s + block] for s in starts])[:HOR] + mu_d
        px = warm[-1] * np.cumprod(1 + rr)
        full = pd.Series(np.concatenate([warm, px]))
        rl = np.clip(np.concatenate([[0], 3 * rr - EXPENSE / TD]), -0.95, None)
        rs = np.clip(np.concatenate([[0], -3 * rr - EXPENSE / TD]), -0.95, None)
        for key, rg in (("plain", None), ("macro", rgfull)):
            tg = targets(full, rg)[59:]
            res[key].append(backtest(tg, rl, rs, P)[0])
        res["bh"].append(np.concatenate([[1], px / warm[-1]]))
    return {k: np.array(v) for k, v in res.items()}


def split_ret(eq):
    mid = len(eq) // 2
    return round(float(eq[mid] / eq[0] - 1) * 100, 2), round(float(eq[-1] / eq[mid] - 1) * 100, 2)


def macro_review(macro, idx, reg, sc, comp):
    t1, t0 = idx[-1], idx[-TD - 1]
    rows = []
    names = dict(dff="기준금리(%)", d10="미 10년물(%)", spr="10Y-2Y(%p)", cpi="CPI 전년비(%)", core="근원PCE 전년비(%)", un="실업률(%)")
    for k, n in names.items():
        s = macro[k]; a, b = float(s.asof(t0)), float(s.asof(t1))
        rows.append(dict(name=n, then=round(a, 2), now=round(b, 2), chg=round(b - a, 2)))
    last = reg[-TD:]
    share = dict(위험선호=round(float((last == 1).mean()) * 100), 중립=round(float((last == 0).mean()) * 100),
                 위험회피=round(float((last == -1).mean()) * 100))
    return dict(rows=rows, share=share, now=int(reg[-1]), score=int(sc[-1]), comp=comp)


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--demo", action="store_true")
    a = ap.parse_args()
    mode = "demo"
    if not a.demo:
        try:
            px = live_prices(); macro = macro_live(); mode = "live"
        except Exception as e:
            print("실데이터 수집 실패:", e, file=sys.stderr); sys.exit(1)
    if mode == "demo":
        end = pd.Timestamp(dt.date.today()).normalize()
        px = demo_prices(end); macro = macro_demo(end)

    soxx = px["SOXX"]
    ind = pd.DataFrame({"close": soxx, "rsi": rsi(soxx, P["rsi_n"])})
    ind["mid"], ind["up"], ind["lo"] = bollinger(soxx, P["bb_n"], P["bb_k"])
    reg, sc, comp = regime_series(macro, soxx.index)
    tg_plain, tg_macro = targets(soxx), targets(soxx, reg)

    w = HOR + 3
    sub = px.iloc[-w:]
    rl, rs = sub["SOXL"].pct_change().fillna(0).values, sub["SOXS"].pct_change().fillna(0).values
    dates = [d.strftime("%Y-%m-%d") for d in sub.index]
    eq_p, tr_p = backtest(tg_plain[-w:], rl, rs, P, dates, sub["SOXL"].values, sub["SOXS"].values, log=True)
    eq_m, tr_m = backtest(tg_macro[-w:], rl, rs, P, dates, sub["SOXL"].values, sub["SOXS"].values, log=True)
    bh = {k: (sub[k] / sub[k].iloc[0]).values for k in ["SOXL", "SOXS", "SOXX"]}
    rnd = lambda v: [round(float(x), 4) for x in v]
    curves = {"RSI·BB": eq_p, "RSI·BB+거시": eq_m, "SOXL 보유": bh["SOXL"], "SOXS 보유": bh["SOXS"], "SOXX 보유": bh["SOXX"]}
    st = {}
    for k, e in curves.items():
        d = stats(e); d["y_prev"], d["y_last"] = split_ret(e); st[k] = d
    win = lambda t: round(100 * np.mean([x["ret"] > 0 for x in t]), 1) if t else 0
    bt = dict(dates=dates, curves={k: rnd(v) for k, v in curves.items()}, regime=[int(x) for x in reg[-w:]],
              stats=st, trades={"RSI·BB": tr_p, "RSI·BB+거시": tr_m}, win={"RSI·BB": win(tr_p), "RSI·BB+거시": win(tr_m)})

    hist_ret = soxx.pct_change().dropna().values[-TD * 2:]
    scen = {"약세": (-0.20, -1), "기본": (0.10, int(reg[-1])), "강세": (0.35, 1)}
    fut = pd.bdate_range(start=soxx.index[-1] + pd.Timedelta(days=1), periods=HOR)
    fc = dict(dates=["기준일"] + [d.strftime("%Y-%m-%d") for d in fut], scen={}, assumptions=dict(
        sigma_ann=round(float(hist_ret.std() * np.sqrt(TD) * 100), 1), paths=200,
        mu={k: v[0] for k, v in scen.items()}, regime={k: v[1] for k, v in scen.items()}))
    pc = lambda x, q: rnd(np.percentile(x, q, axis=0))
    for name, (mu, rc) in scen.items():
        res = simulate(soxx, hist_ret, mu, rc)
        entry = dict(mu=mu * 100, regime=rc, soxx_p50=pc(res["bh"], 50), strat={})
        for key, label in (("plain", "RSI·BB"), ("macro", "RSI·BB+거시")):
            E = res[key]; fin = E[:, -1] - 1
            entry["strat"][label] = dict(p10=pc(E, 10), p50=pc(E, 50), p90=pc(E, 90), stats=dict(
                median=round(float(np.median(fin)) * 100, 1), y1=round(float(np.median(E[:, TD]) - 1) * 100, 1),
                p10=round(float(np.percentile(fin, 10)) * 100, 1), p90=round(float(np.percentile(fin, 90)) * 100, 1),
                win=round(float((fin > 0).mean()) * 100, 1),
                mdd_med=round(float(np.median([mdd(e) for e in E])) * 100, 1)))
        entry["soxx_med"] = round(float(np.median(res["bh"][:, -1] - 1)) * 100, 1)
        fc["scen"][name] = entry

    tail = ind.tail(TD)
    cur = int(tg_macro[-1])
    out = dict(meta=dict(mode=mode, generated=dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
                         last_date=soxx.index[-1].strftime("%Y-%m-%d"), params=P),
               macro=macro_pack(macro), review=macro_review(macro, soxx.index, reg, sc, comp),
               ind=dict(dates=[d.strftime("%Y-%m-%d") for d in tail.index],
                        **{k: [None if pd.isna(v) else round(float(v), 2) for v in tail[k]] for k in tail.columns},
                        rsi_last=round(float(tail["rsi"].iloc[-1]), 1),
                        signal={1: "SOXL 보유", -1: "SOXS 보유", 0: "현금"}[cur],
                        signal_plain={1: "SOXL 보유", -1: "SOXS 보유", 0: "현금"}[int(tg_plain[-1])]),
               backtest=bt, forecast=fc)
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        f.write("window.RESULTS = " + json.dumps(out, ensure_ascii=False) + ";\n")
    print("saved", OUT, "mode =", mode)


if __name__ == "__main__":
    main()
