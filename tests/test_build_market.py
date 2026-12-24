"""tools/build_market.py: split adjustment, merging of two archives, returns."""
import importlib.util, pathlib
import numpy as np, pandas as pd
spec = importlib.util.spec_from_file_location("bm", pathlib.Path(__file__).parents[1] / "tools/build_market.py")
bm = importlib.util.module_from_spec(spec); spec.loader.exec_module(bm)
D = pd.bdate_range("2025-01-01", periods=300)


def frame(s, c, d=D):
    c = np.asarray(c, float)
    return pd.DataFrame({"s": s, "d": d, "c": c, "h": c * 1.01, "l": c * 0.99, "v": 1000.0, "to": c / 100, "dl": 50.0})


def test_official_split_and_unlisted_demerger_are_adjusted():
    c = pd.Series(100.0, index=D); c[D[100]:] = 50.0; c[D[200]:] = 20.0
    k, ev = bm.adjust(c, pd.Series({D[100]: 0.5}))
    assert np.allclose(c * k, 20.0) and len(ev) == 2


def test_split_that_did_not_happen_in_the_price_is_ignored():
    c = pd.Series(100.0, index=D)
    k, ev = bm.adjust(c, pd.Series({D[100]: 0.5}))
    assert (k == 1).all() and not ev


def test_second_archive_is_put_on_the_traded_price_basis():
    raw = frame("X", np.linspace(1000, 1300, 300)); b = raw.drop(index=[50, 51]); a = raw.copy(); a.loc[40:, ["c", "h", "l"]] /= 20
    r = bm.rebase(b, a).set_index("d")
    assert np.allclose(r.c[D[50]], raw.c[50]) and np.allclose(r.c[D[10]], raw.c[10])


def test_row_numbers():
    c = 100 * 1.001 ** np.arange(300); g = frame("X", c)
    r = bm.row(g, D, pd.Series(0.001, index=D), pd.Series(dtype=float))
    assert abs(r["r21"] - (1.001 ** 21 - 1)) < 1e-4 and abs(r["r252"] - (1.001 ** 252 - 1)) < 1e-4 and r["rsi"] == 100 and r["dd"] == 0
