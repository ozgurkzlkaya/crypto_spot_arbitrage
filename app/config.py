import os
import yaml


def load_config(path: str) -> dict:
    with open(path, "r", encoding="utf-8") as f:
        cfg = yaml.safe_load(f)

    exch = cfg.get("exchanges", {})
    def _set_if_empty(ex_name: str, key: str, env_name: str) -> None:
        val = os.getenv(env_name)
        if not val:
            return
        ex = exch.get(ex_name, {})
        if not ex.get(key):
            ex[key] = val
        exch[ex_name] = ex

    _set_if_empty("binance", "api_key", "BINANCE_API_KEY")
    _set_if_empty("binance", "api_secret", "BINANCE_API_SECRET")
    _set_if_empty("bybit", "api_key", "BYBIT_API_KEY")
    _set_if_empty("bybit", "api_secret", "BYBIT_API_SECRET")
    _set_if_empty("kucoin", "api_key", "KUCOIN_API_KEY")
    _set_if_empty("kucoin", "api_secret", "KUCOIN_API_SECRET")
    _set_if_empty("kucoin", "api_passphrase", "KUCOIN_API_PASSPHRASE")
    cfg["exchanges"] = exch
    return cfg


def apply_overrides(cfg: dict, args) -> dict:
    presets = cfg.get("presets", {})
    preset_name = getattr(args, "preset", None) or presets.get("active_preset", "MEDIUM")
    if preset_name not in presets:
        raise ValueError(f"Unknown preset: {preset_name}")

    cfg["active_preset"] = preset_name
    cfg["risk"] = dict(presets[preset_name])  # copy

    quote = getattr(args, "quote", None)
    if quote:
        cfg["quotes_allowed"] = [q.strip().upper() for q in quote.split(",") if q.strip()]

    notional = getattr(args, "notional", None)
    if notional is not None:
        cfg["risk"]["target_notional_usdt"] = float(notional)

    top_gross = getattr(args, "top_gross", None)
    if top_gross is not None:
        cfg["scanning"]["top_gross"] = int(top_gross)

    top_net = getattr(args, "top_net", None)
    if top_net is not None:
        cfg["scanning"]["top_net"] = int(top_net)

    discovery_top_k = getattr(args, "discovery_top_k", None)
    if discovery_top_k is not None:
        cfg["scanning"]["discovery_top_k"] = int(discovery_top_k)

    fee_mode = getattr(args, "fee_mode", None)
    if fee_mode:
        cfg["risk"]["fee_mode"] = fee_mode

    return cfg
