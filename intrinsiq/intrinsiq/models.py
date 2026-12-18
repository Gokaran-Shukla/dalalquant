"""Intrinsic-value models, vectorised over Monte-Carlo draws.

Each model takes a parameter dict ``p`` whose entries are scalars or numpy
arrays of equal length (one element per draw) and returns value per share
(numpy array, NaN where the model is not applicable for that draw).

Guards (robustness):
* discount rate must exceed terminal growth by MIN_SPREAD, else NaN;
* cash-flow models need a positive normalised base flow, else NaN;
* negative equity values are kept (they are information) but values are
  floored at 0 before going to log space in the ensemble.
"""
from __future__ import annotations

import numpy as np

MIN_SPREAD = 0.01


def _a(x):
    return np.asarray(x, dtype=float)


def cost_of_equity(p):
    return _a(p["rf"]) + _a(p["beta"]) * _a(p["erp"]) + _a(p.get("crp", 0.0))


def wacc(p):
    if p.get("wacc_override") is not None:
        return _a(p["wacc_override"])
    ke = cost_of_equity(p)
    E = p["price"] * p["shares"]
    D = p.get("total_debt", 0.0)
    w = E / (E + D) if E + D > 0 else 1.0
    return w * ke + (1 - w) * _a(p["kd"]) * (1 - p["tax"])


def growth_path(g1, gT, n1, n2):
    """n1 years at g1, then linear fade to gT over n2 years."""
    g1, gT = _a(g1), _a(gT)
    path = [g1] * n1
    for j in range(1, n2 + 1):
        path.append(g1 + (gT - g1) * j / n2)
    return path


def pv_stream(cf0, path, r, gT, return_tv_share=False):
    cf0, r, gT = _a(cf0), _a(r), _a(gT)
    shape = np.broadcast(cf0, r, gT, *path).shape
    cf = np.broadcast_to(cf0, shape).astype(float).copy()
    pv = np.zeros(shape)
    disc = np.ones(shape)
    for g in path:
        cf = cf * (1 + g)
        disc = disc * (1 + r)
        pv = pv + cf / disc
    spread = r - gT
    tv = np.where(spread >= MIN_SPREAD, cf * (1 + gT) / np.where(spread > 0, spread, np.nan) / disc, np.nan)
    tot = pv + tv
    bad = (spread < MIN_SPREAD) | ~(np.broadcast_to(cf0, shape) > 0)
    tot = np.where(bad, np.nan, tot)
    if return_tv_share:
        return tot, np.where(bad, np.nan, tv / tot)
    return tot


def _cf(p, key):
    return _a(p[key]) * _a(p.get("cf_mult", 1.0))


# ---------------------------------------------------------------- DCF family
def dcf_fcff(p):
    path = growth_path(p["g1"], p["g_term"], p["n1"], p["n2"])
    ev = pv_stream(_cf(p, "fcff"), path, wacc(p), p["g_term"])
    return (ev - p.get("total_debt", 0) + p.get("cash", 0)) / p["shares"]


def dcf_fcfe(p):
    path = growth_path(p["g1"], p["g_term"], p["n1"], p["n2"])
    return pv_stream(_cf(p, "fcfe"), path, cost_of_equity(p), p["g_term"]) / p["shares"]


def ddm_gordon(p):
    ke, g = cost_of_equity(p), _a(p["g_term"])
    d0 = _cf(p, "dps")
    v = d0 * (1 + g) / (ke - g)
    return np.where((ke - g >= MIN_SPREAD) & (d0 > 0), v, np.nan)


def ddm_two_stage(p):
    path = growth_path(p["g1"], p["g_term"], p["n1"], p["n2"])
    return pv_stream(_cf(p, "dps"), path, cost_of_equity(p), p["g_term"])


def ddm_h_model(p):
    ke, gL, gS = cost_of_equity(p), _a(p["g_term"]), _a(p["g1"])
    H = (p["n1"] + p["n2"]) / 2.0
    d0 = _cf(p, "dps")
    v = d0 * ((1 + gL) + H * (gS - gL)) / (ke - gL)
    return np.where((ke - gL >= MIN_SPREAD) & (d0 > 0), v, np.nan)


# ---------------------------------------------------------------- accounting-based
def residual_income(p):
    """Edwards-Bell-Ohlson with ROE fading to ke+spread and persistence omega."""
    ke = cost_of_equity(p)
    B = np.broadcast_to(_a(p["bvps"]), np.broadcast(ke, _a(p["roe"])).shape).astype(float).copy()
    roe0, n1, n2 = _a(p["roe"]) * _a(p.get("cf_mult", 1.0)), p["n1"], p["n2"]
    roeT = ke + p["roe_term_spread"]
    b = 1 - np.clip(_a(p["payout"]), 0, 1)
    v = B.copy()
    disc = np.ones_like(B)
    ri = np.zeros_like(B)
    for t in range(1, n1 + n2 + 1):
        roe_t = roe0 if t <= n1 else roe0 + (roeT - roe0) * (t - n1) / n2
        ri = (roe_t - ke) * B
        disc = disc * (1 + ke)
        v = v + ri / disc
        B = B * (1 + roe_t * b)
    om = p["ri_persistence"]
    v = v + ri * om / (1 + ke - om) / disc
    return np.where((_a(p["bvps"]) > 0) & (ke > 0), v, np.nan)


def aeg_ohlson_juettner(p):
    ke, g = cost_of_equity(p), _a(p["g_term"])
    g1 = _a(p["g1"])
    eps1 = _a(p["eps_next"]) * _a(p.get("cf_mult", 1.0)) if "eps_next" in p else _cf(p, "eps") * (1 + g1)
    dps1 = _a(p["dps"]) * (1 + g1)
    eps2 = eps1 * (1 + g1)
    aeg2 = eps2 + ke * dps1 - (1 + ke) * eps1
    v = eps1 / ke + aeg2 / (ke * (ke - g))
    return np.where((ke - g >= MIN_SPREAD) & (eps1 > 0), v, np.nan)


def epv_greenwald(p):
    """Earnings power value: zero-growth value of normalised owner earnings."""
    t = p["tax"]
    if "ebit" in p:
        earn = _a(p["ebit"]) * (1 - t) + p.get("da", 0.0) - p.get("maintenance_capex", p.get("da", 0.0))
        earn = earn * _a(p.get("cf_mult", 1.0))
    else:
        earn = _cf(p, "fcff")
    w = wacc(p)
    ev = earn / w
    v = (ev - p.get("total_debt", 0) + p.get("cash", 0)) / p["shares"]
    return np.where((earn > 0) & (w > MIN_SPREAD), v, np.nan)


def graham_number(p):
    e, b = _cf(p, "eps"), _a(p["bvps"])
    return np.where((e > 0) & (b > 0), np.sqrt(22.5 * np.clip(e, 0, None) * np.clip(b, 0, None)), np.nan)


def graham_formula(p):
    e = _cf(p, "eps")
    g = np.clip(_a(p["g1"]) * 100, 0, 20)
    v = e * (8.5 + 2 * g) * 4.4 / (_a(p["aaa"]) * 100)
    return np.where(e > 0, v, np.nan)


def lynch_peg(p):
    e = _cf(p, "eps")
    dy = p["dps"] / p["price"]
    g = np.clip(_a(p["g1"]) * 100, 0, 25) + dy * 100
    return np.where((e > 0) & (g > 0), e * g, np.nan)


# ---------------------------------------------------------------- relative
def rel_pe(p):
    e = _cf(p, "eps")
    return np.where(e > 0, _a(p["pe_peer"]) * _a(p.get("mult_mult", 1.0)) * e, np.nan)


def rel_ev_ebitda(p):
    eb = _cf(p, "ebitda")
    ev = _a(p["ev_ebitda_peer"]) * _a(p.get("mult_mult", 1.0)) * eb
    return np.where(eb > 0, (ev - p.get("total_debt", 0) + p.get("cash", 0)) / p["shares"], np.nan)


def rel_pb(p):
    return np.where(_a(p["bvps"]) > 0, _a(p["pb_peer"]) * _a(p.get("mult_mult", 1.0)) * _a(p["bvps"]), np.nan)


def rel_ps(p):
    r = _cf(p, "revenue")
    return np.where(r > 0, _a(p["ps_peer"]) * _a(p.get("mult_mult", 1.0)) * r / p["shares"], np.nan)


def justified_pb(p):
    """Gordon model rewritten on book value: P/B = (ROE - g) / (ke - g)."""
    ke, g = cost_of_equity(p), _a(p["g_term"])
    roe = _a(p["roe"]) * _a(p.get("cf_mult", 1.0))
    v = _a(p["bvps"]) * (roe - g) / (ke - g)
    return np.where((ke - g >= MIN_SPREAD) & (_a(p["bvps"]) > 0) & (roe > g), v, np.nan)


# ---------------------------------------------------------------- asset-based
def book_value(p):
    return np.where(_a(p["bvps"]) > 0, _a(p["bvps"]), np.nan)


def tangible_book(p):
    v = (p["book_value"] - p.get("intangibles", 0.0)) / p["shares"]
    return np.where(_a(v) > 0, _a(v), np.nan)


# name: (function, required keys, family, structural error tau (log), prior weight, label)
MODELS = {
    "dcf_fcff":      (dcf_fcff, ["fcff"], "DCF", 0.25, 1.0, "DCF - free cash flow to firm (3-stage)"),
    "dcf_fcfe":      (dcf_fcfe, ["fcfe"], "DCF", 0.30, 0.8, "DCF - free cash flow to equity"),
    "ddm_gordon":    (ddm_gordon, ["dps"], "Dividend", 0.50, 0.3, "Dividend discount - Gordon"),
    "ddm_two_stage": (ddm_two_stage, ["dps"], "Dividend", 0.35, 0.5, "Dividend discount - multi-stage"),
    "ddm_h_model":   (ddm_h_model, ["dps"], "Dividend", 0.40, 0.4, "Dividend discount - H-model"),
    "justified_pb":  (justified_pb, ["bvps", "roe"], "Accounting", 0.30, 0.7, "Justified P/B (Gordon on book)"),
    "residual_income": (residual_income, ["bvps", "roe"], "Accounting", 0.25, 1.0, "Residual income (EBO)"),
    "aeg":           (aeg_ohlson_juettner, ["eps"], "Accounting", 0.35, 0.6, "Abnormal earnings growth (Ohlson-Juettner)"),
    "epv":           (epv_greenwald, [], "Earnings power", 0.30, 0.7, "Earnings power value (no growth)"),
    "graham_number": (graham_number, ["eps", "bvps"], "Heuristic", 0.45, 0.3, "Graham number"),
    "graham_formula": (graham_formula, ["eps"], "Heuristic", 0.45, 0.3, "Graham growth formula"),
    "lynch":         (lynch_peg, ["eps"], "Heuristic", 0.50, 0.2, "Lynch fair value (PEG = 1)"),
    "pe":            (rel_pe, ["eps", "pe_peer"], "Relative", 0.30, 0.8, "Peer P/E"),
    "ev_ebitda":     (rel_ev_ebitda, ["ebitda", "ev_ebitda_peer"], "Relative", 0.30, 0.8, "Peer EV/EBITDA"),
    "pb":            (rel_pb, ["bvps", "pb_peer"], "Relative", 0.40, 0.5, "Peer P/B"),
    "ps":            (rel_ps, ["revenue", "ps_peer"], "Relative", 0.50, 0.3, "Peer P/S"),
    "book":          (book_value, ["bvps"], "Asset", 0.60, 0.2, "Book value"),
    "tangible_book": (tangible_book, ["book_value"], "Asset", 0.60, 0.15, "Tangible book value"),
}


def applicable(name: str, p: dict) -> tuple[bool, str]:
    fn, req, *_ = MODELS[name]
    miss = [k for k in req if k not in p]
    if name == "epv" and "ebit" not in p and "fcff" not in p:
        miss.append("ebit or fcff")
    if miss:
        return False, "missing " + ", ".join(miss)
    if p.get("financial") and name in ("dcf_fcff", "dcf_fcfe", "epv", "ev_ebitda", "ps", "lynch"):
        return False, "bank / NBFC - cash flow and EV are not meaningful for lenders"
    if name.startswith("ddm"):
        if p.get("dps", 0) <= 0:
            return False, "no dividend"
        eps = p.get("eps", 0)
        if eps > 0 and p["dps"] / eps < 0.35:
            return False, f"payout {p['dps'] / eps:.0%} < 35% - dividends do not represent cash generation"
    if name in ("book", "tangible_book") and p.get("roe") is not None and p["roe"] > 0.12 and not p.get("financial"):
        return False, "high-ROE going concern - book value is a floor, not a fair value"
    return True, ""


def run_model(name, p):
    with np.errstate(all="ignore"):
        return np.asarray(MODELS[name][0](p), float)


def reverse_dcf_growth(p, lo=-0.3, hi=0.8):
    """Stage-1 growth the market price implies in the FCFF DCF (bisection; robust)."""
    if p.get("fcff", 0) <= 0:
        return None
    q = dict(p)
    q["cf_mult"] = 1.0

    def f(g):
        q["g1"] = g
        v = float(dcf_fcff(q))
        return v - p["price"] if np.isfinite(v) else np.nan

    a, b = lo, hi
    fa, fb = f(a), f(b)
    if not (np.isfinite(fa) and np.isfinite(fb)) or fa * fb > 0:
        return None
    for _ in range(80):
        m = (a + b) / 2
        fm = f(m)
        if not np.isfinite(fm):
            return None
        if fa * fm <= 0:
            b, fb = m, fm
        else:
            a, fa = m, fm
    return (a + b) / 2
