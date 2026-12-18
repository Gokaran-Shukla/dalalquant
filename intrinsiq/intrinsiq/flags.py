"""Company health flags: forensic accounting + quality + market checks -> GREEN / AMBER / RED.

Every check returns {id, group, label, value, threshold, status: green|red|amber|na, why}.
Checks with missing data return status "na" and are ignored in the verdict, so the
module never fails on thin data.  All thresholds are documented and editable.

Scores implemented
  Piotroski F-score (0-9)            Piotroski (2000)
  Altman Z''-score (emerging mkts)   Altman (2005)   6.56 X1 + 3.26 X2 + 6.72 X3 + 1.05 X4 + 3.25
  Beneish M-score (8-variable)       Beneish (1999)  > -1.78 = likely manipulator
"""
from __future__ import annotations

import math

import numpy as np


def _h(f, k):
    v = f.get(k + "_history") or []
    v = [x for x in v if x is not None and isinstance(x, (int, float)) and math.isfinite(x)]
    if not v and isinstance(f.get(k), (int, float)):
        v = [f[k]]
    return v


def _flag(fid, group, label, value, status, threshold, why, weight=1.0):
    return {"id": fid, "group": group, "label": label, "value": value, "status": status,
            "threshold": threshold, "why": why, "weight": weight}


def piotroski(f):
    ni, cfo, ta = _h(f, "net_income"), _h(f, "cfo"), _h(f, "total_assets")
    ltd, ca, cl = _h(f, "long_term_debt"), _h(f, "current_assets"), _h(f, "current_liabilities")
    sh, gp, rev = _h(f, "shares"), _h(f, "gross_profit"), _h(f, "revenue")
    if len(ni) < 2 or len(ta) < 2:
        return None, []
    pts, det = 0, []

    def add(ok, txt):
        nonlocal pts
        if ok is None:
            det.append((txt, None))
            return
        pts += int(ok)
        det.append((txt, bool(ok)))

    roa = [n / a for n, a in zip(ni[-2:], ta[-2:]) if a]
    add(ni[-1] > 0, "positive net income")
    add(cfo[-1] > 0 if cfo else None, "positive operating cash flow")
    add(roa[-1] > roa[0] if len(roa) == 2 else None, "ROA improving")
    add(cfo[-1] > ni[-1] if cfo else None, "cash flow > net income (accruals)")
    add(ltd[-1] / ta[-1] <= ltd[-2] / ta[-2] if len(ltd) >= 2 else None, "leverage not rising")
    add(ca[-1] / cl[-1] > ca[-2] / cl[-2] if len(ca) >= 2 and len(cl) >= 2 and cl[-1] and cl[-2] else None, "current ratio improving")
    add(sh[-1] <= sh[-2] * 1.001 if len(sh) >= 2 else None, "no new shares issued")
    add(gp[-1] / rev[-1] > gp[-2] / rev[-2] if len(gp) >= 2 and len(rev) >= 2 else None, "gross margin improving")
    add(rev[-1] / ta[-1] > rev[-2] / ta[-2] if len(rev) >= 2 else None, "asset turnover improving")
    known = sum(1 for _, x in det if x is not None)
    return (pts if known >= 6 else None), det


def altman_z2(f):
    g = lambda k: f.get(k)
    ta, tl = g("total_assets"), g("total_liabilities")
    need = [ta, tl, g("current_assets"), g("current_liabilities"), g("retained_earnings"), g("ebit"), g("book_value")]
    if any(x is None for x in need) or not ta or not tl:
        return None
    x1 = (g("current_assets") - g("current_liabilities")) / ta
    x2 = g("retained_earnings") / ta
    x3 = g("ebit") / ta
    x4 = g("book_value") / tl
    return 6.56 * x1 + 3.26 * x2 + 6.72 * x3 + 1.05 * x4 + 3.25


def beneish_m(f):
    H = {k: _h(f, k) for k in ("receivables", "revenue", "gross_profit", "current_assets", "ppe", "total_assets",
                               "da", "sga", "net_income", "cfo", "total_liabilities")}
    if any(len(v) < 2 for v in H.values()):
        return None
    try:
        r, rp = H["revenue"][-1], H["revenue"][-2]
        dsri = (H["receivables"][-1] / r) / (H["receivables"][-2] / rp)
        gmi = (H["gross_profit"][-2] / rp) / (H["gross_profit"][-1] / r)
        aq = lambda i: 1 - (H["current_assets"][i] + H["ppe"][i]) / H["total_assets"][i]
        aqi = aq(-1) / aq(-2)
        sgi = r / rp
        dep = lambda i: H["da"][i] / (H["da"][i] + H["ppe"][i])
        depi = dep(-2) / dep(-1)
        sgai = (H["sga"][-1] / r) / (H["sga"][-2] / rp)
        lvgi = (H["total_liabilities"][-1] / H["total_assets"][-1]) / (H["total_liabilities"][-2] / H["total_assets"][-2])
        tata = (H["net_income"][-1] - H["cfo"][-1]) / H["total_assets"][-1]
        m = (-4.84 + 0.92 * dsri + 0.528 * gmi + 0.404 * aqi + 0.892 * sgi + 0.115 * depi - 0.172 * sgai
             + 4.679 * tata - 0.327 * lvgi)
        return m if math.isfinite(m) else None
    except (ZeroDivisionError, TypeError):
        return None


def cagr(v, years=None):
    v = [x for x in v if x is not None]
    if len(v) < 2 or v[0] <= 0 or v[-1] <= 0:
        return None
    n = years or (len(v) - 1)
    return (v[-1] / v[0]) ** (1 / n) - 1


def company_flags(data: dict, valuation: dict | None = None, ke: float | None = None) -> dict:
    f = data.get("fundamentals") or {}
    st = data.get("settings") or {}
    fin = bool(st.get("financial"))
    out = []

    # ---- growth
    rv = _h(f, "revenue")
    g = cagr(rv[-4:]) if len(rv) >= 3 else None
    out.append(_flag("rev_growth", "Growth", "Revenue growth (CAGR)", g,
                     "na" if g is None else "green" if g >= 0.10 else "red" if g < 0 else "amber",
                     "green >= 10%/yr, red < 0", "Sustained sales growth is the root of value creation."))
    ni = _h(f, "net_income")
    gp = cagr(ni[-4:]) if len(ni) >= 3 else None
    out.append(_flag("profit_growth", "Growth", "Profit growth (CAGR)", gp,
                     "na" if gp is None else "green" if gp >= 0.12 else "red" if gp < 0 else "amber",
                     "green >= 12%/yr, red < 0", "Profits should grow at least as fast as sales."))
    loss_years = sum(1 for x in ni[-5:] if x < 0)
    out.append(_flag("losses", "Profitability", "Loss-making years (last 5)", loss_years if ni else None,
                     "na" if not ni else "green" if loss_years == 0 else "red" if loss_years >= 2 else "amber",
                     "green 0, red >= 2", "Repeated losses destroy book value.", 1.5))

    # ---- profitability vs cost of capital
    roe = None
    if f.get("book_value") and ni:
        roe = ni[-1] / f["book_value"] if f["book_value"] > 0 else None
    k = ke if ke is not None else 0.13
    out.append(_flag("roe", "Profitability", "Return on equity vs cost of equity", roe,
                     "na" if roe is None else "green" if roe >= max(0.15, k) else "red" if roe < k - 0.03 else "amber",
                     f"green >= max(15%, ke={k:.1%}), red < ke - 3%",
                     "A company earning less than its cost of equity destroys value as it grows.", 1.5))
    eb, rvl = _h(f, "ebitda"), rv
    if len(eb) >= 3 and len(rvl) >= 3 and not fin:
        m_now, m_old = eb[-1] / rvl[-1], eb[-3] / rvl[-3]
        d = m_now - m_old
        out.append(_flag("margin_trend", "Profitability", "EBITDA margin change (2 yrs)", d,
                         "green" if d > 0.01 else "red" if d < -0.03 else "amber", "red if margin fell > 3 pts",
                         "Falling margins signal pricing pressure or rising costs."))

    # ---- cash quality
    fc = _h(f, "fcff") or _h(f, "fcf")
    if fc and ni and not fin:
        n = min(len(fc), len(ni), 5)
        conv = sum(fc[-n:]) / sum(ni[-n:]) if sum(ni[-n:]) > 0 else None
        out.append(_flag("cash_conversion", "Earnings quality", f"Free cash flow / net profit ({n} yrs)", conv,
                         "na" if conv is None else "green" if conv >= 0.8 else "red" if conv < 0.4 else "amber",
                         "green >= 80%, red < 40%",
                         "Profits that never turn into cash are the classic sign of aggressive accounting.", 1.5))
        neg = sum(1 for x in fc[-5:] if x < 0)
        out.append(_flag("fcf_negative", "Earnings quality", "Negative free-cash-flow years (last 5)", neg,
                         "green" if neg == 0 else "red" if neg >= 3 else "amber", "red >= 3", "Chronic cash burn needs outside funding."))

    # ---- balance sheet
    debt, bv, cash = f.get("total_debt"), f.get("book_value"), f.get("cash", 0) or 0
    if debt is not None and bv and bv > 0 and not fin:
        de = (debt - cash) / bv
        out.append(_flag("net_debt_equity", "Balance sheet", "Net debt / equity", de,
                         "green" if de < 0.3 else "red" if de > 1.5 else "amber", "green < 0.3, red > 1.5",
                         "High leverage magnifies every downturn.", 1.5))
    ebit, intr = f.get("ebit"), f.get("interest_expense")
    if ebit is not None and intr:
        cov = ebit / abs(intr)
        out.append(_flag("interest_cover", "Balance sheet", "Interest coverage (EBIT / interest)", cov,
                         "green" if cov >= 5 else "red" if cov < 2 else "amber", "green >= 5x, red < 2x",
                         "Below 2x a small profit dip can threaten debt service.", 1.5))
    sh = _h(f, "shares")
    if len(sh) >= 2 and sh[0] > 0:
        dil = (sh[-1] / sh[0]) ** (1 / (len(sh) - 1)) - 1
        out.append(_flag("dilution", "Shareholders", "Share count growth per year", dil,
                         "green" if dil <= 0.005 else "red" if dil > 0.05 else "amber", "red > 5%/yr",
                         "Issuing shares dilutes existing owners."))
    pl = f.get("pledge_pct")
    if pl is not None:
        out.append(_flag("pledge", "Shareholders", "Promoter shares pledged", pl / 100 if pl > 1 else pl,
                         "green" if pl == 0 else "red" if (pl / 100 if pl > 1 else pl) > 0.2 else "amber",
                         "red > 20% of promoter holding", "Pledged shares can be sold by lenders in a fall - forced selling risk.", 1.5))
    pay = None
    if f.get("dividends") and ni and ni[-1] > 0:
        pay = f["dividends"] / ni[-1]
        out.append(_flag("payout", "Shareholders", "Dividend payout ratio", pay,
                         "red" if pay > 1.0 else "green" if 0.15 <= pay <= 0.7 else "amber", "red > 100%",
                         "Paying more than you earn is unsustainable."))

    # ---- forensic scores
    F, det = piotroski(f)
    if F is not None:
        out.append(_flag("piotroski", "Forensic", "Piotroski F-score (0-9)", F,
                         "green" if F >= 7 else "red" if F <= 3 else "amber", "green >= 7, red <= 3",
                         "; ".join(f"{'+' if x else '-'} {t}" for t, x in det if x is not None), 1.5))
    Z = None if fin else altman_z2(f)
    if Z is not None:
        out.append(_flag("altman", "Forensic", "Altman Z''-score (emerging markets)", Z,
                         "green" if Z > 5.85 else "red" if Z < 4.35 else "amber", "safe > 5.85, distress < 4.35",
                         "Bankruptcy-risk score built from liquidity, retained earnings, profitability and leverage.", 1.5))
    Mb = None if fin else beneish_m(f)
    if Mb is not None:
        out.append(_flag("beneish", "Forensic", "Beneish M-score", Mb,
                         "red" if Mb > -1.78 else "green" if Mb < -2.22 else "amber", "red > -1.78 (possible manipulation)",
                         "Eight-ratio model that caught earnings manipulators in Beneish's sample.", 1.5))

    # ---- market behaviour
    bars = data.get("bars") or []
    if len(bars) >= 200:
        c = np.array([float(b["c"]) for b in bars])
        sma200 = c[-200:].mean()
        out.append(_flag("trend", "Market", "Price vs 200-day average", c[-1] / sma200 - 1,
                         "green" if c[-1] > sma200 * 1.02 else "red" if c[-1] < sma200 * 0.95 else "amber",
                         "green above, red > 5% below", "Long-term trend; stocks below it tend to keep under-performing."))
        r = np.diff(np.log(c[-253:]))
        vol = float(r.std() * math.sqrt(252))
        out.append(_flag("volatility", "Market", "Annualised volatility", vol,
                         "green" if vol < 0.30 else "red" if vol > 0.55 else "amber", "red > 55%", "Very volatile stocks need smaller positions."))
        peak = np.maximum.accumulate(c[-253:])
        dd = float((c[-253:] / peak - 1).min())
        out.append(_flag("drawdown", "Market", "Worst fall in last year", dd,
                         "green" if dd > -0.20 else "red" if dd < -0.45 else "amber", "red worse than -45%", "Deep drawdowns signal stress or crowded exits."))
        v = np.array([float(b.get("v") or 0) for b in bars[-20:]])
        if v.max() > 0:
            tv = float((v * c[-20:]).mean())
            unit = st.get("unit_rupees", 1.0)
            tv_cr = tv * unit / 1e7
            out.append(_flag("liquidity", "Market", "Average daily traded value (Rs crore)", tv_cr,
                             "green" if tv_cr >= 10 else "red" if tv_cr < 1 else "amber", "red < Rs 1 cr/day",
                             "Illiquid stocks are hard to exit and easy to manipulate."))

    # ---- valuation
    if valuation and valuation.get("ok"):
        pu, po = valuation["probabilities"]["p_undervalued_by_mos"], valuation["probabilities"]["p_overvalued_by_mos"]
        out.append(_flag("valuation", "Valuation", "P(undervalued) - P(overvalued)", pu - po,
                         "green" if pu >= 0.6 else "red" if po >= 0.6 else "amber", "green P(under) >= 60%, red P(over) >= 60%",
                         "From the Monte-Carlo intrinsic value ensemble.", 1.5))

    known = [x for x in out if x["status"] in ("green", "red", "amber") and x["group"] != "Valuation"]
    W = sum(x["weight"] for x in known) or 1.0
    score = 100 * sum(x["weight"] * {"green": 1.0, "amber": 0.5, "red": 0.0}[x["status"]] for x in known) / W
    reds = [x for x in known if x["status"] == "red"]
    severe = [x for x in reds if x["id"] in ("beneish", "altman", "interest_cover", "pledge", "losses", "cash_conversion")]
    if len(known) < 4:
        verdict = "INSUFFICIENT DATA"
    elif severe or score < 40 or len(reds) >= 4:
        verdict = "RED"
    elif score >= 68 and len(reds) <= 1:
        verdict = "GREEN"
    else:
        verdict = "AMBER"
    return {"verdict": verdict, "score": score, "n_checks": len(known),
            "n_green": sum(x["status"] == "green" for x in known), "n_red": len(reds),
            "n_amber": sum(x["status"] == "amber" for x in known),
            "severe": [x["label"] for x in severe], "checks": out}


# ====================================================================== irrational-move detector
def _sadf_path(y: np.ndarray, r0: int) -> np.ndarray:
    """Dickey-Fuller t-statistics of  dy_t = a + rho*y_{t-1} + e  on expanding windows [0, k], k >= r0.
    O(n) using cumulative sums.  y: (..., n) array (vectorised over leading axes)."""
    x = y[..., :-1]
    d = np.diff(y, axis=-1)
    S = lambda z: np.cumsum(z, axis=-1)
    n = S(np.ones_like(x))
    sx, sd, sxx, sxd, sdd = S(x), S(d), S(x * x), S(x * d), S(d * d)
    vx = sxx - sx * sx / n
    rho = (sxd - sx * sd / n) / np.where(vx > 0, vx, np.nan)
    a = (sd - rho * sx) / n
    sse = sdd - a * sd - rho * sxd
    s2 = sse / np.clip(n - 2, 1, None)
    t = rho / np.sqrt(np.clip(s2, 1e-300, None) / np.where(vx > 0, vx, np.nan))
    return t[..., r0:]


def sadf_test(logp: np.ndarray, sims: int = 400, seed: int = 0) -> dict:
    """Phillips-Wu-Yu (2011) sup-ADF test for explosive (bubble) behaviour.  Right-tailed.
    Critical values are simulated under a random-walk null of the same length."""
    n = len(logp)
    r0 = max(20, int(0.1 * n))
    stat_path = _sadf_path(logp[None, :], r0)[0]
    stat = float(np.nanmax(stat_path))
    rng = np.random.default_rng(seed)
    sim = np.cumsum(rng.standard_normal((sims, n)), axis=1)
    null = np.nanmax(_sadf_path(sim, r0), axis=1)
    cv = {k: float(np.quantile(null, q)) for k, q in (("90", 0.90), ("95", 0.95), ("99", 0.99))}
    recent = float(np.nanmax(stat_path[-21:]))
    return {"stat": stat, "recent_stat": recent, "cv": cv, "p_value": float(np.mean(null >= stat)),
            "explosive_now": bool(recent > cv["95"]), "window_days": n}


def irrationality(data: dict, valuation: dict | None = None, ttm_profit_growth: float | None = None) -> dict:
    bars = data.get("bars") or []
    if len(bars) < 260:
        return {"verdict": "INSUFFICIENT DATA", "checks": []}
    c = np.array([float(b["c"]) for b in bars])
    h = np.array([float(b.get("h") or b["c"]) for b in bars])
    lo = np.array([float(b.get("l") or b["c"]) for b in bars])
    v = np.array([float(b.get("v") or 0) for b in bars])
    lp = np.log(c)
    r = np.diff(lp)
    out = []
    up_pts, dn_pts = 0.0, 0.0

    def add(fid, label, value, status, threshold, why, direction=0, pts=1.0):
        nonlocal up_pts, dn_pts
        out.append({"id": fid, "label": label, "value": value, "status": status, "threshold": threshold, "why": why,
                    "direction": direction})
        if status == "red":
            if direction > 0:
                up_pts += pts
            elif direction < 0:
                dn_pts += pts

    # 1. explosive-root test on the last 2 years.  An explosive root is sign-symmetric, so the
    #    direction (bubble vs crash) is taken from the sign of the last 3 months' move.
    w = lp[-504:]
    sd = sadf_test(w)
    dirn = 1 if lp[-1] >= lp[-64] else -1
    sd["direction"] = "up (bubble)" if dirn > 0 else "down (crash)"
    add("sadf", "Explosive-price test (SADF, last 2 yrs)", sd["recent_stat"],
        "red" if sd["explosive_now"] else "amber" if sd["recent_stat"] > sd["cv"]["90"] else "green",
        f"red if > 95% critical value {sd['cv']['95']:.2f}",
        "Price changing faster than exponentially - the statistical signature of a bubble or a crash "
        "(Phillips, Wu & Yu 2011). Direction: " + sd["direction"] + ".", dirn, 2.0)

    # 2. size of recent moves vs the stock's own volatility (robust, pre-move window)
    base = r[-273:-21]
    sig = 1.4826 * np.median(np.abs(base - np.median(base))) or base.std()
    for k, lab in ((5, "1-week"), (21, "1-month"), (63, "3-month")):
        z = (lp[-1] - lp[-1 - k]) / (sig * math.sqrt(k))
        add(f"z{k}", f"{lab} move in own-volatility units", float(z),
            "red" if abs(z) > 3.5 else "amber" if abs(z) > 2.5 else "green", "red if |z| > 3.5",
            "A 3.5-sigma move happens < 1 in 2,000 times by chance.", int(np.sign(z)))

    # 3. circuit streaks (NSE price bands 5 / 10 / 20 %)
    band = (data.get("settings") or {}).get("price_band")
    rets = c[1:] / c[:-1] - 1
    bands = [band] if band else [0.05, 0.10, 0.20]
    uc = dc = 0
    for b in bands:
        hit_u = (rets >= b - 0.002) & (np.abs(h[1:] - c[1:]) / c[1:] < 0.002)
        hit_d = (rets <= -b + 0.002) & (np.abs(lo[1:] - c[1:]) / c[1:] < 0.002)
        uc = max(uc, int(hit_u[-21:].sum()))
        dc = max(dc, int(hit_d[-21:].sum()))
    add("upper_circuits", "Upper-circuit closes (last 21 days)", uc,
        "red" if uc >= 3 else "amber" if uc >= 1 else "green", "red >= 3",
        "Repeated upper circuits with no sellers is the classic operator / pump pattern in Indian small caps.", +1, 2.0)
    add("lower_circuits", "Lower-circuit closes (last 21 days)", dc,
        "red" if dc >= 3 else "amber" if dc >= 1 else "green", "red >= 3",
        "Repeated lower circuits trap holders - no buyers at any price.", -1, 2.0)

    # 4. volume surge
    if v.max() > 0:
        vr = v[-10:].mean() / max(v[-130:-10].mean(), 1e-9)
        mv = float(np.sign(lp[-1] - lp[-11]))
        add("volume", "Volume last 2 weeks vs prior 6 months", float(vr),
            "red" if vr > 4 else "amber" if vr > 2 else "green", "red > 4x",
            "Huge volume with a big price move = new money chasing (or fleeing) the stock.", int(mv), 1.0)

    # 5. distance above 200-DMA
    s200 = c[-200:].mean()
    gap = c[-1] / s200 - 1
    add("stretch", "Distance from 200-day average", float(gap),
        "red" if abs(gap) > 0.6 else "amber" if abs(gap) > 0.35 else "green", "red if > 60% away",
        "Prices rarely stay this far from their long-run trend.", int(np.sign(gap)))

    # 6. fundamentals: price vs intrinsic band and price-vs-profit divergence
    if valuation and valuation.get("ok"):
        ci = valuation["intrinsic_value"]["ci"]["95"]
        p = valuation["price"]
        st = "red" if p > ci[1] * 1.2 or p < ci[0] / 1.2 else "amber" if p > ci[1] or p < ci[0] else "green"
        add("iv_band", "Price vs 95% intrinsic-value band", p / valuation["intrinsic_value"]["median"] - 1, st,
            f"red if > 1.2 x upper ({ci[1]:.0f}) or < lower/1.2 ({ci[0]:.0f})",
            "No combination of plausible assumptions justifies this price.", 1 if p > ci[1] else -1, 2.0)
    if ttm_profit_growth is not None:
        r1y = c[-1] / c[-253] - 1
        div = r1y - ttm_profit_growth
        add("divergence", "1-yr price return minus profit growth", float(div),
            "red" if abs(div) > 1.0 else "amber" if abs(div) > 0.5 else "green", "red if gap > 100 pts",
            "Price racing ahead of (or collapsing far below) earnings.", int(np.sign(div)))

    # liquidity amplifies everything
    tv = float((v[-20:] * c[-20:]).mean()) / 1e7 if v.max() > 0 else None
    thin = tv is not None and tv < 2
    if tv is not None:
        add("thin", "Average traded value (Rs crore/day)", tv, "red" if tv < 1 else "amber" if tv < 5 else "green",
            "red < 1", "Thin stocks are easy to move with little money.", 0)

    lvl = lambda pts: "IRRATIONAL" if pts >= 4 or (pts >= 3 and thin) else "STRETCHED" if pts >= 2 else None
    up, dn = lvl(up_pts), lvl(dn_pts)
    if up and (not dn or up_pts >= dn_pts):
        verdict = "EUPHORIA - " + up
    elif dn:
        verdict = "PANIC - " + dn
    else:
        verdict = "NORMAL"
    return {"verdict": verdict, "up_points": up_pts, "down_points": dn_pts, "thin_liquidity": thin,
            "sadf": sd, "checks": out}
