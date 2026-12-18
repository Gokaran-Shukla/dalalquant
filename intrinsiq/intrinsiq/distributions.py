"""Marginal distributions + Gaussian-copula sampling with scrambled Sobol (quasi-Monte Carlo).

Spec forms accepted for each uncertain parameter:
  {"dist": "normal", "mean": m, "sd": s}
  {"dist": "truncnormal", "mean": m, "sd": s, "low": a, "high": b}
  {"dist": "lognormal", "mean": m, "sd": s}        # m, s are of the variable itself
  {"dist": "triangular", "low": a, "mode": c, "high": b}
  {"dist": "uniform", "low": a, "high": b}
  {"dist": "fixed", "value": v}
"""
from __future__ import annotations

import numpy as np
from scipy import stats
from scipy.stats import qmc


def marginal(spec: dict):
    d = spec.get("dist", "normal")
    if d == "normal":
        return stats.norm(spec["mean"], max(spec["sd"], 1e-12))
    if d == "truncnormal":
        m, s = spec["mean"], max(spec["sd"], 1e-12)
        lo, hi = spec.get("low", -np.inf), spec.get("high", np.inf)
        return stats.truncnorm((lo - m) / s, (hi - m) / s, loc=m, scale=s)
    if d == "lognormal":
        m, s = spec["mean"], spec["sd"]
        if m <= 0:
            raise ValueError("lognormal mean must be > 0")
        s2 = np.log(1 + (s / m) ** 2)
        return stats.lognorm(s=np.sqrt(s2), scale=np.exp(np.log(m) - s2 / 2))
    if d == "triangular":
        a, c, b = spec["low"], spec["mode"], spec["high"]
        if not a <= c <= b or a == b:
            raise ValueError("triangular needs low <= mode <= high, low < high")
        return stats.triang((c - a) / (b - a), loc=a, scale=b - a)
    if d == "uniform":
        return stats.uniform(spec["low"], spec["high"] - spec["low"])
    if d == "fixed":
        v = spec["value"]
        class _F:
            def ppf(self, u):
                return np.full_like(np.asarray(u, float), v)
        return _F()
    raise ValueError(f"unknown distribution {d}")


def nearest_corr(C: np.ndarray) -> np.ndarray:
    """Project a symmetric matrix onto the nearest valid correlation matrix (eigen-clip)."""
    C = (C + C.T) / 2
    w, V = np.linalg.eigh(C)
    w = np.clip(w, 1e-6, None)
    C2 = V @ np.diag(w) @ V.T
    d = np.sqrt(np.diag(C2))
    C2 = C2 / np.outer(d, d)
    np.fill_diagonal(C2, 1.0)
    return C2


def sample(specs: dict, corr: dict, n: int, seed: int = 0) -> dict:
    """Correlated draws.  corr: {"a,b": rho}.  Returns {name: array(n)}."""
    names = list(specs)
    k = len(names)
    if k == 0:
        return {}
    C = np.eye(k)
    for key, rho in (corr or {}).items():
        a, b = [s.strip() for s in key.split(",")]
        if a in names and b in names:
            i, j = names.index(a), names.index(b)
            C[i, j] = C[j, i] = float(np.clip(rho, -0.99, 0.99))
    C = nearest_corr(C)
    L = np.linalg.cholesky(C)
    m = int(np.ceil(np.log2(max(n, 2))))
    u = qmc.Sobol(d=k, scramble=True, seed=seed).random_base2(m)[:n]
    u = np.clip(u, 1e-9, 1 - 1e-9)
    z = stats.norm.ppf(u) @ L.T
    uc = stats.norm.cdf(z)
    return {nm: np.asarray(marginal(specs[nm]).ppf(uc[:, i]), float) for i, nm in enumerate(names)}


def default_uncertainty(p: dict) -> dict:
    """Sensible default uncertainty when the user specifies none (all widths are judgement)."""
    g1 = p["g1"]
    U = {
        "rf": {"dist": "truncnormal", "mean": p["rf"], "sd": 0.005, "low": 0.0, "high": 0.2},
        "erp": {"dist": "truncnormal", "mean": p["erp"], "sd": 0.01, "low": 0.03, "high": 0.12},
        "beta": {"dist": "truncnormal", "mean": p["beta"], "sd": 0.15, "low": 0.3, "high": 2.5},
        "g1": {"dist": "truncnormal", "mean": g1, "sd": max(0.03, 0.3 * abs(g1)), "low": -0.3, "high": 0.6},
        "g_term": {"dist": "truncnormal", "mean": p["g_term"], "sd": 0.01, "low": -0.01, "high": p["rf"] + 0.01},
        "cf_mult": {"dist": "lognormal", "mean": 1.0, "sd": 0.15},
        "mult_mult": {"dist": "lognormal", "mean": 1.0, "sd": 0.10},
        "kd": {"dist": "truncnormal", "mean": p["kd"], "sd": 0.01, "low": 0.0, "high": 0.3},
    }
    if "roe" in p:
        U["roe"] = {"dist": "truncnormal", "mean": p["roe"], "sd": max(0.02, 0.2 * abs(p["roe"])), "low": -0.3, "high": 0.8}
    return U


DEFAULT_CORR = {"g1,g_term": 0.4, "rf,kd": 0.6, "rf,erp": -0.2, "g1,roe": 0.5, "g1,cf_mult": 0.2}
