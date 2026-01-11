from typing import Dict, List


def compute_common_coins(exchange_pairs: Dict[str, List[str]]) -> List[str]:
    """Compute base assets that are listed on ALL provided exchanges.

    Args:
        exchange_pairs: mapping of exchange_name -> list of pair strings (eg 'BTCUSDT' or 'BTC/USDT')

    Returns:
        Sorted list of base symbols (eg ['BTC', 'ETH']). Only USDT pairs considered.
    """
    sets = []
    for pairs in exchange_pairs.values():
        bases = {p.split("/")[0].upper().replace('-', '').replace('_', '').replace('USDT','')
                 if ('/' in p and 'USDT' in p.upper()) or p.upper().endswith('USDT')
                 else p.split("/")[0].upper()
                 for p in pairs}
        # normalize to base only where USDT present
        normalized = set()
        for p in pairs:
            up = p.upper()
            pclean = up.replace('-', '').replace('_', '')
            if 'USDT' in pclean:
                base = pclean.replace('USDT', '')
                if base:
                    normalized.add(base)
        if normalized:
            sets.append(normalized)

    return sorted(list(set.intersection(*sets))) if sets else []
