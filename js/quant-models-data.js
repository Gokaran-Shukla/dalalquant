/* ============================== QUANT MODEL ARENA — real price data ==============================
   Loads public NSE price files at run time (nothing is copied into this repository), cleans them and reports every repair.
     long : ~40 large caps, daily, Jan 2016 → today. History to 30 Mar 2026 from Angel One (rashmib21, pinned commit),
            extended to the latest session with Yahoo closes (jkbisltd/nse-data, refreshed every weekday)
     n200 : NIFTY 200, daily, about two years → today (jkbisltd/nse-data), dividend-adjusted closes                */
(function (root) {
  'use strict';
  const RAW = 'https://raw.githubusercontent.com/', LIVE = RAW + 'jkbisltd/nse-data/main/data/', LONG = RAW + 'rashmib21/Data-Analysis-of-Stock-Market-from-2016-to-2026/365ea75bd24fb5e06d185b6fca440e0e491e733f/50_companies_data3.csv';
  const fileOf = s => s.replace(/&/g, '_');
  function parseYahoo(txt, adj) { const L = txt.trim().split('\n'), h = L[0].trim().split(','), ci = h.indexOf(adj ? 'Adj Close' : 'Close'), vi = h.indexOf('Volume'), o = []; for (let i = 1; i < L.length; i++) { const f = L[i].split(','); if (+f[ci] > 0) o.push([f[0].slice(0, 10), +f[ci], +f[vi] || 0]) } return o }
  function parseLong(txt) { const L = txt.split('\n'), o = {}; for (let i = 1; i < L.length; i++) { const f = L[i].split(','); if (f.length < 7 || !(+f[5] > 0)) continue; (o[f[0]] || (o[f[0]] = [])).push([f[1].slice(0, 10), +f[5], +f[6] || 0]) } return o }
  /* rows: {sym: [[date, close, volume], …]} → panel arrays, with phantom sessions and corporate-action breaks removed */
  function assemble(rows, opt = {}) {
    const syms = Object.keys(rows).filter(s => rows[s].length > 60).sort(), notes = [], day = new Map();
    for (const s of syms) for (const r of rows[s]) { const d = day.get(r[0]) || [0, 0]; d[0]++; if (r[2] > 0) d[1]++; day.set(r[0], d) }
    const all = [...day.keys()].sort(), dates = [], drop = []; const n = syms.length; for (const d of all) { const q = day.get(d); (q[1] >= 0.3 * n ? dates : drop).push(d) } if (drop.length) notes.push(`${drop.length} non-trading dates removed (almost no stock had volume): ${drop.slice(0, 6).join(', ')}${drop.length > 6 ? ' …' : ''}`);
    const at = new Map(dates.map((d, i) => [d, i])), C = [], V = []; const fixes = [], stale = [];
    for (const s of syms) { const c = new Array(dates.length).fill(null), v = new Array(dates.length).fill(0); for (const r of rows[s]) { const i = at.get(r[0]); if (i != null) { c[i] = r[1]; v[i] = r[2] } }
      if (opt.jump) { /* one-day moves above the limit are treated as unadjusted demergers / bonuses and neutralised */ let p = null, k = 1; const j = opt.jumpFrom || ''; for (let i = 0; i < c.length; i++) { if (c[i] == null) continue; const x = c[i]; if (p != null && dates[i] >= j) { const r = x / p - 1; if (Math.abs(r) > opt.jump) { fixes.push(`${s} ${dates[i]} ${(r * 100).toFixed(0)}%`); k *= p / x } } p = x; c[i] = x * k } }
      { let e = c.length - 1; while (e >= 0 && c[e] == null) e--; if (e < c.length - 6) stale.push(`${s} (last price ${dates[e]})`) } C.push(c); V.push(v) }
    if (stale.length) notes.push(`Dropped once their prices stopped updating at the source: ${stale.join(', ')}`);
    if (fixes.length) notes.push(`${fixes.length} one-day jumps above ${opt.jump * 100}% treated as unadjusted corporate actions and set to 0%: ${fixes.join(', ')}`);
    return { dates, syms, C, V, meta: Object.assign({ notes }, opt.meta || {}) }
  }
  function splice(oldRows, newRows) { /* extend by returns: scale the new series so both agree on the last common day */ const m = new Map(newRows.map(r => [r[0], r])); for (let i = oldRows.length - 1; i >= Math.max(0, oldRows.length - 10); i--) { const a = oldRows[i], b = m.get(a[0]); if (b) { const k = a[1] / b[1]; return oldRows.slice(0, i + 1).concat(newRows.filter(r => r[0] > a[0]).map(r => [r[0], r[1] * k, r[2]])) } } return oldRows }
  async function pool(items, k, fn) { let i = 0; await Promise.all(Array.from({ length: k }, async () => { while (i < items.length) { const j = i++; await fn(items[j], j) } })) }
  async function text(url, get) { if (get) return get(url); const r = await fetch(url); if (!r.ok) throw new Error(r.status + ' for ' + url.split('/').slice(-1)[0]); return r.text() }
  async function load(kind, prog = () => { }, get) {
    if (kind === 'long') {
      prog(0.05, 'Downloading 10 years of prices (about 7 MB)'); const o = parseLong(await text(LONG, get)), syms = Object.keys(o), end = o[syms[0]][o[syms[0]].length - 1][0]; let ext = 0, k = 0;
      await pool(syms, 8, async s => { try { const y = parseYahoo(await text(LIVE + 'ohlcv/' + encodeURIComponent(fileOf(s)) + '.csv', get), false); const q = splice(o[s], y); if (q.length > o[s].length) { o[s] = q; ext++ } } catch (e) { } prog(0.3 + 0.7 * ++k / syms.length, 'Extending to today: ' + s) });
      return assemble(o, { jump: 0.3, jumpFrom: end, meta: { kind, label: `${syms.length} NSE large caps, 2016 → today`, div: false, src: `Angel One history to ${end} (github.com/rashmib21), Yahoo closes after that for ${ext} of ${syms.length} (github.com/jkbisltd/nse-data)` } })
    }
    prog(0.02, 'Reading the NIFTY 200 list'); const L = (await text(LIVE + 'constituents.csv', get)).trim().split('\n').slice(1).map(l => l.split(',').slice(-5)[0]), o = {}; let k = 0, bad = 0;
    await pool(L, 12, async s => { try { o[s] = parseYahoo(await text(LIVE + 'ohlcv/' + encodeURIComponent(fileOf(s)) + '.csv', get), true) } catch (e) { bad++ } prog(0.02 + 0.98 * ++k / L.length, 'NIFTY 200: ' + s) });
    if (Object.keys(o).length < 50) throw new Error('only ' + Object.keys(o).length + ' files could be read'); return assemble(o, { jump: 0.3, meta: { kind, label: 'NIFTY 200, two years → today', div: true, src: `Yahoo closes, dividend-adjusted (github.com/jkbisltd/nse-data)${bad ? `, ${bad} files missing` : ''}` } })
  }
  const QMD = { load, assemble, parseLong, parseYahoo, splice, fileOf }; if (typeof module !== 'undefined' && module.exports) module.exports = QMD; root.QMD = QMD;
})(typeof self !== 'undefined' ? self : typeof globalThis !== 'undefined' ? globalThis : this);
