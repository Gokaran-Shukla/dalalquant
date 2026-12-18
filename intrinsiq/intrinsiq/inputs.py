"""Input loading, validation and robust normalisation.

Every amount (cash flows, debt, book value ...) must be in the SAME unit as
price * shares (e.g. Rs crore with shares in crore).  Per-share items (eps,
dps, bvps) are in rupees per share.

Robustness rules applied here
-----------------------------
* hard errors only for things nothing can work without (price, shares > 0);
* every other field is optional - models that need it are skipped with a reason;
* multi-year histories are normalised with a robust statistic (median of the
  last <= 5 years, trend-adjusted) so one bad or one exceptional year cannot
  drive the valuation;
* peer multiples are cleaned (non-positive removed, MAD outlier filter);
* market parameters are range-checked and clamped with warnings;
* beta is Blume-adjusted and clamped.
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from typing import Any

import numpy as np


class InputError(ValueError):
    pass


def _num(x: Any) -> float | None:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def robust_level(history: list | None, latest: float | None) -> tuple[float | None, str]:
    """Normalised level of a flow series (FCF, EPS ...).

    Uses the median of the last <= 5 valid values, grown to "today" with the
    robust (median) growth of the series, so a growing company is not punished.
    Falls back to the latest value.  Returns (value, explanation).
    """
    vals = [v for v in (_num(x) for x in (history or [])) if v is not None]
    if latest is not None and (not vals or vals[-1] != latest):
        vals.append(latest)
    vals = vals[-5:]
    if not vals:
        return None, "missing"
    if len(vals) < 3:
        return vals[-1], "latest value (history < 3 points)"
    arr = np.array(vals)
    med = float(np.median(arr))
    pos = arr[arr > 0]
    g = 0.0
    if len(pos) >= 3 and pos[0] > 0:
        rat = pos[1:] / pos[:-1]
        g = float(np.clip(np.median(rat) - 1.0, -0.2, 0.3))
    # median sits ~ (n-1)/2 years back
    lev = med * (1 + g) ** ((len(arr) - 1) / 2)
    if med > 0 and arr[-1] > 0:
        lev = min(lev, 1.5 * arr[-1]) if lev > arr[-1] else max(lev, arr[-1] / 1.5)
    return float(lev), f"normalised (median of {len(arr)} yrs, trend {g:+.1%})"


def clean_multiples(xs: list | None, cap: float = 200.0) -> np.ndarray:
    """Remove non-positive / absurd peer multiples and MAD outliers (log space)."""
    v = np.array([x for x in (_num(y) for y in (xs or [])) if x is not None and 0 < x < cap])
    if len(v) >= 4:
        lv = np.log(v)
        med = np.median(lv)
        mad = 1.4826 * np.median(np.abs(lv - med))
        mad = max(mad, 0.15)
        v = v[np.abs(lv - med) <= 3.0 * mad]
    return v


@dataclass
class Company:
    name: str
    symbol: str
    price: float
    shares: float
    p: dict = field(default_factory=dict)          # scalar base parameters
    peers: dict = field(default_factory=dict)      # name -> np.ndarray of multiples
    uncertainty: dict = field(default_factory=dict)
    correlations: dict = field(default_factory=dict)
    bars: list = field(default_factory=list)       # [{t,o,h,l,c,v}]
    settings: dict = field(default_factory=dict)
    warnings: list = field(default_factory=list)
    notes: dict = field(default_factory=dict)


RANGES = {  # key: (low, high, default)
    "rf": (0.0, 0.20, 0.068),
    "erp": (0.02, 0.15, 0.07),
    "crp": (0.0, 0.10, 0.0),
    "tax": (0.0, 0.50, 0.2517),
    "g_term": (-0.02, 0.08, 0.05),
    "g1": (-0.30, 0.60, 0.10),
    "payout": (0.0, 1.0, 0.25),
    "ri_persistence": (0.0, 0.95, 0.6),
    "roe_term_spread": (-0.05, 0.10, 0.02),
}


def load_company(src: dict | str) -> Company:
    d = json.loads(open(src).read()) if isinstance(src, str) else dict(src)
    W: list[str] = []
    price, shares = _num(d.get("price")), _num(d.get("shares"))
    bars = d.get("bars") or []
    if (price is None or price <= 0) and bars:
        price = _num(bars[-1].get("c"))
    if price is None or price <= 0:
        raise InputError("price must be a positive number")
    if shares is None or shares <= 0:
        raise InputError("shares must be a positive number (same unit base as the amounts)")

    f = d.get("fundamentals", {}) or {}
    m = d.get("market", {}) or {}
    a = d.get("assumptions", {}) or {}
    P: dict[str, Any] = {"price": price, "shares": shares,
                         "financial": bool((d.get("settings") or {}).get("financial"))}
    notes: dict[str, str] = {}

    # --- flows: normalise robustly -------------------------------------------------
    for key in ("fcff", "fcfe", "net_income", "ebit", "ebitda", "revenue", "dividends"):
        v, why = robust_level(f.get(key + "_history"), _num(f.get(key)))
        if v is not None:
            P[key] = v
            notes[key] = why
    for key in ("da", "maintenance_capex", "total_debt", "cash", "book_value", "intangibles"):
        v = _num(f.get(key))
        if v is not None:
            P[key] = v
    P.setdefault("total_debt", 0.0)
    P.setdefault("cash", 0.0)
    if P["total_debt"] < 0 or P["cash"] < 0:
        raise InputError("debt and cash cannot be negative")

    eps = _num(f.get("eps"))
    if eps is None and "net_income" in P:
        eps = P["net_income"] / shares
    elif eps is not None and f.get("eps_history"):
        eps, notes["eps"] = robust_level(f.get("eps_history"), eps)
    if eps is not None:
        P["eps"] = eps
    if _num(f.get("eps_next")) is not None:
        P["eps_next"] = _num(f.get("eps_next"))
    dps = _num(f.get("dps"))
    if dps is None and "dividends" in P:
        dps = P["dividends"] / shares
    P["dps"] = max(dps or 0.0, 0.0)
    if "book_value" in P:
        P["bvps"] = P["book_value"] / shares
    elif _num(f.get("bvps")) is not None:
        P["bvps"] = _num(f.get("bvps"))
        P["book_value"] = P["bvps"] * shares

    # --- unit sanity --------------------------------------------------------------
    mcap = price * shares
    if "revenue" in P and P["revenue"] > 0:
        ps = mcap / P["revenue"]
        if ps > 500 or ps < 0.005:
            W.append(f"Price/Sales = {ps:.4g} looks implausible: check that amounts and price*shares use the same units.")
    if "eps" in P and "net_income" in P and P["net_income"] != 0:
        ratio = P["eps"] * shares / P["net_income"]
        if not 0.5 < ratio < 2.0:
            W.append("EPS x shares differs from net income by >2x - unit mismatch?")

    # --- market parameters --------------------------------------------------------
    for key in ("rf", "erp", "crp", "tax"):
        P[key] = _num(m.get(key))
    beta = _num(m.get("beta"))
    if beta is None:
        beta = 1.0
        W.append("beta missing - using 1.0")
    raw_beta = beta
    if m.get("blume_adjust", True):
        beta = 0.67 * beta + 0.33
    beta = float(np.clip(beta, 0.3, 2.5))
    notes["beta"] = f"raw {raw_beta:.2f} -> adjusted {beta:.2f} (Blume, clamped 0.3-2.5)"
    P["beta"] = beta
    P["aaa"] = _num(m.get("aaa_yield"))
    P["kd"] = _num(m.get("cost_of_debt"))

    # --- assumptions ---------------------------------------------------------------
    for key in ("g1", "g_term", "payout", "ri_persistence", "roe_term_spread"):
        P[key] = _num(a.get(key))
    P["n1"] = int(np.clip(_num(a.get("n1")) or 5, 1, 15))
    P["n2"] = int(np.clip(_num(a.get("n2")) or 5, 1, 15))
    roe = _num(a.get("roe"))
    if roe is None and "net_income" in P and P.get("book_value", 0) > 0:
        roe = P["net_income"] / P["book_value"]
    if roe is not None:
        P["roe"] = float(np.clip(roe, -0.5, 1.0))
    if P["payout"] is None and P.get("eps", 0) > 0:
        P["payout"] = P["dps"] / P["eps"]

    for key, (lo, hi, dflt) in RANGES.items():
        v = P.get(key)
        if v is None:
            P[key] = dflt
            if key in ("rf", "g1", "g_term"):
                W.append(f"{key} missing - default {dflt}")
        elif not lo <= v <= hi:
            P[key] = float(np.clip(v, lo, hi))
            W.append(f"{key}={v} outside [{lo}, {hi}] - clamped to {P[key]}")
    if P["kd"] is None:
        P["kd"] = P["rf"] + 0.02
    if P["aaa"] is None:
        P["aaa"] = P["rf"] + 0.01
    if P["g_term"] > P["rf"] + 0.01:
        W.append("terminal growth above risk-free + 1% - long-run growth cannot exceed the economy; clamped")
        P["g_term"] = P["rf"] + 0.01

    peers = {k: clean_multiples((d.get("peers") or {}).get(k)) for k in ("pe", "ev_ebitda", "pb", "ps")}
    for k, v in peers.items():
        if 0 < len(v) < 3:
            W.append(f"only {len(v)} peer {k} multiples - relative value is weak")

    return Company(
        name=str(d.get("name") or d.get("symbol") or "Company"),
        symbol=str(d.get("symbol") or ""),
        price=price, shares=shares, p=P, peers=peers,
        uncertainty=d.get("uncertainty") or {}, correlations=d.get("correlations") or {},
        bars=bars, settings=d.get("settings") or {}, warnings=W, notes=notes,
    )
