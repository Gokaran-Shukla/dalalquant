"""Seasonal (calendar) cycle analysis with honest statistics.

For a stock (and optionally its sector and its return in excess of a benchmark):
  * month-of-year mean / median return, % of years up, t-statistic;
  * Benjamini-Hochberg false-discovery control across the 12 months (testing 12 months
    at 5% would 'find' a cycle in pure noise 46% of the time without it);
  * Kruskal-Wallis test that months differ at all;
  * leave-one-year-out (LOYO) out-of-sample check: for every year, the seasonal profile is
    re-estimated WITHOUT that year and used to predict that year's months;
  * best accumulate window (strongest 2-3 consecutive months) and exit month;
  * guidance for the current month and the next two.
"""
from __future__ import annotations

import datetime as dt
import math

import numpy as np
from scipy import stats

MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def monthly_returns(bars: list) -> dict:
    """{(year, month): log return of that calendar month} from daily bars (last close of each month)."""
    last = {}
    for b in bars:
        d = str(b["t"])[:10]
        c = float(b["c"])
        if c > 0:
            last[(int(d[:4]), int(d[5:7]))] = c
    keys = sorted(last)
    out = {}
    for a, b in zip(keys[:-1], keys[1:]):
        if (b[0] * 12 + b[1]) - (a[0] * 12 + a[1]) == 1:
            out[b] = math.log(last[b] / last[a])
    return out


def bh_adjust(p: np.ndarray) -> np.ndarray:
    p = np.asarray(p, float)
    n = len(p)
    o = np.argsort(p)
    q = p[o] * n / (np.arange(n) + 1)
    q = np.minimum.accumulate(q[::-1])[::-1]
    out = np.empty(n)
    out[o] = np.clip(q, 0, 1)
    return out


def _profile(mr: dict, today: dt.date, label: str, drop_current=True) -> dict | None:
    if drop_current:
        mr = {k: v for k, v in mr.items() if (k[0], k[1]) != (today.year, today.month)}
    years = sorted({k[0] for k in mr})
    if len(years) < 4:
        return None
    by_m = [np.array([mr[(y, m)] for y in years if (y, m) in mr]) for m in range(1, 13)]
    rows, pv = [], []
    for m, x in enumerate(by_m, 1):
        if len(x) >= 3:
            t = stats.ttest_1samp(x, 0.0)
            p = float(t.pvalue)
            tt = float(t.statistic)
        else:
            p, tt = 1.0, 0.0
        pv.append(p)
        rows.append({"month": m, "name": MONTHS[m - 1], "n_years": int(len(x)),
                     "mean": float(np.mean(x)) if len(x) else None, "median": float(np.median(x)) if len(x) else None,
                     "pct_up": float(np.mean(x > 0)) if len(x) else None, "t": tt, "p": p,
                     "best": float(np.max(x)) if len(x) else None, "worst": float(np.min(x)) if len(x) else None})
    q = bh_adjust(np.array(pv))
    for r, qq in zip(rows, q):
        r["q_bh"] = float(qq)
        r["significant"] = bool(qq < 0.10 and r["n_years"] >= 5)
    groups = [x for x in by_m if len(x) >= 3]
    kw = stats.kruskal(*groups) if len(groups) >= 6 else None

    # leave-one-year-out: predict each month of year y with the mean of the same month in other years
    pred, act = [], []
    for y in years:
        for m in range(1, 13):
            if (y, m) not in mr:
                continue
            others = [mr[(yy, m)] for yy in years if yy != y and (yy, m) in mr]
            if len(others) >= 3:
                pred.append(np.mean(others))
                act.append(mr[(y, m)])
    pred, act = np.array(pred), np.array(act)
    oos = {}
    if len(pred) >= 24:
        oos["corr"] = float(np.corrcoef(pred, act)[0, 1])
        oos["sign_hit"] = float(np.mean(np.sign(pred) == np.sign(act)))
        oos["corr_p"] = float(stats.pearsonr(pred, act).pvalue)
        strong = np.abs(pred) > np.quantile(np.abs(pred), 0.66)
        oos["strong_month_hit"] = float(np.mean(np.sign(pred[strong]) == np.sign(act[strong]))) if strong.sum() >= 8 else None

    means = np.array([r["mean"] if r["mean"] is not None else 0.0 for r in rows])
    best_win = None
    for L in (2, 3):
        for s in range(12):
            idx = [(s + k) % 12 for k in range(L)]
            tot = float(means[idx].sum())
            if best_win is None or tot > best_win["sum"]:
                best_win = {"start": s + 1, "length": L, "months": [MONTHS[i] for i in idx], "sum": tot}
    worst_win = None
    for L in (2, 3):
        for s in range(12):
            idx = [(s + k) % 12 for k in range(L)]
            tot = float(means[idx].sum())
            if worst_win is None or tot < worst_win["sum"]:
                worst_win = {"start": s + 1, "length": L, "months": [MONTHS[i] for i in idx], "sum": tot}

    sig = [r for r in rows if r["significant"]]
    reliable = bool(sig) and oos.get("corr", 0) > 0.10 and oos.get("corr_p", 1) < 0.05
    weak = (not reliable) and oos.get("corr", 0) > 0.05 and oos.get("sign_hit", 0) > 0.55
    nxt = []
    for k in range(3):
        mm = (today.month - 1 + k) % 12
        r = rows[mm]
        nxt.append({"name": r["name"], "mean": r["mean"], "pct_up": r["pct_up"], "significant": r["significant"],
                    "when": "this month" if k == 0 else "next month" if k == 1 else "in 2 months"})
    return {"label": label, "years": [years[0], years[-1]], "n_years": len(years), "months": rows,
            "kruskal_p": float(kw.pvalue) if kw else None, "oos": oos, "best_window": best_win,
            "worst_window": worst_win, "reliable": reliable, "weak": weak, "next3": nxt,
            "significant_months": [r["name"] for r in sig]}


def _advice(P: dict) -> str:
    if P is None:
        return "Not enough history (need >= 4 full years)."
    bw, ww = P["best_window"], P["worst_window"]
    pre = MONTHS[(bw["start"] - 2) % 12]
    if P["reliable"]:
        head = (f"Reliable cycle over {P['n_years']} years (confirmed out-of-sample, LOYO corr "
                f"{P['oos']['corr']:+.2f}). Historically strongest: {'-'.join(bw['months'])} "
                f"({bw['sum']:+.1%} on average). Accumulate late {pre} / early {bw['months'][0]}; "
                f"consider trimming after {bw['months'][-1]}. Weakest: {'-'.join(ww['months'])} ({ww['sum']:+.1%}).")
    elif P["weak"]:
        head = (f"Weak seasonal tendency (not statistically confirmed): strongest {'-'.join(bw['months'])} "
                f"({bw['sum']:+.1%}), weakest {'-'.join(ww['months'])} ({ww['sum']:+.1%}). Use only as a tie-breaker.")
    else:
        head = (f"No reliable cycle: month-to-month differences over {P['n_years']} years are consistent with noise "
                f"(out-of-sample corr {P['oos'].get('corr', float('nan')):+.2f}). Do not time entries on the calendar.")
    now = P["next3"][0]
    if P["reliable"] or P["weak"]:
        head += (f" This month ({now['name']}) has averaged {now['mean']:+.1%} with {now['pct_up']:.0%} of years up"
                 f"{' (significant)' if now['significant'] else ''}.")
    return head


def seasonality(bars: list, sector_bars: list | None = None, benchmark_bars: list | None = None,
                today: dt.date | None = None) -> dict:
    today = today or (dt.date.fromisoformat(str(bars[-1]["t"])[:10]) if bars else dt.date.today())
    mr = monthly_returns(bars)
    out = {"stock": _profile(mr, today, "Stock")}
    if benchmark_bars:
        bm = monthly_returns(benchmark_bars)
        ex = {k: v - bm[k] for k, v in mr.items() if k in bm}
        out["excess"] = _profile(ex, today, "Stock minus NIFTY")
    if sector_bars:
        acc = {}
        for sb in sector_bars:
            for k, v in monthly_returns(sb).items():
                acc.setdefault(k, []).append(v)
        sec = {k: float(np.mean(v)) for k, v in acc.items() if len(v) >= max(2, len(sector_bars) // 3)}
        out["sector"] = _profile(sec, today, f"Sector ({len(sector_bars)} stocks)")
    for k in list(out):
        if out[k] is not None:
            out[k]["advice"] = _advice(out[k])
    best = next((out[k] for k in ("stock", "sector", "excess") if out.get(k) and out[k]["reliable"]), None)
    out["headline"] = best["advice"] if best else (out["stock"]["advice"] if out.get("stock") else "Not enough history.")
    out["verdict"] = "CYCLE" if best else ("WEAK" if out.get("stock") and out["stock"]["weak"] else "NO CYCLE")
    return out
