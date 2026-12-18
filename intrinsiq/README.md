# intrinsiq — probabilistic intrinsic value and multi-horizon forecasting

The engine behind DalalQuant's **Valuation & Forecast Lab**. Pure Python (numpy + scipy); runs on a server, on your laptop, or in the browser through Pyodide.

| Module | What it does |
|---|---|
| `inputs.py` | Validation, robust normalisation of cash-flow histories, peer-multiple cleaning (MAD), Blume beta, range checks |
| `models.py` | 18 valuation models, vectorised over Monte-Carlo draws, with applicability rules (low payout, banks, r − g guard) |
| `distributions.py` | Marginals, Gaussian copula, nearest-correlation repair, scrambled Sobol sampling |
| `valuation.py` | Monte Carlo, Bayesian pooling with correlated errors, confidence intervals, decision rule, zones, confidence score, batch-means Monte-Carlo error, leave-one-model-out, sensitivity, point-in-time back-test |
| `forecast.py` | 1D/1W/1M/3M forecasts, GARCH(1,1)-t, variance ratio, walk-forward back-test, ensemble selection, conformal bands, Diebold–Mariano, split/bonus adjustment, circuit bands |
| `flags.py` | Health flags (Piotroski, Altman Z″, Beneish, …), irrational-move detector (SADF with simulated critical values, circuit streaks) |
| `seasonality.py` | Month-of-year cycles with Benjamini–Hochberg and leave-one-year-out validation |
| `engine.py` | `run(data)` → JSON for the web page / bridge, STAY AWAY logic |
| `fetch.py` | Build an input from Yahoo Finance for an NSE symbol |
| `cli.py` | Command line |

## Input format (all amounts in ₹ crore, shares in crore)

```json
{"name": "...", "symbol": "XYZ", "price": 1450, "shares": 20,
 "fundamentals": {"revenue": 12000, "revenue_history": [8000, 9100, 10400, 12000], "ebitda": 2400, "ebit": 1900,
                  "net_income": 1350, "fcff": 1300, "fcff_history": [900, 1100, 1250, 1300], "book_value": 8000,
                  "total_debt": 2500, "cash": 1200, "dps": 15},
 "market": {"rf": 0.068, "erp": 0.07, "beta": 1.05, "tax": 0.2517},
 "assumptions": {"g1": 0.14, "n1": 5, "n2": 5, "g_term": 0.055},
 "peers": {"pe": [24, 28, 31], "ev_ebitda": [14, 16, 18]},
 "bars": [{"t": "2024-01-01", "o": 0, "h": 0, "l": 0, "c": 0, "v": 0}],
 "snapshots": [{"date": "2023-06-01", "fundamentals": {}}],
 "settings": {"mos": 0.15, "p_buy": 0.65, "p_sell": 0.65, "price_band": 0.1, "financial": false}}
```

Everything except `price` and `shares` is optional: models that lack data are skipped with a reason.

## Tests

`python -m pytest tests` — 23 tests: Gordon/DCF identities, RI = book when ROE = kₑ, justified P/B identity, reverse-DCF recovery, copula correlation, non-PSD repair, input robustness, bank mode, Monte-Carlo noise, **no look-ahead** (changing future prices leaves past predictions identical), random walk shows no skill with calibrated bands, a predictable series is detected, bonus adjustment, circuit clipping, bubble detector (calm vs pump), SADF size under the null, RED/STAY AWAY, seasonality finds a real cycle and rejects noise, JSON safety. Verified on Python 3.12/3.13 with numpy 1.26 and 2.x and scipy 1.12 and 1.18.

Model output for research and education — not investment advice.
