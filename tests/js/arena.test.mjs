// Model Arena engine: no look-ahead, correct accounting, finds planted signals, does not find signals in noise.
import { test } from 'node:test'; import assert from 'node:assert/strict'; import fs from 'node:fs'; import path from 'node:path'; import { fileURLToPath } from 'node:url'; import vm from 'node:vm';
const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..');
const load = f => { const m = { exports: {} }; vm.runInThisContext('(function(module,self){' + fs.readFileSync(path.join(root, f), 'utf8') + '\n})')(m, globalThis); return m.exports };
const QM = load('js/quant-models-engine.js'), QMD = load('js/quant-models-data.js'), U = QM._;
function dates(n) { const o = []; const d = new Date(Date.UTC(2015, 0, 1)); while (o.length < n) { if (d.getUTCDay() % 6) o.push(d.toISOString().slice(0, 10)); d.setUTCDate(d.getUTCDate() + 1) } return o }
function sim(N, T, seed, drift = () => 0) { const R = U.rng(seed), C = [], V = []; const m = Array.from({ length: T }, () => 0.008 * U.gauss(R)); for (let i = 0; i < N; i++) { const c = [100], v = [1e6]; for (let t = 1; t < T; t++) { c.push(c[t - 1] * (1 + 0.0003 + m[t] + 0.012 * U.gauss(R) + drift(i, t))); v.push(1e6 * (0.5 + R())) } C.push(c); V.push(v) } return { dates: dates(T), syms: C.map((_, i) => 'S' + i), C, V } }

test('no model reads the future: corrupting later prices leaves earlier returns unchanged', () => {
  const raw = sim(14, 1500, 1), cut = 1400, bad = { ...raw, C: raw.C.map((c, i) => c.map((x, t) => t > cut ? x * (1 + 0.5 * Math.sin(i + t)) : x)), V: raw.V.map(v => v.map((x, t) => t > cut ? x * 9 : x)) };
  const A = QM.makePanel(raw), B = QM.makePanel(bad);
  for (const m of QM.MODELS) for (const mode of ['LO', 'LS']) { const o = { mode, start: 1100, frac: 0.25 }, a = QM.runModel(A, m.id, o), b = QM.runModel(B, m.id, o); assert.ok(!a.skip, m.id); for (let k = 0; k < cut - 1100; k++) assert.equal(a.net[k], b.net[k], `${m.id} ${mode} day ${k}`); assert.ok(a.net.every(isFinite), m.id) }
});
test('accounting: one hand-computed portfolio day by day', () => {
  const raw = sim(12, 320, 2), P = QM.makePanel(raw), o = { mode: 'LO', lag: 1, frac: 0.25, start: 253 }, r = QM.runModel(P, 'mom', o); // first basket: chosen at 253, bought at close 254, earns from 255
  const s = raw.C.map((c, i) => [c[253 - 21] / c[253 - 252] - 1, i]).sort((a, b) => b[0] - a[0]).slice(0, 3).map(x => x[1]); const rf = 0.065 / 252;
  assert.ok(Math.abs(r.net[0] - (rf - 0.0017)) < 1e-12); const g = s.reduce((a, i) => a + (raw.C[i][255] / raw.C[i][254] - 1) / 3, 0); assert.ok(Math.abs(r.net[1] - g) < 1e-12);
  const g2 = s.reduce((a, i) => a + raw.C[i][256] / raw.C[i][254] / 3, 0) / (1 + g) - 1; assert.ok(Math.abs(r.net[2] - g2) < 1e-12);
});
test('power: a planted momentum effect is found, and pure noise is not', () => {
  const T = 1700, N = 40, st = Array.from({ length: N }, (_, i) => (i % 2 ? 1 : -1) * 0.0006); const P = QM.makePanel(sim(N, T, 3, i => st[i])), r = QM.arena(P, ['mom', 'resmom', 'ridge', 'random', 'erc'], { mode: 'LS' }), v = Object.fromEntries(r.stats.map(s => [s.id, s])); assert.equal(v.mom.verdict, 'EDGE'); assert.ok(v.ridge.ic > 0.05); assert.notEqual(v.random.verdict, 'EDGE');
  let e = 0; for (let k = 0; k < 6; k++) { const q = QM.arena(QM.makePanel(sim(30, 1700, 50 + k)), ['tsmom', 'mom', 'h52', 'rev', 'lowvol', 'pairs', 'donch', 'random'], { mode: 'LS' }); e += q.stats.filter(s => s.verdict === 'EDGE').length } assert.equal(e, 0);
});
test('planted mean reversion is found by reversal and PCA stat-arb before costs', () => {
  const R = U.rng(9), T = 1700, N = 30, m = Array.from({ length: T }, () => 0.008 * U.gauss(R)), C = []; for (let i = 0; i < N; i++) { let x = 0, l = Math.log(100); const c = []; for (let t = 0; t < T; t++) { l += m[t] + 0.0003; x = 0.85 * x + 0.015 * U.gauss(R); c.push(Math.exp(l + x)) } C.push(c) } const P = QM.makePanel({ dates: dates(T), syms: C.map((_, i) => 'S' + i), C, V: null });
  for (const id of ['rev', 'pca']) { const r = QM.runModel(P, id, { mode: 'LS', costFut: 0, costRoll: 0 }); assert.ok(U.neweyWest(r.net.map(x => x - 0.065 / 252), 5) > 5, id) }
});
test('numerics: simplex QP, GARCH and HMM recover known answers', () => {
  const w = U.qpSimplex([[0.04, 0], [0, 0.01]], [0, 0], 1); assert.ok(Math.abs(w[0] - 0.2) < 1e-4);
  const R = U.rng(4), r = []; let h = 1e-4; for (let t = 0; t < 12000; t++) { const e = Math.sqrt(h) * U.gauss(R); r.push(e); h = 1e-4 * 0.05 + 0.1 * e * e + 0.85 * h } const g = U.garchFit(r); assert.ok(Math.abs(g.a - 0.1) < 0.03 && Math.abs(g.b - 0.85) < 0.04, JSON.stringify(g));
  const x = []; let s = 0; for (let t = 0; t < 6000; t++) { if (R() < (s ? 0.05 : 0.02)) s = 1 - s; x.push((s ? -0.001 : 0.001) + (s ? 0.02 : 0.007) * U.gauss(R)) } const f = U.hmmFit(x); assert.ok(Math.abs(Math.sqrt(f.va[0]) - 0.007) < 0.001 && Math.abs(Math.sqrt(f.va[1]) - 0.02) < 0.002 && Math.abs(f.A[0][0] - 0.98) < 0.01, JSON.stringify(f));
});
test('Almgren–Chriss: risk-neutral is a straight line, risk-averse sells faster', () => { const a = QM.almgrenChriss(100, 1, 10, 0.3, 0.1, 1e-12), b = QM.almgrenChriss(100, 1, 10, 0.3, 0.1, 5); assert.ok(Math.abs(a.x[5] - 50) < 1e-3); assert.ok(b.x[5] < 40 && b.V < a.V && b.E > a.E) });
test('a stock whose prices stop updating is dropped, not held flat', () => { const raw = sim(12, 400, 6); raw.C[0] = raw.C[0].map((x, t) => t > 350 ? null : x); const P = QM.makePanel(raw), n = QM.signalsNow(P, ['mom', 'lowvol'], [], {}); assert.equal(n.rows.length, 11); assert.ok(!n.rows.some(r => r.sym === 'S0')) });
test('data cleaning: phantom sessions and unadjusted splits are repaired', () => { const D = dates(100), mk = f => D.map((d, i) => [d, f(i), i === 50 ? 0 : 1000]), r = QMD.assemble({ A: mk(i => i < 70 ? 100 : 50), B: mk(i => 100 + i), C: mk(() => 20) }, { jump: 0.3 }); assert.equal(r.dates.length, 99); assert.equal(r.C[0][98], 100); assert.equal(r.meta.notes.length, 2) });
test('shipped reference results match the engine format', () => { const j = JSON.parse(fs.readFileSync(path.join(root, 'data/arena-reference.json'))); for (const k of ['long_LO', 'long_LS', 'n200_LO', 'n200_LS']) { assert.ok(j.sets[k].stats.length >= 15); assert.equal(j.sets[k].dates.length, j.sets[k].bench.curve.length); assert.ok(j.sets[k].now.rows.length > 30) } });
