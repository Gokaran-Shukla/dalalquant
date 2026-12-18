/* Valuation & Forecast Lab - Web Worker running the intrinsiq Python engine in Pyodide (off the UI thread). */
const PY_VER = 'v0.26.2';
const FILES = ['__init__', 'inputs', 'distributions', 'models', 'valuation', 'forecast', 'flags', 'seasonality', 'engine'];
let ready = null;
function post(type, extra) { self.postMessage(Object.assign({ type }, extra || {})) }
async function boot(base) {
  post('progress', { pct: 5, msg: 'Loading Python runtime (≈10 MB, cached after the first time)…' });
  importScripts(`https://cdn.jsdelivr.net/pyodide/${PY_VER}/full/pyodide.js`);
  const py = await loadPyodide({ indexURL: `https://cdn.jsdelivr.net/pyodide/${PY_VER}/full/` });
  post('progress', { pct: 35, msg: 'Loading numpy + scipy…' });
  await py.loadPackage(['numpy', 'scipy']);
  post('progress', { pct: 60, msg: 'Loading the intrinsiq engine…' });
  py.FS.mkdirTree('/iq/intrinsiq');
  for (const f of FILES) {
    const r = await fetch(`${base}intrinsiq/intrinsiq/${f}.py`, { cache: 'no-cache' });
    if (!r.ok) throw new Error(`could not load engine file ${f}.py (HTTP ${r.status})`);
    py.FS.writeFile(`/iq/intrinsiq/${f}.py`, await r.text());
  }
  await py.runPythonAsync(`import sys\nsys.path.insert(0, "/iq")\nimport intrinsiq.engine as _eng`);
  return py;
}
self.onmessage = async (e) => {
  const m = e.data;
  try {
    if (!ready) ready = boot(m.base);
    const py = await ready;
    if (m.type === 'warm') { post('ready'); return }
    post('progress', { pct: 70, msg: 'Monte-Carlo valuation, 17 models, walk-forward forecasts…' });
    py.globals.set('_iq_in', JSON.stringify(m.data));
    py.globals.set('_iq_opt', JSON.stringify(m.opt || {}));
    const out = await py.runPythonAsync(`import json as _j\n_o=_j.loads(_iq_opt)\n_eng.run_json(_iq_in, n_draws=int(_o.get("draws", 8192)), test_days=int(_o.get("test_days", 500)))`);
    post('result', { id: m.id, result: JSON.parse(out) });
  } catch (err) {
    ready = ready && !(String(err).includes('pyodide')) ? ready : null;
    post('error', { id: m.id, error: String(err && err.message || err) });
  }
};
