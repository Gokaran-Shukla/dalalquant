'use strict';
/* ============================== switching the older sections to real data (see 05b-real-terminal.js) ============================== */
const RT_FILE = { 'NIFTY 50': 'NIFTY50', 'NIFTY BANK': 'BANKNIFTY', 'NIFTY IT': 'NIFTYIT', 'NIFTY AUTO': 'NIFTYAUTO', 'NIFTY PHARMA': 'NIFTYPHARMA', 'NIFTY FMCG': 'NIFTYFMCG', 'NIFTY METAL': 'NIFTYMETAL', 'NIFTY ENERGY': 'NIFTYENERGY', 'NIFTY REALTY': 'NIFTYREALTY' };
const RT_FREE = new Set(['algo', 'data', 'app', 'live']), rtWaits = t => !SK_REAL.has(t) && !t.startsWith('sec-') && !RT_FREE.has(t);
const rtMine = d => d && (d.src.px === 'live' || d.src.px === 'quote' || d.src.px === 'csv');
/* two-year candle files, kept for the day in the browser's cache */
async function rtCsv(sym) {
  const u = RD_YH + 'ohlcv/' + encodeURIComponent(sym.replace(/&/g, '_')) + '.csv', name = 'dq-prices-' + RD.date; let C = null, hit = null; try { C = await caches.open(name); hit = await C.match(u) } catch (e) { } const txt = hit ? await hit.text() : await rdGet(u, 'text');
  const b = txt.trim().split('\n').slice(1).map(l => l.split(',')).filter(x => +x[4] > 0 && +x[6] > 0).map(x => ({ t: x[0].slice(0, 10), o: +x[1], h: +x[2], l: +x[3], c: +x[4], v: +x[6] })); if (b.length < 30 || RT.stale(b[b.length - 1].t)) throw new Error('old file'); if (C && !hit && b[b.length - 1].t >= RD.date) C.put(u, new Response(txt)).catch(() => { });
  let k = 1; for (let i = b.length - 1; i >= 0; i--) { const x = b[i], c = x.c; x.o *= k; x.h *= k; x.l *= k; x.c *= k; if (i) { const r = c / b[i - 1].c; if (r < 0.7 || r > 1.45) k *= r } } return b
}
async function rtBars(sym) { try { return await rtCsv(sym) } catch (e) { return (await rdHistory(sym)).bars.slice(-756) } }
function rtPut(sym, bars) { const r = RD.by[sym]; let s = S.bySym[sym]; const d = S.D[sym]; if (rtMine(d)) return; if (!s) { s = RT.extra[sym] || rtSym(r); S.uni.push(s); S.bySym[sym] = s; if (!RT.on) RT.added = true } S.D[sym] = Object.assign(rtCompany(r), { bars, gap: rtHole(bars), src: { px: 'eod', f: 'real' } }) }
/* the last hole of more than 12 days within the past year, as [first missing day, last missing day] */
function rtHole(b) { for (let i = b.length - 1; i > Math.max(0, b.length - 253); i--) { const a = Date.parse(b[i - 1].t), z = Date.parse(b[i].t); if (z - a > 12 * 864e5) return [a + 864e5, z - 864e5].map(x => new Date(x).toISOString().slice(0, 10)) } return null }
/* once real data is in, a symbol for which no price arrived is taken out again */
function rtPrune() { if (!RT.on) return; S.uni = S.uni.filter(s => { if (S.D[s.sym] && S.D[s.sym].src.px !== 'sim') return true; delete S.D[s.sym]; delete S.M[s.sym]; delete S.bySym[s.sym]; return false }) }
function rtRefresh() { const n = S.IDX['NIFTY 50'] && RT.ix['NIFTY 50']; S.dates = n ? RT.ix['NIFTY 50'].map(b => b.t) : S.dates; computeAll(); fillDatalist(); updateMode() }
RT.load = function () {
  if (RT.p) return RT.p; RT.state = 'loading'; RT.err = null; const say = (p, t) => { RT.pct = p; const b = $('.rtw i'), x = $('.rtw p'); if (b) b.style.width = p + '%'; if (x) x.textContent = t };
  return RT.p = (async () => {
    say(4, 'Company figures and today’s numbers'); await rdLoad(); const [ix, , , names, sx] = await Promise.all([rdIndices(), rdFin().catch(() => { }), rdFlows().catch(() => { }), rdGet(RD_YH + 'constituents.csv', 'text'), rdGet(RD_ART + 'docs/index_history.json').catch(() => null), rdNews().catch(() => { })]);
    for (const id in RT_FILE) { const x = ix.find(i => i.id === RT_FILE[id]); if (x) RT.ix[id] = x.b } if (!RT.ix['NIFTY 50']) throw new Error('no index prices'); const v = ix.find(i => i.id === 'INDIAVIX'); RT.vix = v ? new Map(v.b.map(b => [b.t, b.c])) : null; const sen = sx && (sx.indices || []).find(i => i.name === 'Sensex'); if (sen) RT.ix.SENSEX = sen.daily.slice(-560).map(x => ({ t: x[0], o: x[1], h: x[2], l: x[3], c: x[4], v: 0 }));
    const n200 = names.trim().split('\n').slice(1).map(l => l.split(',').slice(-5)[0]), own = [...S.watch, ...(S.holdings || []).map(h => h.sym), ...LS.get('dq_uni_extra', []).map(x => x.sym)], want = [...new Set([...n200, ...RD.idx.nifty50, ...RD.idx.next50, ...own])].filter(s => RD.by[s] && RD.by[s].t && !rtMine(S.D[s])), got = {}; let i = 0, k = 0, bad = 0;
    await Promise.all(Array.from({ length: 10 }, async () => { while (i < want.length) { const s = want[i++]; try { got[s] = await rtBars(s) } catch (e) { bad++ } say(8 + 88 * ++k / want.length, `Daily prices: ${k} of ${want.length} shares`) } })); if (Object.keys(got).length < 100) throw new Error('only ' + Object.keys(got).length + ' price files arrived');
    /* from here on nothing simulated may remain */
    S.uni = S.uni.filter(s => rtMine(S.D[s.sym]) || (got[s.sym] && got[s.sym].length > 30)); const keep = new Set(S.uni.map(s => s.sym)); for (const s in S.D) if (!keep.has(s)) delete S.D[s]; S.bySym = Object.fromEntries(S.uni.map(s => [s.sym, s])); S.uni.forEach(s => { if (RD.by[s.sym]) rtSym(RD.by[s.sym], s) });
    RT.list = []; const g = {}; for (const r of RD.rows) { if (!r.nse || !r.t) continue; const s = S.bySym[r.sym] || (RT.extra[r.sym] = rtSym(r)); RT.list.push(s); if (r.mc >= 500) (g[s.sector] = g[s.sector] || []).push(r) } S.uni.forEach(s => { if (!RD.by[s.sym]) RT.list.push(s) }); for (const k2 in g) RT.sec[k2] = { n: g[k2].length, medPE: median(g[k2].filter(r => r.pe > 0 && r.eps > 0).map(r => r.pe)), rev: g[k2].reduce((a, r) => a + (r.pe > 0 && r.npm > 0.5 && r.mc ? r.mc / r.pe / (r.npm / 100) : 0), 0) };
    S.uni.forEach(s => { const d = S.D[s.sym]; if (rtMine(d) && d.src.f === 'sim') { Object.assign(d, rtCompany(RD.by[s.sym])); d.src.f = 'real' } });
    for (const s in got) if (got[s].length > 30) rtPut(s, got[s]); RT.on = true; if (!S.bridge.ok) { S.G = {}; for (const [grp, name, id] of GLOBAL) { const w = RD.world[id]; if (w) S.G[id] = { grp, name, id, c: w.c, st: w, src: 'eod' } } }
    if (RD.flows && !S.nse.fii) S.nse.fii = { history: RD.flows.history || [], today: (RD.flows.latest || []).map(x => ({ category: x.category, netValue: x.net, date: x.date })) }; if (!S.news.length && RD.news) { S.news = RD.news.map(n => classifyNews({ title: n.title, link: n.link, source: n.source, time: n.published })); S.newsAt = Date.now() }
    const F = S.D.RELIANCE ? 'RELIANCE' : S.uni[0].sym; if (!S.D[S.sel]) S.sel = F; [S.inst, S.bt, S.enq].forEach(o => { if (o && o.sym && !S.D[o.sym]) o.sym = F }); S.q.res = null; S.q.sym = null; S.id.bars = null; S.scr.res = null; rtRefresh(); RT.state = 'on'; try { for (const c of await caches.keys()) if (c.startsWith('dq-prices-') && c !== 'dq-prices-' + RD.date) caches.delete(c) } catch (e) { }
  })().catch(e => { console.error(e); RT.on = false; RT.state = 'off'; RT.err = e.message; updateMode() })
};
if (typeof fetch !== 'function') RT.state = 'off';
/* a page of the older sections waits for real numbers instead of showing demo ones */
const _renderRT = render; render = function (tab = S.tab) {
  if (rtWaits(tab) && (RT.state === 'idle' || RT.state === 'loading')) { const el = $('#tab-' + tab); if (el) el.innerHTML = `<div class="phead"><div><h1>${esc(tabLabel(tab))}</h1><p class="sub">${SUBS[tab] || ''}</p></div></div><div class="card rtw"><h3>Loading real NSE prices</h3><div><i style="width:${RT.pct}%"></i></div><p class="mu">Starting</p></div>`; document.body.classList.add('rtl'); RT.load().then(() => { document.body.classList.remove('rtl'); if (rtWaits(S.tab)) render(S.tab) }); return }
  if (RT_FREE.has(tab) && RT.state === 'idle') RT.load().then(() => { const a = document.activeElement; if (S.tab === tab && !(a && /INPUT|SELECT|TEXTAREA/.test(a.tagName))) _renderRT(tab) });
  _renderRT(tab)
};
/* a share that is not loaded yet: fetch it, then go on */
async function rtEnsure(sym) { if (S.D[sym] || !RT.on) return !!S.D[sym]; const r = RD.by[sym]; if (!r || !r.nse || !r.t) return false; toast('Loading ' + esc(sym) + '…'); try { const b = await rtBars(sym); if (b.length < 31) throw new Error('listed too recently'); rtPut(sym, b); rtRefresh(); return true } catch (e) { toast(`${esc(sym)}: ${esc(e.message)}`, 5000); return false } }
const _openRT = openSym; openSym = function (sym) { if (RT.state === 'idle' || RT.state === 'loading') { S.sel = sym; go('analyze'); RT.load().then(() => { if (S.D[sym] || RD.by[sym]) openSym(sym) }); return } if (RT.on && !S.D[sym] && RD.by[sym]) { rtEnsure(sym).then(ok => { if (ok) _openRT(sym); else openStock(sym) }); return } if (RT.on && !S.D[sym]) { toast(`${esc(sym)} has no free price source`, 5000); return } _openRT(sym) };
const _dataList = fillDatalist; fillDatalist = function () { if (!RT.on) { _dataList(); return } const l = $('#symlist'); if (l) l.innerHTML = Object.keys(S.IDX).filter(k => !S.IDX[k].calc).map(k => `<option value="${esc(k)}">`).join('') + RT.list.map(s => `<option value="${esc(s.sym)}">${esc(s.name)}</option>`).join('') };
/* typing a full symbol in any "symbol" box loads that share in the background */
document.addEventListener('input', e => { const i = e.target; if (!RT.on || !i.getAttribute || i.getAttribute('list') !== 'symlist') return; const v = i.value.trim().toUpperCase(); if (v.length > 1 && !S.D[v] && RD.by[v] && RD.by[v].nse) { clearTimeout(RT.tm); RT.tm = setTimeout(() => { if (i.value.trim().toUpperCase() === v) rtEnsure(v).then(ok => ok && toast(esc(v) + ' is ready')) }, 500) } }, true);
document.addEventListener('click', e => { if (e.target.closest && e.target.closest('[data-rkall]')) { S.rk.all = true; render('rankings') } });
