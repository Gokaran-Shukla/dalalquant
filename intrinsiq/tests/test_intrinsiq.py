import datetime as dt
import json
import math
import os
import sys

import numpy as np
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from intrinsiq import models as M  # noqa: E402
from intrinsiq.distributions import sample  # noqa: E402
from intrinsiq.engine import run  # noqa: E402
from intrinsiq.forecast import adjust_corporate_actions, forecast  # noqa: E402
from intrinsiq.inputs import InputError, load_company  # noqa: E402
from intrinsiq.valuation import value_company  # noqa: E402

DEMO = os.path.join(os.path.dirname(__file__), "..", "examples", "demo_company.json")


def bars_from_returns(r, start=dt.date(2019, 1, 1), v=1e5):
    c = 1000 * np.exp(np.cumsum(r))
    d, out = start, []
    for i in range(len(r)):
        while d.weekday() > 4:
            d += dt.timedelta(days=1)
        out.append({"t": d.isoformat(), "c": float(c[i]), "v": v})
        d += dt.timedelta(days=1)
    return out


# ---------------------------------------------------------------- valuation maths
def test_pv_stream_equals_gordon_when_growth_constant():
    g, r, cf0 = 0.05, 0.11, 100.0
    path = M.growth_path(g, g, 5, 5)
    assert math.isclose(float(M.pv_stream(cf0, path, r, g)), cf0 * (1 + g) / (r - g), rel_tol=1e-10)


def test_guard_r_minus_g():
    assert np.isnan(M.pv_stream(100.0, M.growth_path(0.1, 0.10, 3, 3), 0.105, 0.10))


def test_residual_income_equals_book_when_roe_equals_ke():
    p = {"rf": 0.06, "beta": 1.0, "erp": 0.06, "bvps": 250.0, "n1": 5, "n2": 5, "payout": 0.3,
         "roe_term_spread": 0.0, "ri_persistence": 0.6}
    p["roe"] = M.cost_of_equity(p)
    assert math.isclose(float(M.residual_income(p)), 250.0, rel_tol=1e-9)


def test_justified_pb_matches_gordon_identity():
    # P/B = (ROE-g)/(ke-g)  <=>  P = D1/(ke-g) with D1 = B*ROE*(1-b) and g = ROE*b
    p = {"rf": 0.06, "beta": 1.0, "erp": 0.06, "bvps": 100.0, "roe": 0.18, "g_term": 0.06}
    ke, b = 0.12, 0.06 / 0.18
    assert math.isclose(float(M.justified_pb(p)), 100 * 0.18 * (1 - b) / (ke - 0.06), rel_tol=1e-9)


def test_reverse_dcf_recovers_growth():
    c = load_company(DEMO)
    p = dict(c.p)
    p["total_debt"] = 0.0          # keep WACC independent of the price we solve for
    p["g1"] = 0.12
    p["price"] = float(M.dcf_fcff(p))
    assert abs(M.reverse_dcf_growth(p) - 0.12) < 1e-6


def test_copula_recovers_correlation():
    S = sample({"a": {"dist": "normal", "mean": 0, "sd": 1}, "b": {"dist": "normal", "mean": 0, "sd": 1}}, {"a,b": 0.6}, 8192, 1)
    assert abs(np.corrcoef(S["a"], S["b"])[0, 1] - 0.6) < 0.03


def test_bad_correlation_matrix_is_repaired():
    specs = {k: {"dist": "normal", "mean": 0, "sd": 1} for k in "abc"}
    S = sample(specs, {"a,b": 0.95, "b,c": 0.95, "a,c": -0.95}, 1024, 0)  # not PSD
    assert all(np.isfinite(v).all() for v in S.values())


# ---------------------------------------------------------------- robustness of inputs
def test_missing_price_raises():
    with pytest.raises(InputError):
        load_company({"shares": 10})


def test_minimal_input_does_not_crash():
    r = value_company({"price": 100, "shares": 10, "fundamentals": {"net_income": 80, "book_value": 600}}, n=1024)
    assert r["ok"] and r["intrinsic_value"]["median"] > 0


def test_no_applicable_model_reports_cleanly():
    r = value_company({"price": 100, "shares": 10}, n=512)
    assert r["ok"] is False and "No valuation model" in r["error"]


def test_peer_outliers_removed():
    c = load_company({"price": 10, "shares": 1, "peers": {"pe": [20, 22, 25, 21, 400, -5, 0]}})
    assert c.peers["pe"].max() < 30


def test_bank_mode_skips_cash_flow_models():
    d = json.load(open(DEMO))
    d["settings"] = {"financial": True}
    r = value_company(d, n=1024)
    assert "dcf_fcff" in r["skipped"] and "justified_pb" in r["models"]


def test_valuation_demo_is_consistent():
    r = value_company(DEMO, n=4096)
    ci = r["intrinsic_value"]["ci"]
    assert ci["95"][0] <= ci["80"][0] <= r["intrinsic_value"]["median"] <= ci["80"][1] <= ci["95"][1]
    assert 0 <= r["confidence"]["score"] <= 100
    assert r["confidence"]["mc_se_p_under"] < 0.02            # Monte-Carlo noise is negligible
    assert abs(sum(m.get("weight", 0) for m in r["models"].values()) - 1) < 1e-6


# ---------------------------------------------------------------- forecasting
def test_no_look_ahead():
    rng = np.random.default_rng(0)
    r = rng.standard_normal(1200) * 0.012
    a = forecast(bars_from_returns(r), test_days=300)
    r2 = r.copy()
    r2[-40:] += 0.05                                            # change only the last 40 days
    b = forecast(bars_from_returns(r2), test_days=300)
    sa, sb = a["horizons"]["1D"]["series"], b["horizons"]["1D"]["series"]
    cut = len(sa["made"]) - 45                                  # predictions made before the change
    assert np.allclose(sa["pred"][:cut], sb["pred"][:cut]) and np.allclose(sa["lo80"][:cut], sb["lo80"][:cut])


def test_random_walk_has_no_skill_and_calibrated_bands():
    rng = np.random.default_rng(1)
    f = forecast(bars_from_returns(rng.standard_normal(1500) * 0.012))
    H = f["horizons"]["1D"]
    assert H["metrics"]["ensemble"]["oos_r2_vs_rw"] < 0.01
    assert abs(H["coverage"]["80"] - 0.80) < 0.07


def test_predictable_series_is_detected():
    rng = np.random.default_rng(3)
    e = rng.standard_normal(1800) * 0.012
    r = np.zeros(1800)
    for t in range(1, 1800):
        r[t] = 0.25 * r[t - 1] + e[t]
    m = forecast(bars_from_returns(r))["horizons"]["1D"]["metrics"]["ensemble"]
    assert m["oos_r2_vs_rw"] > 0.02 and m["dm_pvalue_vs_rw"] < 0.05


def test_bonus_issue_is_adjusted():
    rng = np.random.default_rng(2)
    r = rng.standard_normal(600) * 0.01
    b = bars_from_returns(r)
    for x in b[400:]:
        x["c"] /= 2
        x["v"] *= 2
    adj, acts = adjust_corporate_actions(b)
    assert acts and acts[0]["ratio"] == 2.0
    assert abs(math.log(adj[400]["c"] / adj[399]["c"])) < 0.1


def test_circuit_band_clips_one_day_range():
    rng = np.random.default_rng(4)
    f = forecast(bars_from_returns(rng.standard_normal(900) * 0.04), price_band=0.05)
    t = f["horizons"]["1D"]["today"]
    p = t["base_price"]
    assert t["intervals"]["95"][0] >= p * 0.95 - 1e-9 and t["intervals"]["95"][1] <= p * 1.05 + 1e-9


def test_engine_output_is_json():
    d = json.load(open(DEMO))
    rng = np.random.default_rng(5)
    d["bars"] = bars_from_returns(rng.standard_normal(800) * 0.015)
    out = run(d, n_draws=1024, test_days=200)
    json.dumps(out, allow_nan=False)
    assert out["valuation"]["ok"] and out["forecast"]["ok"]


# ---------------------------------------------------------------- flags and irrational moves
def test_irrational_detector_calm_vs_pump():
    from intrinsiq.flags import irrationality
    rng = np.random.default_rng(0)
    assert irrationality({"bars": bars_from_returns(rng.standard_normal(900) * 0.015)})["verdict"] == "NORMAL"
    r = rng.standard_normal(900) * 0.015
    r[-80:] += 0.012
    b = bars_from_returns(r)
    for i in range(len(b) - 4, len(b)):
        b[i]["c"] = b[i - 1]["c"] * 1.05
        b[i]["h"], b[i]["l"], b[i]["v"] = b[i]["c"], b[i]["c"] * 0.99, 5e5
    v = irrationality({"bars": b})
    assert v["verdict"].startswith("EUPHORIA") and v["down_points"] == 0


def test_sadf_size_under_null():
    from intrinsiq.flags import sadf_test
    rng = np.random.default_rng(11)
    rej = np.mean([sadf_test(np.cumsum(rng.standard_normal(400)), sims=300, seed=k)["p_value"] < 0.05 for k in range(60)])
    assert rej < 0.15


def test_flags_and_stay_away():
    from intrinsiq.engine import stay_away
    from intrinsiq.flags import company_flags
    bad = {"fundamentals": {"net_income_history": [100, -50, -80, -20], "revenue_history": [1000, 900, 800, 700],
                            "book_value": 300, "fcff_history": [-50, -70, -40, -60], "total_debt": 900, "cash": 10}}
    f = company_flags(bad)
    assert f["verdict"] == "RED"
    assert stay_away({"flags": f})["level"] == "STAY AWAY"


# ---------------------------------------------------------------- seasonality
def _seasonal_bars(effect, years=12, seed=0):
    rng = np.random.default_rng(seed)
    d, c, out = dt.date(2012, 1, 2), 100.0, []
    while d.year < 2012 + years:
        if d.weekday() < 5:
            c *= math.exp(rng.standard_normal() * 0.015 + effect.get(d.month, 0.0) / 21)
            out.append({"t": d.isoformat(), "c": c})
        d += dt.timedelta(days=1)
    return out


def test_seasonality_finds_real_cycle_and_rejects_noise():
    from intrinsiq.seasonality import seasonality
    real = seasonality(_seasonal_bars({3: 0.08, 4: 0.08, 5: 0.06, 8: -0.06, 9: -0.06}))
    assert real["verdict"] == "CYCLE" and "Apr" in real["stock"]["best_window"]["months"]
    noise = [seasonality(_seasonal_bars({}, seed=s))["verdict"] for s in range(8)]
    assert noise.count("CYCLE") <= 1
