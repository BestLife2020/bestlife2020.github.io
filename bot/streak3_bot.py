"""3일 연속 상승=매도 / 3일 연속 하락=매수 (1주) · 토스 API · 카카오 알림 · 엑셀 이력
BUY_ENABLED / SELL_ENABLED 가 true 일 때만 실제 주문합니다. 기본은 꺼짐(모니터링만)."""
import os, sys, json, datetime as dt, urllib.request, urllib.parse, urllib.error
from pathlib import Path
from zoneinfo import ZoneInfo
from openpyxl import Workbook, load_workbook
from top10 import top10

TOSS = "https://openapi.tossinvest.com"
KST, NY = ZoneInfo("Asia/Seoul"), ZoneInfo("America/New_York")

def load_env():
    path = Path(os.environ.get("ENV_FILE") or Path(__file__).with_name(".env")).expanduser()
    if not path.exists(): sys.exit(f".env 파일이 없습니다: {path}")
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1); os.environ[k.strip()] = v.split(" #")[0].strip().strip("\"'")
    return path.resolve().parent

def http(method, url, headers=None, body=None, form=None):
    headers = dict(headers or {}); data = None
    if body is not None: data = json.dumps(body).encode(); headers["Content-Type"] = "application/json"
    if form is not None: data = urllib.parse.urlencode(form).encode(); headers["Content-Type"] = "application/x-www-form-urlencoded"
    try:
        with urllib.request.urlopen(urllib.request.Request(url, data, headers, method=method), timeout=20) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"{url.split('?')[0]} -> {e.code} {e.read().decode(errors='replace')[:200]}")

def toss(method, path, token=None, acct=None, params=None, **kw):
    h = {}
    if token: h["Authorization"] = f"Bearer {token}"
    if acct: h["X-Tossinvest-Account"] = str(acct)
    return http(method, TOSS + path + ("?" + urllib.parse.urlencode(params) if params else ""), h, **kw)

def kakao_send(home, text):
    E = os.environ
    if not E.get("KAKAO_REST_KEY"): print("카카오 설정 없음: 전송 생략"); return
    tf = home / "kakao_token.json"
    saved = json.loads(tf.read_text()) if tf.exists() else {}
    refresh = saved.get("refresh_token") or E.get("KAKAO_REFRESH_TOKEN")
    form = {"grant_type": "refresh_token", "client_id": E["KAKAO_REST_KEY"], "refresh_token": refresh}
    if E.get("KAKAO_CLIENT_SECRET"): form["client_secret"] = E["KAKAO_CLIENT_SECRET"]
    res = http("POST", "https://kauth.kakao.com/oauth/token", form=form)
    # 카카오는 만료가 가까우면 새 refresh_token 을 주므로 저장
    tf.write_text(json.dumps({"refresh_token": res.get("refresh_token", refresh)}))
    url = E.get("PAGE_URL", "https://bestlife2020.github.io/streak3.html")
    chunks, cur = [], ""
    for line in text.split("\n"):
        if cur and len(cur) + len(line) + 1 > 190: chunks.append(cur); cur = ""
        cur = (cur + "\n" + line).strip()
    for c in chunks + [cur]:
        t = {"object_type": "text", "text": c[:200], "link": {"web_url": url, "mobile_web_url": url}}
        http("POST", "https://kapi.kakao.com/v2/api/talk/memo/default/send",
             {"Authorization": f"Bearer {res['access_token']}"}, form={"template_object": json.dumps(t, ensure_ascii=False)})

def save_excel(home, rows):
    path = home / "streak3_history.xlsx"
    head = ["실행시각", "종목", "기준일", "최근 종가", "신호", "보유수량", "조치", "주문가", "주문번호"]
    if path.exists(): wb = load_workbook(path)
    else:
        wb = Workbook(); wb.active.title = "이력"; wb.active.append(head)
        for i, w in enumerate([18, 8, 12, 34, 8, 10, 28, 10, 24]): wb.active.column_dimensions["ABCDEFGHI"[i]].width = w
    for r in rows: wb["이력"].append(r)
    try: wb.save(path)
    except PermissionError:  # 엑셀에서 열어 둔 경우
        wb.save(home / f"streak3_history_{dt.datetime.now():%Y%m%d_%H%M%S}.xlsx")

def signal(c, days):
    if len(c) < days + 1: return None
    c = c[-(days+1):]
    if all(b > a for a, b in zip(c, c[1:])): return "SELL"
    if all(b < a for a, b in zip(c, c[1:])): return "BUY"
    return None

def run(home):
    E = os.environ
    on = {s: E.get(f"{s}_ENABLED", "false").lower() == "true" for s in ("BUY", "SELL")}
    symbols = [s.strip().upper() for s in E.get("SYMBOLS", "").split(",") if s.strip()] or top10()[0]
    days, max_qty = int(E.get("DAYS", 3)), float(E.get("MAX_QTY", 10))
    max_buys, pct = int(E.get("MAX_BUYS_PER_RUN", 3)), float(E.get("LIMIT_PCT", 1.0))
    token = toss("POST", "/oauth2/token", form={"grant_type": "client_credentials",
                 "client_id": E["TOSS_CLIENT_ID"], "client_secret": E["TOSS_CLIENT_SECRET"]})["access_token"]
    want = E.get("TOSS_ACCOUNT_NO", "").replace("-", "")
    found = [a for a in toss("GET", "/api/v1/accounts", token)["result"]
             if not want or str(a["accountNo"]).replace("-", "") == want]
    if len(found) != 1: raise RuntimeError(f"계좌 일치 {len(found)}개: TOSS_ACCOUNT_NO 확인")
    acct = found[0]["accountSeq"]
    held = {i["symbol"]: float(i["quantity"]) for i in toss("GET", "/api/v1/holdings", token, acct)["result"]["items"]}
    sf = home / "streak3_state.json"
    state = json.loads(sf.read_text()) if sf.exists() else {}
    bought = state.setdefault("_bought", {})  # 봇이 산 수량. 10위 밖으로 밀려도 매도 신호는 계속 확인
    extras = [s for s, n in bought.items() if n > 0 and held.get(s, 0) >= 1 and s not in symbols]
    now = dt.datetime.now(KST); stamp = now.strftime("%Y-%m-%d %H:%M")
    et = now.astimezone(NY)
    last_ok = (et.date() if et.hour >= 17 else et.date() - dt.timedelta(days=1)).isoformat()
    rows, lines, buys = [], [], 0
    for s in symbols + extras:
        day, shown, side, action, price, oid = "-", "", None, "대기", "", ""
        try:
            cs = toss("GET", "/api/v1/candles", token, params={"symbol": s, "interval": "1d", "count": days+5})["result"]["candles"]
            cs = sorted((c for c in cs if c["timestamp"][:10] <= last_ok), key=lambda c: c["timestamp"])
            closes = [float(c["closePrice"]) for c in cs]
            if cs: day = cs[-1]["timestamp"][:10]
            shown = " > ".join(f"{x:g}" for x in closes[-(days+1):])
            side = signal(closes, days)
            if side:
                if side == "BUY" and s in extras: action = "10위 밖: 매도만 확인"
                elif not on[side]: action = "신호만(주문 꺼짐)"
                elif state.get(s) == day: action = "이미 주문한 신호"
                elif side == "BUY" and held.get(s, 0) + 1 > max_qty: action = "최대 보유 도달"
                elif side == "BUY" and buys >= max_buys: action = "1회 매수 한도 초과"
                elif side == "SELL" and float(toss("GET", "/api/v1/sellable-quantity", token, acct,
                        params={"symbol": s})["result"]["sellableQuantity"]) < 1: action = "매도 가능 주식 없음"
                else:
                    price = f"{closes[-1] * (1 + (pct if side == 'BUY' else -pct)/100):.2f}"
                    res = toss("POST", "/api/v1/orders", token, acct, body={"symbol": s, "side": side,
                        "orderType": "LIMIT", "timeInForce": "DAY", "quantity": "1", "price": price,
                        "clientOrderId": f"s3-{day}-{s}-{side}"})
                    oid = str((res.get("result") or {}).get("orderId", "")); action = "주문 접수"
                    state[s] = day; buys += side == "BUY"
                    bought[s] = max(0, bought.get(s, 0) + (1 if side == "BUY" else -1)); sf.write_text(json.dumps(state))
        except Exception as ex:
            action = f"오류: {ex}"[:200]
        label = {"BUY": "매수", "SELL": "매도"}.get(side, "-")
        rows.append([stamp, s, day, shown, label, held.get(s, 0), action, price, oid])
        print(s, label, action)
        if side or action.startswith("오류"): lines.append(f"{s} {label} {action[:60]}")
    save_excel(home, rows)
    mode = f"매수 {'ON' if on['BUY'] else 'OFF'} / 매도 {'ON' if on['SELL'] else 'OFF'}"
    kakao_send(home, f"[3일매매] {stamp}\n{mode}\n점검 {len(symbols) + len(extras)}종목\n" + ("\n".join(lines) or "신호 없음"))

def main():
    home = load_env()
    try: run(home)
    except Exception as ex:
        print("실패:", ex)
        try: kakao_send(home, f"[3일매매] 실행 실패\n{ex}"[:190])
        except Exception as k: print("카카오 실패:", k)
        sys.exit(1)

if __name__ == "__main__":
    main()
