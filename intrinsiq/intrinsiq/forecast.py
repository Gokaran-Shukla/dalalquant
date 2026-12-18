"""Multi-horizon price forecasting (1 day, 1 week, 1 month, 3 months) with
walk-forward (point-in-time) back-testing and calibrated intervals.

Everything that produces a prediction at day t uses ONLY data up to t:
* models are re-fitted every ``refit`` days on targets that had already matured;
* ensemble membership is chosen from predictions that had already matured;
* interval widths come from GARCH volatility at t and conformal quantiles of
  normalised errors that had already matured.
So the back-test series (predicted vs actual) is genuinely out-of-sample.

Point models (target = h-day log return):
  rw       random walk (0)                      - the benchmark every model must beat
  drift    historical mean daily return x h
  ewma     exponentially weighted mean return x h (half-life 63 d)
  ar       AR(p) on daily returns, p by BIC, iterated h steps
  ridge    direct ridge regression on 11 technical features
  knn      k-nearest-neighbour analogues of today's feature vector
  ou       mean reversion of price to its 50-day average (AR(1) of the gap)
  holt     damped-trend exponential smoothing of log price
  gbm      histogram gradient-boosted trees (only if scikit-learn is installed and enabled)
Volatility: GARCH(1,1) with Student-t errors (EWMA fall-back).
"""
from __future__ import annotations

import datetime as dt
import math

import numpy as np
from scipy import optimize, stats

HORIZONS = {"1D": 1, "1W": 5, "1M": 21, "3M": 63}
LEVELS = (0.50, 0.80, 0.90, 0.95)
FEATS = ["r1", "r5", "r21", "r63", "r126", "d50", "d200", "rsi", "vol20", "vratio", "volu"]
MODEL_LABELS = {
    "rw": "Random walk (benchmark)", "drift": "Historical drift", "ewma": "EWMA drift",
    "ar": "AR(p) on returns", "ridge": "Ridge regression (features)", "knn": "k-NN analogues",
    "ou": "Mean reversion to 50-DMA (OU)", "holt": "Damped Holt trend", "gbm": "Gradient-boosted trees",
}


# ------------------------------------------------------------------ features
def _roll_mean(x, w):
    c = np.cumsum(np.insert(x, 0, 0.0))
    out = np.full(len(x), np.nan)
    out[w - 1:] = (c[w:] - c[:-w]) / w
    return out


def _roll_std(x, w):
    m = _roll_mean(x, w)
    m2 = _roll_mean(x * x, w)
    return np.sqrt(np.clip(m2 - m * m, 0, None))


def features(lp: np.ndarray, vol: np.ndarray | None) -> np.ndarray:
    n = len(lp)
    r = np.zeros(n)
    r[1:] = np.diff(lp)
    F = np.full((n, len(FEATS)), np.nan)

    def lag(k):
        o = np.full(n, np.nan)
        o[k:] = lp[k:] - lp[:-k]
        return o

    F[:, 0], F[:, 1], F[:, 2], F[:, 3], F[:, 4] = r, lag(5), lag(21), lag(63), lag(126)
    F[:, 5] = lp - _roll_mean(lp, 50)
    F[:, 6] = lp - _roll_mean(lp, 200)
    up, dn = np.clip(r, 0, None), np.clip(-r, 0, None)
    au, ad = _roll_mean(up, 14), _roll_mean(dn, 14)
    F[:, 7] = (100 - 100 / (1 + au / np.where(ad > 0, ad, np.nan)) - 50) / 50
    F[:, 7] = np.where(np.isfinite(F[:, 7]), F[:, 7], 0.0)
    v20, v120 = _roll_std(r, 20), _roll_std(r, 120)
    F[:, 8] = v20
    F[:, 9] = v20 / np.where(v120 > 0, v120, np.nan) - 1
    if vol is not None and np.nanmax(vol) > 0:
        lv = np.log1p(np.clip(vol, 0, None))
        F[:, 10] = lv - _roll_mean(lv, 20)
    else:
        F[:, 10] = 0.0
    return F


# ------------------------------------------------------------------ volatility
def garch_t_fit(r: np.ndarray):
    """MLE of GARCH(1,1) with standardised Student-t errors. Returns (omega, alpha, beta, nu) or None."""
    r = r - r.mean()
    v0 = r.var()
    if v0 <= 0 or len(r) < 250:
        return None

    def unpack(x):
        a = 1 / (1 + math.exp(-x[0])) * 0.3
        b = 1 / (1 + math.exp(-x[1])) * (0.999 - a)
        nu = 2.1 + math.exp(x[2])
        om = v0 * (1 - a - b)
        return om, a, b, nu

    from scipy.signal import lfilter
    r2 = r * r

    def nll(x):
        om, a, b, nu = unpack(x)
        xin = om + a * np.concatenate(([v0], r2[:-1]))
        s2 = lfilter([1.0], [1.0, -b], xin, zi=[b * v0])[0]
        if np.any(s2 <= 0):
            return 1e12
        ll = (math.lgamma((nu + 1) / 2) - math.lgamma(nu / 2) - 0.5 * math.log(math.pi * (nu - 2))
              - 0.5 * np.log(s2) - (nu + 1) / 2 * np.log1p(r2 / ((nu - 2) * s2)))
        return -float(np.sum(ll)) if np.all(np.isfinite(ll)) else 1e12

    try:
        res = optimize.minimize(nll, x0=[-1.5, 2.0, 1.5], method="Nelder-Mead",
                                options={"maxiter": 400, "xatol": 1e-3, "fatol": 1e-3})
        om, a, b, nu = unpack(res.x)
        if not (a + b < 0.999 and om > 0):
            return None
        return om, a, b, nu
    except Exception:
        return None


def garch_filter(r, params, start, end, s2_init):
    om, a, b, _ = params
    s2 = np.empty(end - start + 1)
    prev = s2_init
    for k, t in enumerate(range(start, end + 1)):
        prev = om + a * r[t] ** 2 + b * prev if k else prev
        s2[k] = prev
    return s2


def h_var(s2_next, params, h):
    om, a, b, _ = params
    pers = a + b
    lr = om / (1 - pers)
    k = np.arange(h)
    return float(np.sum(lr + pers ** k * (s2_next - lr)))


# ------------------------------------------------------------------ point models
def _ridge(X, y, lam):
    n, k = X.shape
    return np.linalg.solve(X.T @ X + lam * n * np.eye(k), X.T @ y)


def _ar_fit(r, pmax=5):
    best = None
    for p in range(1, pmax + 1):
        Y = r[p:]
        X = np.column_stack([np.ones(len(Y))] + [r[p - i:-i] for i in range(1, p + 1)])
        beta, *_ = np.linalg.lstsq(X, Y, rcond=None)
        res = Y - X @ beta
        bic = len(Y) * np.log(res.var() + 1e-18) + (p + 1) * np.log(len(Y))
        if best is None or bic < best[0]:
            best = (bic, p, beta)
    return best[1], best[2]


def _ar_pred(r_hist, p, beta, h):
    buf = list(r_hist[-p:])
    tot = 0.0
    for _ in range(h):
        nxt = beta[0] + sum(beta[i] * buf[-i] for i in range(1, p + 1))
        buf.append(nxt)
        tot += nxt
    return tot


def _holt_states(lp, alpha, beta, phi):
    n = len(lp)
    lvl, tr = lp[0], 0.0
    B = np.zeros(n)
    E = np.zeros(n)
    for t in range(1, n):
        f = lvl + phi * tr
        E[t] = lp[t] - f
        nl = alpha * lp[t] + (1 - alpha) * f
        tr = beta * (nl - lvl) + (1 - beta) * phi * tr
        lvl = nl
        B[t] = tr
    return B, E


HOLT_GRID = [(a, b, ph) for a in (0.3, 0.6, 0.9) for b in (0.01, 0.05) for ph in (0.9, 0.98)]


# ------------------------------------------------------------------ main engine
SPLIT_RATIOS = (1.5, 2.0, 2.5, 3.0, 4.0, 5.0, 10.0)


def adjust_corporate_actions(bars: list) -> tuple[list, list]:
    """Detect un-adjusted splits / bonus issues (Indian bonus 1:1 = ratio 2, 1:2 = 1.5 ...)
    and back-adjust earlier prices.  A drop is treated as a corporate action only when the
    close-to-close ratio is within 4% of a standard ratio AND it is not followed by a rebound,
    AND (when volume exists) volume rises after the event."""
    c = np.array([float(b["c"]) for b in bars])
    v = np.array([float(b.get("v") or 0) for b in bars])
    acts = []
    adj = np.ones(len(c))
    for t in range(1, len(c)):
        ratio = c[t - 1] / c[t]
        if ratio < 1.4:
            continue
        k = min(SPLIT_RATIOS, key=lambda x: abs(ratio / x - 1))
        if abs(ratio / k - 1) > 0.04:
            continue
        nxt = c[t:t + 5]
        if nxt.max() > c[t - 1] / k * 1.35:
            continue
        if v[:t].max() > 0 and v[t:t + 5].mean() < 0.8 * max(v[max(0, t - 20):t].mean(), 1e-9):
            continue
        adj[:t] /= k
        acts.append({"date": str(bars[t]["t"])[:10], "ratio": k})
    if not acts:
        return bars, []
    out = []
    for b, a in zip(bars, adj):
        nb = dict(b)
        for key in ("o", "h", "l", "c"):
            if nb.get(key) is not None:
                nb[key] = float(nb[key]) * a
        if nb.get("v"):
            nb["v"] = float(nb["v"]) / a
        out.append(nb)
    return out, acts


def forecast(bars: list, horizons: dict | None = None, test_days: int = 500, refit: int = 21,
             use_gbm: bool = False, min_train: int = 500, price_band: float | None = None,
             holidays: list | None = None, adjust_splits: bool = True) -> dict:
    """price_band: NSE circuit limit for the stock (e.g. 0.05, 0.10, 0.20) - clips the 1-day range.
    holidays: exchange holidays (ISO dates) skipped when computing target dates."""
    horizons = horizons or HORIZONS
    hol = set(str(x)[:10] for x in (holidays or []))
    actions = []
    if adjust_splits:
        bars, actions = adjust_corporate_actions(bars)
    dates = [str(b["t"])[:10] for b in bars]
    c = np.array([float(b["c"]) for b in bars])
    if np.any(~np.isfinite(c)) or np.any(c <= 0):
        keep = np.isfinite(c) & (c > 0)
        c = c[keep]
        dates = [d for d, k in zip(dates, keep) if k]
        bars = [b for b, k in zip(bars, keep) if k]
    n = len(c)
    if n < 300:
        return {"ok": False, "error": f"need at least 300 daily bars, got {n}"}
    vol = np.array([float(b.get("v") or 0) for b in bars])
    lp = np.log(c)
    r = np.zeros(n)
    r[1:] = np.diff(lp)
    # robustness: winsorise extreme daily moves (splits/bad ticks) for model fitting only
    med, mad = np.median(r[1:]), 1.4826 * np.median(np.abs(r[1:] - np.median(r[1:])))
    rw_ = np.clip(r, med - 10 * mad, med + 10 * mad)
    F = features(lp, vol)
    first = 200
    min_train = min(min_train, max(250, n - 260))
    t0 = max(first + min_train, n - test_days)
    ts = max(first + 300, t0 - 300)          # calibration burn-in: predictions made, not scored
    gbm_ok = False
    if use_gbm:
        try:
            from sklearn.ensemble import HistGradientBoostingRegressor  # noqa
            gbm_ok = True
        except Exception:
            gbm_ok = False
    names = ["rw", "drift", "ewma", "ar", "ridge", "knn", "ou", "holt"] + (["gbm"] if gbm_ok else [])

    # causal EWMA mean
    lam = 1 - math.log(2) / 63
    ew = np.zeros(n)
    acc = 0.0
    for t in range(1, n):
        acc = lam * acc + (1 - lam) * rw_[t]
        ew[t] = acc
    holt = [(_holt_states(lp, *g)) for g in HOLT_GRID]

    # volatility (refit every 63 days)
    sig2 = np.full(n, np.nan)   # one-step-ahead variance for day t+1 known at t
    gpar = [None] * n
    vt0 = ts - 1
    cur = None
    s2 = r[1:vt0].var()
    for t in range(vt0, n):
        if cur is None or (t - vt0) % 63 == 0:
            fit = garch_t_fit(rw_[max(1, t - 1500):t + 1])
            if fit:
                cur = fit
                win = rw_[max(1, t - 1500):t + 1] - rw_[max(1, t - 1500):t + 1].mean()
                s2 = win.var()
                for x in win:
                    s2 = fit[0] + fit[1] * x * x + fit[2] * s2
            elif cur is None:
                cur = ("ewma",)
        if cur[0] == "ewma":
            s2 = 0.94 * s2 + 0.06 * rw_[t] ** 2 if t > vt0 else rw_[max(1, t - 250):t + 1].var()
            gpar[t] = None
        else:
            if t > vt0 and gpar[t - 1] is cur:
                s2 = cur[0] + cur[1] * rw_[t] ** 2 + cur[2] * s2
            gpar[t] = cur
        sig2[t] = s2

    vr_cache = {}

    def variance_ratio(t, h):
        """Lo-MacKinlay variance ratio of h-day vs 1-day returns (refreshed every 63 days)."""
        if h == 1:
            return 1.0
        key = (h, (t - ts) // 63)
        if key not in vr_cache:
            seg = rw_[max(1, t - 1500):t + 1]
            if len(seg) < 4 * h + 50:
                vr_cache[key] = 1.0
            else:
                agg = np.convolve(seg, np.ones(h), "valid")
                vr_cache[key] = float(np.clip(agg.var() / (h * seg.var()), 0.5, 2.0))
        return vr_cache[key]

    def sd_h(t, h):
        base = h_var(sig2[t], gpar[t], h) if gpar[t] is not None else sig2[t] * h
        return math.sqrt(max(base * variance_ratio(t, h), 1e-12))

    out_h = {}
    for hk, h in horizons.items():
        y = np.full(n, np.nan)
        y[:n - h] = lp[h:] - lp[:n - h]
        P = {m: np.full(n, np.nan) for m in names}
        SD = np.full(n, np.nan)
        fitted = {}
        for t in range(ts, n):
            if (t - ts) % refit == 0 or t == n - 1:
                last = t - h                          # newest sample whose target is known at t
                lo = max(first, last - 1500)
                idx = np.arange(lo, last + 1)
                idx = idx[np.all(np.isfinite(F[idx]), 1) & np.isfinite(y[idx])]
                X = F[idx]
                mu_, sd_ = X.mean(0), X.std(0) + 1e-12
                Xs = (X - mu_) / sd_
                yt = np.clip(y[idx], np.quantile(y[idx], 0.01), np.quantile(y[idx], 0.99))
                fitted["ridge"] = (mu_, sd_, _ridge(np.column_stack([np.ones(len(Xs)), Xs]), yt, 0.05), yt.mean())
                fitted["knn"] = (mu_, sd_, Xs, yt, max(20, int(math.sqrt(len(Xs)))))
                p_, b_ = _ar_fit(rw_[max(1, t - 1000):t + 1])
                fitted["ar"] = (p_, b_)
                fitted["drift"] = rw_[max(1, t - 750):t + 1].mean()
                x = F[max(first, t - 1000):t + 1, 5]
                x = x[np.isfinite(x)]
                ph = np.polyfit(x[:-1], x[1:], 1)
                fitted["ou"] = (float(np.clip(ph[0], -0.999, 0.999)), float(ph[1]))
                errs = [np.mean(E[max(1, t - 750):t + 1] ** 2) for _, E in holt]
                fitted["holt"] = int(np.argmin(errs))
                if gbm_ok:
                    from sklearn.ensemble import HistGradientBoostingRegressor
                    gb = HistGradientBoostingRegressor(max_iter=150, learning_rate=0.05, max_leaf_nodes=15,
                                                       min_samples_leaf=40, l2_regularization=1.0, random_state=0)
                    gb.fit(X, yt)
                    fitted["gbm"] = gb
            f = F[t]
            if not np.all(np.isfinite(f)):
                continue
            P["rw"][t] = 0.0
            P["drift"][t] = fitted["drift"] * h
            P["ewma"][t] = ew[t] * h
            p_, b_ = fitted["ar"]
            P["ar"][t] = _ar_pred(rw_[:t + 1], p_, b_, h)
            mu_, sd_, beta, _ = fitted["ridge"]
            P["ridge"][t] = float(np.r_[1.0, (f - mu_) / sd_] @ beta)
            mu_, sd_, Xs, yt, k = fitted["knn"]
            dd = np.sum(((f - mu_) / sd_ - Xs) ** 2, 1)
            P["knn"][t] = float(np.mean(yt[np.argpartition(dd, k)[:k]]))
            phi, a = fitted["ou"]
            gap = F[t, 5]
            mbar = a / (1 - phi) if abs(1 - phi) > 1e-6 else 0.0
            P["ou"][t] = (phi ** h - 1) * (gap - mbar) + fitted["drift"] * h
            Bh = holt[fitted["holt"]][0]
            phi_h = HOLT_GRID[fitted["holt"]][2]
            P["holt"][t] = Bh[t] * sum(phi_h ** k for k in range(1, h + 1))
            if gbm_ok:
                P["gbm"][t] = float(fitted["gbm"].predict(f[None, :])[0])
            SD[t] = sd_h(t, h)
        # clip every model to +/- 4 sigma of the horizon (robustness against blow-ups)
        for m in names:
            P[m] = np.clip(P[m], -4 * SD, 4 * SD)

        # ---- ensemble: models that beat the random walk on matured trailing errors
        ENS = np.full(n, np.nan)
        members = [None] * n
        Z = np.full(n, np.nan)
        LO = {l: np.full(n, np.nan) for l in LEVELS}
        HI = {l: np.full(n, np.nan) for l in LEVELS}
        PUP = np.full(n, np.nan)
        nu_now = gpar[n - 1][3] if gpar[n - 1] is not None else 6.0
        for t in range(ts, n):
            if not np.isfinite(SD[t]):
                continue
            m_end = t - h                                    # matured predictions only
            win = np.arange(max(ts, m_end - 250), m_end + 1)
            win = win[np.isfinite(y[win])] if len(win) else win
            sel = []
            if len(win) >= 60:
                e_rw = np.mean((y[win] - P["rw"][win]) ** 2)
                # overlapping h-day targets: only len/h independent errors -> demand a margin
                margin = 1.0 / math.sqrt(max(len(win) / h, 1.0))
                for m in names:
                    if m == "rw":
                        continue
                    e = np.mean((y[win] - P[m][win]) ** 2)
                    if np.isfinite(e) and e < e_rw * (1 - margin):
                        sel.append(m)
            mem = sel if sel else ["rw"]
            ENS[t] = float(np.mean([P[m][t] for m in mem]))
            members[t] = mem
            zwin = np.arange(max(ts, m_end - 500), m_end + 1)
            zz = Z[zwin] if len(zwin) else np.array([])
            zz = zz[np.isfinite(zz)]
            for l in LEVELS:
                if len(zz) >= 60:
                    ql, qh = np.quantile(zz, [(1 - l) / 2, 1 - (1 - l) / 2])
                else:
                    tq = stats.t.ppf(1 - (1 - l) / 2, nu_now) * math.sqrt((nu_now - 2) / nu_now)
                    ql, qh = -tq, tq
                LO[l][t] = ENS[t] + ql * SD[t]
                HI[l][t] = ENS[t] + qh * SD[t]
            PUP[t] = float(np.mean(ENS[t] + SD[t] * zz > 0)) if len(zz) >= 60 else float(
                stats.t.cdf(ENS[t] / SD[t] * math.sqrt(nu_now / (nu_now - 2)), nu_now))
            if np.isfinite(y[t]):
                Z[t] = (y[t] - ENS[t]) / SD[t]

        # ---- metrics on all matured out-of-sample points
        ev = np.arange(t0, n)
        ev = ev[np.isfinite(y[ev]) & np.isfinite(ENS[ev])]
        res_m = {}
        e_rw = y[ev] - P["rw"][ev]
        for m in names + ["ensemble"]:
            pred = ENS[ev] if m == "ensemble" else P[m][ev]
            ok = np.isfinite(pred)
            if ok.sum() < 30:
                continue
            e = y[ev][ok] - pred[ok]
            d_ = e ** 2 - e_rw[ok] ** 2
            dm_p = _dm_pvalue(d_, h) if m != "rw" else None
            nz = pred[ok] != 0
            hit = float(np.mean(np.sign(pred[ok][nz]) == np.sign(y[ev][ok][nz]))) if nz.sum() > 10 else None
            pe = np.exp(pred[ok]) * c[ev][ok]
            pa = np.exp(y[ev][ok]) * c[ev][ok]
            res_m[m] = {"label": MODEL_LABELS.get(m, "Ensemble"), "n": int(ok.sum()),
                        "rmse": float(np.sqrt(np.mean(e ** 2))), "mae": float(np.mean(np.abs(e))),
                        "oos_r2_vs_rw": float(1 - np.sum(e ** 2) / np.sum(e_rw[ok] ** 2)),
                        "dm_pvalue_vs_rw": dm_p, "hit_rate": hit,
                        "price_mape": float(np.mean(np.abs(pe / pa - 1)))}
        cov, cov_err = {}, {}
        n_eff = max(len(ev) / h, 1.0)
        for l in LEVELS:
            inside = (y[ev] >= LO[l][ev]) & (y[ev] <= HI[l][ev])
            cov[f"{int(l*100)}"] = float(np.mean(inside)) if len(ev) else None
            cov_err[f"{int(l*100)}"] = float(1.96 * math.sqrt(l * (1 - l) / n_eff))
        up_true = y[ev] > 0
        brier = float(np.mean((PUP[ev] - up_true) ** 2)) if len(ev) else None
        base_rate = float(np.mean(up_true)) if len(ev) else None

        # ---- the forecast for today
        t = n - 1
        mem = members[t] or ["rw"]
        today = {
            "base_date": dates[t], "base_price": float(c[t]),
            "target_date": _add_bdays(dates[t], h, hol),
            "exp_log_return": float(ENS[t]), "median_price": float(c[t] * math.exp(ENS[t])),
            "mean_price": float(c[t] * math.exp(ENS[t] + 0.5 * SD[t] ** 2)),
            "p_up": float(PUP[t]), "sd_log": float(SD[t]),
            "intervals": {f"{int(l*100)}": [float(c[t] * math.exp(LO[l][t])), float(c[t] * math.exp(HI[l][t]))] for l in LEVELS},
            "members": mem,
            "models": {m: {"label": MODEL_LABELS[m], "exp_log_return": float(P[m][t]),
                           "price": float(c[t] * math.exp(P[m][t]))} for m in names if np.isfinite(P[m][t])},
        }
        # ---- predicted vs actual series (prediction made at t for t+h, aligned to the target date)
        keep = np.arange(t0, n)
        keep = keep[np.isfinite(ENS[keep])]
        series = {"made": [dates[i] for i in keep],
                  "target": [dates[i + h] if i + h < n else _add_bdays(dates[-1], i + h - (n - 1), hol) for i in keep],
                  "pred": [float(c[i] * math.exp(ENS[i])) for i in keep],
                  "actual": [float(c[i + h]) if i + h < n else None for i in keep],
                  "lo80": [float(c[i] * math.exp(LO[0.8][i])) for i in keep],
                  "hi80": [float(c[i] * math.exp(HI[0.8][i])) for i in keep],
                  "lo95": [float(c[i] * math.exp(LO[0.95][i])) for i in keep],
                  "hi95": [float(c[i] * math.exp(HI[0.95][i])) for i in keep],
                  "models": {m: [float(c[i] * math.exp(P[m][i])) if np.isfinite(P[m][i]) else None for i in keep] for m in names}}
        if price_band and h == 1:
            lo_b, hi_b = c[t] * (1 - price_band), c[t] * (1 + price_band)
            for k_, (a_, b_) in today["intervals"].items():
                today["intervals"][k_] = [max(a_, lo_b), min(b_, hi_b)]
            today["circuit_band"] = [lo_b, hi_b]
        ens_m = res_m.get("ensemble", {})
        skill = ens_m.get("oos_r2_vs_rw")
        out_h[hk] = {"h": h, "today": today, "metrics": res_m, "coverage": cov, "coverage_pm95": cov_err,
                     "n_effective": n_eff, "brier": brier,
                     "base_rate_up": base_rate, "series": series,
                     "verdict": _verdict(ens_m, cov, h)}
    return {"ok": True, "n_bars": n, "corporate_actions_adjusted": actions, "first_date": dates[0], "last_date": dates[-1],
            "test_start": dates[t0], "refit_every": refit, "models": names, "horizons": out_h,
            "garch": ({"omega": gpar[n - 1][0], "alpha": gpar[n - 1][1], "beta": gpar[n - 1][2], "nu": gpar[n - 1][3]}
                      if gpar[n - 1] is not None else {"fallback": "EWMA lambda 0.94"})}


def _dm_pvalue(d, h):
    """Diebold-Mariano test (squared loss) with Newey-West variance, lag h-1. Two-sided p."""
    d = d[np.isfinite(d)]
    T = len(d)
    if T < 30:
        return None
    m = d.mean()
    dc = d - m
    g0 = np.mean(dc * dc)
    s = g0
    for k in range(1, min(max(h, 1), T - 1)):
        gk = np.mean(dc[k:] * dc[:-k])
        s += 2 * (1 - k / h) * gk
    if s <= 0:
        return None
    stat = m / math.sqrt(s / T)
    return float(2 * (1 - stats.norm.cdf(abs(stat))))


def _verdict(m, cov, h):
    if not m:
        return "not enough out-of-sample history"
    r2, p, hit = m.get("oos_r2_vs_rw"), m.get("dm_pvalue_vs_rw"), m.get("hit_rate")
    c80 = cov.get("80")
    parts = []
    if r2 is not None and p is not None:
        if r2 > 0 and p < 0.05:
            parts.append(f"beats the random walk (OOS R² {r2:+.1%}, DM p={p:.3f})")
        elif r2 > 0:
            parts.append(f"slightly better than a random walk but not significant (OOS R² {r2:+.1%}, p={p:.2f})")
        else:
            parts.append(f"no better than a random walk (OOS R² {r2:+.1%}) - treat the centre as 'no change'")
    if hit is not None:
        parts.append(f"direction right {hit:.0%} of the time")
    if c80 is not None:
        parts.append(f"80% band held the actual price {c80:.0%} of the time")
    return "; ".join(parts)


def _add_bdays(d: str, k: int, hol: set | None = None) -> str:
    x = dt.date.fromisoformat(d[:10])
    hol = hol or set()
    while k > 0:
        x += dt.timedelta(days=1)
        if x.weekday() < 5 and x.isoformat() not in hol:
            k -= 1
    return x.isoformat()
