# Changelog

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
