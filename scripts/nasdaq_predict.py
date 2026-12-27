"""나스닥 시총 상위 10종목 상승률 예측 -> 엑셀 저장
실행:  pip install yfinance openpyxl pandas numpy
       python nasdaq_predict.py            (주가 다운로드 + 예측)
       python nasdaq_predict.py --offline  (뉴스 점수만)
투자 권유가 아닌 학습용 통계 모형입니다.
"""
import sys, datetime as dt, urllib.parse, urllib.request
import xml.etree.ElementTree as ET
import numpy as np, pandas as pd
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment

# 2026-12 하순 검색 기준. 순위는 출처마다 달라 수시 확인 필요
TICKERS = {"AAPL":"Apple","NVDA":"Nvidia","GOOGL":"Alphabet","MSFT":"Microsoft",
           "AMZN":"Amazon","SPCX":"SpaceX","TSLA":"Tesla","META":"Meta",
           "AVGO":"Broadcom","ANT":"Anthropic"}

# 테마 점수(-2 ~ +2): 뉴스를 보고 사람이 정한 값. 새 뉴스가 나오면 수정
THEMES = [  # 이름, 점수, 근거
 ("금리·통화정책", -1.0, "연준 12/9 0.25%p 인상(4.00~4.25%), 2027년 추가 인상 시사"),
 ("AI 반도체 수요", 1.5, "업계의 2027년 AI 인프라 수요 전망 견조"),
 ("칩 수출통제", -1.0, "수출통제 법안 의회 통과, 트럼프 서명 예고"),
 ("희토류", -1.0, "중국이 보복 예고, 희토류 수출제한 검토 보도"),
 ("미중 무역휴전", 0.5, "6개월 연장 보도(수출통제는 제외)"),
]
# 종목별 테마 노출도(0~1): 가정값        금리  AI  통제 희토류 휴전
EXPOSURE = {"AAPL":[0.5,0.3,0.2,0.7,0.8], "NVDA":[0.6,1.0,1.0,0.6,0.5],
 "GOOGL":[0.5,0.7,0.2,0.2,0.3], "MSFT":[0.5,0.7,0.2,0.2,0.2],
 "AMZN":[0.6,0.6,0.2,0.3,0.5], "SPCX":[0.8,0.4,0.1,0.5,0.1],
 "TSLA":[0.9,0.4,0.2,1.0,0.8], "META":[0.6,0.7,0.1,0.2,0.2],
 "AVGO":[0.6,1.0,0.8,0.6,0.5], "ANT":[0.9,1.0,0.2,0.2,0.1]}
COMPANY = {  # 종목 고유 뉴스 점수
 "AAPL":(1.0,"자사주 매입 확대, 올해 강세"), "NVDA":(0.5,"SpaceX 칩 구매설 호재 / S&P 신용등급 1단계 하향"),
 "GOOGL":(0,"개별 뉴스 미확인"), "MSFT":(0,"개별 뉴스 미확인"), "AMZN":(0,"개별 뉴스 미확인"),
 "SPCX":(1.5,"Starship 성공, 목표가 상향"), "TSLA":(1.0,"Cybercab 첫 개인 인도"),
 "META":(0,"개별 뉴스 미확인"), "AVGO":(0.5,"12/23 반등, 개별 재료 제한적"),
 "ANT":(0.5,"애널리스트 강세 / 고평가·공매도 경고")}

POS = ["surge","jump","beat","upgrade","record","rally","raises","strong","soar"]
NEG = ["fall","drop","miss","downgrade","ban","lawsuit","probe","cut","plunge","slump"]

def headlines(t):
    q = urllib.parse.quote(f"{TICKERS[t]} stock when:7d")
    url = f"https://news.google.com/rss/search?q={q}&hl=en-US&gl=US&ceid=US:en"
    try:
        with urllib.request.urlopen(url, timeout=15) as r:
            return [i.findtext("title","") for i in ET.fromstring(r.read()).findall(".//item")][:20]
    except Exception:
        return []

def headline_score(titles):
    p = sum(any(w in x.lower() for w in POS) for x in titles)
    n = sum(any(w in x.lower() for w in NEG) for x in titles)
    return round((p-n)/(p+n), 2) if p+n else 0.0

def features(close, market):
    r = close.pct_change()
    f = pd.DataFrame({"m5":close.pct_change(5), "m20":close.pct_change(20),
                      "m60":close.pct_change(60), "vol":r.rolling(20).std()})
    up, dn = r.clip(lower=0).rolling(14).mean(), (-r.clip(upper=0)).rolling(14).mean()
    f["rsi"] = up/(up+dn)
    for c in market:  # 나스닥, 반도체(SOXX), 희토류(REMX), 10년금리
        f[c] = market[c].reindex(close.index).ffill().pct_change(20)
    return f

def ridge(X, y, x, lam=10.0):
    mu, sd = X.mean(0), X.std(0) + 1e-9
    Z, z = (X-mu)/sd, (x-mu)/sd
    b = np.linalg.solve(Z.T@Z + lam*np.eye(Z.shape[1]), Z.T@(y-y.mean()))
    return float(y.mean() + z@b)

def forecast(close, market, h):
    """h거래일 뒤 수익률(%), 과거 방향 적중률, 상승만 찍었을 때 적중률"""
    close = close.dropna()
    f = features(close, market)
    y = close.shift(-h)/close - 1
    data = f.assign(y=y).dropna()
    if len(data) < 150:
        return None, None, None
    X, Y = data.drop(columns="y").values, data["y"].values
    hit, base = [], []
    for i in range(max(100, len(data)-250), len(data), h):  # 걸어가기 검증
        tr = i-h+1   # 그 시점에 결과를 알 수 있는 데이터만 사용
        if tr < 80: continue
        p = ridge(X[:tr], Y[:tr], X[i])
        hit.append((p > 0) == (Y[i] > 0)); base.append(Y[i] > 0)
    last = f.iloc[-1].values
    if np.isnan(last).any():
        return None, None, None
    return ridge(X, Y, last)*100, np.mean(hit), np.mean(base)

def load_prices():
    import yfinance as yf
    mk = {"NDX":"^IXIC", "SOXX":"SOXX", "REMX":"REMX", "TNX":"^TNX"}
    raw = yf.download(list(TICKERS)+list(mk.values()), period="5y",
                      auto_adjust=True, progress=False)["Close"]
    market = {k: raw[v].dropna() for k, v in mk.items() if v in raw and raw[v].notna().any()}
    return raw, market

def style(ws, widths):
    for row in ws.iter_rows():
        for c in row:
            c.font = Font(name="Arial", bold=c.row==1, color="FFFFFF" if c.row==1 else c.font.color)
            c.alignment = Alignment(vertical="center", wrap_text=True)
    for c in ws[1]: c.fill = PatternFill("solid", fgColor="1F4E78")
    for k, w in widths.items(): ws.column_dimensions[k].width = w
    ws.freeze_panes = "B2"

def main(offline=False):
    raw, market = (None, {}) if offline else load_prices()
    if not offline and not any(t in raw and raw[t].notna().any() for t in TICKERS):
        sys.exit("주가를 받지 못했습니다. 인터넷 연결을 확인하거나 --offline 으로 실행하세요.")
    wb = Workbook()
    s = wb.active; s.title = "요약"
    s.append(["티커","기업","통계예측 1주(%)","통계예측 1개월(%)","방향 적중률(1개월)",
              "상승만 찍기 적중률","뉴스점수","뉴스 조정(%p)","종합 1개월(%)","순위","비고"])
    th = wb.create_sheet("테마점수"); th.append(["테마","점수(-2~+2)","근거"])
    for t in THEMES: th.append(list(t))
    ex = wb.create_sheet("종목노출도")
    ex.append(["티커"]+[t[0] for t in THEMES]+["고유뉴스 점수","고유뉴스 근거","헤드라인 점수(-1~1)"])
    nw = wb.create_sheet("헤드라인"); nw.append(["티커","최근 7일 뉴스 제목"])
    st = wb.create_sheet("설정"); st.append(["항목","값","설명"])
    st.append(["뉴스 반영계수",0.8,"뉴스점수 1점당 1개월 수익률 조정(%p). 검증되지 않은 가정값"])
    st.append(["작성일",dt.date.today().isoformat(),"파란 글씨는 수정 가능한 입력값"])
    n = len(TICKERS)
    for r, t in enumerate(TICKERS, start=2):
        titles = [] if offline else headlines(t)
        for x in titles:
            nw.append([t, x]); nw.cell(nw.max_row, 2).data_type = "s"
        ex.append([t]+EXPOSURE[t]+[COMPANY[t][0], COMPANY[t][1], headline_score(titles)])
        w = m = hit = base = None; note = "오프라인: 주가 미반영"
        if not offline:
            close = raw[t] if t in raw else pd.Series(dtype=float)
            w = forecast(close, market, 5)[0]
            m, hit, base = forecast(close, market, 20)
            note = "" if m is not None else "상장기간 짧거나 데이터 부족"
            if hit is not None and hit <= base: note = "적중률이 단순추정 이하: 신뢰 낮음"
        theme = "+".join(f"테마점수!$B${i+2}*종목노출도!{'BCDEF'[i]}{r}" for i in range(len(THEMES)))
        s.append([t, TICKERS[t],
                  None if w is None else round(w,2), None if m is None else round(m,2),
                  None if hit is None else float(hit), None if base is None else float(base),
                  f"={theme}+종목노출도!G{r}+종목노출도!I{r}",
                  f"=G{r}*설정!$B$2",
                  f'=IF(ISNUMBER(D{r}),D{r}+H{r},"-")',
                  f"=RANK(I{r},$I$2:$I${n+1})" if m is not None else f'="뉴스 "&RANK(G{r},$G$2:$G${n+1})&"위"',
                  note])
    style(s, dict(A=8,B=12,C=16,D=18,E=18,F=18,G=11,H=15,I=15,J=11,K=34))
    style(th, dict(A=18,B=14,C=60))
    style(ex, dict(A=8,B=15,C=16,D=13,E=10,F=15,G=15,H=48,I=20))
    style(nw, dict(A=8,B=100)); style(st, dict(A=16,B=14,C=65))
    for row in s.iter_rows(min_row=2):
        for i in (2,3,7,8): row[i].number_format = "0.00"
        for i in (4,5): row[i].number_format = "0%"
        row[6].number_format = "0.00"
    blue = Font(name="Arial", color="0000FF")
    for rng in (th["B2:B6"], ex["B2:G11"], st["B2:B2"]):
        for row in rng:
            for c in row: c.font = blue
    out = "nasdaq10_news.xlsx" if offline else f"nasdaq10_forecast_{dt.date.today():%Y%m%d}.xlsx"
    wb.save(out); print("저장:", out)

if __name__ == "__main__":
    main("--offline" in sys.argv)
