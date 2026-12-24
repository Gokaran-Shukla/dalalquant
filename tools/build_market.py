"""Builds market.json: one row of calculated numbers per NSE stock (returns, risk, trend), refreshed every trading evening.

  python tools/build_market.py OUTDIR            (needs git and internet; runs in .github/workflows/market-data.yml)

Closes come from two public archives of NSE's daily files, merged so that a session missing from one is taken from the
other, and are adjusted with NSE's own list of splits and bonuses. Only derived numbers are written, no price history.
"""
import datetime as dt, glob, json, os, subprocess, sys, tempfile, urllib.request
import numpy as np, pandas as pd

RAW = "https://raw.githubusercontent.com/"
ARTHA, BHAV = "devrajai/ArthaSaar", "tilak999/NSE-Data-bank"
SERIES = ["EQ", "BE", "BZ", "SM", "ST"]
KEEP = 420
# BSE Sensex from 21 Dec 2026 (Shriram Finance replaced Trent). Reviewed by BSE every June and December.
SENSEX = "ADANIPORTS ASIANPAINT AXISBANK BAJFINANCE BAJAJFINSV BEL BHARTIARTL ETERNAL HCLTECH HDFCBANK HINDUNILVR ICICIBANK INDIGO INFY ITC KOTAKBANK LT M&M MARUTI NTPC POWERGRID RELIANCE SBIN SHRIRAMFIN SUNPHARMA TATASTEEL TCS TECHM TITAN ULTRACEMCO".split()
IDX = {"nifty50": "Nifty 50", "next50": "Nifty Next 50", "mid150": "Nifty Midcap 150", "small250": "Nifty Smallcap 250", "bank": "Nifty Bank", "it": "Nifty IT"}
# terminal id -> file with daily closes
WORLD = {"^GSPC": "sp500", "^IXIC": "nasdaq", "^DJI": "dow", "^N225": "nikkei", "^HSI": "hangseng", "GC=F": "gold_futures", "SI=F": "silver_futures", "CL=F": "crude_wti", "BZ=F": "crude_brent", "NG=F": "natural_gas", "HG=F": "copper_futures", "ZC=F": "corn_futures", "INR=X": "usd_inr", "EURINR=X": "eur_inr", "GBPINR=X": "gbp_inr", "JPYINR=X": "jpy_inr", "DX-Y.NYB": "dollar_index", "^TNX": "us_10y_yield", "BTC-USD": "bitcoin", "ETH-USD": "ethereum"}


def clone(repo, patterns, to):
    run = lambda *a: subprocess.run(["git", *a], check=True, stdout=subprocess.DEVNULL)
    run("clone", "-q", "--depth", "1", "--filter=blob:none", "--no-checkout", f"https://github.com/{repo}", to)
    run("-C", to, "sparse-checkout", "init", "--no-cone")
    with open(f"{to}/.git/info/sparse-checkout", "w") as f:
        f.write("\n".join(patterns) + "\n")
    run("-C", to, "checkout", "-q")


def load_bhav(folder):
    out = []
    for f in glob.glob(f"{folder}/data/sec_bhavdata_full_*.csv"):
        try:
            d = pd.read_csv(f, skipinitialspace=True)
        except Exception:
            continue
        d.columns = d.columns.str.strip()
        if "CLOSE_PRICE" not in d or not len(d):
            continue
        d = d[d.SERIES.isin(SERIES)].copy()
        if len(d) < 500:
            continue
        d["d"] = pd.to_datetime(d.DATE1.iloc[0].strip(), format="%d-%b-%Y")  # holiday files repeat the previous session
        for c in ("CLOSE_PRICE", "HIGH_PRICE", "LOW_PRICE", "TTL_TRD_QNTY", "TURNOVER_LACS", "DELIV_PER"):
            d[c] = pd.to_numeric(d[c], errors="coerce")
        out.append(d[["SYMBOL", "d", "CLOSE_PRICE", "HIGH_PRICE", "LOW_PRICE", "TTL_TRD_QNTY", "TURNOVER_LACS", "DELIV_PER"]])
    d = pd.concat(out).drop_duplicates(["SYMBOL", "d"], keep="last")
    d.columns = ["s", "d", "c", "h", "l", "v", "to", "dl"]
    return d


def load_artha(folder, start):
    out = []
    for f in glob.glob(f"{folder}/data/stock_history/*_NS.parquet"):
        try:
            d = pd.read_parquet(f, columns=["date", "high", "low", "close", "volume"])
        except Exception:
            continue
        d["date"] = pd.to_datetime(d["date"]).dt.normalize()
        d = d[(d["date"] >= start) & d["close"].gt(0)].drop_duplicates("date", keep="last")
        if len(d):
            out.append(pd.DataFrame({"s": os.path.basename(f)[:-11], "d": d["date"], "c": d["close"], "h": d["high"], "l": d["low"], "v": d["volume"], "to": d["close"] * d["volume"] / 1e5, "dl": np.nan}))
    return pd.concat(out)


def rebase(bhav, artha):
    """The second archive sometimes holds prices already adjusted for a later split. Put them on the traded-price basis
    of the official files, using the ratio on the nearest earlier (else later) day that both archives have."""
    b = bhav[["s", "d", "c"]].drop_duplicates(["s", "d"], keep="last").rename(columns={"c": "bc"})
    a = artha.merge(b, on=["s", "d"], how="left").sort_values(["s", "d"])
    k = a.bc / a.c
    k = k.groupby(a.s).ffill().fillna(k.groupby(a.s).bfill()).fillna(1.0)
    k = k.where((k - 1).abs() > 0.02, 1.0)
    for c in ("c", "h", "l"):
        a[c] = a[c] * k
    return a.drop(columns="bc")


def sessions(d):
    """Real sessions only: a date counts when at least 800 stocks traded."""
    n = d[d.v > 0].groupby("d").s.nunique()
    return n[n >= 800].index


def factors(actions, sym):
    a = actions[actions.symbol == sym].dropna(subset=["factor"])
    a = a[(a.factor > 0) & (a.factor != 1)].drop_duplicates(["ex_date", "type"])
    return a.groupby("ex_date").factor.prod()


def adjust(c, fac):
    """Multiply prices before each ex-date by its factor. Skips an action that the price itself does not show."""
    k = pd.Series(1.0, index=c.index)
    ev = []
    for ex, f in fac.items():
        before = c.index < ex
        if not before.any() or before.all():
            continue
        r = c[~before].iloc[0] / c[before].iloc[-1]
        if abs(np.log(r / f)) < abs(np.log(r)):
            k[before] *= f
            ev.append((ex, f))
    r = (c * k).pct_change()
    for t in r[r.abs() > 0.30].index:  # not on the official list: demerger or data error, so neutralise and flag
        gap = c.index.get_loc(t)
        if (t - c.index[gap - 1]).days > 12:
            continue
        k[c.index < t] *= 1 + r[t]
        ev.append((t, round(1 + r[t], 3)))
    return k, ev


def rsi(c, n=14):
    x = c.diff().dropna()
    if len(x) < n * 4:
        return None
    up, dn = x.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean().iloc[-1], (-x.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean().iloc[-1]
    return 100 - 100 / (1 + up / dn) if dn > 0 else 100.0


def f4(x, n=4):
    return None if x is None or not np.isfinite(x) else round(float(x), n)


def row(g, cal, mkt, fac):
    """g: this stock's sessions. Returns are over calendar sessions, so gaps in one stock do not stretch the window."""
    g = g.set_index("d").sort_index()
    k, ev = adjust(g.c, fac)
    c, h, l = g.c * k, g.h * k, g.l * k
    last = c.index[-1]
    full = c.reindex(cal).ffill(limit=5)
    pos = cal.get_loc(last)
    ret = lambda n: c.iloc[-1] / full.iloc[pos - n] - 1 if pos >= n and np.isfinite(full.iloc[pos - n]) else None
    r = full.iloc[max(0, pos - 252):pos + 1].pct_change(fill_method=None)
    vol = lambda n: r.iloc[-n:].std() * np.sqrt(252) if r.iloc[-n:].count() >= 0.8 * n else None
    y = full.iloc[max(0, pos - 251):pos + 1].dropna()
    hy, ly = h[h.index >= y.index[0]], l[l.index >= y.index[0]]
    m = mkt.reindex(r.index)
    ok = r.notna() & m.notna()
    beta = r[ok].cov(m[ok]) / m[ok].var() if ok.sum() >= 120 else None
    sma = lambda n: c.iloc[-1] / full.iloc[pos - n + 1:pos + 1].mean() - 1 if pos >= n - 1 and full.iloc[pos - n + 1:pos + 1].count() >= 0.9 * n else None
    tr = ((h - l) / c).iloc[-20:].mean()
    wk = y.iloc[::-5][::-1]
    lo, hi = wk.min(), wk.max()
    return dict(px=f4(g.c.iloc[-1], 2), d=str(last)[:10], r1=f4(ret(1)), r5=f4(ret(5)), r21=f4(ret(21)), r63=f4(ret(63)), r126=f4(ret(126)), r252=f4(ret(252)),
                hi=f4(max(hy.max(), y.max()), 2), lo=f4(min(ly.min(), y.min()), 2), s50=f4(sma(50)), s200=f4(sma(200)), rsi=f4(rsi(y), 1),
                v20=f4(vol(20)), v60=f4(vol(60)), v252=f4(vol(252)), rg=f4(tr), dd=f4((y / y.cummax() - 1).min()), beta=f4(beta, 2),
                to=f4(g.to.iloc[-20:].mean() / 100, 2), dl=f4(g.dl.iloc[-20:].mean(), 1), vx=f4(g.v.iloc[-1] / g.v.iloc[-21:-1].mean(), 2) if len(g) > 21 and g.v.iloc[-21:-1].mean() > 0 else None,
                sp=[int(round((x - lo) / (hi - lo) * 99)) if hi > lo else 50 for x in wk], ev=[[str(t)[:10], f4(f, 3)] for t, f in ev if t >= y.index[0]] or None)


def build(bhav, artha, actions, members, names):
    actions = actions.copy()
    actions["ex_date"] = pd.to_datetime(actions.ex_date)
    d = pd.concat([bhav, rebase(bhav, artha)]).drop_duplicates(["s", "d"], keep="first")
    cal = sessions(d)[-KEEP:]
    d = d[d.d.isin(cal) & d.c.gt(0)]
    n50 = d[d.s.isin(members["nifty50"])].pivot(index="d", columns="s", values="c").reindex(cal)
    mr = n50.pct_change(fill_method=None)
    mkt = mr.where(mr.abs() < 0.2).mean(axis=1)
    rows = {}
    for s, g in d.groupby("s"):
        if s not in names or (cal[-1] - g.d.max()).days > 10 or len(g) < 2:
            continue
        rows[s] = dict(n=names[s], **row(g, cal, mkt, factors(actions, s)))
    return dict(date=str(cal[-1])[:10], built=dt.datetime.now(dt.timezone.utc).isoformat(timespec="minutes"), sessions=len(cal), idx=members, rows=rows)


def world(folder):
    out = {}
    for k, f in WORLD.items():
        try:
            d = pd.read_parquet(f"{folder}/data/macro/{f}.parquet", columns=["date", "close"]).dropna()
        except Exception:
            continue
        c = pd.Series(d.close.values * (100 if k == "JPYINR=X" else 1), index=pd.to_datetime(d["date"])).sort_index()
        c = c[~c.index.duplicated(keep="last")]
        if len(c) < 260:
            continue
        last, at = c.index[-1], lambda days: c[c.index <= last - pd.Timedelta(days=days)].iloc[-1]
        y0 = c[c.index < f"{last.year}-01-01"].iloc[-1]
        x = c.iloc[-1]
        out[k] = dict(d=str(last)[:10], v=f4(x), r1=f4(x / c.iloc[-2] - 1), w=f4(x / at(7) - 1), m=f4(x / at(30) - 1), y=f4(x / at(365) - 1), ytd=f4(x / y0 - 1), c=[float(f"{v:.5g}") for v in c.iloc[-60:]])
    return out


def get(url):
    with urllib.request.urlopen(url, timeout=60) as r:
        return r.read()


def main(out, bhav_dir=None, artha_dir=None):
    tmp = tempfile.mkdtemp()
    y = dt.date.today().year
    if not bhav_dir:
        bhav_dir = f"{tmp}/b"
        clone(BHAV, [f"data/*{k}.csv" for k in (y, y - 1, y - 2)], bhav_dir)
    if not artha_dir:
        artha_dir = f"{tmp}/a"
        clone(ARTHA, ["data/stock_history/", "data/corporate_actions/splits_bonuses.csv", "docs/indices.json", "docs/universe.json", "data/macro/"], artha_dir)
    actions = pd.read_csv(f"{artha_dir}/data/corporate_actions/splits_bonuses.csv")
    ix = {i["name"]: [c["symbol"] for c in i["constituents"]] for i in json.load(open(f"{artha_dir}/docs/indices.json"))["indices"]}
    members = {k: sorted(ix[v]) for k, v in IDX.items()}
    members["sensex"] = SENSEX
    for k, n in dict(nifty50=50, next50=50, mid150=150, small250=250, sensex=30, bank=14, it=10).items():
        assert abs(len(members[k]) - n) <= 4, (k, len(members[k]))
    names = {r["symbol"]: r["name"] for r in json.load(open(f"{artha_dir}/docs/universe.json"))["rows"]}
    b = load_bhav(bhav_dir)
    res = build(b, load_artha(artha_dir, b.d.max() - pd.Timedelta(days=700)), actions, members, names)
    res["world"] = world(artha_dir)
    assert len(res["rows"]) > 1800, len(res["rows"])
    missing = [s for s in members["nifty50"] + members["next50"] if s not in res["rows"]]
    assert len(missing) <= 3, missing
    os.makedirs(out, exist_ok=True)
    with open(f"{out}/market.json", "w") as f:
        json.dump(res, f, separators=(",", ":"))
    print(res["date"], len(res["rows"]), "stocks; missing from index lists:", [s for k in members for s in members[k] if s not in res["rows"]])


if __name__ == "__main__":
    main(*sys.argv[1:])
