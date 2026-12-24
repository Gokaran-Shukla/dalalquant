# Changelog

## v2.4.0 — 2026-12-24
### Changed: the older sections now run on real NSE closing data
- Markets, Market Mood, World, News, Large/Mid/Small, Company, Compare, Quant, Valuation Lab, Backtest, Portfolio, Alerts and the rest no longer start from simulated prices. A progress card shows while the data loads. Demo data appears only if the download fails, and the banner then says why.
- **Screener and Rankings** cover every NSE share (about 2,660) instead of 294. New screener fields: Sales growth 5Years, Free cash flow, Free cash flow yield, Pledged shares, Promoter change 6months, Institution change 6months, Traded value, Delivery. New presets: Cash machines; Promoters buying, no pledge.
- Real index levels, real India VIX, real FII/DII flows, and world indices, commodities and currencies with the date of each figure. World figures older than 4 days are shown but not used as signals.
- Large, Mid and Small Cap comparison uses the full lists: 100, 150 and about 1,300 shares.
- Any NSE share opens in Company, Quant and Backtest: its candles are fetched when you ask for it.
- Shares with an unlikely-to-repeat profit get no fair value and cannot reach BUY ZONE.
- Signal Track Record: the replay uses price signals only, because old company figures are not in the free data; simulated entries are removed from the ledger.
### Removed on real data
- US shares, simulated minute candles, demo funds and demo alternative data. Minute candles and option chains need your broker; the option chain is still theoretical until then and is labelled.
### Fixed
- **Earnings per share was last year's figure while the P/E covered the last four quarters.** Both now cover the last four quarters, in Stock Search too (for example Hindustan Petroleum 6.75, not 84.80). Checked against reported quarterly profits of about 200 companies. Book value follows the same price basis, which corrects Bosch after its share split.
- Loss-making companies no longer get a fair value.
- Wide tables no longer push the page sideways on phones. Index and quarter-on-year charts handle short histories.

## v2.3.0 — 2026-12-25
### New: Stocks and Sectors (real NSE closing data)
- **Today**: market in one page — breadth, index levels, movers, sectors, FII/DII flows, 52-week highs and lows, headlines. It is now the landing page.
- **Stock Search**: about 5,900 NSE and BSE companies; one page per share with price chart since 2019, score, good signs and warnings, financials, valuation against its sector, shareholding, technicals, risk and position size, past behaviour, peers, news and links. Shareable address `#stock/SYMBOL`.
- **Nifty 50, Nifty Next 50, Sensex, Large, Mid and Small Cap**: ranked best to worst, with heatmap and movers. **Most Volatile** large and mid caps, **Movers**, **Red Flags**, **My Watchlist**.
- **Sectors**: overview plus one tab for each of 19 sectors.
- Nightly GitHub Action (`market-data.yml`) calculates returns, risk and trend from NSE's daily files, adjusted with NSE's list of splits and bonuses, and publishes `market.json` on the `data` branch.
### Fixed
- Opening the keyboard on a phone redrew the page and took the focus away from the field being typed in.
- The pop-up of "opportunities" no longer appears when it would be based on simulated prices.

## v2.2.0 — 2026-12-25
### New: Model Arena (Quant → Model Arena)
- 23 published quant model families plus a random control: time-series momentum, EWMAC, Donchian, Kalman trend, 12−1 / 52-week-high / residual momentum, reversal, low volatility, betting against beta, seasonality, PCA stat-arb, cointegration pairs, GARCH volatility targeting, hidden-Markov regimes, minimum variance (Ledoit–Wolf), risk parity, HRP, Black–Litterman, ridge, boosted trees, neural network, signal blend.
- Walk-forward tests on real NSE prices (about 40 large caps from 2016, NIFTY 200 for two years, or your own bridge/CSV prices), never on the simulated demo data. Indian costs, next-day execution, futures roll, survivorship note.
- Skill-or-luck statistics: Newey–West t, deflated Sharpe, White's reality check, probability of backtest overfitting, sub-period and parameter checks, 50 random portfolios.
- Volatility contest (EWMA, GARCH, GJR, HAR; QLIKE and Diebold–Mariano), regime probabilities, next-month ranking with honest probabilities, sizing / impact / cost calculators.
### New: Model Derivations (Quant → Model Derivations)
- Every model derived step by step with colour-coded equations, what the code does, where it breaks, questions with answers, and its live test result.
### Fixed
- Coloured equations in the Valuation & Forecast Lab failed to render (KaTeX macro colours were not escaped).

## v2.1.0 — 2026-12-19
### New: Valuation & Forecast Lab (Quant → Valuation & Forecast Lab)
- Search any company by name (via the bridge) and get a full probabilistic valuation and multi-horizon price forecast from the new Python engine `intrinsiq/` (runs in your browser through Pyodide, or on the bridge).
- 18 intrinsic-value models, Monte-Carlo with Sobol sequences and a Gaussian copula, Bayesian pooling with correlated model errors, 50/80/90/95% confidence intervals, BUY/HOLD/SELL with probabilities, buy and sell zones, confidence score, sensitivity tornado, DCF grid, reverse DCF, leave-one-model-out.
- Next-day, next-week, next-month and next-quarter forecasts (random walk, drift, EWMA, AR(p), ridge, k-NN, OU mean reversion, damped Holt, optional gradient-boosted trees; GARCH(1,1)-t volatility with variance-ratio correction) with walk-forward back-tests, Diebold–Mariano tests and conformal-calibrated bands; predicted-vs-actual charts.
- Point-in-time intrinsic-value back-test with every model side by side and a "closest to reality" ranking.
- Company health green/red flags (Piotroski F, Altman Z″, Beneish M, cash conversion, leverage, interest cover, pledge, dilution, trend, liquidity) and a STAY AWAY warning.
- "Going crazy" detector: SADF bubble/crash test, moves in own-volatility units, NSE circuit streaks, volume surge, price vs intrinsic-value band.
- Seasonal cycle by calendar month for the stock, its sector and vs NIFTY, with Benjamini–Hochberg correction and leave-one-year-out validation; timing guidance.
- Indian-market handling: bonus/split auto-adjustment, circuit-band clipping, bank/NBFC mode, promoter pledge.
- Live ledger: every forecast is logged and scored when the real price arrives; CSV export.
- Built-in Guide, Math & proofs (KaTeX, colour-coded equations) and Practice quizzes.
- Bridge: `/intrinsiq/resolve`, `/intrinsiq/data`, `/intrinsiq/run`; requirements add numpy, scipy (scikit-learn optional).

## v2.0.0 — 2026-11-28
**Live site:** https://gokaran-shukla.github.io/dalalquant/ · **Classic (v1) site:** https://gokaran-shukla.github.io/dalalquant/classic/

### New
- **TradingView-quality price charts** (TradingView Lightweight Charts™, Apache-2.0) on Company, Strategy Lab and Intraday: smooth zoom and pan, crosshair with price and date labels, candles with volume, RSI / MACD / volume panes, buy-sell markers, level lines, 1M–All range buttons, PNG export.
- **Decision Lab**: runs nine quant engines per stock and flashes ENTER / ENTER IN PARTS / BUY ON DIP / WAIT / EXIT with confidence, stop-loss, target, R:R and position size. No call is given on simulated prices.
- **My Radar**: unlimited named watchlists, entry/exit call and market-cap columns, notes, sorting, drag-reorder, CSV, share links.
- **Smart lists**: whole-NSE high-volatility scan (NSE end-of-day files + AMFI market caps), Large / Mid / Small cap lists ordered by market cap, with a "why in or out" checker.
- **Symbol Search** (TradingView-style) across every NSE equity and ETF, indices, BSE, US/global and crypto; search bar on the Company tab.
- 120 more NSE stocks in the built-in universe (MAZDOCK, BDL, IRCTC, NSDL, …).
- Alternative data, execution & risk, installable app with sync, event-driven and ML ranking tabs.

### Improved
- Bigger, higher-contrast type and section bar; tidy forms (Algo & Brokers, Portfolio, Strategy Lab); full-width sector rotation map with non-overlapping labels.
- Bridge: Fyers rate limiting with back-off, Yahoo fallback per symbol, `/symbols/search`, `/scan/volatility`, `/gtt`, `/sync`.

### Classic version
The previous interface (canvas charts) is kept at **/classic/**. Both versions share the same watchlists and settings in your browser.

## v1.0.0 — 2026-11-16
First archived release (Zenodo DOI 10.5281/zenodo.24334668).
