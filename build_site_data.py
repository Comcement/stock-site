#!/usr/bin/env python3
"""個股重點網站資料產生器。
抓 FinMind 開放資料（原始來源：證交所、櫃買中心、公開資訊觀測站、各新聞網站），
算好技術訊號與 K 線統計區間，輸出 <out>/index.json 與 <out>/<代號>.json。

用法: python3 build_site_data.py [-o data] [代號 ...]
匿名每小時有請求上限（約 300 次，實測更少）；每檔約 8 次（含 3 天新聞）。
可設 FINMIND_TOKEN 環境變數提高額度；超過額度時每 5 分鐘重試（FM_NO_WAIT=1 則跳過）。
"""
import json, sys, os, time, math, datetime, statistics, urllib.request, urllib.error, urllib.parse

API = "https://api.finmindtrade.com/api/v4/data"
STOCKS = ["7769", "2330", "2454", "2317", "2308", "2382", "3231", "6669", "3661",
          "2303", "3711", "2345", "3017", "2376", "2357", "3008", "2603", "2412", "1216", "2912"]
NEWS_DAYS = 3

CACHE = os.environ.get("FM_CACHE", "/tmp/fm-cache")
TOKEN = os.environ.get("FINMIND_TOKEN", "")

class RateLimited(Exception):
    pass

def get(dataset, sid=None, start=None):
    """FinMind 查詢，當天結果快取在 CACHE，重跑不重抓。遇到 402（超過每小時額度）丟 RateLimited。"""
    q = {"dataset": dataset}
    if sid: q["data_id"] = sid
    if start: q["start_date"] = start
    key = f"{datetime.date.today()}_{dataset}_{sid}_{start}".replace("/", "_")
    path = os.path.join(CACHE, key + ".json")
    if os.path.exists(path):
        return json.load(open(path))
    url = API + "?" + urllib.parse.urlencode(q)
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {TOKEN}"} if TOKEN else {})
    for i in range(3):
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                j = json.load(r)
            if j.get("status") == 200:
                os.makedirs(CACHE, exist_ok=True); json.dump(j["data"], open(path, "w"))
                return j["data"]
            raise RuntimeError(j.get("msg"))
        except urllib.error.HTTPError as e:
            if e.code == 402: raise RateLimited()
            print("  retry", dataset, sid, e, file=sys.stderr); time.sleep(3 + 10 * i)
        except Exception as e:
            print("  retry", dataset, sid, e, file=sys.stderr); time.sleep(3 + 10 * i)
    return []

def pct(xs, p):
    xs = sorted(xs); k = (len(xs) - 1) * p; f = int(k); c = min(f + 1, len(xs) - 1)
    return xs[f] + (xs[c] - xs[f]) * (k - f)

def sma(a, n):
    return [None if i + 1 < n else sum(a[i + 1 - n:i + 1]) / n for i in range(len(a))]

def ema(a, n):
    k, out, e = 2 / (n + 1), [], None
    for x in a:
        e = x if e is None else x * k + e * (1 - k); out.append(e)
    return out

def rsi(c, n=14):
    g = l = 0
    for i in range(1, n + 1):
        d = c[i] - c[i - 1]; g += max(d, 0); l += max(-d, 0)
    g /= n; l /= n
    for i in range(n + 1, len(c)):
        d = c[i] - c[i - 1]; g = (g * (n - 1) + max(d, 0)) / n; l = (l * (n - 1) + max(-d, 0)) / n
    return 100 if l == 0 else 100 - 100 / (1 + g / l)

def kd(h, l, c, n=9):
    k = d = 50.0; ks = []
    for i in range(len(c)):
        lo, hi = min(l[max(0, i - n + 1):i + 1]), max(h[max(0, i - n + 1):i + 1])
        rsv = 50 if hi == lo else (c[i] - lo) / (hi - lo) * 100
        k = k * 2 / 3 + rsv / 3; d = d * 2 / 3 + k / 3; ks.append((k, d))
    return ks

def r2(x, n=2):
    return None if x is None else round(x, n)

def trading_days_after(d, n):
    out, cur = [], datetime.date.fromisoformat(d)
    while len(out) < n:
        cur += datetime.timedelta(days=1)
        if cur.weekday() < 5: out.append(cur.isoformat())
    return out

def signals(px, inst, months, pe):
    c = [r["close"] for r in px]; h = [r["max"] for r in px]; l = [r["min"] for r in px]; v = [r["Trading_Volume"] for r in px]
    ma5, ma20, ma60 = sma(c, 5), sma(c, 20), sma(c, 60)
    last = c[-1]; out = []
    def add(name, score, val, text): out.append({"name": name, "score": score, "value": val, "text": text})
    if ma60[-1]:
        if ma5[-1] > ma20[-1] > ma60[-1]: add("均線排列", 1, "多頭排列", "5 日 > 20 日 > 60 日均線，短中期趨勢向上")
        elif ma5[-1] < ma20[-1] < ma60[-1]: add("均線排列", -1, "空頭排列", "5 日 < 20 日 < 60 日均線，短中期趨勢向下")
        else: add("均線排列", 0, "糾結", "均線交錯，方向未明")
        d60 = (last / ma60[-1] - 1) * 100
        add("季線（60 日）", 1 if d60 > 0 else -1, f"{'站上' if d60 > 0 else '跌破'} {abs(d60):.1f}%",
            f"股價{'高於' if d60 > 0 else '低於'}季線 {ma60[-1]:,.1f}")
    e12, e26 = ema(c, 12), ema(c, 26); dif = [a - b for a, b in zip(e12, e26)]; sig = ema(dif, 9)
    hist = [a - b for a, b in zip(dif, sig)]
    if hist[-1] > 0: add("MACD", 1, "柱狀體翻紅" if hist[-2] <= 0 else ("紅柱放大" if hist[-1] > hist[-2] else "紅柱縮小"), "DIF 在訊號線之上，動能偏多")
    else: add("MACD", -1, "柱狀體翻綠" if hist[-2] > 0 else ("綠柱放大" if hist[-1] < hist[-2] else "綠柱縮小"), "DIF 在訊號線之下，動能偏空")
    k, d = kd(h, l, c)[-1]
    if k > 80: add("KD", 0, f"K {k:.0f}／D {d:.0f}", "高檔過熱區，追高要小心")
    elif k < 20: add("KD", 0, f"K {k:.0f}／D {d:.0f}", "低檔超賣區，可能出現反彈")
    else: add("KD", 1 if k > d else -1, f"K {k:.0f}／D {d:.0f}", "K 值在 D 值之上（黃金交叉側）" if k > d else "K 值在 D 值之下（死亡交叉側）")
    rv = rsi(c)
    add("RSI(14)", 0 if rv > 70 or rv < 30 else (1 if rv >= 50 else -1), f"{rv:.0f}",
        "超過 70，短線過熱" if rv > 70 else "低於 30，短線超賣" if rv < 30 else ("50 以上，買方較強" if rv >= 50 else "50 以下，賣方較強"))
    av = sum(v[-21:-1]) / 20; vr = v[-1] / av if av else 1; up = c[-1] >= c[-2]
    add("成交量", (1 if up else -1) if vr > 1.3 else 0, f"{vr:.1f} 倍均量",
        f"量增{'價漲' if up else '價跌'}" if vr > 1.3 else "量能正常" if vr > 0.7 else "量縮觀望")
    if inst:
        days = sorted({r["date"] for r in inst})[-5:]
        net = sum(r["buy"] - r["sell"] for r in inst if r["date"] in days and r["name"] in ("Foreign_Investor", "Investment_Trust", "Dealer_self", "Dealer_Hedging"))
        lots = net / 1000
        add("三大法人（近 5 日）", 1 if lots > 0 else -1 if lots < 0 else 0, f"{'買超' if lots >= 0 else '賣超'} {abs(lots):,.0f} 張",
            "外資、投信、自營商合計")
    if len(months) >= 15:
        r3 = sum(x[1] for x in months[-3:]); p3 = sum(x[1] for x in months[-15:-12])
        y = (r3 / p3 - 1) * 100 if p3 else 0
        add("營收動能", 1 if y > 5 else -1 if y < -5 else 0, f"近 3 月年增 {y:+.1f}%", "與去年同期相比")
    if pe and pe.get("now"):
        n = pe["now"]
        add("本益比位置", 1 if n < pe["p25"] else -1 if n > pe["p75"] else 0, f"{n:.1f} 倍",
            f"歷史區間 {pe['p25']:.1f}～{pe['p75']:.1f}（25%～75%）" + ("，偏便宜" if n < pe["p25"] else "，偏貴" if n > pe["p75"] else "，合理"))
    hi52, lo52 = max(h[-250:]), min(l[-250:])
    pos = (last - lo52) / (hi52 - lo52) * 100 if hi52 > lo52 else 50
    add("52 週位置", 0, f"{pos:.0f}%", f"52 週高 {hi52:,.0f}／低 {lo52:,.0f}")
    total = sum(s["score"] for s in out)
    status = "偏多" if total >= 3 else "偏空" if total <= -3 else "中性"
    ind = {"ma5": [r2(x) for x in ma5], "ma20": [r2(x) for x in ma20], "ma60": [r2(x) for x in ma60]}
    return out, total, status, ind

def forecast(px, n=20):
    c = [r["close"] for r in px]
    lr = [math.log(c[i] / c[i - 1]) for i in range(len(c) - 120, len(c))]
    sd = statistics.pstdev(lr)
    y = [math.log(x) for x in c[-60:]]; xs = list(range(60)); mx = sum(xs) / 60; my = sum(y) / 60
    slope = sum((a - mx) * (b - my) for a, b in zip(xs, y)) / sum((a - mx) ** 2 for a in xs)
    dates = trading_days_after(px[-1]["date"], n); last = c[-1]; out = []
    for i, d in enumerate(dates, 1):
        s = sd * math.sqrt(i)
        out.append({"t": d, "trend": round(last * math.exp(slope * i), 2), "mid": last,
                    "u1": round(last * math.exp(s), 2), "l1": round(last * math.exp(-s), 2),
                    "u2": round(last * math.exp(2 * s), 2), "l2": round(last * math.exp(-2 * s), 2)})
    return {"days": n, "dailyVol": round(sd * 100, 2), "trendPerDay": round(slope * 100, 3), "path": out}

def build(sid, info, today):
    rev = get("TaiwanStockMonthRevenue", sid, today.replace(year=today.year - 3, day=1).isoformat())
    fs = get("TaiwanStockFinancialStatements", sid, today.replace(year=today.year - 4).isoformat())
    per = get("TaiwanStockPER", sid, today.replace(year=today.year - 5).isoformat())
    px = get("TaiwanStockPrice", sid, (today - datetime.timedelta(days=560)).isoformat())
    inst = get("TaiwanStockInstitutionalInvestorsBuySell", sid, (today - datetime.timedelta(days=14)).isoformat())
    months = sorted({(r["revenue_year"], r["revenue_month"]): r["revenue"] for r in rev}.items())
    months = [[f"{y}-{m:02d}", v] for (y, m), v in months]
    q = {}
    for r in fs: q.setdefault(r["date"], {})[r["type"]] = r["value"]
    quarters = []
    for d in sorted(q):
        v = q[d]; ni = v.get("EquityAttributableToOwnersOfParent", v.get("IncomeAfterTaxes"))
        if v.get("Revenue") and ni is not None and v.get("EPS") is not None:
            quarters.append({"q": d[:7], "rev": v["Revenue"], "ni": ni, "eps": v["EPS"], "gp": v.get("GrossProfit"), "op": v.get("OperatingIncome")})
    px = [r for r in px if r.get("close") and r.get("Trading_Volume")]
    pes = [r["PER"] for r in per if r.get("PER", 0) > 0]
    if not (months and quarters and pes and len(px) > 130):
        print("  skip", sid, file=sys.stderr); return None
    pe = {"from": per[0]["date"], "n": len(pes), "now": pes[-1], "min": min(pes), "p10": pct(pes, .1), "p25": pct(pes, .25),
          "med": statistics.median(pes), "p75": pct(pes, .75), "p90": pct(pes, .9), "max": max(pes)}
    yr = str(today.year); ype = [r["PER"] for r in per if r["date"][:4] == yr and r.get("PER", 0) > 0]
    pxy = [r for r in px if r["date"][:4] == yr]
    sig, score, status, ind = signals(px, inst, months, pe)
    keep = 250
    news = []
    d = today
    while len(news) < 200 and (today - d).days < NEWS_DAYS + 4:
        if d.weekday() < 5 or d == today:
            news += get("TaiwanStockNews", sid, d.isoformat())
        if len({n["date"][:10] for n in news}) >= NEWS_DAYS: break
        d -= datetime.timedelta(days=1)
    seen, clean = set(), []
    for n in sorted(news, key=lambda r: r["date"], reverse=True):
        t = n["title"].rsplit(" - ", 1)[0].strip()
        if "股市爆料同學會" in n["title"] or "個股概覽" in t or t in seen: continue
        seen.add(t); clean.append({"d": n["date"][:16], "t": t, "s": n.get("source", ""), "u": n["link"]})
    last = px[-1]; prev = px[-2]
    return {
        "id": sid, "name": info.get("stock_name", ""), "industry": info.get("industry_category", ""), "market": info.get("type", ""),
        "price": last["close"], "priceDate": last["date"], "chg": round(last["close"] - prev["close"], 2),
        "chgPct": round((last["close"] / prev["close"] - 1) * 100, 2),
        "ytd": {"year": yr, "hi": max(r["max"] for r in pxy), "lo": min(r["min"] for r in pxy), "open": pxy[0]["open"],
                "peMin": min(ype) if ype else None, "peMax": max(ype) if ype else None, "peAvg": sum(ype) / len(ype) if ype else None},
        "pbr": per[-1].get("PBR"), "dy": per[-1].get("dividend_yield"),
        "months": months, "quarters": quarters[-12:], "pe": pe,
        "ohlc": [[r["date"], r["open"], r["max"], r["min"], r["close"], r["Trading_Volume"]] for r in px[-keep:]],
        "ma": {k: v[-keep:] for k, v in ind.items()},
        "signals": sig, "score": score, "status": status, "forecast": forecast(px),
        "news": clean[:15],
    }

def main():
    args = sys.argv[1:]; out = "data"
    if "-o" in args:
        i = args.index("-o"); out = args[i + 1]; del args[i:i + 2]
    ids = args or STOCKS; today = datetime.date.today(); os.makedirs(out, exist_ok=True)
    info = {}
    for r in get("TaiwanStockInfo"):
        if r["stock_id"] not in info or (r.get("date") or "") > (info[r["stock_id"]].get("date") or ""): info[r["stock_id"]] = r
    idx, built = [], []
    for sid in ids:
        print("fetch", sid, file=sys.stderr)
        while True:
            try:
                s = build(sid, info.get(sid, {}), today); break
            except RateLimited:
                if os.environ.get("FM_NO_WAIT"): s = None; break
                print("  rate limited, waiting 5 min", file=sys.stderr); time.sleep(300)
        if s: built.append(s)
    for s in built:  # 同產業其他個股的新聞
        peers = [(p["name"], n) for p in built if p is not s and p["industry"] == s["industry"] for n in p["news"]]
        own = {n["t"] for n in s["news"]}
        s["industryNews"] = [dict(n, p=name) for name, n in sorted(peers, key=lambda x: x[1]["d"], reverse=True) if n["t"] not in own][:10]
        sid = s["id"]
        json.dump(s, open(os.path.join(out, f"{sid}.json"), "w"), ensure_ascii=False, separators=(",", ":"))
        idx.append({"id": sid, "name": s["name"], "industry": s["industry"], "price": s["price"], "chgPct": s["chgPct"], "status": s["status"]})
    json.dump({"built": datetime.datetime.now().isoformat(timespec="minutes"), "source": "FinMind 開放資料（證交所、櫃買中心、公開資訊觀測站、新聞彙整）",
               "stocks": idx}, open(os.path.join(out, "index.json"), "w"), ensure_ascii=False, separators=(",", ":"))
    print("wrote", len(idx), "stocks to", out, file=sys.stderr)

if __name__ == "__main__":
    main()
