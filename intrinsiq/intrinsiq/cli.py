"""Command line:  python -m intrinsiq.cli company.json [-o result.json]
               python -m intrinsiq.cli --fetch TCS        (needs yfinance + internet)"""
from __future__ import annotations

import argparse
import json
import sys

from .engine import run


def main(argv=None):
    ap = argparse.ArgumentParser(prog="intrinsiq", description="Probabilistic intrinsic value + multi-horizon forecast")
    ap.add_argument("input", nargs="?", help="company JSON file")
    ap.add_argument("--fetch", help="NSE symbol to fetch with yfinance (e.g. TCS, CDSL)")
    ap.add_argument("-o", "--out", help="write full JSON result here")
    ap.add_argument("--draws", type=int, default=8192)
    ap.add_argument("--gbm", action="store_true", help="add gradient-boosted trees (needs scikit-learn)")
    a = ap.parse_args(argv)
    if a.fetch:
        from .fetch import fetch_company
        data = fetch_company(a.fetch)
    elif a.input:
        data = json.load(open(a.input))
    else:
        ap.error("give a JSON file or --fetch SYMBOL")
    res = run(data, n_draws=a.draws, use_gbm=a.gbm)
    if a.out:
        json.dump(res, open(a.out, "w"), indent=1)
    print(summary(res))
    return 0


def summary(res: dict) -> str:
    L = [f"== {res.get('name')} ({res.get('symbol')}) =="]
    w = res.get("warning")
    if w:
        L.append(f"!!! {w['level']}: {w['message']}")
        L += [f"    - {r}" for r in w["reasons"]]
    fl, ir = res.get("flags") or {}, res.get("irrational") or {}
    if fl:
        L.append(f"Company health: {fl.get('verdict')} ({fl.get('n_green', 0)} green / {fl.get('n_amber', 0)} amber / {fl.get('n_red', 0)} red)")
    if ir:
        L.append(f"Price behaviour: {ir.get('verdict')}")
    se = res.get("seasonality") or {}
    if se:
        L.append(f"Seasonal cycle: {se.get('verdict')} - {se.get('headline')}")
    v = res.get("valuation") or {}
    if v.get("ok"):
        iv = v["intrinsic_value"]
        L.append(f"Price {v['price']:.2f} | intrinsic value median {iv['median']:.2f} "
                 f"(80% CI {iv['ci']['80'][0]:.2f} - {iv['ci']['80'][1]:.2f}; 95% CI {iv['ci']['95'][0]:.2f} - {iv['ci']['95'][1]:.2f})")
        pr, cf = v["probabilities"], v["confidence"]
        L.append(f"P(IV > price) {pr['p_iv_above_price']:.0%} | P(undervalued by {v['mos']:.0%}) {pr['p_undervalued_by_mos']:.0%} "
                 f"| P(overvalued) {pr['p_overvalued_by_mos']:.0%}  ->  {v['decision']}")
        L.append(f"Confidence {cf['grade']} ({cf['score']:.0f}/100) | zones: buy below {v['zones']['buy_below']:.2f}, "
                 f"sell above {v['zones']['sell_above']:.2f}")
        L.append(f"{'model':18s}{'point':>10s}{'median':>10s}{'5%':>10s}{'95%':>10s}{'weight':>8s}")
        for k, m in v["models"].items():
            q = m.get("q", {})
            f = lambda x: f"{x:10.1f}" if isinstance(x, (int, float)) else f"{'-':>10s}"
            L.append(f"{k:18s}{f(m.get('point'))}{f(m.get('median'))}{f(q.get('0.05'))}{f(q.get('0.95'))}{m.get('weight', 0):8.3f}")
        for k, why in v.get("skipped", {}).items():
            L.append(f"  skipped {k}: {why}")
    elif v:
        L.append("Valuation: " + str(v.get("error")))
    fc = res.get("forecast") or {}
    if fc.get("ok"):
        for k, H in fc["horizons"].items():
            t = H["today"]
            L.append(f"{k:>3s} -> {t['target_date']}: median {t['median_price']:.2f}  80% [{t['intervals']['80'][0]:.2f}, "
                     f"{t['intervals']['80'][1]:.2f}]  P(up) {t['p_up']:.0%}  | back-test: {H['verdict']}")
    elif fc:
        L.append("Forecast: " + str(fc.get("error")))
    L.append("Model output, not investment advice.")
    return "\n".join(L)


if __name__ == "__main__":
    sys.exit(main())
