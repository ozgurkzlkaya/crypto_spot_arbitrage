def apply_filters(op, cfg: dict) -> bool:
    risk = cfg["risk"]
    enforce_net = bool(risk.get("enforce_net_positive", True))
    stale_ms = int(cfg["scanning"].get("stale_price_max_ms", 1500))
    active_preset = cfg.get("active_preset", "")
    def _add_flag(flag: str) -> None:
        if flag not in op.flags:
            op.flags.append(flag)
    if op.gross_spread_pct < risk["min_gross_spread_pct"]:
        op.decision_reason = "GROSS_TOO_LOW"
        return False
    if op.fee_source != "inventory" and op.headroom_pct <= 0:
        op.decision_reason = "GROSS_BELOW_FIXED_COSTS"
        return False
    if op.net_before_withdraw_usdt <= 0:
        op.decision_reason = "NET_BEFORE_WITHDRAW_NEG"
        return False
    min_headroom = float(risk.get("min_headroom_pct", 0.0))
    if op.headroom_pct < min_headroom:
        op.decision_reason = "HEADROOM_TOO_LOW"
        return False
    if op.net_profit_pct < risk["min_net_profit_pct"]:
        if op.net_profit_usdt <= 0 or active_preset != "MEDIUM_INV":
            _add_flag("LOW_NET_WARN")
        if enforce_net:
            op.decision_reason = "NET_PCT_TOO_LOW"
            return False
    if op.net_profit_usdt < risk["min_net_profit_usdt"]:
        if op.net_profit_usdt <= 0 or active_preset != "MEDIUM_INV":
            _add_flag("LOW_NET_WARN")
        if enforce_net:
            op.decision_reason = "NET_USDT_TOO_LOW"
            return False
    if op.total_slippage_pct > risk["max_total_slippage_pct"]:
        op.decision_reason = "MAX_SLIP_EXCEEDED"
        return False
    if op.buy_age_ms > stale_ms:
        _add_flag("STALE_WARN")
        op.decision_reason = "STALE_PRICE"
        return False
    if op.sell_age_ms > stale_ms:
        _add_flag("STALE_WARN")
        op.decision_reason = "STALE_PRICE"
        return False
    if "INSUFFICIENT_DEPTH" in op.flags:
        _add_flag("DEPTH_REJECT")
        op.decision_reason = "INSUFFICIENT_DEPTH"
        return False
    if op.buy_inside_spread_pct > risk["max_inside_spread_pct"]:
        _add_flag("WIDE_INSIDE_WARN")
    if op.sell_inside_spread_pct > risk["max_inside_spread_pct"]:
        _add_flag("WIDE_INSIDE_WARN")
    if op.buy_depth_usdt < risk["min_orderbook_depth_usdt"]:
        _add_flag("LOW_DEPTH_WARN")
    if op.sell_depth_usdt < risk["min_orderbook_depth_usdt"]:
        _add_flag("LOW_DEPTH_WARN")
    if op.fee_source != "inventory":
        max_ratio = risk.get("max_withdraw_ratio_pct")
        if max_ratio is not None and op.notional_usdt > 0:
            ratio_pct = (op.withdraw_fee_usdt / op.notional_usdt) * 100.0
            if ratio_pct > float(max_ratio):
                _add_flag("WITHDRAW_RATIO_REJECT")
                op.decision_reason = "WITHDRAW_RATIO_EXCEEDED"
                return False
    if op.net_profit_usdt < (risk["min_net_profit_usdt"] * 2) and op.fee_source == "unknown_penalty":
        _add_flag("UNKNOWN_FEE_EDGE")
    if op.buy_volume_usdt <= 0 or op.sell_volume_usdt <= 0:
        _add_flag("VOL_MISSING_WARN")
        if not risk.get("allow_volume_missing", True):
            op.decision_reason = "FILTER_VOL_MISSING"
            return False
    if op.buy_volume_usdt < risk["min_24h_quote_volume_usdt"]:
        _add_flag("LOW_VOL_WARN")
        if not risk.get("allow_volume_missing", True):
            op.decision_reason = "FILTER_LOW_VOL"
            return False
    if op.sell_volume_usdt < risk["min_24h_quote_volume_usdt"]:
        _add_flag("LOW_VOL_WARN")
        if not risk.get("allow_volume_missing", True):
            op.decision_reason = "FILTER_LOW_VOL"
            return False
    return True
