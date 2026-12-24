/* Model Arena worker: downloads real prices, runs the walk-forward tests off the UI thread. */
importScripts('quant-models-engine.js', 'quant-models-data.js');
const panels = {};
const say = (pct, msg) => self.postMessage({ type: 'progress', pct, msg });
async function panel(m) { if (m.raw) return panels[m.kind] = QM.makePanel(m.raw); if (!panels[m.kind]) panels[m.kind] = QM.makePanel(await QMD.load(m.kind, (f, t) => say(f * 30, t))); return panels[m.kind] }
self.onmessage = async e => {
  const m = e.data; try {
    const P = await panel(m); let r;
    if (P.T < 300 || P.N < 10) throw new Error(`this data has ${P.N} stocks and ${P.T} days; at least 10 stocks and 300 days are needed`);
    if (m.type === 'run') { r = QM.arena(P, m.ids, m.opt, (f, t) => say(30 + f * 64, 'Testing: ' + t)); say(95, 'Reading today’s signals'); r.now = QM.signalsNow(P, m.ids, r.stats, m.opt); r.vol = QM.volContest(P.mkt.slice(1)) }
    else if (m.type === 'sweep') { say(50, 'Re-running with other settings'); r = QM.sweep(P, m.id, m.opt) }
    self.postMessage({ type: 'result', id: m.seq, result: r })
  } catch (err) { self.postMessage({ type: 'error', id: m.seq, error: err.message || String(err) }) }
};
