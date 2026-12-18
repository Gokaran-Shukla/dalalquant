"""One call that runs everything and returns a JSON-safe dict (used by the web page, bridge and CLI)."""
from __future__ import annotations

import json
import math
import time

import numpy as np

from .flags import company_flags, irrationality
from .forecast import HORIZONS, forecast
from .seasonality import seasonality
from .valuation import iv_backtest, value_company


def _clean(o):
    if isinstance(o, dict):
        return {str(k): _clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_clean(v) for v in o]
    if isinstance(o, np.ndarray):
        return _clean(o.tolist())
    if isinstance(o, (np.floating, float)):
        f = float(o)
        return f if math.isfinite(f) else None
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, np.bool_):
        return bool(o)
    return o


def run(data: dict, n_draws: int = 8192, do_valuation: bool = True, do_forecast: bool = True,
        do_backtest: bool = True, use_gbm: bool = False, test_days: int = 500) -> dict:
    t0 = time.time()
    out = {"engine": "intrinsiq", "version": "1.0.0", "symbol": data.get("symbol"), "name": data.get("name")}
    st = data.get("settings") or {}
    if do_valuation:
        try:
            out["valuation"] = value_company(data, n=n_draws)
        except Exception as e:  # never let one part kill the other
            out["valuation"] = {"ok": False, "error": f"{type(e).__name__}: {e}"}
        if do_backtest and data.get("snapshots"):
            try:
                out["iv_backtest"] = iv_backtest(data, data["snapshots"], data.get("bars") or [])
            except Exception as e:
                out["iv_backtest"] = {"ok": False, "error": f"{type(e).__name__}: {e}"}
    try:
        v = out.get("valuation") or {}
        a = v.get("assumptions") or {}
        ke = a["rf"] + a["beta"] * a["erp"] + a.get("crp", 0) if v.get("ok") else None
        out["flags"] = company_flags(data, v, ke)
    except Exception as e:
        out["flags"] = {"verdict": "INSUFFICIENT DATA", "error": f"{type(e).__name__}: {e}", "checks": []}
    try:
        f = data.get("fundamentals") or {}
        ni = [x for x in (f.get("net_income_history") or []) if x is not None]
        pg = ni[-1] / ni[-2] - 1 if len(ni) >= 2 and ni[-2] > 0 else None
        out["irrational"] = irrationality(data, out.get("valuation"), pg)
    except Exception as e:
        out["irrational"] = {"verdict": "INSUFFICIENT DATA", "error": f"{type(e).__name__}: {e}", "checks": []}
    if data.get("bars"):
        try:
            out["seasonality"] = seasonality(data["bars"], data.get("sector_bars"), data.get("benchmark_bars"))
        except Exception as e:
            out["seasonality"] = {"verdict": "ERROR", "headline": f"{type(e).__name__}: {e}"}
    out["warning"] = stay_away(out)
    if do_forecast and data.get("bars"):
        try:
            out["forecast"] = forecast(data["bars"], HORIZONS, test_days=test_days, use_gbm=use_gbm,
                                       price_band=st.get("price_band"), holidays=st.get("holidays"))
        except Exception as e:
            out["forecast"] = {"ok": False, "error": f"{type(e).__name__}: {e}"}
    out["runtime_sec"] = round(time.time() - t0, 2)
    return _clean(out)


def stay_away(out: dict) -> dict | None:
    """Loud warning when the stock is dangerous: irrational price action, forensic red flags or poor health."""
    reasons, level = [], None
    irr = (out.get("irrational") or {}).get("verdict", "")
    if "IRRATIONAL" in irr:
        level = "STAY AWAY"
        reasons.append(("Price is moving irrationally (" + irr.split(" - ")[0].lower() + "): "
                        + ", ".join(c["label"] for c in out["irrational"]["checks"] if c["status"] == "red")))
    elif "STRETCHED" in irr:
        level = level or "CAUTION"
        reasons.append("Price action is stretched (" + irr.split(" - ")[0].lower() + ").")
    fl = out.get("flags") or {}
    if fl.get("severe"):
        level = "STAY AWAY"
        reasons.append("Severe red flags: " + ", ".join(fl["severe"]))
    if fl.get("verdict") == "RED":
        level = level or "STAY AWAY"
        reasons.append(f"Company health RED ({fl.get('n_red')} red flags, score {fl.get('score', 0):.0f}/100).")
    if not level:
        return None
    return {"level": level, "reasons": reasons,
            "message": ("Stay away: the risks below outweigh any model upside. Do not average down or chase."
                        if level == "STAY AWAY" else "Caution: size small and use a stop-loss.")}


def run_json(s: str, **kw) -> str:
    return json.dumps(run(json.loads(s), **kw))
