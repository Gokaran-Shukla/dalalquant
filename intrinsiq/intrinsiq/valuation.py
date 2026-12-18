"""Monte-Carlo intrinsic value, Bayesian model ensemble, confidence intervals,
robustness diagnostics (convergence, leave-one-model-out), sensitivity and a
point-in-time historical back-test of the intrinsic value.
"""
from __future__ import annotations

import numpy as np
from scipy import stats

from .distributions import DEFAULT_CORR, default_uncertainty, marginal, sample
from .inputs import Company, load_company
from .models import MODELS, applicable, reverse_dcf_growth, run_model

CI_LEVELS = (0.50, 0.80, 0.90, 0.95)
PEER_KEYS = {"pe": "pe_peer", "ev_ebitda": "ev_ebitda_peer", "pb": "pb_peer", "ps": "ps_peer"}


def _q(x, qs):
    x = x[np.isfinite(x)]
    return {f"{q:g}": float(np.quantile(x, q)) for q in qs} if len(x) else {}


def base_params(c: Company) -> dict:
    p = dict(c.p)
    for k, key in PEER_KEYS.items():
        if len(c.peers.get(k, [])):
            p[key] = float(np.median(c.peers[k]))
    return p


def _draws(c: Company, p: dict, n: int, seed: int) -> dict:
    specs = default_uncertainty(p)
    for k, s in (c.uncertainty or {}).items():
        specs[k] = s
    specs = {k: v for k, v in specs.items() if k in p or k in ("cf_mult", "mult_mult")}
    corr = dict(DEFAULT_CORR)
    corr.update(c.correlations or {})
    S = sample(specs, corr, n, seed)
    q = dict(p)
    q.update(S)
    rng = np.random.default_rng(seed + 7)
    for k, key in PEER_KEYS.items():     # bootstrap the peer median -> sampling uncertainty of the multiple
        v = c.peers.get(k, np.array([]))
        if len(v):
            idx = rng.integers(0, len(v), size=(n, len(v)))
            q[key] = np.median(v[idx], axis=1)
    return q, specs


def _combine(V: dict, names: list, tau: np.ndarray, prior: np.ndarray, rho: float, eps: np.ndarray):
    """Per-draw Bayesian combination in log space with equicorrelated structural errors.

    w_i  proportional to prior_i / tau_i^2 over the models valid in that draw;
    log IV = sum w_i log V_i + e,  e ~ N(0, w' Sigma w),  Sigma_ij = rho tau_i tau_j (i != j), tau_i^2 (i = j).
    """
    L = np.column_stack([np.log(np.clip(V[m], 1e-9, None)) for m in names])
    ok = np.column_stack([np.isfinite(V[m]) & (V[m] > 0) for m in names])
    w = np.where(ok, (prior / tau ** 2)[None, :], 0.0)
    ws = w.sum(1, keepdims=True)
    good = ws[:, 0] > 0
    w = np.divide(w, ws, out=np.zeros_like(w), where=ws > 0)
    mu = (np.where(ok, L, 0.0) * w).sum(1)
    var = (w ** 2 * tau ** 2).sum(1) * (1 - rho) + rho * (w * tau).sum(1) ** 2
    out = np.exp(mu + np.sqrt(var) * eps)
    out[~good] = np.nan
    return out, w


def _decision(p_under, p_over, thr_buy, thr_sell):
    if p_under >= 0.8:
        return "STRONG BUY"
    if p_under >= thr_buy:
        return "BUY"
    if p_over >= 0.8:
        return "STRONG SELL"
    if p_over >= thr_sell:
        return "SELL"
    return "HOLD"


def confidence_grade(rel_width80, agreement_mad, n_models, frac_valid):
    """0-100 score + label describing how well-determined the intrinsic value is."""
    s = 100.0
    s -= np.clip((rel_width80 - 0.20) / 0.80, 0, 1) * 45      # wide 80% interval
    s -= np.clip((agreement_mad - 0.10) / 0.40, 0, 1) * 30    # models disagree
    s -= np.clip((5 - n_models) / 4, 0, 1) * 15               # few applicable models
    s -= np.clip((0.9 - frac_valid) / 0.4, 0, 1) * 10         # many invalid draws
    s = float(np.clip(s, 0, 100))
    return s, ("High" if s >= 70 else "Medium" if s >= 45 else "Low")


def value_company(src, n: int = 8192, seed: int = 0, mos: float | None = None,
                  thr_buy: float | None = None, thr_sell: float | None = None,
                  rho: float = 0.5, batches: int = 8) -> dict:
    c = src if isinstance(src, Company) else load_company(src)
    st = c.settings or {}
    mos = st.get("mos", 0.15) if mos is None else mos
    thr_buy = st.get("p_buy", 0.65) if thr_buy is None else thr_buy
    thr_sell = st.get("p_sell", 0.65) if thr_sell is None else thr_sell
    p = base_params(c)
    price = c.price

    # applicability + deterministic point values ------------------------------------
    models, skipped, point = [], {}, {}
    for name in MODELS:
        ok, why = applicable(name, p)
        if not ok:
            skipped[name] = why
            continue
        v = float(run_model(name, p))
        point[name] = v if np.isfinite(v) else None
        models.append(name)

    # Monte Carlo in independent batches (convergence diagnostics) -------------------
    per = max(256, int(2 ** np.ceil(np.log2(max(n // batches, 2)))))
    allV = {m: [] for m in models}
    batch_id = []
    specs = None
    for b in range(batches):
        q, specs = _draws(c, p, per, seed + 1000 * b)
        for m in models:
            allV[m].append(run_model(m, q) * np.ones(per))
        batch_id.append(np.full(per, b))
    V = {m: np.concatenate(allV[m]) for m in models}
    batch_id = np.concatenate(batch_id)
    N = len(batch_id)

    # per-model statistics ----------------------------------------------------------
    per_model = {}
    for m in models:
        x = V[m]
        fin = np.isfinite(x) & (x > 0)
        per_model[m] = {
            "label": MODELS[m][5], "family": MODELS[m][2], "point": point[m],
            "valid_frac": float(fin.mean()),
            "median": float(np.median(x[fin])) if fin.any() else None,
            "q": _q(x[fin], (0.05, 0.10, 0.25, 0.75, 0.90, 0.95)),
            "tau": MODELS[m][3], "prior": MODELS[m][4],
        }
    use = [m for m in models if per_model[m]["valid_frac"] >= 0.5]
    for m in models:
        if m not in use:
            per_model[m]["excluded"] = "valid in < 50% of draws (unstable)"

    # robust outlier down-weighting --------------------------------------------------
    prior = np.array([MODELS[m][4] for m in use], float)
    tau = np.array([MODELS[m][3] for m in use], float)
    if len(use) >= 3:
        lm = np.log([per_model[m]["median"] for m in use])
        w0 = prior / tau ** 2
        order = np.argsort(lm)
        cw = np.cumsum(w0[order]) / w0.sum()
        cons = lm[order][np.searchsorted(cw, 0.5)]
        mad = max(1.4826 * np.median(np.abs(lm - cons)), 0.10)
        z = (lm - cons) / mad
        for i, m in enumerate(use):
            per_model[m]["robust_z"] = float(z[i])
            if abs(z[i]) > 3:
                prior[i] *= 0.25
                per_model[m]["downweighted"] = f"outlier vs consensus (robust z = {z[i]:+.1f})"
        agreement = float(1.4826 * np.median(np.abs(lm - np.median(lm))))
    else:
        agreement = 0.5

    if not use:
        return {"ok": False, "name": c.name, "symbol": c.symbol, "price": price,
                "error": "No valuation model is applicable - supply cash flow, earnings, book value or peers.",
                "skipped": skipped, "warnings": c.warnings}

    eps = np.random.default_rng(seed + 99).standard_normal(N)
    ens, W = _combine(V, use, tau, prior, rho, eps)
    good = np.isfinite(ens)
    E = ens[good]
    mean_w = W[good].mean(0)
    for i, m in enumerate(use):
        per_model[m]["weight"] = float(mean_w[i])

    def probs(x):
        return (float(np.mean(x > price * (1 + mos))), float(np.mean(x < price * (1 - mos))), float(np.mean(x > price)))

    p_under, p_over, p_above = probs(E)
    decision = _decision(p_under, p_over, thr_buy, thr_sell)

    # convergence: batch-to-batch spread
    bm, bp = [], []
    for b in range(batches):
        x = ens[(batch_id == b) & good]
        if len(x):
            bm.append(np.median(x))
            bp.append(np.mean(x > price * (1 + mos)))
    se_med = float(np.std(bm, ddof=1) / np.sqrt(len(bm))) if len(bm) > 1 else None
    se_p = float(np.std(bp, ddof=1) / np.sqrt(len(bp))) if len(bp) > 1 else None

    # leave-one-model-out stability
    loo = []
    if len(use) >= 3:
        for j, m in enumerate(use):
            keep = [k for k in use if k != m]
            ix = [use.index(k) for k in keep]
            e2, _ = _combine(V, keep, tau[ix], prior[ix], rho, eps)
            e2 = e2[np.isfinite(e2)]
            pu, po, _ = probs(e2)
            loo.append({"without": m, "median": float(np.median(e2)), "p_under": pu, "p_over": po,
                        "decision": _decision(pu, po, thr_buy, thr_sell)})
    stability = float(np.mean([r["decision"] == decision for r in loo])) if loo else None

    med = float(np.median(E))
    cis = {f"{int(l*100)}": [float(np.quantile(E, (1 - l) / 2)), float(np.quantile(E, 1 - (1 - l) / 2))] for l in CI_LEVELS}
    rel_w80 = (cis["80"][1] - cis["80"][0]) / med
    score, grade = confidence_grade(rel_w80, agreement, len(use), float(good.mean()))

    # zones consistent with the decision rule
    buy_below = float(np.quantile(E, 1 - thr_buy) / (1 + mos))
    sell_above = float(np.quantile(E, thr_sell) / (1 - mos))

    # mixture distribution (model uncertainty shown without pooling)
    rng = np.random.default_rng(seed + 5)
    pw = prior / prior.sum()
    pick = rng.choice(len(use), size=N, p=pw)
    mix = np.array([V[use[k]][i] for i, k in enumerate(pick)])
    mix = mix[np.isfinite(mix) & (mix > 0)]

    hist_lo, hist_hi = np.quantile(E, [0.005, 0.995])
    h, edges = np.histogram(np.clip(E, hist_lo, hist_hi), bins=60)

    out = {
        "ok": True, "name": c.name, "symbol": c.symbol, "price": price,
        "n_draws": int(N), "mos": mos, "thresholds": {"buy": thr_buy, "sell": thr_sell},
        "intrinsic_value": {
            "median": med, "mean": float(np.mean(E)), "ci": cis,
            "upside_median": med / price - 1,
            "mixture_median": float(np.median(mix)) if len(mix) else None,
            "mixture_ci90": [float(np.quantile(mix, 0.05)), float(np.quantile(mix, 0.95))] if len(mix) else None,
            "histogram": {"counts": h.tolist(), "edges": edges.tolist()},
        },
        "probabilities": {"p_iv_above_price": p_above, "p_undervalued_by_mos": p_under, "p_overvalued_by_mos": p_over},
        "decision": decision,
        "zones": {"buy_below": buy_below, "sell_above": sell_above},
        "confidence": {"score": score, "grade": grade, "rel_width_80": rel_w80, "model_disagreement_log_mad": agreement,
                       "n_models": len(use), "valid_draw_frac": float(good.mean()),
                       "mc_se_median": se_med, "mc_se_p_under": se_p, "loo_decision_stability": stability},
        "models": per_model, "skipped": skipped, "loo": loo,
        "reverse_dcf_implied_g1": reverse_dcf_growth(p),
        "assumptions": {k: (float(v) if isinstance(v, (int, float, np.floating)) else v) for k, v in p.items()
                        if isinstance(v, (int, float, np.floating))},
        "uncertainty_specs": specs, "notes": c.notes, "warnings": c.warnings,
    }
    out["sensitivity"] = sensitivity(c, p, use, prior, tau, specs)
    return out


def det_ensemble(p, use, prior, tau):
    vals, ws = [], []
    for i, m in enumerate(use):
        v = float(run_model(m, p))
        if np.isfinite(v) and v > 0:
            vals.append(np.log(v))
            ws.append(prior[i] / tau[i] ** 2)
    return float(np.exp(np.dot(vals, ws) / np.sum(ws))) if ws else np.nan


def sensitivity(c, p, use, prior, tau, specs):
    base = det_ensemble(p, use, prior, tau)
    torn = []
    for k, s in specs.items():
        if k not in p and k not in ("cf_mult", "mult_mult"):
            continue
        try:
            mg = marginal(s)
            lo, hi = float(mg.ppf(0.1)), float(mg.ppf(0.9))
        except Exception:
            continue
        r = []
        for v in (lo, hi):
            q = dict(p)
            q[k] = v
            r.append(det_ensemble(q, use, prior, tau))
        torn.append({"param": k, "low_value": lo, "high_value": hi, "iv_at_low": r[0], "iv_at_high": r[1],
                     "swing": abs(r[1] - r[0]) if np.all(np.isfinite(r)) else None})
    torn.sort(key=lambda x: -(x["swing"] or 0))
    grid = None
    if "dcf_fcff" in use:
        from .models import dcf_fcff, wacc
        w0 = float(wacc(p))
        ws = np.round(np.linspace(w0 - 0.03, w0 + 0.03, 7), 4)
        gs = np.round(np.linspace(max(p["g_term"] - 0.02, -0.01), p["g_term"] + 0.02, 5), 4)
        Z = []
        for g in gs:
            row = []
            for w in ws:
                q = dict(p)
                q["wacc_override"], q["g_term"] = w, g
                v = float(dcf_fcff(q))
                row.append(v if np.isfinite(v) else None)
            Z.append(row)
        grid = {"wacc": ws.tolist(), "g_term": gs.tolist(), "value": Z}
    return {"base_point": base, "tornado": torn, "dcf_grid": grid}


# ------------------------------------------------------------------ point-in-time back-test
def iv_backtest(base: dict, snapshots: list, bars: list, horizons=(63, 126, 252)) -> dict:
    """Re-value the company at past dates using only the fundamentals known then
    (``snapshots``: [{"date": "YYYY-MM-DD", "fundamentals": {...}, "assumptions": {...}}]),
    then compare the predicted upside with the return that actually followed.
    """
    if not snapshots or not bars:
        return {"ok": False, "reason": "no point-in-time snapshots"}
    dates = np.array([str(b["t"])[:10] for b in bars])
    close = np.array([float(b["c"]) for b in bars])
    rows = []
    for s in snapshots:
        i = int(np.searchsorted(dates, str(s["date"])[:10]))
        if i >= len(dates):
            continue
        d = dict(base)
        d["fundamentals"] = s.get("fundamentals", {})
        d["assumptions"] = {**base.get("assumptions", {}), **s.get("assumptions", {})}
        d["price"] = close[i]
        d.pop("bars", None)
        try:
            c = load_company(d)
            p = base_params(c)
            use = [m for m in MODELS if applicable(m, p)[0]]
            prior = np.array([MODELS[m][4] for m in use])
            tau = np.array([MODELS[m][3] for m in use])
            iv = det_ensemble(p, use, prior, tau)
            per = {}
            for m in use:
                v = float(run_model(m, p))
                per[m] = v if np.isfinite(v) and v > 0 else None
        except Exception:
            continue
        if not np.isfinite(iv):
            continue
        r = {"date": dates[i], "price": float(close[i]), "iv": iv, "upside": iv / close[i] - 1, "models": per}
        for h in horizons:
            j = i + h
            r[f"ret_{h}"] = float(close[j] / close[i] - 1) if j < len(close) else None
            r[f"px_{h}"] = float(close[j]) if j < len(close) else None
        rows.append(r)
    res = {"ok": True, "rows": rows, "metrics": {}, "model_scores": {}, "horizons": list(horizons)}

    def score(get_iv, h):
        """How close a model's value at t came to the price realised at t+h."""
        pts = [(get_iv(r), r["price"], r[f"px_{h}"]) for r in rows if r[f"px_{h}"] is not None]
        pts = [x for x in pts if x[0] is not None and x[0] > 0]
        if len(pts) < 3:
            return None
        iv, p0, ph = np.array(pts).T
        err = np.log(iv / ph)                      # + : model too high, - : too low
        up, rt = iv / p0 - 1, ph / p0 - 1
        out = {"n": len(pts), "mape": float(np.mean(np.abs(iv / ph - 1))), "median_log_err": float(np.median(err)),
               "beats_today_price": float(np.mean(np.abs(err) < np.abs(np.log(p0 / ph))))}
        if len(pts) >= 4 and np.std(up) > 0 and np.std(rt) > 0:
            ic = stats.spearmanr(up, rt)
            out["rank_ic"] = float(ic.statistic)
            out["ic_pvalue"] = float(ic.pvalue)
        sig = np.abs(up) > 0.10
        out["hit_rate"] = float(np.mean(np.sign(up[sig]) == np.sign(rt[sig]))) if sig.sum() else None
        return out

    for h in horizons:
        m0 = score(lambda r: r["iv"], h)
        if m0:
            res["metrics"][str(h)] = m0
        names = sorted({k for r in rows for k in r["models"]})
        sc = {m: score(lambda r, m=m: r["models"].get(m), h) for m in names}
        sc = {m: v for m, v in sc.items() if v}
        res["model_scores"][str(h)] = dict(sorted(sc.items(), key=lambda kv: kv[1]["mape"]))
    return res
