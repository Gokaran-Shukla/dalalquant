"""intrinsiq - probabilistic intrinsic value + multi-horizon price forecasting engine for DalalQuant."""
__version__ = "1.0.0"
from .inputs import load_company, InputError  # noqa: F401
from .valuation import value_company, iv_backtest  # noqa: F401
