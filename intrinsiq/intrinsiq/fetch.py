"""Build an intrinsiq input from Yahoo Finance (yfinance) for an NSE/BSE symbol.

Runs on your own machine (needs internet + `pip install yfinance`).  Amounts are
converted to Rs crore and shares to crore so they match DalalQuant's convention.
Peers: pass NSE symbols of comparable companies; their multiples are fetched too.
"""
from __future__ import annotations

import datetime as dt

CR = 1e7


def _row(df, *names):
    for n in names:
        if df is not None and not df.empty and n in df.index:
            return df.loc[n].dropna().sort_index()
    return None


def _ysym(sym: str) -> str:
    s = sym.upper().strip()
    if s.startswith("^") or "." in s:
        return s
    return s + ".NS"


def _multiples(sym: str) -> dict:
    import yfinance as yf
    try:
        i = yf.Ticker(_ysym(sym)).info or {}
    except Exception:
        return {}
    return {"pe": i.get("trailingPE"), "ev_ebitda": i.get("enterpriseToEbitda"),
            "pb": i.get("priceToBook"), "ps": i.get("priceToSalesTrailing12Months")}


def fetch_company(symbol: str, peers: list | None = None, rf: float = 0.068, erp: float = 0.07,
                  years_of_prices: str = "max") -> dict:
    import yfinance as yf
    tk = yf.Ticker(_ysym(symbol))
    info = {}
    try:
        info = tk.info or {}
    except Exception:
        pass
    inc, cf, bs = tk.income_stmt, tk.cashflow, tk.balance_sheet
    hist = tk.history(period=years_of_prices, auto_adjust=True)
    bars = [{"t": ix.strftime("%Y-%m-%d"), "o": float(r.Open), "h": float(r.High), "l": float(r.Low),
             "c": float(r.Close), "v": float(r.Volume)} for ix, r in hist.iterrows() if r.Close == r.Close]
    if not bars:
        raise ValueError(f"no price history for {symbol}")

    def series(df, *names):
        s = _row(df, *names)
        return [] if s is None else [float(x) / CR for x in s.values]

    rev, ebit, ebitda = series(inc, "Total Revenue"), series(inc, "EBIT", "Operating Income"), series(inc, "EBITDA", "Normalized EBITDA")
    ni = series(inc, "Net Income", "Net Income Common Stockholders")
    fcf = series(cf, "Free Cash Flow")
    da = series(cf, "Depreciation And Amortization", "Depreciation Amortization Depletion")
    capex = [-x for x in series(cf, "Capital Expenditure")]
    divs = [-x for x in series(cf, "Cash Dividends Paid", "Common Stock Dividend Paid")]
    debt_iss = series(cf, "Net Issuance Payments Of Debt")
    intr = series(inc, "Interest Expense")
    tax_rate = info.get("effectiveTaxRate") or 0.2517
    fcff = fcf[:]
    if fcf and intr and len(intr) == len(fcf):                    # FCF from CFO-capex is after interest in Ind-AS often;
        fcff = [f + i * (1 - tax_rate) for f, i in zip(fcf, intr)]  # add back after-tax interest -> FCFF
    fcfe = [f + d for f, d in zip(fcf, debt_iss)] if fcf and debt_iss and len(debt_iss) == len(fcf) else []
    last = lambda df, *n: (lambda s: None if s is None or s.empty else float(s.iloc[-1]) / CR)(_row(df, *n))
    shares = (info.get("sharesOutstanding") or 0) / CR
    if not shares:
        raise ValueError("shares outstanding not available")
    data = {
        "name": info.get("longName") or symbol, "symbol": symbol.upper(), "price": bars[-1]["c"], "shares": shares,
        "fundamentals": {
            "revenue": rev[-1] if rev else None, "revenue_history": rev,
            "ebit": ebit[-1] if ebit else None, "ebit_history": ebit,
            "ebitda": ebitda[-1] if ebitda else None, "ebitda_history": ebitda,
            "net_income": ni[-1] if ni else None, "net_income_history": ni,
            "fcff": fcff[-1] if fcff else None, "fcff_history": fcff,
            "fcfe": fcfe[-1] if fcfe else None, "fcfe_history": fcfe,
            "da": da[-1] if da else None,
            "maintenance_capex": min(capex[-1], da[-1]) if capex and da else None,
            "dividends": divs[-1] if divs else None,
            "book_value": last(bs, "Stockholders Equity", "Common Stock Equity"),
            "intangibles": last(bs, "Goodwill And Other Intangible Assets", "Other Intangible Assets"),
            "total_debt": last(bs, "Total Debt") or 0.0,
            "cash": last(bs, "Cash And Cash Equivalents", "Cash Cash Equivalents And Short Term Investments") or 0.0,
        },
        "market": {"rf": rf, "erp": erp, "beta": info.get("beta") or 1.0, "tax": tax_rate},
        "assumptions": {},
        "peers": {"pe": [], "ev_ebitda": [], "pb": [], "ps": []},
        "bars": bars,
        "settings": {"financial": (info.get("sector") or "") == "Financial Services"},
        "source": f"yfinance {dt.date.today().isoformat()}",
    }
    try:
        data["period_ends"] = sorted(c.strftime("%Y-%m-%d") for c in inc.columns)[-len(rev):] if rev else []
    except Exception:
        data["period_ends"] = []
    if len(rev) >= 2 and rev[0] > 0:
        cagr = (rev[-1] / rev[0]) ** (1 / (len(rev) - 1)) - 1
        data["assumptions"]["g1"] = max(-0.05, min(0.25, cagr))
    for p in peers or []:
        m = _multiples(p)
        for k in data["peers"]:
            if m.get(k):
                data["peers"][k].append(float(m[k]))
    F = data["fundamentals"]
    for key, df, names in [("cfo", cf, ("Operating Cash Flow", "Cash Flow From Continuing Operating Activities")),
                           ("total_assets", bs, ("Total Assets",)),
                           ("total_liabilities", bs, ("Total Liabilities Net Minority Interest",)),
                           ("current_assets", bs, ("Current Assets",)), ("current_liabilities", bs, ("Current Liabilities",)),
                           ("long_term_debt", bs, ("Long Term Debt",)), ("receivables", bs, ("Accounts Receivable", "Receivables")),
                           ("ppe", bs, ("Net PPE",)), ("retained_earnings", bs, ("Retained Earnings",)),
                           ("gross_profit", inc, ("Gross Profit",)), ("sga", inc, ("Selling General And Administration",)),
                           ("shares", bs, ("Ordinary Shares Number", "Share Issued")),
                           ("book_value", bs, ("Stockholders Equity", "Common Stock Equity")),
                           ("total_debt", bs, ("Total Debt",)),
                           ("cash", bs, ("Cash And Cash Equivalents", "Cash Cash Equivalents And Short Term Investments"))]:
        h = series(df, *names)
        if h:
            F[key + "_history"] = h
            F.setdefault(key, h[-1])
    if da:
        F["da_history"] = da
    if intr:
        F["interest_expense"] = intr[-1]
    F["shares_history"] = [x for x in F.get("shares_history", [])]
    F.pop("shares", None)
    data["fundamentals"] = {k: v for k, v in F.items() if v not in (None, [])}
    return data
