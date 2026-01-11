import logging

logger = logging.getLogger("src.utils.symbols")


def normalize_symbol(symbol: str) -> str:
    if not isinstance(symbol, str):
        return ""
    return symbol.strip().replace("-", "").upper()


def base_from_symbol(symbol: str) -> str:
    norm = normalize_symbol(symbol)
    if not norm:
        return ""
    for q in ("USDT", "USDC", "USD", "BTC", "ETH", "TRY", "EUR"):
        if norm.endswith(q) and len(norm) > len(q):
            return norm[:-len(q)]
    if "/" in norm:
        return norm.split("/", 1)[0]
    logger.warning("Unrecognized symbol format for base_from_symbol: %s", norm)
    return ""
