"""
DalalQuant bridge — connects the DalalQuant web terminal to real market data and your broker.

Run it on your own computer (or a small server you control):

    pip install -r requirements.txt
    cp config.example.json config.json      # fill in your broker keys
    python bridge.py                         # serves http://127.0.0.1:8765

Then open https://gokaran-shukla.github.io/dalalquant → Algo & Brokers → Connect.

Why a bridge?  NSE/BSE do not offer a free public real-time feed that a web page can call,
and broker API secrets must never sit inside a public web page.  The bridge keeps your keys
on your machine and exposes one small REST contract for every broker.

Providers (set "broker" in config.json, or send header X-Broker):
    nse      – official NSE end-of-day bhavcopy files (with delivery %), cached locally; POST /nse/sync first
    yahoo    – Yahoo Finance via yfinance: delayed quotes + history, no trading, no keys needed
    zerodha  – Kite Connect (pip install kiteconnect)
    fyers    – Fyers API v3 (pip install fyers-apiv3)
    dhan     – DhanHQ (pip install dhanhq)
    angel    – Angel One SmartAPI (pip install smartapi-python pyotp)
    groww    – Groww Trade API (pip install growwapi)

Real-time streaming (/ws/live, /live/*, /agent/*): live_feed.py holds one push WebSocket to your broker
(Fyers, Zerodha, Angel One) for NSE and BSE ticks; agent.py watches it (ORB, VWAP, volume, fast moves,
NSE–BSE spread) and answers questions through Claude tools. Set "live.feed": "sim" to test after hours.

Fundamentals (/fundamentals), world markets (/global) and news (/news) come from yfinance and
public RSS feeds for every provider.  yfinance and RSS feeds are unofficial/free sources:
check their terms of use, and expect gaps.

IMPORTANT: the broker adapters follow each SDK's published interface but could not be tested
against live accounts by the author of this file.  Test every adapter in paper/small size first.
"""
from __future__ import annotations

import datetime as dt
import json
import logging
import math
import os
import threading
import time
import urllib.parse
import urllib.request
from functools import lru_cache
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from pydantic import BaseModel

log = logging.getLogger("dalalquant.bridge")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

HERE = Path(__file__).resolve().parent
CFG_PATH = Path(os.environ.get("DQ_CONFIG", HERE / "config.json"))
CFG: dict[str, Any] = json.loads(CFG_PATH.read_text()) if CFG_PATH.exists() else {}
TOKEN_STORE = HERE / ".tokens.json"


def cfg(path: str, default: Any = None) -> Any:
    cur: Any = CFG
    for part in path.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return os.environ.get("DQ_" + path.upper().replace(".", "_"), default)
        cur = cur[part]
    return cur


def load_tokens() -> dict:
    try:
        return json.loads(TOKEN_STORE.read_text())
    except Exception:
        return {}


def save_token(broker: str, value: Any) -> None:
    t = load_tokens()
    t[broker] = {"value": value, "date": dt.date.today().isoformat()}
    TOKEN_STORE.write_text(json.dumps(t))
    try:
        os.chmod(TOKEN_STORE, 0o600)
    except Exception:
        pass


def today_token(broker: str) -> Any:
    t = load_tokens().get(broker)
    return t["value"] if t and t.get("date") == dt.date.today().isoformat() else None


# --------------------------------------------------------------------------- symbols
INDEX_ALIASES = {  # DalalQuant name -> per-provider symbols
    "NIFTY 50": {"zerodha": "NSE:NIFTY 50", "fyers": "NSE:NIFTY50-INDEX", "yahoo": "^NSEI", "fo": "NIFTY"},
    "NIFTY BANK": {"zerodha": "NSE:NIFTY BANK", "fyers": "NSE:NIFTYBANK-INDEX", "yahoo": "^NSEBANK", "fo": "BANKNIFTY"},
    "SENSEX": {"zerodha": "BSE:SENSEX", "fyers": "BSE:SENSEX-INDEX", "yahoo": "^BSESN", "fo": "SENSEX"},
    "NIFTY IT": {"zerodha": "NSE:NIFTY IT", "fyers": "NSE:NIFTYIT-INDEX", "yahoo": "^CNXIT"},
    "NIFTY FIN SERVICE": {"zerodha": "NSE:NIFTY FIN SERVICE", "fyers": "NSE:FINNIFTY-INDEX", "yahoo": "NIFTY_FIN_SERVICE.NS", "fo": "FINNIFTY"},
    "NIFTY NEXT 50": {"zerodha": "NSE:NIFTY NEXT 50", "fyers": "NSE:NIFTYNXT50-INDEX", "yahoo": "^NSMIDCP", "fo": "NIFTYNXT50"},
    "INDIA VIX": {"zerodha": "NSE:INDIA VIX", "fyers": "NSE:INDIAVIX-INDEX", "yahoo": "^INDIAVIX"},
}
US_SYMBOLS = set(cfg("us_symbols", [
    "AAPL", "MSFT", "NVDA", "AMZN", "GOOGL", "META", "AVGO", "TSLA", "BRK.B", "JPM", "LLY", "V", "UNH", "XOM", "MA",
    "COST", "WMT", "JNJ", "PG", "HD", "NFLX", "ORCL", "BAC", "ABBV", "KO", "CVX", "MRK", "AMD", "PEP", "ADBE", "CRM",
    "CSCO", "TMO", "MCD", "INTC", "QCOM", "GS", "CAT", "IBM", "PLTR"]))


EXTRA_FILE = Path(__file__).with_name("symbols_extra.json")
try:
    EXTRA_SYMS: dict[str, dict] = json.loads(EXTRA_FILE.read_text()) if EXTRA_FILE.exists() else {}
except Exception:  # noqa: BLE001
    EXTRA_SYMS = {}


def yahoo_symbol(sym: str) -> str:
    if sym in INDEX_ALIASES:
        return INDEX_ALIASES[sym]["yahoo"]
    if sym in EXTRA_SYMS:
        return EXTRA_SYMS[sym]["yahoo"]
    if sym in US_SYMBOLS:
        return sym.replace(".", "-")
    return sym + ".NS"


def is_us(sym: str) -> bool:
    """True for anything served by Yahoo rather than the Indian broker (US stocks, BSE-only, crypto, foreign)."""
    return sym in US_SYMBOLS or sym in EXTRA_SYMS


# --------------------------------------------------------------------------- maths
def _ncdf(x: float) -> float:
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def bs_price(s: float, k: float, t: float, r: float, v: float, typ: str) -> float:
    if t <= 0 or v <= 0:
        return max(0.0, s - k) if typ == "CE" else max(0.0, k - s)
    d1 = (math.log(s / k) + (r + v * v / 2) * t) / (v * math.sqrt(t))
    d2 = d1 - v * math.sqrt(t)
    if typ == "CE":
        return s * _ncdf(d1) - k * math.exp(-r * t) * _ncdf(d2)
    return k * math.exp(-r * t) * _ncdf(-d2) - s * _ncdf(-d1)


def implied_vol(px: float, s: float, k: float, t: float, r: float, typ: str) -> float | None:
    if px <= 0 or t <= 0:
        return None
    lo, hi = 0.01, 3.0
    for _ in range(70):
        mid = (lo + hi) / 2
        if bs_price(s, k, t, r, mid, typ) > px:
            hi = mid
        else:
            lo = mid
    return (lo + hi) / 2


def bs_delta(s, k, t, r, v, typ):
    if not v or t <= 0:
        return None
    d1 = (math.log(s / k) + (r + v * v / 2) * t) / (v * math.sqrt(t))
    return _ncdf(d1) if typ == "CE" else _ncdf(d1) - 1


def fy_label(d: dt.date) -> tuple[str, int, int]:
    m, y = d.month, d.year
    if m >= 4:
        q, fy = (m - 4) // 3 + 1, y + 1
    else:
        q, fy = 4, y
    return f"Q{q} FY{str(fy)[2:]}", fy, q


# --------------------------------------------------------------------------- provider base
class Provider:
    name = "base"

    def quote(self, symbols: list[str], kind: str = "equity") -> dict:
        raise HTTPException(501, f"{self.name}: quotes not implemented")

    def history(self, symbol: str, days: int) -> list[dict]:
        return YahooProvider().history(symbol, days)

    def optionchain(self, underlying: str, expiry: str | None) -> dict:
        raise HTTPException(501, f"{self.name}: option chain not implemented")

    def intraday(self, symbol: str, interval: int, days: int) -> list[dict]:
        return YahooProvider().intraday(symbol, interval, days)

    def order(self, o: "OrderIn") -> dict:
        raise HTTPException(501, f"{self.name}: order placement not supported")

    def gtt_oco(self, symbol: str, qty: int, sl: float, tp: float, ltp: float, side: str, product: str) -> dict:
        raise HTTPException(501, f"{self.name}: GTT/OCO not available through this adapter — place the bracket in your broker app")

    def positions(self) -> list:
        return []

    def holdings(self) -> list:
        return []

    def funds(self) -> dict:
        return {}


class YahooProvider(Provider):
    """Delayed data, no trading. Works with no keys — good for first runs."""
    name = "yahoo"

    def __init__(self):
        import yfinance  # noqa: F401

    def quote(self, symbols, kind="equity"):
        import yfinance as yf
        ymap = {yahoo_symbol(s): s for s in symbols}
        out = {}
        data = yf.download(list(ymap), period="5d", interval="1d", group_by="ticker", progress=False, threads=True, auto_adjust=False)
        for ys, s in ymap.items():
            try:
                df = data[ys] if len(ymap) > 1 else data
                df = df.dropna(subset=["Close"])
                if df.empty:
                    continue
                lastrow, prev = df.iloc[-1], df.iloc[-2] if len(df) > 1 else df.iloc[-1]
                out[s] = {"ltp": float(lastrow["Close"]), "open": float(lastrow["Open"]), "high": float(lastrow["High"]),
                          "low": float(lastrow["Low"]), "prev_close": float(prev["Close"]), "volume": float(lastrow.get("Volume", 0) or 0)}
            except Exception:
                continue
        return out

    def history(self, symbol, days):
        import yfinance as yf
        period = "5y" if days > 1100 else "3y" if days > 730 else "2y" if days > 365 else "1y"
        df = yf.Ticker(yahoo_symbol(symbol)).history(period=period, interval="1d", auto_adjust=False)
        df = df.dropna(subset=["Close"])
        return [{"t": i.strftime("%Y-%m-%d"), "o": float(r.Open), "h": float(r.High), "l": float(r.Low), "c": float(r.Close),
                 "v": float(r.Volume or 0)} for i, r in df.tail(days).iterrows()]

    def intraday(self, symbol, interval, days):
        import yfinance as yf
        iv = {1: "1m", 2: "2m", 5: "5m", 15: "15m", 30: "30m", 60: "60m"}.get(interval, "5m")
        period = f"{min(days, 7 if iv == '1m' else 59)}d"
        df = yf.Ticker(yahoo_symbol(symbol)).history(period=period, interval=iv)
        df = df.dropna(subset=["Close"])
        return [{"t": i.tz_convert("Asia/Kolkata").strftime("%Y-%m-%d %H:%M") if i.tzinfo else i.strftime("%Y-%m-%d %H:%M"), "o": float(r.Open), "h": float(r.High),
                 "l": float(r.Low), "c": float(r.Close), "v": float(r.Volume or 0)} for i, r in df.iterrows()]


class ZerodhaProvider(Provider):
    """Kite Connect. Daily login: open http://127.0.0.1:8765/login/zerodha in a browser."""
    name = "zerodha"
    _instr: dict[str, dict] = {}

    def __init__(self):
        from kiteconnect import KiteConnect
        self.kite = KiteConnect(api_key=cfg("zerodha.api_key"))
        tok = today_token("zerodha") or cfg("zerodha.access_token")
        if not tok:
            raise HTTPException(401, "Zerodha: not logged in today — open /login/zerodha on the bridge")
        self.kite.set_access_token(tok)

    def _sym(self, s, kind):
        if s in INDEX_ALIASES:
            return INDEX_ALIASES[s]["zerodha"]
        return "NSE:" + s

    def _instruments(self, exch):
        key = exch + dt.date.today().isoformat()
        if key not in ZerodhaProvider._instr:
            ZerodhaProvider._instr[key] = self.kite.instruments(exch)
        return ZerodhaProvider._instr[key]

    def quote(self, symbols, kind="equity"):
        keys = {self._sym(s, kind): s for s in symbols}
        out = {}
        items = list(keys)
        for i in range(0, len(items), 450):
            q = self.kite.quote(items[i:i + 450])
            for k, v in q.items():
                o = v.get("ohlc", {})
                out[keys[k]] = {"ltp": v.get("last_price"), "open": o.get("open"), "high": o.get("high"), "low": o.get("low"),
                                "prev_close": o.get("close"), "volume": v.get("volume", 0)}
        return out

    def history(self, symbol, days):
        if is_us(symbol):
            return YahooProvider().history(symbol, days)
        if symbol in INDEX_ALIASES:
            exch, ts = INDEX_ALIASES[symbol]["zerodha"].split(":", 1)
        else:
            exch, ts = "NSE", symbol
        tok = next((x["instrument_token"] for x in self._instruments(exch) if x["tradingsymbol"] == ts), None)
        if tok is None:
            raise HTTPException(404, f"instrument not found: {symbol}")
        to = dt.date.today()
        frm = to - dt.timedelta(days=int(days * 1.5))
        rows = self.kite.historical_data(tok, frm, to, "day")
        return [{"t": r["date"].strftime("%Y-%m-%d"), "o": r["open"], "h": r["high"], "l": r["low"], "c": r["close"], "v": r["volume"]} for r in rows][-days:]

    def intraday(self, symbol, interval, days):
        if is_us(symbol):
            return YahooProvider().intraday(symbol, interval, days)
        exch, ts = (INDEX_ALIASES[symbol]["zerodha"].split(":", 1) if symbol in INDEX_ALIASES else ("NSE", symbol))
        tok = next((x["instrument_token"] for x in self._instruments(exch) if x["tradingsymbol"] == ts), None)
        iv = {1: "minute", 3: "3minute", 5: "5minute", 15: "15minute", 30: "30minute", 60: "60minute"}.get(interval, "5minute")
        to = dt.datetime.now()
        rows = self.kite.historical_data(tok, to - dt.timedelta(days=days + 3), to, iv)
        return [{"t": r["date"].strftime("%Y-%m-%d %H:%M"), "o": r["open"], "h": r["high"], "l": r["low"], "c": r["close"], "v": r["volume"]} for r in rows]

    def optionchain(self, underlying, expiry):
        name = INDEX_ALIASES.get(underlying, {}).get("fo", underlying)
        exch = "BFO" if name == "SENSEX" else "NFO"
        opts = [x for x in self._instruments(exch) if x["name"] == name and x["instrument_type"] in ("CE", "PE")]
        if not opts:
            raise HTTPException(404, f"no options for {underlying}")
        expiries = sorted({x["expiry"] for x in opts})
        exp = dt.date.fromisoformat(expiry) if expiry else expiries[0]
        spot = self.quote([underlying])[underlying]["ltp"]
        chain = [x for x in opts if x["expiry"] == exp]
        strikes = sorted({x["strike"] for x in chain})
        step = min((b - a) for a, b in zip(strikes, strikes[1:])) if len(strikes) > 1 else 50
        atm = min(strikes, key=lambda k: abs(k - spot))
        near = [k for k in strikes if abs(k - atm) <= 15 * step]
        keys = [f"{exch}:{x['tradingsymbol']}" for x in chain if x["strike"] in near]
        q = {}
        for i in range(0, len(keys), 450):
            q.update(self.kite.quote(keys[i:i + 450]))
        t = max((exp - dt.date.today()).days, 0.5) / 365
        r = float(cfg("risk_free", 0.065))
        rows = {}
        for x in chain:
            if x["strike"] not in near:
                continue
            v = q.get(f"{exch}:{x['tradingsymbol']}", {})
            ltp = v.get("last_price") or 0
            iv = implied_vol(ltp, spot, x["strike"], t, r, x["instrument_type"])
            leg = {"ltp": ltp, "oi": v.get("oi", 0), "chgoi": (v.get("oi", 0) or 0) - (v.get("oi_day_low", 0) or 0),
                   "iv": iv * 100 if iv else None, "delta": bs_delta(spot, x["strike"], t, r, iv, x["instrument_type"]),
                   "vol": v.get("volume", 0), "symbol": x["tradingsymbol"]}
            rows.setdefault(x["strike"], {"K": x["strike"]})["ce" if x["instrument_type"] == "CE" else "pe"] = leg
        return {"spot": spot, "step": step, "atm": atm, "expiry": exp.isoformat(), "expiries": [e.isoformat() for e in expiries[:8]],
                "rows": [rows[k] for k in sorted(rows) if "ce" in rows[k] and "pe" in rows[k]]}

    def order(self, o):
        k = self.kite
        exch = "NFO" if o.exchange == "NFO" else "NSE"
        oid = k.place_order(variety=k.VARIETY_REGULAR, exchange=exch, tradingsymbol=o.symbol,
                            transaction_type=k.TRANSACTION_TYPE_BUY if o.side == "BUY" else k.TRANSACTION_TYPE_SELL,
                            quantity=int(o.qty), product={"CNC": k.PRODUCT_CNC, "MIS": k.PRODUCT_MIS, "NRML": k.PRODUCT_NRML}[o.product],
                            order_type=k.ORDER_TYPE_LIMIT if o.type == "LIMIT" else k.ORDER_TYPE_MARKET,
                            price=o.price if o.type == "LIMIT" else None, tag=(o.tag or "DQ")[:20])
        return {"status": "PLACED", "order_id": oid}

    def positions(self):
        return [{"symbol": p["tradingsymbol"], "qty": p["quantity"], "avg_price": p["average_price"], "pnl": p["pnl"]} for p in self.kite.positions()["net"]]

    def gtt_oco(self, symbol, qty, sl, tp, ltp, side, product):
        k = self.kite
        exit_side = k.TRANSACTION_TYPE_SELL if side == "LONG" else k.TRANSACTION_TYPE_BUY
        orders = [{"exchange": "NSE", "tradingsymbol": symbol, "transaction_type": exit_side, "quantity": int(qty), "order_type": k.ORDER_TYPE_LIMIT,
                   "product": {"CNC": k.PRODUCT_CNC, "MIS": k.PRODUCT_MIS, "NRML": k.PRODUCT_NRML}.get(product, k.PRODUCT_CNC), "price": float(px)} for px in (sl, tp)]
        gid = k.place_gtt(trigger_type=k.GTT_TYPE_OCO, tradingsymbol=symbol, exchange="NSE", trigger_values=[float(sl), float(tp)], last_price=float(ltp), orders=orders)
        return {"status": "GTT_PLACED", "id": gid}

    def holdings(self):
        return [{"symbol": h["tradingsymbol"], "qty": h["quantity"] + h.get("t1_quantity", 0), "avg_price": h["average_price"]} for h in self.kite.holdings()]

    def funds(self):
        return self.kite.margins()


class _RateLimit:
    """Thread-safe sliding-window limiter (Fyers: 10 req/s, 200 req/min)."""

    def __init__(self, per_sec: int, per_min: int):
        from collections import deque
        self.ps, self.pm, self.q, self.lock = per_sec, per_min, deque(), threading.Lock()

    def wait(self):
        while True:
            with self.lock:
                now = time.time()
                while self.q and now - self.q[0] > 60:
                    self.q.popleft()
                last_sec = sum(1 for t in self.q if now - t < 1)
                if len(self.q) < self.pm and last_sec < self.ps:
                    self.q.append(now)
                    return
                pause = 0.15 if len(self.q) < self.pm else 60 - (now - self.q[0]) + 0.05
            time.sleep(max(pause, 0.05))


_FYERS_RL = _RateLimit(per_sec=8, per_min=170)


class FyersProvider(Provider):
    """Fyers API v3. Daily login: open /login/fyers on the bridge."""
    name = "fyers"

    def __init__(self):
        from fyers_apiv3 import fyersModel
        tok = today_token("fyers") or cfg("fyers.access_token")
        if not tok:
            raise HTTPException(401, "Fyers: not logged in today — open /login/fyers on the bridge")
        self.f = fyersModel.FyersModel(client_id=cfg("fyers.client_id"), token=tok, is_async=False, log_path="")

    def _sym(self, s):
        if s in INDEX_ALIASES:
            return INDEX_ALIASES[s]["fyers"]
        return f"NSE:{s}-EQ"

    def quote(self, symbols, kind="equity"):
        keys = {self._sym(s): s for s in symbols if not is_us(s)}
        out = {}
        items = list(keys)
        for i in range(0, len(items), 50):
            _FYERS_RL.wait()
            r = self.f.quotes(data={"symbols": ",".join(items[i:i + 50])})
            for d in r.get("d", []):
                v = d.get("v", {})
                s = keys.get(d.get("n"))
                if s:
                    out[s] = {"ltp": v.get("lp"), "open": v.get("open_price"), "high": v.get("high_price"), "low": v.get("low_price"),
                              "prev_close": v.get("prev_close_price"), "volume": v.get("volume", 0)}
        us = [s for s in symbols if is_us(s)]
        if us:
            out.update(YahooProvider().quote(us))
        return out

    def history(self, symbol, days):
        if is_us(symbol):
            return YahooProvider().history(symbol, days)
        end = dt.date.today()
        start = end - dt.timedelta(days=int(days * 1.46))
        bars, cur = [], start
        while cur < end:  # Fyers limits daily candles to 366 days per request
            nxt = min(cur + dt.timedelta(days=365), end)
            for attempt in range(4):
                _FYERS_RL.wait()
                r = self.f.history(data={"symbol": self._sym(symbol), "resolution": "D", "date_format": "1",
                                         "range_from": cur.isoformat(), "range_to": nxt.isoformat(), "cont_flag": "1"})
                limited = isinstance(r, dict) and (r.get("code") in (429, -429) or "limit" in str(r.get("message", "")).lower())
                if not limited:
                    break
                log.info("Fyers rate limit hit on %s, backing off", symbol)
                time.sleep(5 * (attempt + 1))
            if not isinstance(r, dict) or r.get("s") not in ("ok", "no_data"):
                msg = r.get("message") if isinstance(r, dict) else str(r)
                raise HTTPException(502, f"Fyers history {self._sym(symbol)}: {msg} (code {r.get('code') if isinstance(r, dict) else '?'})")
            for c in r.get("candles", []) or []:
                bars.append({"t": dt.datetime.fromtimestamp(c[0]).strftime("%Y-%m-%d"), "o": c[1], "h": c[2], "l": c[3], "c": c[4], "v": c[5]})
            cur = nxt + dt.timedelta(days=1)
        seen, out = set(), []
        for b in bars:
            if b["t"] not in seen:
                seen.add(b["t"]); out.append(b)
        return out[-days:]

    def intraday(self, symbol, interval, days):
        if is_us(symbol):
            return YahooProvider().intraday(symbol, interval, days)
        to = dt.date.today()
        r = self.f.history(data={"symbol": self._sym(symbol), "resolution": str(interval), "date_format": "1",
                                 "range_from": (to - dt.timedelta(days=days + 3)).isoformat(), "range_to": to.isoformat(), "cont_flag": "1"})
        return [{"t": dt.datetime.fromtimestamp(c[0]).strftime("%Y-%m-%d %H:%M"), "o": c[1], "h": c[2], "l": c[3], "c": c[4], "v": c[5]} for c in r.get("candles", [])]

    def optionchain(self, underlying, expiry):
        r = self.f.optionchain(data={"symbol": self._sym(underlying), "strikecount": 15, "timestamp": expiry or ""})
        d = r.get("data", {})
        rows, spot = {}, None
        for x in d.get("optionsChain", []):
            if x.get("option_type") not in ("CE", "PE"):
                spot = x.get("ltp", spot)
                continue
            k = x.get("strike_price")
            rows.setdefault(k, {"K": k})["ce" if x["option_type"] == "CE" else "pe"] = {
                "ltp": x.get("ltp"), "oi": x.get("oi", 0), "chgoi": x.get("oich", 0), "iv": None, "delta": None, "vol": x.get("volume", 0), "symbol": x.get("symbol")}
        strikes = sorted(rows)
        step = min((b - a) for a, b in zip(strikes, strikes[1:])) if len(strikes) > 1 else 50
        spot = spot or self.quote([underlying])[underlying]["ltp"]
        return {"spot": spot, "step": step, "atm": min(strikes, key=lambda k: abs(k - spot)) if strikes else None,
                "expiries": [e.get("date") for e in d.get("expiryData", [])], "rows": [rows[k] for k in strikes if "ce" in rows[k] and "pe" in rows[k]]}

    def order(self, o):
        sym = o.symbol if ":" in o.symbol else (f"NSE:{o.symbol}" if o.exchange == "NFO" else self._sym(o.symbol))
        r = self.f.place_order(data={"symbol": sym, "qty": int(o.qty), "type": 1 if o.type == "LIMIT" else 2, "side": 1 if o.side == "BUY" else -1,
                                     "productType": {"CNC": "CNC", "MIS": "INTRADAY", "NRML": "MARGIN"}[o.product], "limitPrice": o.price or 0,
                                     "stopPrice": 0, "validity": "DAY", "disclosedQty": 0, "offlineOrder": False, "orderTag": (o.tag or "DQ")[:20]})
        return {"status": "PLACED" if r.get("s") == "ok" else "ERROR", "order_id": r.get("id"), "message": r.get("message")}

    def positions(self):
        return [{"symbol": p["symbol"], "qty": p["netQty"], "avg_price": p["netAvg"], "pnl": p["pl"]} for p in self.f.positions().get("netPositions", [])]

    def holdings(self):
        return [{"symbol": h["symbol"].split(":")[-1].replace("-EQ", ""), "qty": h["quantity"], "avg_price": h["costPrice"]} for h in self.f.holdings().get("holdings", [])]

    def funds(self):
        return self.f.funds()


@lru_cache(maxsize=1)
def dhan_scrips() -> dict:
    """symbol -> security_id from Dhan's public scrip master (downloaded once per run)."""
    import csv, io, urllib.request
    url = cfg("dhan.scrip_master", "https://images.dhan.co/api-data/api-scrip-master.csv")
    text = urllib.request.urlopen(url, timeout=60).read().decode()
    out = {}
    for r in csv.DictReader(io.StringIO(text)):
        if r.get("SEM_EXM_EXCH_ID") == "NSE" and r.get("SEM_SEGMENT") == "E" and r.get("SEM_SERIES") == "EQ":
            out[r["SEM_TRADING_SYMBOL"]] = r["SEM_SMST_SECURITY_ID"]
    return out


class DhanProvider(Provider):
    name = "dhan"

    def __init__(self):
        import dhanhq as mod
        cid, tok = cfg("dhan.client_id"), cfg("dhan.access_token")
        if not (cid and tok):
            raise HTTPException(401, "Dhan: set dhan.client_id and dhan.access_token in config.json")
        if hasattr(mod, "DhanContext"):  # dhanhq >= 2.1
            self.d = mod.dhanhq(mod.DhanContext(cid, tok))
        else:
            self.d = mod.dhanhq(cid, tok)

    def quote(self, symbols, kind="equity"):
        ids = dhan_scrips()
        want = {int(ids[s]): s for s in symbols if s in ids}
        out = {}
        items = list(want)
        for i in range(0, len(items), 900):
            r = self.d.ohlc_data(securities={"NSE_EQ": items[i:i + 900]})
            data = (r.get("data") or {}).get("data", {}).get("NSE_EQ", {})
            for sid, v in data.items():
                s = want.get(int(sid))
                o = v.get("ohlc", {})
                if s:
                    out[s] = {"ltp": v.get("last_price"), "open": o.get("open"), "high": o.get("high"), "low": o.get("low"), "prev_close": o.get("close"), "volume": v.get("volume", 0)}
        return out

    def history(self, symbol, days):
        sid = dhan_scrips().get(symbol)
        if not sid or is_us(symbol):
            return YahooProvider().history(symbol, days)
        to = dt.date.today()
        frm = to - dt.timedelta(days=int(days * 1.5))
        r = self.d.historical_daily_data(security_id=sid, exchange_segment="NSE_EQ", instrument_type="EQUITY", from_date=frm.isoformat(), to_date=to.isoformat())
        d = r.get("data", {})
        ts = d.get("timestamp", [])
        return [{"t": dt.datetime.fromtimestamp(t).strftime("%Y-%m-%d"), "o": d["open"][i], "h": d["high"][i], "l": d["low"][i], "c": d["close"][i], "v": d["volume"][i]} for i, t in enumerate(ts)][-days:]

    def order(self, o):
        sid = dhan_scrips().get(o.symbol)
        if not sid:
            raise HTTPException(404, "Dhan security id not found for " + o.symbol)
        r = self.d.place_order(security_id=sid, exchange_segment=self.d.NSE, transaction_type=self.d.BUY if o.side == "BUY" else self.d.SELL,
                               quantity=int(o.qty), order_type=self.d.LIMIT if o.type == "LIMIT" else self.d.MARKET,
                               product_type={"CNC": self.d.CNC, "MIS": self.d.INTRA, "NRML": self.d.MARGIN}[o.product], price=o.price or 0)
        return {"status": r.get("status", "SENT"), "order_id": (r.get("data") or {}).get("orderId"), "message": r.get("remarks")}

    def positions(self):
        return [{"symbol": p.get("tradingSymbol"), "qty": p.get("netQty"), "avg_price": p.get("buyAvg"), "pnl": p.get("realizedProfit")} for p in (self.d.get_positions().get("data") or [])]

    def holdings(self):
        return [{"symbol": h.get("tradingSymbol"), "qty": h.get("totalQty"), "avg_price": h.get("avgCostPrice")} for h in (self.d.get_holdings().get("data") or [])]

    def funds(self):
        return self.d.get_fund_limits()


@lru_cache(maxsize=1)
def angel_scrips() -> dict:
    import urllib.request
    url = cfg("angel.scrip_master", "https://margincalculator.angelbroking.com/OpenAPI_File/files/OpenAPIScripMaster.json")
    rows = json.loads(urllib.request.urlopen(url, timeout=90).read())
    return {r["symbol"].replace("-EQ", ""): r["token"] for r in rows if r.get("exch_seg") == "NSE" and r.get("symbol", "").endswith("-EQ")}


class AngelProvider(Provider):
    name = "angel"
    _session: Any = None

    def __init__(self):
        from SmartApi import SmartConnect
        import pyotp
        if AngelProvider._session is None or AngelProvider._session[1] != dt.date.today():
            obj = SmartConnect(api_key=cfg("angel.api_key"))
            data = obj.generateSession(cfg("angel.client_code"), cfg("angel.pin"), pyotp.TOTP(cfg("angel.totp_secret")).now())
            if not data or not data.get("status"):
                raise HTTPException(401, "Angel One login failed: " + str(data))
            AngelProvider._session = (obj, dt.date.today())
        self.a = AngelProvider._session[0]

    def quote(self, symbols, kind="equity"):
        toks = angel_scrips()
        want = {toks[s]: s for s in symbols if s in toks}
        out = {}
        items = list(want)
        for i in range(0, len(items), 50):
            r = self.a.getMarketData(mode="OHLC", exchangeTokens={"NSE": items[i:i + 50]})
            for v in (r.get("data") or {}).get("fetched", []):
                s = want.get(v.get("symbolToken"))
                if s:
                    out[s] = {"ltp": v.get("ltp"), "open": v.get("open"), "high": v.get("high"), "low": v.get("low"), "prev_close": v.get("close"), "volume": v.get("tradeVolume", 0)}
        return out

    def history(self, symbol, days):
        tok = angel_scrips().get(symbol)
        if not tok:
            return YahooProvider().history(symbol, days)
        to = dt.datetime.now()
        frm = to - dt.timedelta(days=int(days * 1.5))
        r = self.a.getCandleData({"exchange": "NSE", "symboltoken": tok, "interval": "ONE_DAY", "fromdate": frm.strftime("%Y-%m-%d 09:15"), "todate": to.strftime("%Y-%m-%d 15:30")})
        return [{"t": c[0][:10], "o": c[1], "h": c[2], "l": c[3], "c": c[4], "v": c[5]} for c in (r.get("data") or [])][-days:]

    def intraday(self, symbol, interval, days):
        tok = angel_scrips().get(symbol)
        if not tok:
            return YahooProvider().intraday(symbol, interval, days)
        iv = {1: "ONE_MINUTE", 3: "THREE_MINUTE", 5: "FIVE_MINUTE", 15: "FIFTEEN_MINUTE", 30: "THIRTY_MINUTE", 60: "ONE_HOUR"}.get(interval, "FIVE_MINUTE")
        to = dt.datetime.now()
        r = self.a.getCandleData({"exchange": "NSE", "symboltoken": tok, "interval": iv, "fromdate": (to - dt.timedelta(days=days + 3)).strftime("%Y-%m-%d 09:15"), "todate": to.strftime("%Y-%m-%d %H:%M")})
        return [{"t": c[0][:16].replace("T", " "), "o": c[1], "h": c[2], "l": c[3], "c": c[4], "v": c[5]} for c in (r.get("data") or [])]

    def order(self, o):
        tok = angel_scrips().get(o.symbol)
        oid = self.a.placeOrder({"variety": "NORMAL", "tradingsymbol": o.symbol + "-EQ", "symboltoken": tok, "transactiontype": o.side, "exchange": "NSE",
                                 "ordertype": "LIMIT" if o.type == "LIMIT" else "MARKET", "producttype": {"CNC": "DELIVERY", "MIS": "INTRADAY", "NRML": "CARRYFORWARD"}[o.product],
                                 "duration": "DAY", "price": str(o.price or 0), "quantity": str(int(o.qty))})
        return {"status": "PLACED", "order_id": oid}

    def positions(self):
        return [{"symbol": p.get("tradingsymbol"), "qty": p.get("netqty"), "avg_price": p.get("netprice"), "pnl": p.get("pnl")} for p in (self.a.position().get("data") or [])]

    def holdings(self):
        return [{"symbol": h.get("tradingsymbol", "").replace("-EQ", ""), "qty": h.get("quantity"), "avg_price": h.get("averageprice")} for h in (self.a.holding().get("data") or [])]

    def funds(self):
        return self.a.rmsLimit()


class GrowwProvider(Provider):
    name = "groww"

    def __init__(self):
        from growwapi import GrowwAPI
        tok = cfg("groww.access_token")
        if not tok:
            raise HTTPException(401, "Groww: set groww.access_token in config.json")
        self.g = GrowwAPI(tok)

    def quote(self, symbols, kind="equity"):
        out = {}
        for s in symbols:
            if is_us(s) or s in INDEX_ALIASES:
                continue
            try:
                q = self.g.get_quote(exchange=self.g.EXCHANGE_NSE, segment=self.g.SEGMENT_CASH, trading_symbol=s)
                o = q.get("ohlc", {})
                out[s] = {"ltp": q.get("last_price"), "open": o.get("open"), "high": o.get("high"), "low": o.get("low"), "prev_close": o.get("close"), "volume": q.get("volume", 0)}
            except Exception as e:  # rate limits etc.
                log.debug("groww quote %s: %s", s, e)
        return out

    def order(self, o):
        g = self.g
        r = g.place_order(trading_symbol=o.symbol, quantity=int(o.qty), validity=g.VALIDITY_DAY, exchange=g.EXCHANGE_NSE, segment=g.SEGMENT_CASH,
                          product={"CNC": g.PRODUCT_CNC, "MIS": g.PRODUCT_MIS, "NRML": g.PRODUCT_NRML}[o.product],
                          order_type=g.ORDER_TYPE_LIMIT if o.type == "LIMIT" else g.ORDER_TYPE_MARKET,
                          transaction_type=g.TRANSACTION_TYPE_BUY if o.side == "BUY" else g.TRANSACTION_TYPE_SELL, price=o.price or 0)
        return {"status": r.get("order_status", "SENT"), "order_id": r.get("groww_order_id")}

    def holdings(self):
        r = self.g.get_holdings_for_user()
        return [{"symbol": h.get("trading_symbol"), "qty": h.get("quantity"), "avg_price": h.get("average_price")} for h in r.get("holdings", [])]

    def positions(self):
        r = self.g.get_positions_for_user()
        return [{"symbol": p.get("trading_symbol"), "qty": p.get("quantity"), "avg_price": p.get("net_price")} for p in r.get("positions", [])]

    def funds(self):
        return self.g.get_available_margin_details()


class NseProvider(Provider):
    """Official NSE end-of-day files (bhavcopy with delivery %), cached locally. Run /nse/sync first."""
    name = "nse"

    def quote(self, symbols, kind="equity"):
        import nse_data
        return nse_data.quotes([s for s in symbols if not is_us(s) and s not in INDEX_ALIASES])

    def history(self, symbol, days):
        import nse_data
        if is_us(symbol) or symbol in INDEX_ALIASES:
            return YahooProvider().history(symbol, days)
        bars = nse_data.history(symbol, days)
        return bars or YahooProvider().history(symbol, days)


PROVIDERS = {"nse": NseProvider, "yahoo": YahooProvider, "zerodha": ZerodhaProvider, "fyers": FyersProvider, "dhan": DhanProvider, "angel": AngelProvider, "groww": GrowwProvider}


# --------------------------------------------------------------------------- app
from contextlib import asynccontextmanager


@asynccontextmanager
async def _lifespan(_app):
    _start_scheduler()          # defined further down; runs once the server is up
    _agent_autostart()          # live NSE/BSE stream for the agent, if enabled
    yield


app = FastAPI(title="DalalQuant bridge", version="1.0", lifespan=_lifespan)
ALLOWED = cfg("allowed_origins", ["https://gokaran-shukla.github.io", "http://localhost:8000", "http://127.0.0.1:8000", "null"])
_cors = dict(allow_origins=ALLOWED, allow_methods=["*"], allow_headers=["*"], allow_credentials=False)
try:  # Starlette >= 0.38 handles Chrome Private Network Access itself
    import inspect
    if "allow_private_network" in inspect.signature(CORSMiddleware.__init__).parameters:
        _cors["allow_private_network"] = True
except Exception:
    pass
app.add_middleware(CORSMiddleware, **_cors)


@app.middleware("http")
async def private_network_access(request: Request, call_next):
    # Chrome's Private Network Access: lets a public https page talk to this local server.
    if request.method == "OPTIONS" and request.headers.get("access-control-request-private-network"):
        resp = await call_next(request)
        resp.headers["Access-Control-Allow-Private-Network"] = "true"
        return resp
    resp = await call_next(request)
    resp.headers["Access-Control-Allow-Private-Network"] = "true"
    return resp


def auth(authorization: str | None = Header(default=None)):
    need = cfg("bridge_token")
    if need and authorization != f"Bearer {need}":
        raise HTTPException(401, "bad bridge token")


def provider(x_broker: str | None = Header(default=None)) -> Provider:
    name = (cfg("force_broker") or x_broker or cfg("broker", "yahoo")).lower()
    if name not in PROVIDERS:
        raise HTTPException(400, f"unknown broker {name}")
    try:
        return PROVIDERS[name]()
    except HTTPException:
        raise
    except ImportError as e:
        raise HTTPException(500, f"{name}: SDK not installed ({e}). See requirements.txt")
    except Exception as e:
        raise HTTPException(500, f"{name}: {e}")


class OrderIn(BaseModel):
    symbol: str
    exchange: str = "NSE"
    side: str
    qty: float
    type: str = "MARKET"
    price: float | None = 0
    product: str = "CNC"
    tag: str | None = "DQ"


SYNC_FILE = Path(__file__).with_name("sync_state.json")


@app.get("/sync", dependencies=[Depends(auth)])
def sync_get():
    """Return the last saved app state (watchlists, settings, journal…) for multi-device sync."""
    if not SYNC_FILE.exists():
        return {"updated": 0, "state": {}}
    return json.loads(SYNC_FILE.read_text())


@app.put("/sync", dependencies=[Depends(auth)])
async def sync_put(request: Request):
    body = await request.json()
    if not isinstance(body, dict) or not isinstance(body.get("state"), dict):
        raise HTTPException(400, "expected {updated, state:{...}}")
    raw = json.dumps(body)
    if len(raw) > 8_000_000:
        raise HTTPException(413, "state too large (8 MB max)")
    cur = json.loads(SYNC_FILE.read_text()) if SYNC_FILE.exists() else {"updated": 0}
    if body.get("updated", 0) < cur.get("updated", 0) and not body.get("force"):
        raise HTTPException(409, "the bridge has a newer state — pull first (or force)")
    tmp = SYNC_FILE.with_suffix(".tmp")
    tmp.write_text(raw)
    tmp.replace(SYNC_FILE)
    return {"ok": True, "updated": body.get("updated"), "bytes": len(raw)}


@app.get("/health")
def health(x_broker: str | None = Header(default=None)):
    return {"status": "ok", "broker": (cfg("force_broker") or x_broker or cfg("broker", "yahoo")), "time": dt.datetime.now().isoformat(), "live_orders": bool(cfg("allow_live_orders", False))}


@app.get("/quote", dependencies=[Depends(auth)])
def quote(symbols: str, kind: str = "equity", p: Provider = Depends(provider)):
    syms = [s.strip() for s in symbols.split(",") if s.strip()]
    try:
        out = p.quote(syms, kind)
    except HTTPException as e:
        if e.status_code != 501:
            raise
        out = {}
    missing = [s for s in syms if s not in out]
    if missing and cfg("yahoo_fallback", True) and p.name != "yahoo":
        try:
            out.update(YahooProvider().quote(missing))
        except Exception as e:
            log.warning("yahoo fallback failed: %s", e)
    return {"quotes": out}


@app.get("/history", dependencies=[Depends(auth)])
def history(symbol: str, interval: str = "day", days: int = 1100, p: Provider = Depends(provider)):
    try:
        bars = p.history(symbol, min(days, 2000))
        if len(bars) > 30 or p.name == "yahoo":
            return {"bars": bars, "src": p.name}
        err = f"{p.name}: only {len(bars)} bars"
    except Exception as e:  # noqa: BLE001
        err = getattr(e, "detail", None) or str(e)
    log.warning("history %s failed on %s: %s", symbol, p.name, err)
    if cfg("yahoo_fallback", True) and p.name != "yahoo":
        bars = YahooProvider().history(symbol, min(days, 2000))
        if bars:
            return {"bars": bars, "src": "yahoo-fallback", "warning": err}
    raise HTTPException(502, err)


@app.get("/optionchain", dependencies=[Depends(auth)])
def optionchain(underlying: str, expiry: str | None = None, p: Provider = Depends(provider)):
    return p.optionchain(underlying, expiry)


@app.post("/order", dependencies=[Depends(auth)])
def order(o: OrderIn, p: Provider = Depends(provider)):
    if not cfg("allow_live_orders", False):
        raise HTTPException(403, "Live orders are disabled. Set \"allow_live_orders\": true in config.json once you have tested in paper mode.")
    if o.qty * (o.price or 0) > float(cfg("max_order_value", 200000)) and o.type == "LIMIT":
        raise HTTPException(403, "order value above max_order_value in config.json")
    log.info("ORDER %s %s %s x%s %s", p.name, o.side, o.symbol, o.qty, o.type)
    return p.order(o)


class GttIn(BaseModel):
    symbol: str
    qty: float
    sl: float
    tp: float
    ltp: float
    side: str = "LONG"
    product: str = "CNC"


@app.post("/gtt", dependencies=[Depends(auth)])
def gtt(g: GttIn, p: Provider = Depends(provider)):
    if not cfg("allow_live_orders", False):
        raise HTTPException(403, "Live orders are disabled in config.json")
    if not (g.sl < g.ltp < g.tp) and g.side == "LONG":
        raise HTTPException(400, "for a long position stop < LTP < target")
    return p.gtt_oco(g.symbol, int(g.qty), g.sl, g.tp, g.ltp, g.side, g.product)


@app.get("/positions", dependencies=[Depends(auth)])
def positions(p: Provider = Depends(provider)):
    return {"positions": p.positions()}


@app.get("/holdings", dependencies=[Depends(auth)])
def holdings(p: Provider = Depends(provider)):
    return {"holdings": p.holdings()}


@app.get("/funds", dependencies=[Depends(auth)])
def funds(p: Provider = Depends(provider)):
    return {"funds": p.funds()}


# ---- notifications, server-side alerts, morning brief -------------------------
class NotifyIn(BaseModel):
    title: str
    text: str
    channels: list[str] | None = None


@app.post("/notify", dependencies=[Depends(auth)])
def notify_ep(n: NotifyIn):
    import notify
    return {"result": notify.send(cfg, n.title, n.text, n.channels)}


@app.get("/alerts", dependencies=[Depends(auth)])
def alerts_get():
    import notify
    return {"rules": notify.load_rules()}


@app.post("/alerts", dependencies=[Depends(auth)])
async def alerts_set(request: Request):
    import notify
    body = await request.json()
    notify.save_rules(body.get("rules", []))
    return {"saved": len(body.get("rules", []))}


HI_WORDS = ("fed", "rbi", "repo", "inflation", "cpi", "crude", "opec", "war", "tariff", "sanction", "budget", "gdp", "rate cut", "rate hike", "fii")


def build_brief() -> tuple[str, str]:
    """Plain-text pre-market brief from Yahoo quotes + news headlines (no broker needed)."""
    lines = []
    try:
        y = YahooProvider()
        q = y.quote(["NIFTY 50", "NIFTY BANK", "SENSEX", "INDIA VIX"])
        for k, v in q.items():
            lines.append(f"{k}: {v['ltp']:.0f} ({(v['ltp'] / v['prev_close'] - 1) * 100:+.2f}%)")
        g = global_markets("^GSPC,^IXIC,^N225,^HSI,GC=F,BZ=F,INR=X,^TNX")["instruments"]
        names = {"^GSPC": "S&P 500", "^IXIC": "Nasdaq", "^N225": "Nikkei", "^HSI": "Hang Seng", "GC=F": "Gold", "BZ=F": "Brent", "INR=X": "USD/INR", "^TNX": "US 10Y"}
        lines.append("")
        lines.append("Global: " + " · ".join(f"{names[k]} {(v['ltp'] / v['prev_close'] - 1) * 100:+.1f}%" for k, v in g.items() if k in names))
    except Exception as e:
        lines.append(f"(market data unavailable: {e})")
    try:
        items = news()["items"]
        hot = [i for i in items if any(w in i["title"].lower() for w in HI_WORDS)][:6]
        if hot:
            lines.append("")
            lines.append("High-impact headlines:")
            lines += [f"• {i['title']} ({i['source']})" for i in hot]
    except Exception:
        pass
    try:
        import notify
        syms = sorted({r["sym"] for r in notify.load_rules()} | set(cfg("watchlist", [])))[:25]
        if syms:
            wq = YahooProvider().quote(syms)
            lines.append("")
            lines.append("Watchlist: " + " · ".join(f"{s} {(v['ltp'] / v['prev_close'] - 1) * 100:+.1f}%" for s, v in wq.items()))
    except Exception:
        pass
    lines.append("")
    lines.append("Open DalalQuant for opportunities and signals: https://gokaran-shukla.github.io/dalalquant")
    return f"DalalQuant morning brief · {dt.date.today():%a %d %b %Y}", "\n".join(lines)


@app.post("/brief/send", dependencies=[Depends(auth)])
def brief_send(text: str | None = None):
    import notify
    title, body = build_brief()
    if text:
        body = text + "\n\n" + body
    return {"result": notify.send(cfg, title, body), "preview": body}


def _start_scheduler():
    if cfg("scheduler", True):
        import notify
        def prov():
            name = (cfg("force_broker") or cfg("broker", "yahoo")).lower()
            return PROVIDERS[name]()
        notify.Scheduler(cfg, prov, build_brief, every=int(cfg("alert_poll_seconds", 180))).start()


# ---- intraday candles + live tick stream -------------------------------------
@app.get("/intraday", dependencies=[Depends(auth)])
def intraday(symbol: str, interval: int = 5, days: int = 5, p: Provider = Depends(provider)):
    return {"bars": p.intraday(symbol, interval, min(days, 30))}


@app.websocket("/ws/ticks")
async def ws_ticks(ws: WebSocket):
    """Streams {sym: {ltp, volume, ...}} every `every` seconds for ?symbols=A,B (token via ?token= if bridge_token set)."""
    import asyncio
    need = cfg("bridge_token")
    if need and ws.query_params.get("token") != need:
        await ws.close(code=4401)
        return
    await ws.accept()
    syms = [s for s in (ws.query_params.get("symbols") or "").split(",") if s][:200]
    every = max(1.0, float(ws.query_params.get("every", 2)))
    name = (cfg("force_broker") or ws.query_params.get("broker") or cfg("broker", "yahoo")).lower()
    try:
        prov = PROVIDERS[name]()
        while True:
            try:
                q = await asyncio.get_event_loop().run_in_executor(None, prov.quote, syms)
                await ws.send_json({"t": dt.datetime.now().isoformat(timespec="seconds"), "quotes": q})
            except Exception as e:
                await ws.send_json({"error": str(e)})
            await asyncio.sleep(every)
    except WebSocketDisconnect:
        return
    except Exception as e:
        try:
            await ws.send_json({"error": str(e)})
            await ws.close()
        except Exception:
            pass


# ---- real-time NSE/BSE stream (live_feed.py) + market agent (agent.py) ------------
import live_feed
import agent as dq_agent


def _live_feed_name() -> str:
    return (cfg("live.feed") or cfg("force_broker") or cfg("broker", "yahoo")).lower()


def _notify_send(title: str, text: str):
    import notify
    return notify.send(cfg, title, text)


_LIVE_CTX = {"cfg": cfg, "token": today_token, "index_aliases": INDEX_ALIASES, "make_provider": lambda n: PROVIDERS[n]()}
HUB = live_feed.FeedHub(lambda hub: live_feed.make_adapter(_live_feed_name(), hub, _LIVE_CTX), set(INDEX_ALIASES))
AGENT = dq_agent.MarketAgent(HUB, cfg, _notify_send)


def _agent_autostart():
    """"agent.autostart": true → stream the config watchlist (NSE, plus BSE legs if "agent.watch_bse") from bridge start-up."""
    if not cfg("agent.autostart", False):
        return
    syms = list(cfg("watchlist", [])) + list(cfg("agent.watch_indices", ["NIFTY 50", "NIFTY BANK", "SENSEX"]))
    if cfg("agent.watch_bse", False):
        syms += ["BSE:" + s for s in cfg("watchlist", [])]
    try:
        AGENT.watch(syms)
        log.info("agent watching %d symbols on %s", len(syms), _live_feed_name())
    except Exception as e:
        log.warning("agent autostart: %s (log in to your broker, then POST /live/restart)", e)


@app.websocket("/ws/live")
async def ws_live(ws: WebSocket):
    """Push stream of real NSE/BSE ticks from the broker WebSocket.

    Query: ?symbols=RELIANCE,BSE:RELIANCE,NIFTY 50&token=…&throttle=250
    Client → server: {"op":"sub","symbols":[…]} · {"op":"unsub","symbols":[…]}
    Server → client: {"type":"hello"|"ticks"|"bar"|"event"|"note"|"status"|"error", …}
      ticks: {"type":"ticks","d":{key: tick}} — coalesced to the latest tick per symbol every `throttle` ms
    """
    import asyncio
    need = cfg("bridge_token")
    if need and ws.query_params.get("token") != need:
        await ws.close(code=4401)
        return
    await ws.accept()
    loop = asyncio.get_running_loop()
    mine: set[str] = set()
    pending: dict[str, dict] = {}
    outq: asyncio.Queue = asyncio.Queue(maxsize=2000)
    throttle = min(2000, max(50, int(ws.query_params.get("throttle", cfg("live.throttle_ms", 250))))) / 1000

    def _put(msg):
        if not outq.full():
            outq.put_nowait(msg)

    def sink(kind, x):  # runs on the feed thread
        if kind == "tick":
            if x["k"] in mine:
                loop.call_soon_threadsafe(pending.__setitem__, x["k"], x)
        elif kind == "bar":
            if x["k"] in mine:
                loop.call_soon_threadsafe(_put, {"type": "bar", **{a: b for a, b in x.items() if a != "m"}})
        elif kind == "event":
            if x["k"] in mine or x["k"] == "*" or x["k"] in AGENT.owned:
                loop.call_soon_threadsafe(_put, {"type": "event", "e": x})
        elif kind in ("note", "status"):
            loop.call_soon_threadsafe(_put, {"type": kind, **x})

    async def sub(keys):
        keys = [k for k in keys if k and k.strip()][:300]
        try:
            added = await loop.run_in_executor(None, HUB.subscribe, keys)
            mine.update(added)
            await ws.send_json({"type": "subscribed", "symbols": sorted(mine), "snapshot": HUB.snapshot(added)})
        except Exception as e:
            await ws.send_json({"type": "error", "error": f"{_live_feed_name()}: {e}"})

    async def reader():
        while True:
            m = await ws.receive_json()
            op, keys = m.get("op"), list(m.get("symbols") or [])
            if op == "sub":
                await sub(keys)
            elif op == "unsub":
                ks = [live_feed.canon(k, HUB.index_names) for k in keys]
                HUB.unsubscribe([k for k in ks if k in mine])
                mine.difference_update(ks)

    async def writer():
        while True:
            try:
                msg = await asyncio.wait_for(outq.get(), timeout=throttle)
                await ws.send_json(msg)
            except asyncio.TimeoutError:
                pass
            if pending:
                d = dict(pending)
                pending.clear()
                await ws.send_json({"type": "ticks", "d": d})

    HUB.listeners.append(sink)
    try:
        await ws.send_json({"type": "hello", "feed": _live_feed_name(), "status": HUB.status_dict(), "params": AGENT.params(),
                            "events": AGENT.recent(limit=50)})
        first = [s for s in (ws.query_params.get("symbols") or "").split(",") if s.strip()]
        if first:
            await sub(first)
        tasks = [asyncio.create_task(reader()), asyncio.create_task(writer())]
        done, rest = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for t in rest:
            t.cancel()
        for t in done:
            if not t.cancelled() and t.exception() and not isinstance(t.exception(), (WebSocketDisconnect, RuntimeError)):
                log.warning("ws/live: %s", t.exception())
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        try:
            HUB.listeners.remove(sink)
        except ValueError:
            pass
        if mine:
            HUB.unsubscribe(list(mine))


@app.get("/live/status", dependencies=[Depends(auth)])
def live_status():
    return {**HUB.status_dict(), "configured_feed": _live_feed_name(), "agent_watching": sorted(AGENT.owned)}


@app.get("/live/snapshot", dependencies=[Depends(auth)])
def live_snapshot(symbols: str = ""):
    return {"quotes": AGENT.quotes([s for s in symbols.split(",") if s.strip()] or None)}


@app.get("/live/bars", dependencies=[Depends(auth)])
def live_bars(symbol: str, n: int = 120):
    return {"bars": HUB.get_bars(symbol, min(max(n, 1), 400))}


@app.post("/live/restart", dependencies=[Depends(auth)])
def live_restart():
    """Reconnect the feed (e.g. after the daily broker login)."""
    try:
        HUB.restart()
        return HUB.status_dict()
    except Exception as e:
        raise HTTPException(502, str(e))


class WatchIn(BaseModel):
    symbols: list[str]


@app.post("/agent/watch", dependencies=[Depends(auth)])
def agent_watch(w: WatchIn):
    """Symbols the agent keeps streaming (and alerting on) even with no page open."""
    try:
        return {"watching": AGENT.watch(w.symbols)}
    except Exception as e:
        raise HTTPException(502, f"{_live_feed_name()}: {e}")


@app.get("/agent/events", dependencies=[Depends(auth)])
def agent_events(since: int = 0, symbol: str | None = None, limit: int = 100):
    return {"events": AGENT.recent(symbol, min(limit, 1000), since)}


@app.get("/agent/params", dependencies=[Depends(auth)])
def agent_params_get():
    return AGENT.params()


@app.post("/agent/params", dependencies=[Depends(auth)])
async def agent_params_set(request: Request):
    return AGENT.set_params(await request.json())


class AgentAskIn(BaseModel):
    question: str
    history: list[dict] | None = None


@app.post("/agent/ask", dependencies=[Depends(auth)])
def agent_ask(a: AgentAskIn):
    """Ask the live-market agent a question; it reads the stream through tools (read-only, no orders)."""
    try:
        return AGENT.ask(a.question, a.history)
    except RuntimeError as e:
        raise HTTPException(400, str(e))


# ---- mutual funds (mfapi.in, AMFI data) · IPOs ---------------------------------
def _json(url, timeout=30):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 DalalQuant"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


# ---- symbol search (TradingView-style): full NSE list + ETFs + Yahoo for BSE/US/global/crypto --------------
_TYPE_MAP = {"EQUITY": "stock", "ETF": "etf", "INDEX": "index", "CRYPTOCURRENCY": "crypto", "FUTURE": "futures",
             "MUTUALFUND": "fund", "CURRENCY": "forex"}


def _rank(q: str, sym: str, name: str) -> int:
    q, sym, name = q.upper(), sym.upper(), name.upper()
    if sym == q:
        return 0
    if sym.startswith(q):
        return 1
    if name.startswith(q):
        return 2
    if any(w.startswith(q) for w in name.split()):
        return 3
    if q in sym:
        return 4
    if q in name:
        return 5
    return 99


@app.get("/symbols/search", dependencies=[Depends(auth)])
def symbols_search(q: str, kind: str = "all", limit: int = 40):
    q = q.strip()
    if not q:
        return {"rows": []}
    import nse_data
    rows: list[dict] = []
    if kind in ("all", "stock", "etf"):
        for r in nse_data.equity_list():
            if kind != "all" and r["type"] != kind:
                continue
            k = _rank(q, r["sym"], r["name"])
            if k < 99:
                rows.append(dict(r, rank=k))
    if kind in ("all", "index"):
        for k_, v in INDEX_ALIASES.items():
            k = _rank(q, k_, k_)
            if k < 99:
                rows.append({"sym": k_, "name": k_, "exch": "NSE" if "SENSEX" not in k_ else "BSE", "type": "index", "rank": k})
    have = {r["sym"] for r in rows}
    if kind in ("all", "stock", "etf", "crypto", "futures", "forex", "fund", "index", "global"):
        try:
            y = _json("https://query2.finance.yahoo.com/v1/finance/search?" + urllib.parse.urlencode(
                {"q": q, "quotesCount": 20, "newsCount": 0, "listsCount": 0}), timeout=10)
            for it in y.get("quotes", []):
                ys = it.get("symbol") or ""
                t = _TYPE_MAP.get(it.get("quoteType", ""), "other")
                if kind not in ("all", "global") and t != kind:
                    continue
                exch = it.get("exchDisp") or it.get("exchange") or ""
                base = ys[:-3] if ys.endswith((".NS", ".BO")) else ys
                if ys.endswith(".NS") and base in have:
                    continue  # already in the NSE list
                if ys.endswith(".BO") and ((it.get("shortname") or "").upper().replace(" ", "") in have or base in have):
                    continue  # BSE twin of an NSE stock
                if ys.endswith(".NS"):
                    sym, route = base, "broker"
                else:
                    sym, route = (base if ys.endswith(".BO") and base not in have else ys.replace("^", "")), "yahoo"
                rows.append({"sym": sym, "name": it.get("longname") or it.get("shortname") or ys, "exch": exch, "type": t,
                             "yahoo": ys, "route": route, "sector": it.get("sectorDisp") or it.get("sector") or "",
                             "industry": it.get("industryDisp") or it.get("industry") or "", "rank": 6 + _rank(q, base, it.get("shortname") or "") / 100})
                have.add(sym)
        except Exception as e:  # noqa: BLE001
            log.info("yahoo search failed: %s", e)
    rows.sort(key=lambda r: (r["rank"], len(r["sym"])))
    return {"rows": rows[:limit], "nse_list": len(nse_data.equity_list())}


@app.get("/scan/volatility", dependencies=[Depends(auth)])
def scan_volatility(years: float = 2, min_turnover_cr: float = 1.0):
    """Every NSE equity's volatility stats from the NSE EOD cache, with AMFI market cap and Large/Mid/Small category."""
    import nse_data
    res = nse_data.vol_scan(years, min_turnover_cr)
    if res["cached_days"] < 120:
        raise HTTPException(409, f"NSE end-of-day cache has only {res['cached_days']} days. Run the NSE sync first "
                                 "(Data & Settings → NSE official EOD → Sync NSE files), then scan again.")
    am = nse_data.amfi_mcap()
    for r in res["rows"]:
        a = am["rows"].get(r["sym"])
        if a:
            r.update(mcap_cr=a["mcap_cr"], rank=a["rank"], cat=a["cat"])
    res.update(amfi_period=am.get("period"), amfi_n=len(am["rows"]))
    return res


class SymReg(BaseModel):
    sym: str
    yahoo: str


@app.post("/symbols/register", dependencies=[Depends(auth)])
def symbols_register(r: SymReg):
    """Remember that a symbol is served by Yahoo (BSE-only, US, crypto, foreign) so quotes and history route there."""
    EXTRA_SYMS[r.sym] = {"yahoo": r.yahoo}
    EXTRA_FILE.write_text(json.dumps(EXTRA_SYMS, indent=1))
    return {"ok": True, "sym": r.sym, "yahoo": r.yahoo}


@app.get("/mf/search", dependencies=[Depends(auth)])
def mf_search(q: str):
    return {"rows": _json("https://api.mfapi.in/mf/search?q=" + urllib.parse.quote(q))[:50]}


@app.get("/mf/nav", dependencies=[Depends(auth)])
def mf_nav(code: str):
    d = _json(f"https://api.mfapi.in/mf/{urllib.parse.quote(code)}")
    rows = []
    for x in d.get("data", []):
        try:
            rows.append({"t": dt.datetime.strptime(x["date"], "%d-%m-%Y").date().isoformat(), "nav": float(x["nav"])})
        except (KeyError, ValueError):
            continue
    rows.sort(key=lambda r: r["t"])
    return {"meta": d.get("meta", {}), "nav": rows}


@app.get("/ipo", dependencies=[Depends(auth)])
def ipo():
    import nse_data
    cur = nse_data._api("ipo-current-issue", ttl=1800) or []
    up = nse_data._api("all-upcoming-issues?category=ipo", ttl=3600) or []
    return {"current": cur if isinstance(cur, list) else cur.get("data", []), "upcoming": up if isinstance(up, list) else up.get("data", [])}


# ---- NSE public data ------------------------------------------------------------
@app.post("/nse/sync", dependencies=[Depends(auth)])
def nse_sync(days: int = 760, fo_days: int = 60):
    import nse_data
    threading.Thread(target=nse_data.sync, args=(days, fo_days), daemon=True).start()
    return {"started": True, **nse_data.STATUS}


@app.get("/nse/status", dependencies=[Depends(auth)])
def nse_status():
    import nse_data
    n = len(list((nse_data.CACHE / "eq").glob("*.json")))
    return {**nse_data.STATUS, "eq_days_cached": n, "fo_days_cached": len(list((nse_data.CACHE / "fo").glob("*.json")))}


@app.get("/nse/fiidii", dependencies=[Depends(auth)])
def nse_fiidii():
    import nse_data
    return nse_data.fii_dii()


@app.get("/nse/deals", dependencies=[Depends(auth)])
def nse_deals():
    import nse_data
    return {"deals": nse_data.deals()}


@app.get("/nse/insider", dependencies=[Depends(auth)])
def nse_insider(symbol: str | None = None, days: int = 90):
    import nse_data
    return {"rows": nse_data.insider(symbol, days)}


@app.get("/nse/pledge", dependencies=[Depends(auth)])
def nse_pledge():
    import nse_data
    return {"rows": nse_data.pledges()}


@app.get("/nse/delivery", dependencies=[Depends(auth)])
def nse_delivery(symbol: str, days: int = 120):
    import nse_data
    return {"bars": [{"t": b["t"], "d": b.get("d"), "v": b["v"], "c": b["c"]} for b in nse_data.history(symbol, days, adjust=False)]}


@app.get("/nse/announcements", dependencies=[Depends(auth)])
def nse_announcements(days: int = 30):
    import nse_data
    return {"rows": nse_data.announcements(days)}


@app.get("/nse/fnoban", dependencies=[Depends(auth)])
def nse_fnoban():
    import nse_data
    return nse_data.fno_ban()


@app.get("/fo/buildup", dependencies=[Depends(auth)])
def fo_buildup():
    import nse_data
    return {"rows": nse_data.fo_buildup()}


@app.get("/fo/rollover", dependencies=[Depends(auth)])
def fo_rollover(symbol: str):
    import nse_data
    return nse_data.rollover(symbol) or {}


@app.get("/fo/participants", dependencies=[Depends(auth)])
def fo_participants():
    import nse_data
    return nse_data.participant_oi() or {}


@app.get("/fo/ivhistory", dependencies=[Depends(auth)])
def fo_ivhistory(symbol: str, days: int = 60):
    import nse_data
    return {"rows": nse_data.option_history(symbol, days)}


# ---- tradebook for the P&L report --------------------------------------------
@app.get("/tradebook", dependencies=[Depends(auth)])
def tradebook(frm: str | None = None, to: str | None = None, request: Request = None, p: Provider = Depends(provider)):
    """Executed trades. Most broker APIs only expose today's trades; Dhan exposes a dated history.
    For a full year import the tradebook CSV from the broker console into the P&L tab."""
    q = dict(request.query_params) if request else {}
    frm = q.get("from", frm) or (dt.date.today() - dt.timedelta(days=365)).isoformat()
    to = to or dt.date.today().isoformat()
    out, note = [], "today's trades only (broker API limit)"
    try:
        if p.name == "zerodha":
            for t in p.kite.trades():
                out.append({"symbol": t["tradingsymbol"], "date": str(t.get("fill_timestamp") or t.get("exchange_timestamp"))[:10], "side": t["transaction_type"],
                            "qty": t["quantity"], "price": t["average_price"], "segment": "INTRADAY" if t.get("product") == "MIS" else t.get("exchange", "EQ")})
        elif p.name == "fyers":
            for t in p.f.tradebook().get("tradeBook", []):
                out.append({"symbol": t["symbol"].split(":")[-1].replace("-EQ", ""), "date": str(t.get("orderDateTime", ""))[:10], "side": "BUY" if t.get("side") == 1 else "SELL",
                            "qty": t.get("tradedQty"), "price": t.get("tradePrice"), "segment": "INTRADAY" if t.get("productType") == "INTRADAY" else "EQ"})
        elif p.name == "angel":
            for t in (p.a.tradeBook().get("data") or []):
                out.append({"symbol": t.get("tradingsymbol", "").replace("-EQ", ""), "date": dt.date.today().isoformat(), "side": t.get("transactiontype"),
                            "qty": t.get("fillsize"), "price": t.get("fillprice"), "segment": "INTRADAY" if t.get("producttype") == "INTRADAY" else "EQ"})
        elif p.name == "dhan":
            note = "dated trade history"
            page = 0
            while page < 50:
                r = p.d.get_trade_history(frm, to, page)
                rows = r.get("data") or []
                if not rows:
                    break
                for t in rows:
                    out.append({"symbol": t.get("tradingSymbol") or t.get("customSymbol"), "date": str(t.get("exchangeTime") or t.get("createTime"))[:10],
                                "side": t.get("transactionType"), "qty": t.get("tradedQuantity"), "price": t.get("tradedPrice"),
                                "segment": "INTRADAY" if t.get("productType") == "INTRADAY" else "EQ"})
                page += 1
        elif p.name == "groww":
            note = "not available through the Groww API — import the P&L/tradebook CSV from the Groww app"
        else:
            note = "no tradebook for this provider"
    except Exception as e:
        raise HTTPException(500, f"tradebook: {e}")
    return {"trades": out, "note": note}


# ---- fundamentals (yfinance) ------------------------------------------------
_FCACHE: dict[str, tuple[float, dict]] = {}


@app.get("/fundamentals", dependencies=[Depends(auth)])
def fundamentals(symbol: str):
    if symbol in _FCACHE and time.time() - _FCACHE[symbol][0] < 6 * 3600:
        return _FCACHE[symbol][1]
    import yfinance as yf
    tk = yf.Ticker(yahoo_symbol(symbol))
    unit = 1e6 if is_us(symbol) else 1e7  # US$ million, or ₹ crore

    def row(df, *names):
        for n in names:
            if df is not None and not df.empty and n in df.index:
                return df.loc[n]
        return None

    inc = tk.quarterly_income_stmt
    cf = tk.quarterly_cashflow
    bs = tk.quarterly_balance_sheet
    rev, ebitda, ni = row(inc, "Total Revenue", "Operating Revenue"), row(inc, "EBITDA", "Normalized EBITDA"), row(inc, "Net Income", "Net Income Common Stockholders")
    fcf = row(cf, "Free Cash Flow")
    if rev is None or ni is None:
        raise HTTPException(404, "no fundamentals for " + symbol)
    q = []
    for col in sorted(rev.index):
        d = col.date() if hasattr(col, "date") else col
        label, fy, qn = fy_label(d)
        val = lambda s: (None if s is None or col not in s.index or s[col] != s[col] else float(s[col]) / unit)
        if val(rev) is None or val(ni) is None:
            continue
        q.append({"p": label, "fy": fy, "qn": qn, "rev": val(rev), "ebitda": val(ebitda), "np": val(ni), "fcf": val(fcf)})
    info = {}
    try:
        info = tk.info or {}
    except Exception:
        pass
    latest = lambda s: (float(s.dropna().iloc[0]) / unit if s is not None and not s.dropna().empty else None)
    out = {"q": q, "source": "yfinance",
           "shares": (info.get("sharesOutstanding") or 0) / unit or None,
           "debt": latest(row(bs, "Total Debt")), "cash": latest(row(bs, "Cash And Cash Equivalents", "Cash Cash Equivalents And Short Term Investments")),
           "equity": latest(row(bs, "Stockholders Equity", "Common Stock Equity")),
           "promoter": (info.get("heldPercentInsiders") or 0) * 100 or None,
           "fii": None, "dii": (info.get("heldPercentInstitutions") or 0) * 100 or None,
           "dy": (info.get("dividendYield") or 0) / (100 if (info.get("dividendYield") or 0) > 1 else 1) or None}
    _FCACHE[symbol] = (time.time(), out)
    return out


# ---- intrinsiq: probabilistic intrinsic value + multi-horizon forecast ---------------------
# The same Python engine the Valuation & Forecast Lab page runs in the browser (Pyodide).
# Running it here is faster and adds gradient-boosted trees when scikit-learn is installed.
def _intrinsiq():
    import sys as _s
    root = str(Path(__file__).resolve().parent.parent / "intrinsiq")
    if root not in _s.path:
        _s.path.insert(0, root)
    import intrinsiq.engine as eng
    import intrinsiq.fetch as fch
    return eng, fch


_ICACHE: dict[str, tuple[float, dict]] = {}


@app.get("/intrinsiq/resolve", dependencies=[Depends(auth)])
def intrinsiq_resolve(q: str):
    """Company name (or symbol) -> best NSE stock matches."""
    rows = [r for r in symbols_search(q, "stock", 10)["rows"] if r.get("type") == "stock"]
    return {"rows": rows}


@app.get("/intrinsiq/data", dependencies=[Depends(auth)])
def intrinsiq_data(symbol: str, peers: str = "", rf: float = 0.068, erp: float = 0.07):
    """Annual fundamentals (5 yrs incl. forensic items), full adjusted price history and peer multiples."""
    key = f"{symbol}|{peers}|{rf}|{erp}"
    if key in _ICACHE and time.time() - _ICACHE[key][0] < 6 * 3600:
        return _ICACHE[key][1]
    _, fch = _intrinsiq()
    sym = symbol.upper()
    yahoo = (EXTRA_SYMS.get(sym) or {}).get("yahoo") or (sym if "." in sym else sym + ".NS")
    try:
        data = fch.fetch_company(yahoo, [p for p in peers.split(",") if p.strip()][:12], rf=rf, erp=erp)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(502, f"could not fetch {symbol}: {e}")
    data["symbol"] = sym
    try:
        import nse_data
        for r in nse_data.pledges():
            if (r.get("sym") or "").upper() == sym and r.get("pledgedPct") is not None:
                data["fundamentals"]["pledge_pct"] = float(r["pledgedPct"])
                break
    except Exception:  # noqa: BLE001
        pass
    _ICACHE[key] = (time.time(), data)
    return data


@app.post("/intrinsiq/run", dependencies=[Depends(auth)])
async def intrinsiq_run(request: Request):
    eng, _ = _intrinsiq()
    data = await request.json()
    try:
        import sklearn  # noqa: F401
        gbm = True
    except Exception:  # noqa: BLE001
        gbm = False
    import asyncio
    return await asyncio.to_thread(eng.run, data, 8192, True, True, True, gbm)


# ---- world markets (yfinance) -----------------------------------------------
GLOBAL_MAP = {"GIFTNIFTY": None, "IN10Y": None}  # not on Yahoo; supply via your broker/data vendor


@app.get("/global", dependencies=[Depends(auth)])
def global_markets(ids: str):
    import yfinance as yf
    want = [i for i in ids.split(",") if i and GLOBAL_MAP.get(i, i)]
    data = yf.download(want, period="1y", interval="1d", group_by="ticker", progress=False, threads=True, auto_adjust=False)
    out = {}
    for i in want:
        try:
            df = (data[i] if len(want) > 1 else data).dropna(subset=["Close"])
            closes = [float(x) for x in df["Close"].tolist()]
            if len(closes) > 1:
                out[i] = {"ltp": closes[-1], "prev_close": closes[-2], "closes": closes}
        except Exception:
            continue
    return {"instruments": out}


# ---- news (RSS) ---------------------------------------------------------------
DEFAULT_FEEDS = [
    ("ET Markets", "https://economictimes.indiatimes.com/markets/rssfeeds/1977021501.cms"),
    ("Moneycontrol", "https://www.moneycontrol.com/rss/marketreports.xml"),
    ("Mint", "https://www.livemint.com/rss/markets"),
    ("CNBC", "https://www.cnbc.com/id/100003114/device/rss/rss.html"),
    ("Google News · India markets", "https://news.google.com/rss/search?q=sensex+OR+nifty+OR+RBI&hl=en-IN&gl=IN&ceid=IN:en"),
    ("Google News · India policy", "https://news.google.com/rss/search?q=cabinet+approves+OR+government+scheme+OR+PLI+OR+budget+India+economy&hl=en-IN&gl=IN&ceid=IN:en"),
    ("Google News · Global macro", "https://news.google.com/rss/search?q=federal+reserve+OR+crude+oil+OR+tariffs+stocks&hl=en-US&gl=US&ceid=US:en"),
]
_NEWS: dict[str, Any] = {"t": 0, "items": []}
_NLOCK = threading.Lock()


@app.get("/news", dependencies=[Depends(auth)])
def news():
    import feedparser
    with _NLOCK:
        if time.time() - _NEWS["t"] < 90:
            return {"items": _NEWS["items"]}
        items, seen = [], set()
        for src, url in [tuple(x) for x in cfg("news_feeds", DEFAULT_FEEDS)]:
            try:
                f = feedparser.parse(url)
                for e in f.entries[:40]:
                    title = (e.get("title") or "").strip()
                    key = title.lower()[:90]
                    if not title or key in seen:
                        continue
                    seen.add(key)
                    ts = e.get("published_parsed") or e.get("updated_parsed")
                    items.append({"title": title, "link": e.get("link"), "source": src,
                                  "time": dt.datetime(*ts[:6], tzinfo=dt.timezone.utc).isoformat() if ts else None,
                                  "summary": (e.get("summary") or "")[:300]})
            except Exception as ex:
                log.warning("feed %s failed: %s", src, ex)
        items.sort(key=lambda x: x["time"] or "", reverse=True)
        _NEWS.update(t=time.time(), items=items[:300])
        return {"items": _NEWS["items"]}


# ---- company profile, events, news (yfinance + Google News RSS) ---------------
_CCACHE: dict[str, tuple[float, dict]] = {}


@app.get("/company", dependencies=[Depends(auth)])
def company(symbol: str):
    if symbol in _CCACHE and time.time() - _CCACHE[symbol][0] < 3 * 3600:
        return _CCACHE[symbol][1]
    import urllib.parse
    import feedparser
    import yfinance as yf
    tk = yf.Ticker(yahoo_symbol(symbol))
    info = {}
    try:
        info = tk.info or {}
    except Exception:
        pass
    events = []
    try:
        cal = tk.calendar or {}
        if isinstance(cal, dict):
            for k in ("Earnings Date", "Ex-Dividend Date", "Dividend Date"):
                v = cal.get(k)
                if v:
                    vals = v if isinstance(v, list) else [v]
                    events.append({"type": k.replace(" Date", ""), "date": ", ".join(str(x)[:10] for x in vals), "detail": "(scheduled)"})
    except Exception:
        pass
    try:
        acts = tk.actions
        if acts is not None and not acts.empty:
            for idx, r in acts.tail(8).iloc[::-1].iterrows():
                if r.get("Dividends", 0):
                    events.append({"type": "Dividend", "date": idx.strftime("%Y-%m-%d"), "detail": f"{r['Dividends']:.2f} per share"})
                if r.get("Stock Splits", 0):
                    events.append({"type": "Split/bonus", "date": idx.strftime("%Y-%m-%d"), "detail": f"ratio {r['Stock Splits']:g}"})
    except Exception:
        pass
    name = info.get("shortName") or info.get("longName") or symbol
    q = urllib.parse.quote(f'"{name}" stock' if is_us(symbol) else f'"{name}" share OR stock OR results')
    region = "hl=en-US&gl=US&ceid=US:en" if is_us(symbol) else "hl=en-IN&gl=IN&ceid=IN:en"
    news = []
    try:
        f = feedparser.parse(f"https://news.google.com/rss/search?q={q}&{region}")
        for e in f.entries[:15]:
            ts = e.get("published_parsed")
            news.append({"title": e.get("title"), "link": e.get("link"), "source": (e.get("source") or {}).get("title", "Google News"),
                         "time": dt.datetime(*ts[:6], tzinfo=dt.timezone.utc).isoformat() if ts else None})
    except Exception as ex:
        log.warning("company news failed: %s", ex)
    out = {"name": name, "summary": info.get("longBusinessSummary"), "industry": info.get("industry"), "sector": info.get("sector"),
           "website": info.get("website"), "employees": info.get("fullTimeEmployees"), "city": info.get("city"),
           "officers": [{"name": o.get("name"), "title": o.get("title")} for o in (info.get("companyOfficers") or [])[:5]],
           "events": events, "news": news}
    _CCACHE[symbol] = (time.time(), out)
    return out


class AskIn(BaseModel):
    symbol: str
    question: str
    context: str


@app.post("/ask", dependencies=[Depends(auth)])
def ask(a: AskIn):
    """Company Q&A through the Anthropic Messages API. Needs "anthropic_api_key" in config.json."""
    import urllib.request
    key = cfg("anthropic_api_key") or os.environ.get("ANTHROPIC_API_KEY")
    if not key:
        raise HTTPException(400, "Set anthropic_api_key in bridge/config.json (or ANTHROPIC_API_KEY) to use the AI analyst.")
    model = cfg("anthropic_model", "claude-sonnet-5-5")
    system = ("You are an equity research analyst for Indian (NSE/BSE) and US markets. Answer the user's question about the company "
              "using the JSON dossier provided (prices, fundamentals, valuation, technicals, scenarios, drivers, risks, events, headlines) "
              "and your general knowledge of the business. Be specific and quantitative, structure the answer with short headings and bullets, "
              "give entry/exit levels when asked, separate facts in the dossier from your own judgement, flag if data_source says 'sim' "
              "(simulated demo data), and end with one line noting this is analysis, not investment advice.")
    body = json.dumps({"model": model, "max_tokens": 1500, "system": system,
                       "messages": [{"role": "user", "content": f"Dossier:\n{a.context[:60000]}\n\nQuestion: {a.question}"}]}).encode()
    req = urllib.request.Request("https://api.anthropic.com/v1/messages", data=body, method="POST",
                                 headers={"x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=110) as r:
            resp = json.loads(r.read())
    except urllib.error.HTTPError as e:
        raise HTTPException(e.code, e.read().decode()[:300])
    text = "".join(b.get("text", "") for b in resp.get("content", []) if b.get("type") == "text")
    return {"answer": text, "model": resp.get("model", model)}


# ---- general AI endpoint (market brief, document Q&A) --------------------------
AI_SYSTEMS = {
    "brief": ("You are the chief market strategist of an Indian equity desk. Using ONLY the JSON/market context provided, write today's "
              "pre-market brief for NSE/BSE: 1) one-paragraph market read, 2) global cues and what they mean for Indian sectors, "
              "3) sectors to favour / avoid, 4) the opportunity list with one line each, 5) risks and events to watch, 6) a 3-bullet game plan. "
              "Be concise, quantitative and neutral; flag if the context says the data is simulated; end with one line noting it is not investment advice."),
    "doc": ("You are an equity research analyst reading a company document (annual report, earnings-call transcript or filing). Answer the "
            "question using ONLY the numbered excerpts provided, quoting figures exactly and citing pages like [p. 12]. If the excerpts do "
            "not contain the answer, say so. Structure with short headings and bullets."),
}


class AiIn(BaseModel):
    task: str = "doc"
    prompt: str
    context: str


@app.post("/ai", dependencies=[Depends(auth)])
def ai(a: AiIn):
    key = cfg("anthropic_api_key") or os.environ.get("ANTHROPIC_API_KEY")
    if not key:
        raise HTTPException(400, "Set anthropic_api_key in bridge/config.json (or ANTHROPIC_API_KEY) to use AI features.")
    model = cfg("anthropic_model", "claude-sonnet-5-5")
    body = json.dumps({"model": model, "max_tokens": 2000, "system": AI_SYSTEMS.get(a.task, AI_SYSTEMS["doc"]),
                       "messages": [{"role": "user", "content": f"Context:\n{a.context[:120000]}\n\nTask: {a.prompt}"}]}).encode()
    req = urllib.request.Request("https://api.anthropic.com/v1/messages", data=body, method="POST",
                                 headers={"x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=150) as r:
            resp = json.loads(r.read())
    except urllib.error.HTTPError as e:
        raise HTTPException(e.code, e.read().decode()[:300])
    return {"answer": "".join(b.get("text", "") for b in resp.get("content", []) if b.get("type") == "text"), "model": resp.get("model", model)}


# ---- daily broker logins ------------------------------------------------------
def _restart_live_if(broker: str):
    if _live_feed_name() == broker and (HUB.subscribed() or AGENT.owned):
        try:
            HUB.restart()
        except Exception as e:
            log.warning("live feed restart after %s login: %s", broker, e)


@app.get("/login/zerodha")
def login_zerodha():
    from kiteconnect import KiteConnect
    return RedirectResponse(KiteConnect(api_key=cfg("zerodha.api_key")).login_url())


@app.get("/callback/zerodha")
def callback_zerodha(request_token: str):
    from kiteconnect import KiteConnect
    k = KiteConnect(api_key=cfg("zerodha.api_key"))
    s = k.generate_session(request_token, api_secret=cfg("zerodha.api_secret"))
    save_token("zerodha", s["access_token"])
    _restart_live_if("zerodha")
    return JSONResponse({"status": "Zerodha session saved for today. You can close this tab."})


def _setup_page(title: str, steps: list[str], code: int = 400) -> HTMLResponse:
    items = "".join(f"<li>{x}</li>" for x in steps)
    return HTMLResponse(f"""<!doctype html><meta charset=utf-8><title>DalalQuant bridge</title>
<body style="font:15px/1.6 system-ui,sans-serif;background:#0B0F17;color:#E6EAF2;max-width:720px;margin:40px auto;padding:0 20px">
<h2 style="color:#F5A524">{title}</h2><ol>{items}</ol>
<p style="color:#9AA4B5">After fixing, stop the bridge (Ctrl+C), start it again with <code>python bridge.py</code>, and reopen this page.</p></body>""", status_code=code)


def _fyers_session():
    """Build a Fyers SessionModel, or return an HTML page explaining exactly what is missing."""
    try:
        from fyers_apiv3 import fyersModel
    except ImportError:
        return None, _setup_page("Fyers library not installed", [
            "In the bridge terminal (inside the <code>.venv</code>) run: <code>pip install fyers-apiv3</code>"], 500)
    cid, sec = (cfg("fyers.client_id") or "").strip(), (cfg("fyers.secret_key") or "").strip()
    red = cfg("fyers.redirect_uri", "http://127.0.0.1:8765/callback/fyers")
    missing = [k for k, v in (("client_id", cid), ("secret_key", sec)) if not v]
    if missing:
        return None, _setup_page("Fyers keys missing in bridge/config.json", [
            "Log in to the <b>Fyers API dashboard</b> (myapi.fyers.in) → your app. Copy the <b>App ID</b> (looks like <code>XXXXXXXX-100</code>) and the <b>Secret ID</b>.",
            f"In <code>bridge/config.json</code> fill <code>\"fyers\": {{\"client_id\": \"XXXXXXXX-100\", \"secret_key\": \"…\", \"redirect_uri\": \"{red}\"}}</code> and set <code>\"broker\": \"fyers\"</code>.",
            f"In the Fyers app settings the <b>Redirect URL</b> must be exactly <code>{red}</code>.",
            "Missing now: <b>" + ", ".join(missing) + "</b>"])
    sess = fyersModel.SessionModel(client_id=cid, secret_key=sec, redirect_uri=red, response_type="code", grant_type="authorization_code")
    return sess, None


@app.get("/login/fyers")
def login_fyers():
    sess, err = _fyers_session()
    if err:
        return err
    try:
        return RedirectResponse(sess.generate_authcode())
    except Exception as e:  # noqa: BLE001
        log.exception("Fyers login URL failed")
        return _setup_page("Fyers login could not start", [f"Fyers said: <code>{e}</code>", "Check the App ID and Secret ID in <code>bridge/config.json</code>."], 500)


@app.get("/callback/fyers")
def callback_fyers(auth_code: str | None = None, s: str | None = None, message: str | None = None):
    if not auth_code:
        return _setup_page("Fyers did not return a login code", [
            f"Fyers said: <code>{message or s or 'no auth_code in the redirect'}</code>",
            "Make sure the Redirect URL in your Fyers app equals <code>redirect_uri</code> in config.json, then open <code>/login/fyers</code> again."])
    sess, err = _fyers_session()
    if err:
        return err
    sess.set_token(auth_code)
    try:
        r = sess.generate_token()
    except Exception as e:  # noqa: BLE001
        log.exception("Fyers token exchange failed")
        return _setup_page("Fyers login failed", [f"Fyers said: <code>{e}</code>", "Usually a wrong Secret ID, or the login code expired — open <code>/login/fyers</code> again."], 500)
    if not isinstance(r, dict) or "access_token" not in r:
        return _setup_page("Fyers refused the login", [f"Fyers said: <code>{r}</code>", "Check the Secret ID and the Redirect URL, then open <code>/login/fyers</code> again."])
    save_token("fyers", r["access_token"])
    _restart_live_if("fyers")
    return HTMLResponse("""<!doctype html><meta charset=utf-8><body style="font:16px system-ui;background:#0B0F17;color:#E6EAF2;text-align:center;padding-top:15vh">
<h2 style="color:#34D399">Fyers session saved for today ✓</h2><p>Go back to DalalQuant and press <b>Retry</b> (or Connect). You can close this tab.</p></body>""")


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host=cfg("host", "127.0.0.1"), port=int(cfg("port", 8765)))
