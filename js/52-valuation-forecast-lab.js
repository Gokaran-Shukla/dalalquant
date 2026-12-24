'use strict';
/* ============================== VALUATION & FORECAST LAB (intrinsiq engine) ==============================
   Type a company → real data (bridge: yfinance annual statements + full price history; otherwise the terminal's data)
   → the Python engine (intrinsiq/, run in a Web Worker via Pyodide or on the bridge) computes:
     • 18 intrinsic-value models, Monte-Carlo (Sobol + Gaussian copula), Bayesian ensemble, confidence intervals
     • next day / week / month / quarter forecasts, walk-forward back-tests vs a random walk, calibrated bands
     • company health (green / red flags), irrational-move (bubble / panic) detector, seasonal cycle
   Every forecast is logged in the Live ledger and scored when the real price arrives. */
const IQ = Object.assign({ sym: null, res: null, data: null, busy: false, sub: 'overview', bt: '1D', src: null, err: null },
  { opts: Object.assign({ erp: 7.0, mos: 15, pbuy: 65, psell: 65, g1: '', gt: '', n1: 5, n2: 5, beta: '', draws: 8192, engine: 'auto', band: '', fin: 'auto', test: 500 }, LS.get('dq_iq_opts', {})) },
  { ledger: LS.get('dq_iq_ledger', []), recent: LS.get('dq_iq_recent', []) });
const IQ_SUBS = [['overview', 'Overview'], ['models', 'Models side-by-side'], ['forecast', 'Price forecast'], ['backtest', 'Back-test'], ['health', 'Health & red flags'], ['cycle', 'Seasonal cycle'], ['ledger', 'Live ledger'], ['guide', 'Guide'], ['math', 'Math & proofs'], ['practice', 'Practice']];
const iqE = s => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
const iqN = (x, d = 2) => x == null || !isFinite(x) ? '—' : Number(x).toLocaleString('en-IN', { minimumFractionDigits: d, maximumFractionDigits: d });
const iqP = (x, d = 1, sign = true) => x == null || !isFinite(x) ? '—' : (sign && x > 0 ? '+' : '') + (x * 100).toFixed(d) + '%';
const iqR = x => x == null || !isFinite(x) ? '—' : '₹' + iqN(x, x >= 1000 ? 0 : 2);
const iqDecCls = d => /BUY/.test(d || '') ? 'g' : /SELL/.test(d || '') ? 'r' : 'a';
function iqSave() { LS.set('dq_iq_opts', IQ.opts) }

/* ---------------------------------------------------------------- engine plumbing */
let _iqW = null, _iqSeq = 0; const _iqCb = {};
function iqWorker() {
  if (_iqW) return _iqW;
  _iqW = new Worker('js/intrinsiq-worker.js');
  _iqW.onmessage = e => { const m = e.data; if (m.type === 'progress') iqProg(m.pct, m.msg); else if (m.type === 'result' && _iqCb[m.id]) { _iqCb[m.id].ok(m.result); delete _iqCb[m.id] } else if (m.type === 'error') { const cb = _iqCb[m.id] || Object.values(_iqCb)[0]; if (cb) { cb.bad(new Error(m.error)); delete _iqCb[m.id] } } };
  _iqW.onerror = e => { Object.values(_iqCb).forEach(c => c.bad(new Error(e.message || 'worker failed'))); for (const k in _iqCb) delete _iqCb[k]; _iqW = null };
  return _iqW
}
function iqBase() { return location.href.replace(/[#?].*$/, '').replace(/[^/]*$/, '') }
function iqRunWorker(data, opt) { const id = ++_iqSeq; return new Promise((ok, bad) => { _iqCb[id] = { ok, bad }; iqWorker().postMessage({ type: 'run', id, data, opt, base: iqBase() }) }) }
function iqProg(pct, msg) { const b = $('#iqProg'), t = $('#iqProgT'); if (b) { b.parentElement.classList.add('on'); b.style.width = pct + '%' } if (t) t.textContent = msg || '' }

/* ---------------------------------------------------------------- data: terminal (quarterly) */
function iqQEnd(q) { const fy = q.fy, n = q.qn || q.q; const m = { 1: [fy - 1, 5, 30], 2: [fy - 1, 8, 30], 3: [fy - 1, 11, 31], 4: [fy, 2, 31] }[n]; if (!m) return null; return new Date(Date.UTC(m[0], m[1], m[2])) }
function iqSectorSyms(sym) { const s = S.bySym[sym]; if (!s) return []; return S.uni.filter(u => u.sector === s.sector && u.sym !== sym && u.mkt === s.mkt).map(u => u.sym) }
function iqPeerLists(sym) {
  const P = { pe: [], ev_ebitda: [], pb: [], ps: [] };
  for (const u of iqSectorSyms(sym)) { const m = S.M[u]; if (!m || !m.hasF) continue; if (m.pe > 0) P.pe.push(m.pe); if (m.evEb > 0) P.ev_ebitda.push(m.evEb); if (m.pb > 0) P.pb.push(m.pb); if (m.mcap > 0 && m.revTTM > 0) P.ps.push(m.mcap / m.revTTM) }
  return P
}
function iqMarket(beta) {
  const o = IQ.opts; return { rf: (S.cfg && S.cfg.rf != null ? S.cfg.rf : 6.8) / 100, erp: (+o.erp || 7) / 100, beta: o.beta !== '' ? +o.beta : (beta || 1), tax: 0.2517, aaa_yield: ((S.cfg && S.cfg.aaa) || 7.5) / 100 }
}
function iqAssump(g1def) {
  const o = IQ.opts, a = { n1: +o.n1 || 5, n2: +o.n2 || 5 };
  if (o.g1 !== '') a.g1 = +o.g1 / 100; else if (g1def != null) a.g1 = g1def;
  a.g_term = o.gt !== '' ? +o.gt / 100 : ((S.cfg && S.cfg.tg) || 5) / 100; return a
}
function iqSettings(fin) { const o = IQ.opts; return { mos: (+o.mos || 15) / 100, p_buy: (+o.pbuy || 65) / 100, p_sell: (+o.psell || 65) / 100, price_band: o.band ? +o.band / 100 : null, financial: o.fin === 'auto' ? !!fin : o.fin === 'yes' } }
function iqMonthly(bars) { const last = {}; for (const b of bars) last[String(b.t).slice(0, 7)] = b; return Object.values(last).map(b => ({ t: b.t, c: b.c })) }
function iqContext(sym) {
  const out = {}; const secs = iqSectorSyms(sym).filter(u => S.D[u] && S.D[u].bars && S.D[u].bars.length > 500 && S.D[u].src && S.D[u].src.px !== 'sim').slice(0, 15);
  if (secs.length >= 3) out.sector_bars = secs.map(u => iqMonthly(S.D[u].bars));
  const nm = S._niftyMap; if (nm && nm.size > 300) out.benchmark_bars = iqMonthly([...nm.entries()].sort().map(([t, c]) => ({ t, c })));
  return out
}
function iqFromApp(sym) {
  const s = S.bySym[sym], d = S.D[sym], m = S.M[sym] || {};
  if (!d || !d.bars || d.bars.length < 60) throw new Error('no price history for ' + sym);
  const q = d.q || [], L = q.length, T = (k, off) => (typeof ttm === 'function' ? ttm(q, k, off) : null);
  const hist = (k, base = 0) => { const h = []; for (let off = base + 16; off >= base; off -= 4) { const v = T(k, off); if (v != null) h.push(v) } return h };
  const F = {};
  const put = (key, k, base = 0) => { const h = hist(k, base); if (h.length) { F[key] = h[h.length - 1]; F[key + '_history'] = h } };
  put('revenue', 'rev'); put('ebitda', 'ebitda'); put('net_income', 'np'); if (!FIN.has(s.sector)) put('fcff', 'fcf');
  if (d.equity) F.book_value = d.equity; F.total_debt = d.debt || 0; F.cash = d.cash || 0;
  if (d.src.f === 'real') { const Y = d.y || [], h = (k, now) => { const a = Y.map(y => y[k]).filter(v => v != null); if (now != null) a.push(now); return a }; [['revenue', 'rev', m.revTTM], ['ebitda', 'ebitda', FIN.has(s.sector) ? null : m.ebitdaTTM], ['net_income', 'np', m.npTTM], ['fcff', 'fcf', m.fcfTTM]].forEach(([K, k, now]) => { const a = h(k, now); if (a.length) { F[K] = a[a.length - 1]; F[K + '_history'] = a } }) }
  const price = d.bars[d.bars.length - 1].c;
  if (m.dy && d.shares) F.dividends = m.dy * price * d.shares;
  const g1 = m.rev3y != null ? m.rev3y : m.rev5y != null ? m.rev5y : m.rev1y != null ? m.rev1y : null;
  const data = { name: s.name || sym, symbol: sym, price, shares: d.shares, fundamentals: F, market: iqMarket(m.beta), assumptions: iqAssump(g1 != null ? Math.max(-0.05, Math.min(0.25, g1)) : null),
    peers: iqPeerLists(sym), bars: d.bars.map(b => ({ t: b.t, o: b.o, h: b.h, l: b.l, c: b.c, v: b.v })), settings: iqSettings(FIN.has(s.sector)), snapshots: [] };
  if (!d.shares) delete data.shares;
  // point-in-time snapshots: every quarter with >= 4 quarters of history, valued 45 days after quarter end
  const pay = F.dividends && F.net_income > 0 ? F.dividends / F.net_income : 0.25;
  for (let off = 4; off <= L - 4; off += 1) {
    const qq = q[L - 1 - off]; const qe = iqQEnd(qq); if (!qe) continue; const dt = new Date(qe.getTime() + 45 * 864e5).toISOString().slice(0, 10);
    const Fs = {}; const ph = (key, k) => { const h = hist(k, off); if (h.length) { Fs[key] = h[h.length - 1]; Fs[key + '_history'] = h } };
    ph('revenue', 'rev'); ph('ebitda', 'ebitda'); ph('net_income', 'np'); if (!FIN.has(s.sector)) ph('fcff', 'fcf');
    if (d.equity) { let later = 0; for (let i = L - off; i < L; i++) later += q[i].np || 0; Fs.book_value = Math.max(d.equity - later * (1 - pay), d.equity * 0.2) }
    Fs.total_debt = F.total_debt; Fs.cash = F.cash; if (F.dividends) Fs.dividends = F.dividends * (Fs.net_income || 0) / (F.net_income || 1);
    data.snapshots.push({ date: dt, fundamentals: Fs })
  }
  data.snapshots.reverse();
  Object.assign(data, iqContext(sym));
  data._src = d.src && d.src.px === 'sim' ? 'sim' : 'app'; data._fsim = d.src && d.src.f === 'sim';
  return data
}

/* ---------------------------------------------------------------- data: bridge (annual, yfinance) */
async function iqFromBridge(sym) {
  const peers = iqSectorSyms(sym).slice(0, 12).join(',');
  const rf = (S.cfg && S.cfg.rf != null ? S.cfg.rf : 6.8) / 100;
  const d = await bridgeFetch(`/intrinsiq/data?symbol=${encodeURIComponent(sym)}&peers=${encodeURIComponent(peers)}&rf=${rf}&erp=${(+IQ.opts.erp || 7) / 100}`, { timeout: 90000 });
  d.market = Object.assign(d.market || {}, iqMarket(d.market && d.market.beta));
  d.assumptions = Object.assign(iqAssump(d.assumptions && d.assumptions.g1), {});
  d.settings = Object.assign(d.settings || {}, iqSettings(d.settings && d.settings.financial));
  const ap = iqPeerLists(sym); for (const k in ap) if (!(d.peers[k] || []).length && ap[k].length) d.peers[k] = ap[k];
  // point-in-time snapshots from annual statements (valued 60 days after each fiscal year end)
  const F = d.fundamentals || {}, ends = d.period_ends || [], N = ends.length; d.snapshots = [];
  for (let i = 1; i < N - 0; i++) {
    const cut = N - 1 - i; if (cut <= 0 && i === N - 1) { } const Fs = {};
    for (const k in F) { if (!k.endsWith('_history')) continue; const h = F[k]; const base = k.slice(0, -8); const take = h.slice(0, Math.max(0, h.length - (N - 1 - i))); if (take.length) { Fs[k] = take; Fs[base] = take[take.length - 1] } }
    if (!Fs.revenue && !Fs.net_income) continue;
    const dt = new Date(new Date(ends[i]).getTime() + 60 * 864e5).toISOString().slice(0, 10);
    if (i < N - 1 || true) d.snapshots.push({ date: dt, fundamentals: Fs })
  }
  Object.assign(d, iqContext(sym));
  d._src = 'live'; return d
}

/* ---------------------------------------------------------------- run */
async function iqRun(sym) {
  sym = (sym || IQ.sym || '').toUpperCase().trim(); if (!sym || IQ.busy) return;
  IQ.sym = sym; IQ.busy = true; IQ.err = null; renderIQ(); iqProg(2, 'Gathering data…');
  try {
    let data = null;
    if (S.bridge && S.bridge.ok) { try { iqProg(4, 'Fetching 5 years of statements and full price history from the bridge…'); data = await iqFromBridge(sym) } catch (e) { console.warn(e); toast('Bridge fetch failed — using the terminal data: ' + e.message) } }
    if (!data) { if (!S.bySym[sym]) throw new Error(`${sym} is not in the terminal. Connect the bridge (Setup → Algo & Brokers) to fetch any NSE company by name.`); data = iqFromApp(sym) }
    IQ.data = data; IQ.src = data._src;
    const opt = { draws: +IQ.opts.draws || 8192, test_days: +IQ.opts.test || 500 };
    let res;
    const useBridge = IQ.opts.engine === 'bridge' || (IQ.opts.engine === 'auto' && S.bridge && S.bridge.ok);
    if (useBridge && S.bridge && S.bridge.ok) { try { iqProg(40, 'Running the engine on your bridge (with gradient-boosted trees)…'); res = await bridgeFetch('/intrinsiq/run', { method: 'POST', body: JSON.stringify(data), timeout: 240000 }) } catch (e) { console.warn(e); res = null } }
    if (!res) res = await iqRunWorker(data, opt);
    res.src = data._src; res.fsim = !!data._fsim; res.ranAt = Date.now(); res.price = data.price;
    res.lastBars = data.bars.slice(-130).map(b => ({ t: b.t, c: b.c }));
    IQ.res = res; iqLedgerAdd(res); iqLedgerScore(sym, data.bars);
    IQ.recent = [sym].concat(IQ.recent.filter(x => x !== sym)).slice(0, 8); LS.set('dq_iq_recent', IQ.recent);
    iqProg(100, `Done in ${res.runtime_sec != null ? res.runtime_sec + ' s' : 'a few seconds'}.`)
  } catch (e) { IQ.err = e.message; iqProg(0, '') }
  IQ.busy = false; renderIQ();
  if (IQ.res && IQ.res.warning) { const w = $('#iqWarn'); if (w) w.classList.add('flash') }
}

/* ---------------------------------------------------------------- live ledger */
function iqLedgerAdd(res) {
  const fc = res.forecast, v = res.valuation; const L = IQ.ledger; const now = new Date().toISOString();
  if (fc && fc.ok) for (const [k, H] of Object.entries(fc.horizons)) {
    const t = H.today; const id = `${res.symbol}|${t.base_date}|${k}`; if (L.find(x => x.id === id)) continue;
    L.push({ id, sym: res.symbol, kind: 'price', h: k, made: now, base_date: t.base_date, base: t.base_price, target: t.target_date, pred: t.median_price, lo80: t.intervals['80'][0], hi80: t.intervals['80'][1], lo95: t.intervals['95'][0], hi95: t.intervals['95'][1], pup: t.p_up, skill: (H.metrics.ensemble || {}).oos_r2_vs_rw })
  }
  if (v && v.ok && fc && fc.ok) { const bd = fc.horizons['1D'].today.base_date; const id = `${res.symbol}|${bd}|IV`; if (!L.find(x => x.id === id)) { const tg = new Date(new Date(bd).getTime() + 365 * 864e5).toISOString().slice(0, 10); L.push({ id, sym: res.symbol, kind: 'iv', h: '1Y', made: now, base_date: bd, base: v.price, target: tg, pred: v.intrinsic_value.median, lo80: v.intrinsic_value.ci['80'][0], hi80: v.intrinsic_value.ci['80'][1], lo95: v.intrinsic_value.ci['95'][0], hi95: v.intrinsic_value.ci['95'][1], pup: v.probabilities.p_iv_above_price, decision: v.decision }) } }
  IQ.ledger = L.slice(-3000); LS.set('dq_iq_ledger', IQ.ledger)
}
function iqLedgerScore(sym, bars) {
  if (!bars || !bars.length) return; const idx = new Map(bars.map((b, i) => [String(b.t).slice(0, 10), i])); const dates = bars.map(b => String(b.t).slice(0, 10)); let ch = false;
  for (const r of IQ.ledger) {
    if (r.sym !== sym || r.actual != null) continue; if (r.target > dates[dates.length - 1]) continue;
    let i = idx.get(r.target); if (i == null) { i = dates.findIndex(d => d >= r.target); if (i < 0) continue }
    r.actual = bars[i].c; r.actual_date = dates[i]; r.in80 = r.actual >= r.lo80 && r.actual <= r.hi80; r.in95 = r.actual >= r.lo95 && r.actual <= r.hi95;
    r.dir_ok = r.kind === 'iv' ? (Math.sign(r.pred - r.base) === Math.sign(r.actual - r.base)) : (Math.abs(r.pred / r.base - 1) < 1e-6 ? null : Math.sign(r.pred - r.base) === Math.sign(r.actual - r.base)); r.err = r.actual / r.pred - 1; ch = true
  }
  if (ch) LS.set('dq_iq_ledger', IQ.ledger)
}
function iqLedgerRefresh() { const syms = [...new Set(IQ.ledger.filter(r => r.actual == null).map(r => r.sym))]; for (const s of syms) { const d = S.D[s]; if (d && d.bars && d.src && d.src.px !== 'sim') iqLedgerScore(s, d.bars) } }

/* ---------------------------------------------------------------- SVG helpers */
function iqScale(a, b, A, B) { const k = (B - A) / ((b - a) || 1); return x => A + (x - a) * k }
function iqRing(score, color, size = 54) { const r = size / 2 - 5, c = 2 * Math.PI * r, f = Math.max(0, Math.min(1, score / 100)); return `<svg class="ring" width="${size}" height="${size}" viewBox="0 0 ${size} ${size}"><circle cx="${size / 2}" cy="${size / 2}" r="${r}" fill="none" stroke="var(--p3)" stroke-width="6"/><circle cx="${size / 2}" cy="${size / 2}" r="${r}" fill="none" stroke="${color}" stroke-width="6" stroke-linecap="round" stroke-dasharray="${c * f} ${c}" transform="rotate(-90 ${size / 2} ${size / 2})"/><text x="50%" y="54%" text-anchor="middle" class="tx" style="font:700 13px Space Grotesk,Inter">${Math.round(score)}</text></svg>` }
function iqRangeChart(v) {
  const W = 760, H = 230, iv = v.intrinsic_value, ci = iv.ci, p = v.price, z = v.zones, hs = iv.histogram;
  const lo = Math.min(ci['95'][0], p, z.buy_below) * 0.92, hi = Math.max(ci['95'][1], p, z.sell_above) * 1.06; const X = iqScale(lo, hi, 30, W - 20);
  const mx = Math.max(...hs.counts); const Y = iqScale(0, mx, 150, 30); let bars = '';
  hs.counts.forEach((c, i) => { const a = X(hs.edges[i]), b = X(hs.edges[i + 1]); bars += `<rect x="${a}" y="${Y(c)}" width="${Math.max(0.5, b - a - 0.6)}" height="${150 - Y(c)}" fill="var(--iq-b)" opacity=".55"/>` });
  const band = (k, y, h, op) => `<rect x="${X(ci[k][0])}" y="${y}" width="${X(ci[k][1]) - X(ci[k][0])}" height="${h}" rx="5" fill="var(--iq-v)" opacity="${op}"/>`;
  const ticks = []; for (let i = 0; i <= 6; i++) { const t = lo + (hi - lo) * i / 6; ticks.push(`<text x="${X(t)}" y="${H - 4}" text-anchor="middle">${iqN(t, 0)}</text>`) }
  return `<svg viewBox="0 0 ${W} ${H}" width="100%" role="img" aria-label="Intrinsic value distribution">
   <rect x="${X(lo)}" y="24" width="${Math.max(0, X(z.buy_below) - X(lo))}" height="${H - 50}" fill="var(--iq-g)" opacity=".07"/>
   <rect x="${X(z.sell_above)}" y="24" width="${Math.max(0, X(hi) - X(z.sell_above))}" height="${H - 50}" fill="var(--iq-r)" opacity=".07"/>
   ${bars}
   ${band('95', 160, 30, .18)}${band('80', 165, 20, .3)}${band('50', 170, 10, .55)}
   <line x1="${X(iv.median)}" x2="${X(iv.median)}" y1="20" y2="196" stroke="var(--iq-v)" stroke-width="2"/>
   <text x="${X(iv.median)}" y="14" text-anchor="middle" class="tx" style="font-weight:700">IV ${iqN(iv.median, 0)}</text>
   <line x1="${X(p)}" x2="${X(p)}" y1="20" y2="196" stroke="var(--tx)" stroke-width="2" stroke-dasharray="4 3"/>
   <text x="${X(p)}" y="${X(p) > X(iv.median) ? 28 : 28}" dx="${X(p) > X(iv.median) ? 6 : -6}" text-anchor="${X(p) > X(iv.median) ? 'start' : 'end'}" class="tx">Price ${iqN(p, 0)}</text>
   <text x="${X(lo) + 6}" y="40" style="fill:var(--iq-g);font-weight:600">BUY ZONE &lt; ${iqN(z.buy_below, 0)}</text>
   <text x="${X(hi) - 6}" y="40" text-anchor="end" style="fill:var(--iq-r);font-weight:600">SELL ZONE &gt; ${iqN(z.sell_above, 0)}</text>
   ${ticks.join('')}</svg>
   <div class="legend"><span><i style="background:var(--iq-b);opacity:.55"></i>Monte-Carlo distribution of intrinsic value</span><span><i style="background:var(--iq-v);opacity:.55"></i>50% / 80% / 95% confidence intervals</span><span><i style="background:var(--tx)"></i>Current price</span></div>`
}
function iqTornado(s) {
  const T = (s.tornado || []).filter(t => t.swing != null).slice(0, 8); if (!T.length) return '<p class="muted">Not available.</p>'; const base = s.base_point;
  const vals = T.flatMap(t => [t.iv_at_low, t.iv_at_high]).concat([base]); const lo = Math.min(...vals), hi = Math.max(...vals); const W = 520, rh = 26, H = T.length * rh + 30; const X = iqScale(lo, hi, 130, W - 20);
  const NAMES = { rf: 'Risk-free rate', erp: 'Equity risk premium', beta: 'Beta', g1: 'Growth (stage 1)', g_term: 'Terminal growth', cf_mult: 'Cash-flow level', mult_mult: 'Peer multiples', kd: 'Cost of debt', roe: 'Return on equity' };
  return `<svg viewBox="0 0 ${W} ${H}" width="100%">${T.map((t, i) => { const y = 10 + i * rh; const a = X(Math.min(t.iv_at_low, t.iv_at_high)), b = X(Math.max(t.iv_at_low, t.iv_at_high)); const lowIsLeft = t.iv_at_low < t.iv_at_high;
    return `<text x="124" y="${y + 15}" text-anchor="end" class="tx">${NAMES[t.param] || t.param}</text><rect x="${a}" y="${y + 4}" width="${X(base) - a}" height="16" rx="3" fill="${lowIsLeft ? 'var(--iq-r)' : 'var(--iq-g)'}" opacity=".75"/><rect x="${X(base)}" y="${y + 4}" width="${b - X(base)}" height="16" rx="3" fill="${lowIsLeft ? 'var(--iq-g)' : 'var(--iq-r)'}" opacity=".75"/>` }).join('')}
   <line x1="${X(base)}" x2="${X(base)}" y1="4" y2="${H - 22}" stroke="var(--tx)"/><text x="${X(base)}" y="${H - 6}" text-anchor="middle" class="tx">base ${iqN(base, 0)}</text></svg>
   <div class="legend"><span><i style="background:var(--iq-r)"></i>value when the input is at its 10th percentile</span><span><i style="background:var(--iq-g)"></i>at its 90th percentile</span></div>`
}
function iqFan(fc, lastBars) {
  const W = 760, H = 280; let hist = (lastBars || []).filter(b => b && isFinite(b.c)).slice(-120); if (!hist.length) { const t0 = Object.values(fc.horizons)[0].today; hist = [{ t: t0.base_date, c: t0.base_price }] } const n = hist.length; const hz = Object.values(fc.horizons); const maxH = Math.max(...hz.map(h => h.h));
  const ys = hist.map(b => b.c).concat(hz.flatMap(h => [h.today.intervals['95'][0], h.today.intervals['95'][1]]));
  const lo = Math.min(...ys) * 0.98, hi = Math.max(...ys) * 1.02; const X = iqScale(0, n - 1 + maxH, 40, W - 50), Y = iqScale(lo, hi, H - 26, 12);
  const line = hist.map((b, i) => `${i ? 'L' : 'M'}${X(i).toFixed(1)},${Y(b.c).toFixed(1)}`).join('');
  const pts = [[0, hist[n - 1].c, hist[n - 1].c, hist[n - 1].c, hist[n - 1].c, hist[n - 1].c]].concat(hz.map(h => [h.h, h.today.intervals['95'][0], h.today.intervals['80'][0], h.today.median_price, h.today.intervals['80'][1], h.today.intervals['95'][1]]));
  const poly = (i, j) => pts.map(p => `${X(n - 1 + p[0])},${Y(p[i])}`).join(' ') + ' ' + pts.slice().reverse().map(p => `${X(n - 1 + p[0])},${Y(p[j])}`).join(' ');
  const yt = []; for (let i = 0; i <= 4; i++) { const v = lo + (hi - lo) * i / 4; yt.push(`<text x="${W - 46}" y="${Y(v) + 4}">${iqN(v, 0)}</text><line x1="40" x2="${W - 50}" y1="${Y(v)}" y2="${Y(v)}" stroke="var(--ln)" stroke-dasharray="2 4"/>`) }
  return `<svg viewBox="0 0 ${W} ${H}" width="100%" role="img" aria-label="Price forecast fan chart">${yt.join('')}
   <polygon points="${poly(1, 5)}" fill="var(--iq-b)" opacity=".14"/><polygon points="${poly(2, 4)}" fill="var(--iq-b)" opacity=".26"/>
   <path d="${line}" fill="none" stroke="var(--tx)" stroke-width="1.6"/>
   <polyline points="${pts.map(p => `${X(n - 1 + p[0])},${Y(p[3])}`).join(' ')}" fill="none" stroke="var(--iq-b)" stroke-width="2" stroke-dasharray="5 4"/>
   ${hz.map((h, i) => `<circle cx="${X(n - 1 + h.h)}" cy="${Y(h.today.median_price)}" r="4" fill="var(--iq-b)"/><text x="${X(n - 1 + h.h)}" y="${Y(h.today.median_price) - 10 - (i % 2) * 12}" text-anchor="middle" class="tx" style="font-weight:700">${Object.keys(fc.horizons).find(k => fc.horizons[k] === h)}</text>`).join('')}
   <line x1="${X(n - 1)}" x2="${X(n - 1)}" y1="10" y2="${H - 24}" stroke="var(--mu)" stroke-dasharray="3 3"/><text x="${X(n - 1)}" y="${H - 8}" text-anchor="middle">today</text></svg>
   <div class="legend"><span><i style="background:var(--tx)"></i>Last 6 months</span><span><i style="background:var(--iq-b)"></i>Median forecast</span><span><i style="background:var(--iq-b);opacity:.45"></i>80% band</span><span><i style="background:var(--iq-b);opacity:.2"></i>95% band</span></div>`
}
function iqPvA(S_) {
  const W = 780, H = 300; const n = S_.pred.length; if (n < 5) return '<p class="muted">Not enough history.</p>';
  const all = S_.lo95.concat(S_.hi95, S_.actual.filter(x => x != null)); const lo = Math.min(...all) * 0.99, hi = Math.max(...all) * 1.01;
  const X = iqScale(0, n - 1, 44, W - 10), Y = iqScale(lo, hi, H - 30, 10);
  const area = (a, b) => S_[a].map((v, i) => `${X(i)},${Y(v)}`).join(' ') + ' ' + S_[b].map((v, i) => `${X(i)},${Y(v)}`).reverse().join(' ');
  const path = arr => { let d = '', pen = false; arr.forEach((v, i) => { if (v == null) { pen = false; return } d += (pen ? 'L' : 'M') + X(i).toFixed(1) + ',' + Y(v).toFixed(1); pen = true }); return d };
  const xt = []; for (let i = 0; i < 6; i++) { const k = Math.round(i * (n - 1) / 5); xt.push(`<text x="${X(k)}" y="${H - 10}" text-anchor="middle">${S_.target[k]}</text>`) }
  const yt = []; for (let i = 0; i <= 4; i++) { const v = lo + (hi - lo) * i / 4; yt.push(`<text x="40" y="${Y(v) + 4}" text-anchor="end">${iqN(v, 0)}</text><line x1="44" x2="${W - 10}" y1="${Y(v)}" y2="${Y(v)}" stroke="var(--ln)" stroke-dasharray="2 4"/>`) }
  return `<svg viewBox="0 0 ${W} ${H}" width="100%" role="img" aria-label="Predicted versus actual">${yt.join('')}<polygon points="${area('lo95', 'hi95')}" fill="var(--iq-b)" opacity=".12"/><polygon points="${area('lo80', 'hi80')}" fill="var(--iq-b)" opacity=".22"/>
   <path d="${path(S_.pred)}" fill="none" stroke="var(--iq-b)" stroke-width="1.6"/><path d="${path(S_.actual)}" fill="none" stroke="var(--tx)" stroke-width="1.4"/>${xt.join('')}</svg>
   <div class="legend"><span><i style="background:var(--tx)"></i>Actual price on the target date</span><span><i style="background:var(--iq-b)"></i>What the model predicted (made earlier, using only data available then)</span><span><i style="background:var(--iq-b);opacity:.4"></i>80% / 95% bands</span></div>`
}
function iqMiniRange(q, med, price, lo, hi) { const W = 160, X = iqScale(lo, hi, 4, W - 4); if (!q || q['0.05'] == null) return ''; return `<svg width="${W}" height="18" viewBox="0 0 ${W} 18"><line x1="${X(q['0.05'])}" x2="${X(q['0.95'])}" y1="9" y2="9" stroke="var(--iq-v)" stroke-width="2" opacity=".6"/><rect x="${X(q['0.25'] ?? q['0.1'])}" y="4" width="${Math.max(2, X(q['0.75'] ?? q['0.9']) - X(q['0.25'] ?? q['0.1']))}" height="10" rx="2" fill="var(--iq-v)" opacity=".55"/><circle cx="${X(med)}" cy="9" r="3.5" fill="var(--iq-v)"/><line x1="${X(price)}" x2="${X(price)}" y1="1" y2="17" stroke="var(--tx)" stroke-width="1.5"/></svg>` }

/* ---------------------------------------------------------------- render */
function iqTip(t) { return `<span class="q" title="${iqE(t)}">?</span>` }
function iqHero() {
  const r = IQ.res, src = IQ.src, o = IQ.opts; const bridge = S.bridge && S.bridge.ok;
  const chip = src === 'live' ? '<span class="chip live"><i></i>LIVE · yfinance via bridge</span>' : src === 'app' ? '<span class="chip app"><i></i>Terminal data (real)</span>' : src === 'sim' ? '<span class="chip sim"><i></i>SIMULATED demo data — not real</span>' : '';
  return `<div class="hero"><h2>Valuation &amp; Forecast Lab</h2><p class="sub">What is the company really worth, how sure is the model, where is the price likely to be tomorrow, next week, next month and next quarter — and has this model actually been right before?</p>
   <div class="srow"><div class="sbox"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="11" cy="11" r="7"/><path d="M20 20l-3.5-3.5"/></svg>
     <input id="iqQ" placeholder="Type a company name or NSE symbol — e.g. Mazagon Dock, CDSL, Apollo Hospitals" autocomplete="off" value="${iqE(IQ.sym || '')}" aria-label="Company"><div class="sugg" id="iqSugg"></div></div>
    <button class="go" id="iqGo" ${IQ.busy ? 'disabled' : ''}>${IQ.busy ? 'Running…' : '▶ Analyse'}</button><button class="ghost" id="iqOptT" title="Assumptions">Assumptions</button></div>
   <div class="meta">${chip}${bridge ? '<span class="chip live"><i></i>Bridge connected</span>' : '<span class="chip"><i></i>Bridge not connected — only stocks already in the terminal</span>'}${IQ.recent.length ? 'Recent: ' + IQ.recent.map(s => `<button class="ghost sm" data-iqrun="${iqE(s)}">${iqE(s)}</button>`).join(' ') : ''}</div>
   <div class="prog"><i id="iqProg"></i></div><div class="progt" id="iqProgT"></div>
   ${IQ.err ? `<div class="warn caution" style="margin-top:12px"><div class="wi">⚠</div><div><h3>Could not run</h3>${iqE(IQ.err)}</div></div>` : ''}
   <details class="opts" id="iqOpts"><summary>Assumptions &amp; settings (defaults are sensible — change only if you have a view)</summary><div class="ogrid">
    ${[['erp', 'Equity risk premium %', 'India ~6–8%'], ['beta', 'Beta override', 'blank = measured'], ['g1', 'Stage-1 growth %', 'blank = revenue CAGR'], ['gt', 'Terminal growth %', 'blank = settings'], ['n1', 'High-growth years', '1–15'], ['n2', 'Fade years', '1–15'], ['mos', 'Margin of safety %', 'needed to call BUY/SELL'], ['pbuy', 'P(under) for BUY %', 'default 65'], ['psell', 'P(over) for SELL %', 'default 65'], ['band', 'Circuit band %', '5 / 10 / 20; clips 1-day range'], ['draws', 'Monte-Carlo draws', '2048 – 32768'], ['test', 'Back-test days', '250 – 1500']].map(([k, l, h]) => `<label>${l}<input data-iqopt="${k}" value="${iqE(o[k])}"><span class="hint">${h}</span></label>`).join('')}
    <label>Company type<select data-iqopt="fin"><option value="auto" ${o.fin === 'auto' ? 'selected' : ''}>Auto-detect</option><option value="no" ${o.fin === 'no' ? 'selected' : ''}>Non-financial</option><option value="yes" ${o.fin === 'yes' ? 'selected' : ''}>Bank / NBFC / insurer</option></select><span class="hint">lenders use book-value models</span></label>
    <label>Engine<select data-iqopt="engine"><option value="auto" ${o.engine === 'auto' ? 'selected' : ''}>Auto (bridge if connected)</option><option value="browser" ${o.engine === 'browser' ? 'selected' : ''}>In this browser (Pyodide)</option><option value="bridge" ${o.engine === 'bridge' ? 'selected' : ''}>On the bridge</option></select><span class="hint">same Python code either way</span></label>
   </div></details></div>`
}
function iqWarnHTML(w) { if (!w) return ''; const sa = w.level === 'STAY AWAY'; return `<div class="warn ${sa ? '' : 'caution'}" id="iqWarn"><div class="wi">${sa ? '⛔' : '⚠'}</div><div><h3>${iqE(w.level)}</h3><div>${iqE(w.message)}</div><ul>${w.reasons.map(r => `<li>${iqE(r)}</li>`).join('')}</ul></div></div>` }
function iqTiles(r) {
  const v = r.valuation, f = r.flags || {}, ir = r.irrational || {}, fc = r.forecast, se = r.seasonality || {}; const t = [];
  if (v && v.ok) { const iv = v.intrinsic_value; const up = iv.upside_median; t.push(`<div class="tile ${up > 0.1 ? 'g' : up < -0.1 ? 'r' : 'a'}"><span class="bar"></span><div class="k">Intrinsic value (median) ${iqTip('Median of the Bayesian ensemble of all applicable models after Monte-Carlo over every uncertain input.')}</div><div class="v">${iqR(iv.median)}</div><div class="s">${iqP(up)} vs price ${iqR(v.price)}<br>80% CI ${iqN(iv.ci['80'][0], 0)} – ${iqN(iv.ci['80'][1], 0)}</div></div>`);
    t.push(`<div class="tile ${iqDecCls(v.decision)}"><span class="bar"></span><div class="k">Valuation call ${iqTip('BUY if P(value exceeds price by the margin of safety) ≥ threshold; SELL if P(value is below price by the margin) ≥ threshold; otherwise HOLD.')}</div><div class="v">${iqE(v.decision)}</div><div class="s">P(undervalued ≥${Math.round(v.mos * 100)}%) ${iqP(v.probabilities.p_undervalued_by_mos, 0, false)} · P(overvalued) ${iqP(v.probabilities.p_overvalued_by_mos, 0, false)}<br>Buy below ${iqN(v.zones.buy_below, 0)} · sell above ${iqN(v.zones.sell_above, 0)}</div></div>`);
    const c = v.confidence; const col = c.grade === 'High' ? 'var(--iq-g)' : c.grade === 'Medium' ? 'var(--iq-a)' : 'var(--iq-r)'; t.push(`<div class="tile ${c.grade === 'High' ? 'g' : c.grade === 'Medium' ? 'a' : 'r'}"><span class="bar"></span>${iqRing(c.score, col)}<div class="k">Model confidence ${iqTip('0–100: penalised for a wide 80% interval, disagreement between models, few applicable models and invalid draws. See Guide → Confidence score.')}</div><div class="v">${iqE(c.grade)}</div><div class="s">80% range = ±${(c.rel_width_80 * 50).toFixed(0)}% of value<br>${c.n_models} models · decision stable in ${c.loo_decision_stability != null ? Math.round(c.loo_decision_stability * 100) + '%' : '—'} of leave-one-out runs</div></div>`) }
  else if (v) t.push(`<div class="tile a"><span class="bar"></span><div class="k">Intrinsic value</div><div class="v">n/a</div><div class="s">${iqE(v.error || '')}</div></div>`);
  if (f.verdict) t.push(`<div class="tile ${f.verdict === 'GREEN' ? 'g' : f.verdict === 'RED' ? 'r' : 'a'}"><span class="bar"></span><div class="k">Company health ${iqTip('Forensic and quality checks (growth, ROE vs cost of equity, cash conversion, leverage, Piotroski, Altman, Beneish, pledge, dilution, trend, liquidity).')}</div><div class="v">${f.verdict === 'GREEN' ? '🟢 GREEN' : f.verdict === 'RED' ? '🔴 RED' : f.verdict === 'AMBER' ? '🟠 AMBER' : iqE(f.verdict)}</div><div class="s">${f.n_green || 0} green · ${f.n_amber || 0} amber · ${f.n_red || 0} red flags<br>score ${f.score != null ? Math.round(f.score) : '—'}/100</div></div>`);
  if (ir.verdict) { const bad = /IRRATIONAL/.test(ir.verdict), st = /STRETCHED/.test(ir.verdict); t.push(`<div class="tile ${bad ? 'r' : st ? 'a' : 'g'}"><span class="bar"></span><div class="k">Price behaviour ${iqTip('Bubble / panic detector: SADF explosive-root test, moves in own-volatility units, circuit streaks, volume surge, distance from trend, price vs intrinsic band.')}</div><div class="v" style="font-size:${ir.verdict.length > 12 ? 17 : 25}px">${iqE(ir.verdict)}</div><div class="s">${se.verdict ? 'Seasonal: ' + iqE(se.verdict) : ''}${fc && fc.ok ? `<br>1-day P(up) ${iqP(fc.horizons['1D'].today.p_up, 0, false)}` : ''}</div></div>`) }
  return `<div class="tiles">${t.join('')}</div>`
}
function iqPane(k, r) {
  try { return ({ overview: iqOverview, models: iqModels, forecast: iqForecastPane, backtest: iqBacktest, health: iqHealth, cycle: iqCycle, ledger: iqLedgerPane, guide: r => typeof iqGuideHTML === 'function' ? iqGuideHTML(r) : '', math: r => typeof iqMathHTML === 'function' ? iqMathHTML(r) : '', practice: r => typeof iqPracticeHTML === 'function' ? iqPracticeHTML(r) : '' })[k](r) }
  catch (e) { console.error(e); return `<div class="cardx">This panel could not be drawn: ${iqE(e.message)}</div>` }
}
function iqOverview(r) {
  if (!r) return iqEmpty(); const v = r.valuation, fc = r.forecast; let h = '';
  if (r.src === 'sim' || r.fsim) h += `<div class="warn caution"><div class="wi">⚠</div><div><h3>Demo data</h3>${r.src === 'sim' ? 'Prices' : 'Fundamentals'} for this stock are <b>simulated</b> in the terminal. Connect the bridge for real data before acting on anything here.</div></div>`;
  if (v && v.ok) {
    const iv = v.intrinsic_value;
    h += `<div class="g2"><div class="cardx"><h3>What is it worth? <span class="badge2 ${iqDecCls(v.decision)}">${iqE(v.decision)}</span></h3><p class="lead">Every bar is one of ${iqN(v.n_draws, 0)} simulated worlds: growth, discount rate, beta, margins and peer multiples are drawn together (with realistic correlations) and all applicable models are pooled.</p>${iqRangeChart(v)}
      <p class="small">There is a <b>${iqP(v.probabilities.p_iv_above_price, 0, false)}</b> chance the business is worth more than today's price, <b>${iqP(v.probabilities.p_undervalued_by_mos, 0, false)}</b> that it is worth at least ${Math.round(v.mos * 100)}% more, and <b>${iqP(v.probabilities.p_overvalued_by_mos, 0, false)}</b> that it is worth at least ${Math.round(v.mos * 100)}% less.
      ${v.reverse_dcf_implied_g1 != null ? `Today's price already assumes about <b>${iqP(v.reverse_dcf_implied_g1, 1, false)}</b> a year of cash-flow growth for ${v.assumptions.n1 || 5} years (reverse DCF) — ask yourself whether the company can beat that.` : ''}</p></div>
     <div class="cardx"><h3>Confidence intervals</h3><p class="lead">The true value lies in each range with the stated probability — given the inputs and the models.</p>
      <table class="it"><thead><tr><th>Confidence</th><th class="n">From</th><th class="n">To</th><th class="n">Width</th></tr></thead><tbody>${['50', '80', '90', '95'].map(k => `<tr><td>${k}%</td><td class="n">${iqN(iv.ci[k][0], 0)}</td><td class="n">${iqN(iv.ci[k][1], 0)}</td><td class="n">±${((iv.ci[k][1] - iv.ci[k][0]) / iv.median * 50).toFixed(0)}%</td></tr>`).join('')}</tbody></table>
      <h3 style="margin-top:14px">How robust is this?</h3><table class="it"><tbody>
       <tr><td>Monte-Carlo noise in the median</td><td class="n">± ${iqN(v.confidence.mc_se_median, 2)}</td></tr><tr><td>Monte-Carlo noise in P(undervalued)</td><td class="n">± ${iqP(v.confidence.mc_se_p_under, 2, false)}</td></tr>
       <tr><td>Models that agree (log-MAD)</td><td class="n">${iqN(v.confidence.model_disagreement_log_mad, 2)}</td></tr><tr><td>Decision unchanged when any one model is dropped</td><td class="n">${v.confidence.loo_decision_stability != null ? Math.round(v.confidence.loo_decision_stability * 100) + '%' : '—'}</td></tr>
       <tr><td>Simple-mixture median (no pooling)</td><td class="n">${iqN(iv.mixture_median, 0)}</td></tr></tbody></table>
      ${(v.warnings || []).length ? `<div class="small muted" style="margin-top:8px">⚠ ${v.warnings.map(iqE).join('<br>⚠ ')}</div>` : ''}</div></div>
     <div class="g2e"><div class="cardx"><h3>What moves the value most?</h3><p class="lead">Each input is set to its 10th and 90th percentile while the others stay at base.</p>${iqTornado(v.sensitivity)}</div>
     <div class="cardx"><h3>DCF value grid</h3><p class="lead">Value per share of the cash-flow model for different discount rates (WACC) and terminal growth rates.</p>${iqGrid(v.sensitivity.dcf_grid, v.price)}</div></div>`
  }
  if (fc && fc.ok) h += `<div class="cardx"><h3>Where is the price heading?</h3><p class="lead">Median path and ranges. Open <b>Price forecast</b> for details and <b>Back-test</b> to see how often these ranges were right before.</p>${iqFan(fc, r.lastBars || [])}${iqFcCards(fc)}</div>`;
  if (r.seasonality && r.seasonality.headline) h += `<div class="cardx"><h3>Seasonal cycle <span class="badge2 ${r.seasonality.verdict === 'CYCLE' ? 'g' : r.seasonality.verdict === 'WEAK' ? 'a' : 'b'}">${iqE(r.seasonality.verdict)}</span></h3><p>${iqE(r.seasonality.headline)}</p></div>`;
  return h + `<p class="disc">Model output for education and research — not investment advice. Always check the data, the assumptions and the back-test.</p>`
}
function iqGrid(g, price) { if (!g) return '<p class="muted">Needs free cash flow.</p>'; return `<div class="tw"><table class="it"><thead><tr><th>g ↓ / WACC →</th>${g.wacc.map(w => `<th class="n">${(w * 100).toFixed(1)}%</th>`).join('')}</tr></thead><tbody>${g.g_term.map((gg, i) => `<tr><td>${(gg * 100).toFixed(1)}%</td>${g.value[i].map(x => `<td class="n" style="color:${x == null ? 'var(--mu)' : x > price ? 'var(--iq-g)' : 'var(--iq-r)'}">${x == null ? '—' : iqN(x, 0)}</td>`).join('')}</tr>`).join('')}</tbody></table></div><div class="legend"><span><i style="background:var(--iq-g)"></i>above today's price</span><span><i style="background:var(--iq-r)"></i>below</span></div>` }
function iqFcCards(fc) {
  return `<div class="g4" style="margin-top:12px">${Object.entries(fc.horizons).map(([k, H]) => { const t = H.today, ch = t.median_price / t.base_price - 1, m = H.metrics.ensemble || {}; const skill = m.oos_r2_vs_rw > 0 && m.dm_pvalue_vs_rw != null && m.dm_pvalue_vs_rw < 0.05;
    const name = { '1D': 'Next day', '1W': 'Next week', '1M': 'Next month', '3M': 'Next 3 months' }[k] || k;
    return `<div class="fc"><div class="h"><b>${name}</b><span class="badge2 ${skill ? 'g' : 'b'}" title="${iqE(H.verdict)}">${skill ? 'proven skill' : 'range only'}</span></div><div class="small muted">by ${iqE(t.target_date)}</div>
      <div class="px">${iqR(t.median_price)} <span class="small ${ch >= 0 ? 'up' : 'dn'}">${iqP(ch, 2)}</span></div>
      <div class="rng">80%: ${iqN(t.intervals['80'][0], 1)} – ${iqN(t.intervals['80'][1], 1)}<br>95%: ${iqN(t.intervals['95'][0], 1)} – ${iqN(t.intervals['95'][1], 1)}</div>
      <div class="pbar"><i style="width:${(t.p_up * 100).toFixed(0)}%"></i></div><div class="small"><span class="up">P(up) ${iqP(t.p_up, 0, false)}</span> · <span class="dn">P(down) ${iqP(1 - t.p_up, 0, false)}</span></div>
      <div class="small muted" style="margin-top:6px">Past ${k}: 80% band held ${H.coverage['80'] != null ? Math.round(H.coverage['80'] * 100) + '%' : '—'} ± ${Math.round((H.coverage_pm95 || {})['80'] * 100 || 0)}% · direction ${m.hit_rate != null ? Math.round(m.hit_rate * 100) + '%' : 'n/a'}</div></div>` }).join('')}</div>`
}
function iqModels(r) {
  if (!r) return iqEmpty(); const v = r.valuation; if (!v || !v.ok) return `<div class="cardx">${iqE((v && v.error) || 'No valuation.')}</div>`;
  const M = Object.entries(v.models); const qs = M.flatMap(([, m]) => [m.q['0.05'], m.q['0.95']]).filter(x => x != null).concat([v.price]); const lo = Math.min(...qs) * 0.95, hi = Math.max(...qs) * 1.03;
  const bt = r.iv_backtest && r.iv_backtest.ok ? r.iv_backtest.model_scores['252'] || r.iv_backtest.model_scores['126'] || {} : {};
  const rows = M.sort((a, b) => (b[1].weight || 0) - (a[1].weight || 0)).map(([k, m]) => { const s = bt[k];
    return `<tr class="${m.excluded ? 'off' : ''}"><td><b>${iqE(m.label)}</b><div class="small muted">${iqE(m.family)}${m.downweighted ? ' · <span style="color:var(--iq-a)">' + iqE(m.downweighted) + '</span>' : ''}${m.excluded ? ' · ' + iqE(m.excluded) : ''}</div></td>
     <td class="n">${iqN(m.point, 0)}</td><td class="n"><b>${iqN(m.median, 0)}</b></td><td class="n">${iqN(m.q['0.05'], 0)} – ${iqN(m.q['0.95'], 0)}</td><td>${iqMiniRange(m.q, m.median, v.price, lo, hi)}</td>
     <td class="n ${m.median > v.price ? 'up' : 'dn'}">${iqP(m.median / v.price - 1, 0)}</td><td><span class="wbar" style="width:${Math.round((m.weight || 0) * 140)}px"></span> <span class="small">${iqP(m.weight || 0, 1, false)}</span></td>
     <td class="n">${iqP(m.valid_frac, 0, false)}</td><td class="n">${s ? iqP(s.mape, 0, false) : '—'}</td></tr>` }).join('');
  const sk = Object.entries(v.skipped || {}).map(([k, w]) => `<tr class="off"><td><b>${iqE(k)}</b></td><td colspan="8" class="small">not used: ${iqE(w)}</td></tr>`).join('');
  return `<div class="cardx"><h3>Every model, side by side</h3><p class="lead">Point = the model with today's base inputs. Median and 90% range = after Monte-Carlo. Weight = share in the Bayesian ensemble (more precise families get more; outliers are down-weighted). "Past error" = how far that model's value was from the price actually seen a year later, in the point-in-time back-test.</p>
   <div class="tw"><table class="it"><thead><tr><th>Model</th><th class="n">Point</th><th class="n">Median</th><th class="n">90% range</th><th>Range vs price (│)</th><th class="n">vs price</th><th>Weight</th><th class="n">Valid draws</th><th class="n">Past error (1y)</th></tr></thead><tbody>${rows}${sk}
   <tr class="best"><td><b>Ensemble</b><div class="small muted">Bayesian pooling of all the above</div></td><td class="n">${iqN(v.sensitivity.base_point, 0)}</td><td class="n"><b>${iqN(v.intrinsic_value.median, 0)}</b></td><td class="n">${iqN(v.intrinsic_value.ci['90'][0], 0)} – ${iqN(v.intrinsic_value.ci['90'][1], 0)}</td><td></td><td class="n">${iqP(v.intrinsic_value.upside_median, 0)}</td><td>100%</td><td></td><td class="n">${r.iv_backtest && r.iv_backtest.metrics && r.iv_backtest.metrics['252'] ? iqP(r.iv_backtest.metrics['252'].mape, 0, false) : '—'}</td></tr></tbody></table></div>
   <p class="small muted">Open <b>Back-test</b> to see each model's value at every past date next to the price that followed, and which models have tracked reality best for this company.</p></div>
   <div class="cardx"><h3>Leave-one-model-out</h3><p class="lead">The ensemble re-run without each model. If one model flips the decision, the call is fragile.</p><div class="tw"><table class="it"><thead><tr><th>Without</th><th class="n">Median</th><th class="n">P(undervalued)</th><th class="n">P(overvalued)</th><th>Decision</th></tr></thead><tbody>${(v.loo || []).map(x => `<tr><td>${iqE((v.models[x.without] || {}).label || x.without)}</td><td class="n">${iqN(x.median, 0)}</td><td class="n">${iqP(x.p_under, 0, false)}</td><td class="n">${iqP(x.p_over, 0, false)}</td><td><span class="badge2 ${iqDecCls(x.decision)}">${iqE(x.decision)}</span>${x.decision !== v.decision ? ' ⚠ flips' : ''}</td></tr>`).join('')}</tbody></table></div></div>`
}
function iqForecastPane(r) {
  if (!r) return iqEmpty(); const fc = r.forecast; if (!fc || !fc.ok) return `<div class="cardx">${iqE((fc && fc.error) || 'No forecast (needs ≥ 300 daily prices).')}</div>`;
  const ks = Object.keys(fc.horizons); const names = fc.models;
  return `<div class="cardx"><h3>Forecast for ${iqE(r.name || r.symbol)}</h3><p class="lead">Built from all ${iqN(fc.n_bars, 0)} daily prices since ${iqE(fc.first_date)}. Bands come from GARCH volatility, corrected by the errors the model actually made in the past (conformal calibration).${(fc.corporate_actions_adjusted || []).length ? ' Split/bonus adjusted: ' + fc.corporate_actions_adjusted.map(a => `${a.date} (÷${a.ratio})`).join(', ') + '.' : ''}</p>${iqFan(fc, r.lastBars || [])}${iqFcCards(fc)}</div>
   <div class="cardx"><h3>Every model's prediction, side by side</h3><p class="lead">Models highlighted in green are in today's ensemble because they beat a random walk by a clear margin on recent out-of-sample data. If none qualify, the ensemble is the random walk — the honest "no edge" answer.</p>
    <div class="tw"><table class="it"><thead><tr><th>Model</th>${ks.map(k => `<th class="n">${k} price</th><th class="n">${k} OOS R²</th>`).join('')}</tr></thead><tbody>
    ${names.map(m => `<tr>${'<td><b>' + iqE((fc.horizons['1D'].metrics[m] || {}).label || m) + '</b></td>'}${ks.map(k => { const H = fc.horizons[k], t = H.today.models[m], met = H.metrics[m] || {}; const inE = H.today.members.includes(m); return `<td class="n" style="${inE ? 'color:var(--iq-g);font-weight:700' : ''}">${t ? iqN(t.price, 1) : '—'}</td><td class="n ${met.oos_r2_vs_rw > 0 ? 'up' : 'muted'}">${met.oos_r2_vs_rw != null ? iqP(met.oos_r2_vs_rw, 2) : '—'}</td>` }).join('')}</tr>`).join('')}
    <tr class="best"><td><b>Ensemble</b></td>${ks.map(k => { const H = fc.horizons[k]; return `<td class="n"><b>${iqN(H.today.median_price, 1)}</b></td><td class="n">${iqP((H.metrics.ensemble || {}).oos_r2_vs_rw, 2)}</td>` }).join('')}</tr></tbody></table></div>
    <p class="small muted">OOS R² &gt; 0 means the model's squared error was smaller than "price stays where it is". Daily stock returns are close to unpredictable; most models usually fail this test, and the page tells you so instead of hiding it. GARCH(1,1)-t now: ${fc.garch && fc.garch.alpha != null ? `α=${iqN(fc.garch.alpha, 3)}, β=${iqN(fc.garch.beta, 3)}, ν=${iqN(fc.garch.nu, 1)}` : iqE(fc.garch && fc.garch.fallback)}.</p></div>`
}
function iqBacktest(r) {
  if (!r) return iqEmpty(); const fc = r.forecast; let h = '';
  if (fc && fc.ok) { const k = fc.horizons[IQ.bt] ? IQ.bt : '1D', H = fc.horizons[k];
    const met = Object.entries(H.metrics).sort((a, b) => (b[1].oos_r2_vs_rw ?? -9) - (a[1].oos_r2_vs_rw ?? -9));
    h += `<div class="cardx"><h3>Predicted vs actual — ${k} ahead <span class="row" style="display:inline-flex;gap:6px;margin-left:auto">${Object.keys(fc.horizons).map(x => `<button class="ghost sm" data-iqbt="${x}" style="${x === k ? 'border-color:var(--iq-b);color:var(--tx)' : ''}">${x}</button>`).join('')}</span></h3>
     <p class="lead">Walk-forward test from ${iqE(fc.test_start)}: on every past day the models were refitted (every ${fc.refit_every} days) using only data available that day, then asked for the ${k} price. Nothing from the future leaks in. ${iqE(H.verdict)}.</p>${iqPvA(H.series)}</div>
     <div class="g2"><div class="cardx"><h3>Scorecard by model (${k})</h3><div class="tw"><table class="it"><thead><tr><th>Model</th><th class="n">n</th><th class="n">OOS R² vs RW</th><th class="n">DM p-value</th><th class="n">Direction hit</th><th class="n">Price error</th></tr></thead><tbody>
      ${met.map(([m, s]) => `<tr class="${m === 'ensemble' ? 'best' : ''}"><td>${iqE(s.label)}</td><td class="n">${s.n}</td><td class="n ${s.oos_r2_vs_rw > 0 ? 'up' : ''}">${iqP(s.oos_r2_vs_rw, 2)}</td><td class="n">${s.dm_pvalue_vs_rw != null ? iqN(s.dm_pvalue_vs_rw, 3) : '—'}</td><td class="n">${s.hit_rate != null ? iqP(s.hit_rate, 1, false) : '—'}</td><td class="n">${iqP(s.price_mape, 2, false)}</td></tr>`).join('')}</tbody></table></div>
      <p class="small muted">DM p &lt; 0.05 with positive R² = statistically better than a random walk (Diebold–Mariano test, Newey–West variance). Direction hit is only shown for models that predict a non-zero move.</p></div>
     <div class="cardx"><h3>Are the bands honest?</h3><p class="lead">How often the actual price landed inside each band. A well-calibrated model hits the nominal level within the ± error (only ≈ ${Math.round(H.n_effective)} independent ${k} periods in the test).</p>${['50', '80', '90', '95'].map(l => { const c = H.coverage[l], e = (H.coverage_pm95 || {})[l] || 0; const ok = c != null && Math.abs(c - l / 100) <= e; return `<div style="margin:10px 0"><div class="small" style="display:flex;justify-content:space-between"><span>${l}% band</span><span>${c != null ? Math.round(c * 100) + '%' : '—'} actual ${ok ? '<span class="badge2 g">calibrated</span>' : '<span class="badge2 a">off</span>'}</span></div><div style="position:relative;height:10px;border-radius:6px;background:var(--p3);margin-top:4px"><i style="position:absolute;left:0;top:0;bottom:0;width:${(c || 0) * 100}%;background:var(--iq-b);border-radius:6px;opacity:.8"></i><i style="position:absolute;left:${l}%;top:-3px;bottom:-3px;width:2px;background:var(--tx)"></i><i style="position:absolute;left:${(l / 100 - e) * 100}%;width:${e * 200}%;top:3px;height:4px;background:var(--tx);opacity:.25"></i></div></div>` }).join('')}
      <p class="small muted">Brier score of P(up): ${iqN(H.brier, 4)} (0.25 = coin flip). Up-days base rate ${iqP(H.base_rate_up, 1, false)}.</p></div></div>` }
  const ib = r.iv_backtest;
  if (ib && ib.ok && ib.rows.length) { const mk = [...new Set(ib.rows.flatMap(x => Object.keys(x.models)))]; const lab = k => ((r.valuation && r.valuation.models[k]) || {}).label || k;
    h += `<div class="cardx"><h3>Intrinsic value back-test — every model at every past date</h3><p class="lead">The company was re-valued at each past date using only the results published by then (${ib.rows.length} dates). Compare each model's value with the price that followed — the model whose numbers sit closest to the later prices has been "closest to reality" for this company.</p>
     <div class="tw" style="max-height:480px"><table class="it"><thead><tr><th>Valued on</th><th class="n">Price then</th>${mk.map(k => `<th class="n" title="${iqE(lab(k))}">${iqE(lab(k).replace(/ \(.*\)/, '').slice(0, 18))}</th>`).join('')}<th class="n">Ensemble</th>${ib.horizons.map(x => `<th class="n">Price +${x}d</th>`).join('')}</tr></thead><tbody>
     ${ib.rows.slice().reverse().map(x => { const later = x[`px_${ib.horizons[ib.horizons.length - 1]}`] ?? x[`px_${ib.horizons[1]}`] ?? x[`px_${ib.horizons[0]}`]; const close = v => later && v ? Math.abs(Math.log(v / later)) : null; const best = later ? mk.reduce((a, k) => { const c = close(x.models[k]); return c != null && (a == null || c < a[1]) ? [k, c] : a }, null) : null;
       return `<tr><td>${iqE(x.date)}</td><td class="n">${iqN(x.price, 0)}</td>${mk.map(k => `<td class="n" style="${best && best[0] === k ? 'color:var(--iq-g);font-weight:700' : ''}">${iqN(x.models[k], 0)}</td>`).join('')}<td class="n"><b>${iqN(x.iv, 0)}</b></td>${ib.horizons.map(hh => `<td class="n">${iqN(x[`px_${hh}`], 0)}</td>`).join('')}</tr>` }).join('')}</tbody></table></div>
     <p class="small muted">Green = the model closest to the latest available later price on that row. Limitations: balance-sheet items before today are approximated when only quarterly data is available, and fundamentals that are restated later can differ from what was first published.</p></div>`;
    const sc = ib.model_scores; const hz = Object.keys(sc).filter(k => Object.keys(sc[k]).length);
    if (hz.length) { const H0 = hz[hz.length - 1]; h += `<div class="cardx"><h3>Which model tracks reality best? (value vs price ${H0} trading days later)</h3><div class="tw"><table class="it"><thead><tr><th>#</th><th>Model</th><th class="n">n</th><th class="n">Avg |error|</th><th class="n">Bias</th><th class="n">Rank IC</th><th class="n">Hit rate when ≥10% mispriced</th><th class="n">Closer than "price stays the same"</th></tr></thead><tbody>
      ${Object.entries(sc[H0]).map(([k, s], i) => `<tr class="${i === 0 ? 'best' : ''}"><td>${i + 1}</td><td>${iqE(lab(k))}</td><td class="n">${s.n}</td><td class="n">${iqP(s.mape, 0, false)}</td><td class="n">${iqP(Math.exp(s.median_log_err) - 1, 0)}</td><td class="n">${s.rank_ic != null ? iqN(s.rank_ic, 2) : '—'}</td><td class="n">${s.hit_rate != null ? iqP(s.hit_rate, 0, false) : '—'}</td><td class="n">${iqP(s.beats_today_price, 0, false)}</td></tr>`).join('')}</tbody></table></div><p class="small muted">With one company and a few dozen dates these statistics are noisy — treat a model as reliable only if it ranks well across several companies and horizons.</p></div>` } }
  else h += `<div class="cardx"><h3>Intrinsic value back-test</h3><p class="muted">Needs at least a few years of quarterly or annual results.</p></div>`;
  return h
}
function iqHealth(r) {
  if (!r) return iqEmpty(); const f = r.flags || {}, ir = r.irrational || {}; const groups = {};
  (f.checks || []).forEach(c => (groups[c.group] = groups[c.group] || []).push(c));
  const fmt = c => { const v = c.value; if (v == null) return '—'; if (/growth|ratio|equity|margin|payout|pledged|volatility|fall|average|minus|vs|P\(|Distance|move/i.test(c.label) && Math.abs(v) < 20 && !/Piotroski|Altman|Beneish|coverage|units|traded|closes|Volume/i.test(c.label)) return iqP(v, 1); return iqN(v, /Piotroski|closes|years/i.test(c.label) ? 0 : 2) };
  const row = c => `<div class="chk"><span class="dot ${c.status}"></span><div><div class="l">${iqE(c.label)}</div><div class="w">${iqE(c.why)}</div></div><div><div class="val">${fmt(c)}</div><div class="th">${iqE(c.threshold)}</div></div></div>`;
  return `<div class="g2e"><div class="cardx"><h3>Company health <span class="badge2 ${f.verdict === 'GREEN' ? 'g' : f.verdict === 'RED' ? 'r' : 'a'}">${iqE(f.verdict || '—')}</span></h3><p class="lead">Green flags = signs of a good business; red flags = reasons to be careful. Severe red flags (possible earnings manipulation, distress, unsafe pledge, chronic losses or cash burn) trigger the STAY AWAY warning on their own.</p>
     ${Object.entries(groups).map(([g, cs]) => `<div class="grp">${iqE(g)}</div>${cs.map(row).join('')}`).join('') || '<p class="muted">Not enough fundamentals.</p>'}</div>
    <div class="cardx"><h3>Is the price going crazy? <span class="badge2 ${/IRRATIONAL/.test(ir.verdict) ? 'r' : /STRETCHED/.test(ir.verdict) ? 'a' : 'g'}">${iqE(ir.verdict || '—')}</span></h3><p class="lead">Detects moves that fundamentals cannot explain — euphoric run-ups and panic crashes — using statistics, Indian circuit-limit patterns and the intrinsic-value band.</p>
     ${(ir.checks || []).map(row).join('') || '<p class="muted">Needs ≥ 1 year of prices.</p>'}
     ${ir.sadf ? `<p class="small muted">SADF on the last ${ir.sadf.window_days} days: recent statistic ${iqN(ir.sadf.recent_stat, 2)} vs simulated critical values 90% ${iqN(ir.sadf.cv['90'], 2)} · 95% ${iqN(ir.sadf.cv['95'], 2)} · 99% ${iqN(ir.sadf.cv['99'], 2)}; p = ${iqN(ir.sadf.p_value, 3)}.</p>` : ''}</div></div>`
}
function iqCycle(r) {
  if (!r) return iqEmpty(); const se = r.seasonality; if (!se || !se.stock) return `<div class="cardx">${iqE((se && se.headline) || 'Needs ≥ 4 years of prices.')}</div>`;
  const prof = P => { if (!P) return ''; const mx = Math.max(...P.months.map(m => Math.abs(m.mean || 0)), 0.01); const now = P.next3[0].name;
    return `<div class="cardx"><h3>${iqE(P.label)} · ${P.years[0]}–${P.years[1]} <span class="badge2 ${P.reliable ? 'g' : P.weak ? 'a' : 'b'}">${P.reliable ? 'reliable cycle' : P.weak ? 'weak tendency' : 'no reliable cycle'}</span></h3><p class="lead">${iqE(P.advice)}</p>
     <svg viewBox="0 0 760 210" width="100%">${P.months.map((m, i) => { const x = 20 + i * 61, h = Math.abs(m.mean || 0) / mx * 80, up = (m.mean || 0) >= 0; return `<rect x="${x}" y="${up ? 100 - h : 100}" width="44" height="${h}" rx="4" fill="${up ? 'var(--iq-g)' : 'var(--iq-r)'}" opacity="${m.significant ? 0.95 : 0.45}" ${m.name === now ? 'stroke="var(--tx)" stroke-width="2"' : ''}/><text x="${x + 22}" y="198" text-anchor="middle" class="${m.name === now ? 'tx' : ''}">${m.name}</text><text x="${x + 22}" y="${up ? 92 - h : 116 + h}" text-anchor="middle" class="tx" style="font-size:10px">${iqP(m.mean, 1)}</text>` }).join('')}<line x1="14" x2="750" y1="100" y2="100" stroke="var(--ln)"/></svg>
     <div class="legend"><span><i style="background:var(--iq-g)"></i>average gain</span><span><i style="background:var(--iq-r)"></i>average loss</span><span>solid = statistically significant after correction · outlined = this month</span></div>
     <div class="tw" style="margin-top:10px"><table class="it"><thead><tr><th>Month</th><th class="n">Years</th><th class="n">Average</th><th class="n">Median</th><th class="n">% years up</th><th class="n">Best</th><th class="n">Worst</th><th class="n">p (BH-adjusted)</th></tr></thead><tbody>${P.months.map(m => `<tr class="${m.significant ? 'best' : ''}"><td>${m.name}</td><td class="n">${m.n_years}</td><td class="n ${m.mean >= 0 ? 'up' : 'dn'}">${iqP(m.mean, 1)}</td><td class="n">${iqP(m.median, 1)}</td><td class="n">${iqP(m.pct_up, 0, false)}</td><td class="n">${iqP(m.best, 0)}</td><td class="n">${iqP(m.worst, 0)}</td><td class="n">${iqN(m.q_bh, 3)}</td></tr>`).join('')}</tbody></table></div>
     <p class="small muted">Out-of-sample check (each year predicted from the other years only): correlation ${iqN(P.oos.corr, 2)} (p ${iqN(P.oos.corr_p, 3)}), sign right ${iqP(P.oos.sign_hit, 0, false)} of months. Kruskal–Wallis test that months differ: p = ${iqN(P.kruskal_p, 3)}.</p></div>` };
  return `<div class="cardx"><h3>Timing by the calendar <span class="badge2 ${se.verdict === 'CYCLE' ? 'g' : se.verdict === 'WEAK' ? 'a' : 'b'}">${iqE(se.verdict)}</span></h3><p>${iqE(se.headline)}</p><div class="g4" style="margin-top:10px">${se.stock.next3.map(n => `<div class="fc"><div class="h"><b>${iqE(n.name)}</b><span class="small muted">${iqE(n.when)}</span></div><div class="px ${n.mean >= 0 ? 'up' : 'dn'}">${iqP(n.mean, 1)}</div><div class="small muted">${iqP(n.pct_up, 0, false)} of years up${n.significant ? ' · significant' : ''}</div></div>`).join('')}</div></div>` + prof(se.stock) + prof(se.sector) + prof(se.excess)
}
function iqLedgerPane() {
  iqLedgerRefresh(); const L = IQ.ledger.slice().reverse(); const sc = L.filter(r => r.actual != null);
  const st = k => { const a = sc.filter(r => r.h === k); if (!a.length) return null; const d = a.filter(r => r.dir_ok != null); return { n: a.length, in80: a.filter(r => r.in80).length / a.length, in95: a.filter(r => r.in95).length / a.length, dir: d.length ? d.filter(r => r.dir_ok).length / d.length : null, mape: a.reduce((s, r) => s + Math.abs(r.err), 0) / a.length } };
  return `<div class="cardx"><h3>Live ledger — the real test <span class="row" style="display:inline-flex;gap:6px;margin-left:auto"><button class="ghost sm" id="iqLCsv">Export CSV</button><button class="ghost sm" id="iqLClr">Clear</button></span></h3><p class="lead">Every analysis saves its forecasts here with a timestamp. When the target date passes and the real price is known (open the stock again or keep the terminal's data live), each forecast is scored. This is out-of-sample by construction — the only test that cannot be fooled.</p>
   <div class="g4">${['1D', '1W', '1M', '3M', '1Y'].map(k => { const s = st(k); return `<div class="fc"><div class="h"><b>${k === '1Y' ? 'Intrinsic value (1 yr)' : k}</b><span class="small muted">${s ? s.n + ' scored' : 'none yet'}</span></div>${s ? `<div class="small" style="margin-top:8px">Inside 80% band: <b>${iqP(s.in80, 0, false)}</b><br>Inside 95% band: <b>${iqP(s.in95, 0, false)}</b><br>Direction right: <b>${s.dir != null ? iqP(s.dir, 0, false) : '—'}</b><br>Avg error: <b>${iqP(s.mape, 1, false)}</b></div>` : '<div class="small muted" style="margin-top:8px">Waiting for target dates to pass.</div>'}</div>` }).join('')}</div></div>
   <div class="cardx"><div class="tw" style="max-height:520px"><table class="it"><thead><tr><th>Stock</th><th>Horizon</th><th>Made on</th><th>Target date</th><th class="n">Price then</th><th class="n">Predicted</th><th class="n">80% band</th><th class="n">Actual</th><th class="n">Error</th><th>Result</th></tr></thead><tbody>
   ${L.slice(0, 400).map(r => `<tr><td><b>${iqE(r.sym)}</b></td><td>${iqE(r.h)}</td><td>${iqE(r.base_date)}</td><td>${iqE(r.target)}</td><td class="n">${iqN(r.base, 1)}</td><td class="n">${iqN(r.pred, 1)}</td><td class="n">${iqN(r.lo80, 0)}–${iqN(r.hi80, 0)}</td><td class="n">${r.actual != null ? iqN(r.actual, 1) : '<span class="muted">pending</span>'}</td><td class="n">${r.actual != null ? iqP(r.err, 1) : ''}</td><td>${r.actual == null ? '' : `<span class="badge2 ${r.in80 ? 'g' : r.in95 ? 'a' : 'r'}">${r.in80 ? 'in 80%' : r.in95 ? 'in 95%' : 'outside'}</span>${r.dir_ok === true ? ' ✓ dir' : r.dir_ok === false ? ' ✗ dir' : ''}`}</td></tr>`).join('') || '<tr><td colspan="10" class="muted">No forecasts yet — analyse a company.</td></tr>'}</tbody></table></div></div>`
}
function iqEmpty() {
  return `<div class="cardx empty"><div class="big">🔭</div><h3>Type any company above and press Analyse</h3><p>You will get its intrinsic value with confidence intervals, a BUY / HOLD / SELL call with probabilities, green and red flags, a bubble/panic detector, its seasonal cycle, and price forecasts for tomorrow, next week, next month and next quarter — each with a back-test showing how often the model was right before.</p>
   <div class="steps"><div class="step"><b>1 · Search</b>Name or NSE symbol. With the bridge connected, any listed company works.</div><div class="step"><b>2 · Analyse</b>18 valuation models × 8,192 simulated scenarios + 9 forecasting models, all in your browser.</div><div class="step"><b>3 · Check the proof</b>Back-test tab: predicted vs actual on past data, model by model.</div><div class="step"><b>4 · Track live</b>Every forecast is logged and scored when the real price arrives.</div></div>
   <div class="quick">${(IQ.recent.length ? IQ.recent : (wlActive && wlActive().syms || []).slice(0, 6)).map(s => `<button class="ghost sm" data-iqrun="${iqE(s)}">${iqE(s)}</button>`).join('')}</div>
   <p class="small" style="margin-top:16px">New here? Start with the <a href="#" data-iqsub="guide">Guide</a> — everything is explained on this page.</p></div>`
}
function renderIQ() {
  const el = $('#tab-ivlab'); if (!el) return; const r = IQ.res && IQ.res.symbol === IQ.sym ? IQ.res : IQ.res;
  el.innerHTML = `<div class="iq">${iqHero()}${r ? iqWarnHTML(r.warning) + iqTiles(r) : ''}
   <div class="stabs" role="tablist">${IQ_SUBS.map(([k, l]) => `<button data-iqsub="${k}" class="${IQ.sub === k ? 'on' : ''}" role="tab">${l}</button>`).join('')}</div>
   <div class="pane on" id="iqPane">${iqPane(IQ.sub, r)}</div></div>`;
  iqWire(); if (IQ.sub === 'math' && typeof iqTypeset === 'function') iqTypeset(); if (IQ.sub === 'practice' && typeof iqPracticeWire === 'function') iqPracticeWire()
}
function iqWire() {
  const q = $('#iqQ'), sg = $('#iqSugg'); let k = -1, items = [], tmr = null;
  const show = list => { items = list; k = -1; sg.innerHTML = list.map((x, i) => `<button data-i="${i}"><b>${iqE(x.sym)}</b><span>${iqE(x.name || '')}${x.sector ? ' · ' + iqE(x.sector) : ''}</span></button>`).join(''); sg.classList.toggle('on', !!list.length) };
  const local = s => { s = s.trim().toUpperCase(); if (!s) return []; const out = []; for (const u of S.uni) { if (u.mkt && u.mkt !== 'IN') continue; const nm = (u.name || '').toUpperCase(); const sc = u.sym === s ? 0 : u.sym.startsWith(s) ? 1 : nm.startsWith(s) ? 2 : nm.includes(s) ? 3 : u.sym.includes(s) ? 4 : 9; if (sc < 9) out.push([sc, u]) } return out.sort((a, b) => a[0] - b[0]).slice(0, 8).map(x => ({ sym: x[1].sym, name: x[1].name, sector: x[1].sector })) };
  if (q) {
    q.oninput = () => { const v = q.value; show(local(v)); clearTimeout(tmr); if (S.bridge && S.bridge.ok && v.trim().length >= 2) tmr = setTimeout(async () => { try { const r = await bridgeFetch('/intrinsiq/resolve?q=' + encodeURIComponent(v)); const have = new Set(items.map(x => x.sym)); show(items.concat((r.rows || []).filter(x => !have.has(x.sym)).map(x => ({ sym: x.sym, name: x.name, sector: x.sector }))).slice(0, 10)) } catch (e) { } }, 300) };
    q.onkeydown = e => { if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { e.preventDefault(); k = Math.max(0, Math.min(items.length - 1, k + (e.key === 'ArrowDown' ? 1 : -1))); [...sg.children].forEach((b, i) => b.classList.toggle('k', i === k)) } else if (e.key === 'Enter') { e.preventDefault(); const pick = items[k >= 0 ? k : 0]; sg.classList.remove('on'); iqRun(pick ? pick.sym : q.value) } else if (e.key === 'Escape') sg.classList.remove('on') };
    q.onblur = () => setTimeout(() => sg.classList.remove('on'), 180)
  }
  if (sg) sg.onclick = e => { const b = e.target.closest('button[data-i]'); if (!b) return; const x = items[+b.dataset.i]; sg.classList.remove('on'); iqRun(x.sym) };
  const go = $('#iqGo'); if (go) go.onclick = () => { const pick = items[0]; iqRun(q && q.value && pick && q.value.trim().toUpperCase() !== pick.sym && !S.bySym[q.value.trim().toUpperCase()] ? pick.sym : q && q.value) };
  const ot = $('#iqOptT'); if (ot) ot.onclick = () => { const d = $('#iqOpts'); d.open = !d.open };
  $$('#tab-ivlab [data-iqopt]').forEach(i => i.onchange = () => { IQ.opts[i.dataset.iqopt] = i.value; iqSave(); toast('Saved — press Analyse to re-run') });
  $$('#tab-ivlab [data-iqrun]').forEach(b => b.onclick = e => { e.preventDefault(); iqRun(b.dataset.iqrun) });
  $$('#tab-ivlab [data-iqsub]').forEach(b => b.onclick = e => { e.preventDefault(); IQ.sub = b.dataset.iqsub; renderIQ(); window.scrollTo({ top: $('#tab-ivlab .stabs').offsetTop - 70, behavior: 'smooth' }) });
  $$('#tab-ivlab [data-iqbt]').forEach(b => b.onclick = () => { IQ.bt = b.dataset.iqbt; renderIQ() });
  const lc = $('#iqLCsv'); if (lc) lc.onclick = () => { const H = ['sym', 'kind', 'h', 'base_date', 'target', 'base', 'pred', 'lo80', 'hi80', 'lo95', 'hi95', 'pup', 'actual', 'actual_date', 'err', 'in80', 'in95', 'dir_ok']; const csv = [H.join(',')].concat(IQ.ledger.map(r => H.map(k => r[k] == null ? '' : r[k]).join(','))).join('\n'); const a = document.createElement('a'); a.href = URL.createObjectURL(new Blob([csv], { type: 'text/csv' })); a.download = 'intrinsiq_ledger.csv'; a.click() };
  const lx = $('#iqLClr'); if (lx) lx.onclick = () => { if (confirm('Delete all logged forecasts? This cannot be undone.')) { IQ.ledger = []; LS.set('dq_iq_ledger', []); renderIQ() } }
}
addTab('ivlab', '◆', 'Valuation & Forecast Lab', 'quant', renderIQ);
(function () { const g = GROUPS.find(g => g[0] === 'quant'); if (g && !g[3].includes('ivlab')) g[3].unshift('ivlab'); if (typeof SUBS === 'object') SUBS.ivlab = 'Intrinsic value with confidence intervals, red/green flags, bubble detector, seasonal cycle and back-tested price forecasts' })();
