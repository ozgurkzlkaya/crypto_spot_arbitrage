def normalize_pair(base: str, quote: str) -> str:
    return f"{base.strip().upper()}/{quote.strip().upper()}"


def exchange_symbol(exchange: str, base: str, quote: str) -> str:
    base = base.strip().upper()
    quote = quote.strip().upper()
    if exchange == "kucoin":
        return f"{base}-{quote}"
    return f"{base}{quote}"
