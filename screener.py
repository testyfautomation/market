import io, json, datetime as dt
import requests
import yfinance as yf, pandas as pd

LARGE = """ADANIENT ADANIPORTS APOLLOHOSP ASIANPAINT AXISBANK BAJAJ-AUTO BAJFINANCE BAJAJFINSV BEL
BHARTIARTL CIPLA COALINDIA DRREDDY EICHERMOT ETERNAL GRASIM HCLTECH HDFCBANK HDFCLIFE HINDALCO
HINDUNILVR ICICIBANK ITC INFY INDIGO JSWSTEEL JIOFIN KOTAKBANK LT M&M MARUTI MAXHEALTH NTPC NESTLEIND
ONGC POWERGRID RELIANCE SBILIFE SHRIRAMFIN SBIN SUNPHARMA TCS TATACONSUM TMPV TATASTEEL TECHM TITAN
TRENT ULTRACEMCO WIPRO""".split()
HORIZONS = {"1 day": 1, "7 days": 5, "1 month": 21, "3 months": 63, "1 year": 252}

def signals(c):  # True means the indicator says "up"
    avg = lambda n: c.rolling(n).mean()
    ema = lambda n: c.ewm(span=n, adjust=False).mean()
    d = c.diff()
    gain = d.clip(lower=0).ewm(alpha=1/14, adjust=False).mean()
    loss = (-d.clip(upper=0)).ewm(alpha=1/14, adjust=False).mean()
    macd = c.ewm(span=12, adjust=False).mean() - c.ewm(span=26, adjust=False).mean()
    return pd.DataFrame({
        "20/50 day average": avg(20) > avg(50),
        "50/200 day average": avg(50) > avg(200),
        "EMA 20/50/200 stacked up": (c > ema(20)) & (ema(20) > ema(50)) & (ema(50) > ema(200)),
        "RSI reversal (below 50)": 100 - 100 / (1 + gain / loss) < 50,
        "Bollinger reversal (below middle)": c < avg(20),
        "MACD": macd > macd.ewm(span=9, adjust=False).mean(),
        "6 month momentum": c > c.shift(126),
        "12 month momentum": c > c.shift(252),
    }).iloc[252:]

NAMES = {}

def nifty(name):  # official index list
    for base in ("https://www.niftyindices.com/IndexConstituent/", "https://nsearchives.nseindia.com/content/indices/"):
        try:
            r = requests.get(base + name + ".csv", headers={"User-Agent": "Mozilla/5.0"}, timeout=30)
            r.raise_for_status()
            df = pd.read_csv(io.StringIO(r.text))
            NAMES.update(dict(zip(df["Symbol"], df["Company Name"] if "Company Name" in df else df["Symbol"])))
            return list(df["Symbol"])
        except Exception as e:
            print(name, "list failed:", e)
    return []

def low_priced():  # under Rs 50, keeping the most traded
    syms = [x + ".NS" for x in nifty("ind_niftytotalmarket_list")]
    if not syms:
        return []
    d = yf.download(syms, period="1mo", progress=False)
    price, value = d["Close"].ffill().iloc[-1], (d["Close"] * d["Volume"]).median()
    return [x[:-3] for x in value[price < 50].sort_values(ascending=False).index[:50]]

def load(symbols):
    data = {}
    for s in symbols:
        try:
            c = yf.Ticker(s + ".NS").history(period="10y")["Close"].dropna()
            c.index = c.index.date
            if len(c) > 600:  # skip stocks with too little history
                data[s] = (c, signals(c))
        except Exception as e:
            print(s, "failed:", e)
    return data

GROUPS = {"Large cap": lambda: nifty("ind_nifty50list") or LARGE,
          "Mid cap": lambda: nifty("ind_niftymidcap50list"),
          "Small cap": lambda: nifty("ind_niftysmallcap50list"),
          "Low price (under ₹50)": low_priced}
out = {"updated": str(dt.date.today()), "groups": {}}

for group, symbols in GROUPS.items():
    try:
        data = load(symbols())
        if len(data) < 10:
            print(group, "skipped: only", len(data), "stocks")
            continue
        days = sorted(set().union(*[set(c.index) for c, _ in data.values()]))
        split = days[int(len(days) * 0.7)]  # choose on older data, test on newer data
        horizons = {}
        for label, n in HORIZONS.items():
            frames = []
            for c, sig in data.values():
                f = sig.copy()
                f["fwd"] = (c.shift(-n) / c - 1).reindex(f.index)
                f["end"] = pd.Series(c.index, index=c.index).shift(-n).reindex(f.index)
                frames.append(f.dropna())
            pool = pd.concat(frames)
            train, test = pool[pool["end"] < split], pool[pool.index >= split]
            names = [k for k in pool.columns if k not in ("fwd", "end")]
            accuracy = lambda f, k: float((f[k].astype(bool) == (f["fwd"] > 0)).mean() * 100)
            best = max(names, key=lambda k: accuracy(train, k))
            rows = []
            for s, (c, sig) in data.items():
                now = bool(sig[best].iloc[-1])
                fwd = c.shift(-n) / c - 1
                past = fwd.reindex(sig.index)[sig[best] == now].dropna()
                if len(past) < 100:
                    continue
                t = frames[list(data).index(s)]
                t = t[t.index >= split]
                if len(t):
                    ours = round(float((t[best].astype(bool) == (t["fwd"] > 0)).mean() * 100))
                    lazy = round(float((t["fwd"] > 0).mean() * 100))
                else:
                    ours = lazy = 0
                rows.append({"n": len(t), "ours": ours, "lazy": lazy, "name": s, "company": str(NAMES.get(s, "")), "price": round(float(c.iloc[-1]), 2),
                             "move": round(float(past.mean() * 100), 2),
                             "rose": round(float((past > 0).mean() * 100)),
                             "low": round(float(past.quantile(.2) * 100), 2),
                             "high": round(float(past.quantile(.8) * 100), 2),
                             "chart": [round(float(x), 1) for x in c.tail(250).iloc[::5]]})
            rows.sort(key=lambda r: r["move"], reverse=True)
            horizons[label] = {
                "indicator": best, "accuracy": round(accuracy(test, best), 1),
                "always_up": round(float((test["fwd"] > 0).mean() * 100), 1),
                "rows": rows}
        out["groups"][group] = {"split": str(split), "horizons": horizons}
    except Exception as e:
        print(group, "failed:", e)

if not out["groups"]:
    raise SystemExit("No stock data")
def strategies():
    """Compare buy-and-hold, a 200 DMA rule and a golden cross on past prices (long only)."""
    items = []
    cutoff = dt.date.today() - dt.timedelta(days=3652)  # last 10 years
    for name, symbol in [("Nifty 50", "^NSEI"), ("Bank Nifty", "^NSEBANK"), ("Reliance", "RELIANCE.NS"),
                         ("HDFC Bank", "HDFCBANK.NS"), ("ICICI Bank", "ICICIBANK.NS"),
                         ("SBI", "SBIN.NS"), ("TCS", "TCS.NS"), ("Infosys", "INFY.NS")]:
        try:
            c = yf.Ticker(symbol).history(period="max")["Close"].dropna()
            c.index = c.index.date
            if len(c) < 800:
                continue
            sma200, sma50 = c.rolling(200).mean(), c.rolling(50).mean()
            ret = c.pct_change().fillna(0)
            rules = {"Buy and hold": pd.Series(True, index=c.index),
                     "200 DMA trend rule": c > sma200,
                     "Golden cross (50/200)": sma50 > sma200}
            result = {}
            for rule, sig in rules.items():
                pos = sig.shift(1, fill_value=False).astype(float)  # act on the next day
                strat = ret * pos - pos.diff().abs().fillna(0) * 0.001  # 0.1% per switch
                keep = [d > cutoff for d in strat.index]
                strat, pos = strat[keep], pos[keep]
                eq = (1 + strat).cumprod() * 100
                years = (eq.index[-1] - eq.index[0]).days / 365.25
                result[rule] = {"total": round(float(eq.iloc[-1] - 100), 1),
                                "cagr": round(float((eq.iloc[-1] / 100) ** (1 / years) - 1) * 100, 1),
                                "maxdd": round(float((eq / eq.cummax() - 1).min()) * 100, 1),
                                "trades": int(((pos == 1) & (pos.shift(1, fill_value=0) == 0)).sum()),
                                "invested": round(float(pos.mean()) * 100),
                                "curve": [round(float(v), 1) for v in eq.iloc[::5]]}
            gc = rules["Golden cross (50/200)"]
            changed = gc[gc != gc.shift(1)].index[1:]
            items.append({"name": name, "price": round(float(c.iloc[-1]), 2),
                          "vs200": round(float((c.iloc[-1] / sma200.iloc[-1] - 1) * 100), 1),
                          "golden": bool(gc.iloc[-1]), "since": str(changed[-1]) if len(changed) else "",
                          "from": str(eq.index[0]), "rules": result})
        except Exception as e:
            print(name, "strategy failed:", e)
    return items

def nifty500():
    """The Nifty 500 list (symbol, company, industry) for the live price board."""
    for base in ("https://www.niftyindices.com/IndexConstituent/", "https://nsearchives.nseindia.com/content/indices/"):
        try:
            r = requests.get(base + "ind_nifty500list.csv", headers={"User-Agent": "Mozilla/5.0"}, timeout=30)
            r.raise_for_status()
            df = pd.read_csv(io.StringIO(r.text))
            return [{"s": str(a), "n": str(b), "i": str(c)} for a, b, c in zip(df["Symbol"], df["Company Name"], df["Industry"])]
        except Exception as e:
            print("nifty500 list failed:", e)
    return []

out["strategies"] = strategies()
out["nifty500"] = nifty500()
json.dump(out, open("screener.json", "w"))
