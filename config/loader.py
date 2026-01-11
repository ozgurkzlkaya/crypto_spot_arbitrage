import yaml
from decimal import Decimal, getcontext
from pathlib import Path

getcontext().prec = 12


def load_config(path: str = None) -> dict:
    """Load configuration from config/config.yaml (by default).

    Returns a dict with values. Numeric values are left as-is; callers
    should convert to Decimal when precision is required.
    """
    if path is None:
        base = Path(__file__).resolve().parent
        path = base / "config.yaml"

    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"Config file not found: {path}")

    with path.open('r', encoding='utf8') as f:
        cfg = yaml.safe_load(f)

    return cfg or {}


def d(value) -> Decimal:
    """Helper to convert numeric values to Decimal safely."""
    if value is None:
        return Decimal(0)
    if isinstance(value, Decimal):
        return value
    try:
        return Decimal(str(value))
    except Exception:
        return Decimal(0)
