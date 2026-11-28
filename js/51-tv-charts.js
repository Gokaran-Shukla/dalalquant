'use strict';
/* ============================== PRO PRICE CHARTS (TradingView Lightweight Charts™) ==============================
   Replaces the hand-drawn canvas price charts on the Company, Strategy Lab and Intraday tabs with TradingView's
   open-source library: smooth zoom & pan, crosshair with price/time labels, candle + volume, indicator panes,
   buy/sell markers and level lines. Same call signature as priceChart(), so nothing else changes; if the library
   fails to load, the original canvas chart is used. Library: Apache-2.0, © TradingView, Inc. (vendor/lightweight-charts). */
const TVC = { charts: {}, ok: typeof LightweightCharts === 'object' && !!LightweightCharts.createChart };
const TV_IDS = ['anChart', 'btPx', 'idChart'];
function tvTheme() { const light = document.documentElement.dataset.theme === 'light';
  return light ? { bg: '#ffffff', tx: '#334155', grid: '#eef2f7', border: '#e2e8f0', up: '#16a34a', dn: '#dc2626', cross: '#94a3b8' }
               : { bg: 'transparent', tx: '#9aa7bd', grid: 'rgba(148,163,184,.07)', border: '#1f2a3a', up: '#22c55e', dn: '#ef4444', cross: '#64748b' } }
function tvTimes(bars) {   // real dates where possible; otherwise an evenly spaced index scale with the original labels
  const t = bars.map(b => { const s = String(b.t); if (/^\d{4}-\d{2}-\d{2}$/.test(s)) return Date.UTC(+s.slice(0, 4), +s.slice(5, 7) - 1, +s.slice(8, 10)) / 1000; const d = Date.parse(s.replace(' ', 'T') + (/[zZ+]/.test(s) ? '' : 'Z')); return isNaN(d) ? NaN : d / 1000 });
  const ok = t.every((v, i) => isFinite(v) && (i === 0 || v > t[i - 1])); if (ok) return { t, idx: false };
  return { t: bars.map((_, i) => 86400 * (i + 1)), idx: true } }
const _priceChartCanvas = priceChart;
priceChart = function (cv, bars, o = {}) {
  if (!TVC.ok || !cv || !TV_IDS.includes(cv.id) || !bars || !bars.length) return _priceChartCanvas(cv, bars, o);
  let host = cv.nextElementSibling && cv.nextElementSibling.classList && cv.nextElementSibling.classList.contains('tvHost') ? cv.nextElementSibling : null;
  if (!host) { host = document.createElement('div'); host.className = 'tvHost'; host.dataset.for = cv.id; const h = parseInt(cv.style.height) || cv.clientHeight || 380; host.style.height = Math.max(h, 320) + (o.sub ? 90 : 0) + 'px'; cv.after(host); cv.style.display = 'none' }
  const th = tvTheme(); const T = tvTimes(bars); const lbl = new Map(T.t.map((x, i) => [x, bars[i].t]));
  const key = cv.id; const prev = TVC.charts[key]; let range = null;
  if (prev && prev.host === host && prev.n === bars.length && prev.first === bars[0].t) { try { range = prev.chart.timeScale().getVisibleLogicalRange() } catch (e) { } }
  if (prev) { try { prev.chart.remove() } catch (e) { } }
  const LC = LightweightCharts;
  const chart = LC.createChart(host, { autoSize: true,
    layout: { background: { type: 'solid', color: th.bg }, textColor: th.tx, fontFamily: 'Inter, system-ui, sans-serif', fontSize: 12, attributionLogo: true, panes: { separatorColor: th.border, enableResize: true } },
    grid: { vertLines: { color: th.grid }, horzLines: { color: th.grid } },
    crosshair: { mode: LC.CrosshairMode.Normal, vertLine: { color: th.cross, labelBackgroundColor: '#1e293b' }, horzLine: { color: th.cross, labelBackgroundColor: '#1e293b' } },
    rightPriceScale: { borderColor: th.border, scaleMargins: { top: 0.08, bottom: 0.08 } },
    timeScale: { borderColor: th.border, rightOffset: 4, barSpacing: Math.max(3, Math.min(12, (host.clientWidth || 900) / Math.max(40, bars.length) * 0.9)), timeVisible: !T.idx && bars.length < 2000 && /:/.test(String(bars[0].t)), secondsVisible: false,
      tickMarkFormatter: T.idx ? (t => String(lbl.get(t) || '').slice(-8)) : undefined },
    localization: { priceFormatter: p => fN(p), timeFormatter: T.idx ? (t => String(lbl.get(t) || '')) : undefined } });
  const candles = chart.addSeries(LC.CandlestickSeries, { upColor: th.up, downColor: th.dn, borderUpColor: th.up, borderDownColor: th.dn, wickUpColor: th.up, wickDownColor: th.dn, priceLineColor: '#F5A524' });
  candles.setData(bars.map((b, i) => ({ time: T.t[i], open: +b.o, high: +b.h, low: +b.l, close: +b.c })));
  // volume underlay (unless a dedicated volume pane is requested)
  const hasVol = bars.some(b => b.v > 0); const volInSub = o.sub && /volume/i.test(o.sub.label || '');
  if (hasVol && !volInSub) { const vol = chart.addSeries(LC.HistogramSeries, { priceScaleId: 'vol', priceFormat: { type: 'volume' }, lastValueVisible: false, priceLineVisible: false });
    vol.priceScale().applyOptions({ scaleMargins: { top: 0.82, bottom: 0 } }); vol.setData(bars.map((b, i) => ({ time: T.t[i], value: +b.v || 0, color: b.c >= b.o ? 'rgba(34,197,94,.28)' : 'rgba(239,68,68,.28)' }))) }
  const line = (data, color, opts = {}, pane = 0) => { const s = chart.addSeries(LC.LineSeries, Object.assign({ color, lineWidth: 2, lastValueVisible: false, priceLineVisible: false, crosshairMarkerVisible: false }, opts), pane);
    s.setData(data.map((v, i) => v == null || !isFinite(v) ? { time: T.t[i] } : { time: T.t[i], value: v })); return s };
  if (o.bands) { line(o.bands.up, 'rgba(79,140,255,.55)', { lineWidth: 1 }); line(o.bands.lo, 'rgba(79,140,255,.55)', { lineWidth: 1 }) }
  (o.overlays || []).forEach(ov => line(ov.data, ov.color, { lineWidth: ov.w ? Math.round(ov.w + 0.4) : 2, lineStyle: ov.dash ? LC.LineStyle.Dashed : LC.LineStyle.Solid }));
  (o.hlines || []).forEach(hl => candles.createPriceLine({ price: hl.v, color: hl.color, lineWidth: 1, lineStyle: LC.LineStyle.Dashed, axisLabelVisible: true, title: hl.label || '' }));
  if (o.markers && o.markers.length) { const mk = o.markers.filter(m => m.i >= 0 && m.i < bars.length).map(m => ({ time: T.t[m.i], position: m.buy ? 'belowBar' : 'aboveBar', color: m.buy ? th.up : '#f97316', shape: m.buy ? 'arrowUp' : 'arrowDown', text: m.buy ? 'B' : 'S' })).sort((a, b) => a.time - b.time);
    try { LC.createSeriesMarkers(candles, mk) } catch (e) { } }
  // indicator pane (RSI / MACD / volume)
  if (o.sub) { const sb = o.sub, P = 1;
    if (sb.hist) { const hs = chart.addSeries(LC.HistogramSeries, { priceFormat: /volume/i.test(sb.label || '') ? { type: 'volume' } : undefined, lastValueVisible: false, priceLineVisible: false }, P);
      hs.setData(sb.hist.map((v, i) => v == null ? { time: T.t[i] } : { time: T.t[i], value: v, color: sb.histColor ? sb.histColor(i, v) : (v >= 0 ? 'rgba(34,197,94,.6)' : 'rgba(239,68,68,.6)') })) }
    let first = null; (sb.series || []).forEach(s => { const l = line(s.data, s.color, { lineWidth: 2, lastValueVisible: true }, P); first = first || l });
    if (first) (sb.levels || []).forEach(v => first.createPriceLine({ price: v, color: '#475569', lineWidth: 1, lineStyle: LC.LineStyle.Dotted, axisLabelVisible: true, title: '' }));
    try { const panes = chart.panes(); if (panes[1]) { panes[1].setHeight(Math.round(host.clientHeight * 0.26)) } } catch (e) { }
    if (sb.label) { const tag = document.createElement('div'); tag.className = 'tvPaneTag'; tag.textContent = sb.label; host.appendChild(tag) } }
  // crosshair → the tab's OHLC read-out
  if (o.onHover) chart.subscribeCrosshairMove(p => { if (!p || p.logical == null || p.logical < 0 || p.logical >= bars.length) { o.onHover(null); return } o.onHover(Math.round(p.logical)) });
  if (range) chart.timeScale().setVisibleLogicalRange(range); else { const show = Math.min(bars.length, cv.id === 'btPx' ? bars.length : 260); chart.timeScale().setVisibleLogicalRange({ from: bars.length - show - 0.5, to: bars.length + 3 }) }
  TVC.charts[key] = { chart, host, n: bars.length, first: bars[0].t };
  // toolbar: fit, 1M/3M/6M/1Y/All, screenshot
  if (!host.querySelector('.tvBar')) { const bar = document.createElement('div'); bar.className = 'tvBar';
    bar.innerHTML = (key === 'idChart' ? [] : ['1M:21', '3M:63', '6M:126', '1Y:252', 'All:0']).map(x => { const [l, n] = x.split(':'); return `<button data-tvn="${n}">${l}</button>` }).join('') + '<button data-tvfit title="Fit everything">⤢</button><button data-tvpng title="Download PNG">⤓</button>';
    host.appendChild(bar);
    bar.addEventListener('click', e => { const b = e.target.closest('button'); const C = TVC.charts[key]; if (!b || !C) return; const n = C.n;
      if (b.dataset.tvfit != null) C.chart.timeScale().fitContent();
      else if (b.dataset.tvpng != null) { const c = C.chart.takeScreenshot(); const a = document.createElement('a'); a.href = c.toDataURL('image/png'); a.download = `${S.sel || key}-chart.png`; a.click() }
      else { const k = +b.dataset.tvn; C.chart.timeScale().setVisibleLogicalRange(k ? { from: n - k - 0.5, to: n + 3 } : { from: -1, to: n + 3 }) } }) }
};
// keep the hidden canvas from getting a duplicate "Download PNG" button, and re-theme charts when the theme flips
new MutationObserver(() => { Object.values(TVC.charts).forEach(c => { try { const th = tvTheme(); c.chart.applyOptions({ layout: { background: { type: 'solid', color: th.bg }, textColor: th.tx }, grid: { vertLines: { color: th.grid }, horzLines: { color: th.grid } } }) } catch (e) { } }) }).observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] });
