"""Fetch and normalize spot trading symbols from Binance, Bybit, and KuCoin.

Functions:
 - fetch_binance_symbols() -> List[Tuple[str, float]] (symbol, volume)
 - fetch_bybit_symbols() -> List[Tuple[str, float]]
 - fetch_kucoin_symbols() -> List[Tuple[str, float]]
 - find_common_symbols(...) -> List[str]
 - select_top_by_volume(..., top_n=10) -> List[str]
"""
from __future__ import annotations

import asyncio
import logging
from typing import Dict, List, Optional, Tuple

try:
    import aiohttp
except ImportError:
    aiohttp = None

logger = logging.getLogger(__name__)


def normalize_base(symbol: str) -> str:
    """Convert BTCUSDT -> BTC, BTC-USDT -> BTC, etc."""
    s = symbol.replace('-', '')
    for suf in ('USDT', 'USD', 'BUSD', 'USDC'):
        if s.endswith(suf) and len(s) > len(suf):
            return s[:-len(suf)]
    return s


async def fetch_binance_symbols() -> Optional[List[Tuple[str, float]]]:
    """Fetch Binance USDT spot symbols with 24h volume."""
    if not aiohttp:
        logger.warning('aiohttp not available, skipping Binance fetch')
        return None

    try:
        async with aiohttp.ClientSession() as session:
            async with session.get('https://api.binance.com/api/v3/ticker/24hr', timeout=aiohttp.ClientTimeout(total=10)) as resp:
                if resp.status != 200:
                    logger.warning('Binance API returned %s', resp.status)
                    return None
                data = await resp.json()

        result: Dict[str, float] = {}
        for item in data:
            symbol = item.get('symbol', '')
            if symbol.endswith('USDT'):
                try:
                    volume = float(item.get('quoteAssetVolume', 0))
                    result[symbol] = volume
                except Exception:
                    pass
        return list(result.items())
    except Exception as e:
        logger.exception('Error fetching Binance symbols: %s', e)
        return None


async def fetch_bybit_symbols() -> Optional[List[Tuple[str, float]]]:
    """Fetch Bybit spot symbols with 24h volume from tickers endpoint."""
    if not aiohttp:
        logger.warning('aiohttp not available, skipping Bybit fetch')
        return None

    try:
        # Use /v5/market/tickers endpoint instead of /instruments
        async with aiohttp.ClientSession() as session:
            async with session.get(
                'https://api.bybit.com/v5/market/tickers?category=spot',
                timeout=aiohttp.ClientTimeout(total=10)
            ) as resp:
                if resp.status != 200:
                    logger.warning('Bybit API returned %s', resp.status)
                    return None
                data = await resp.json()

        result: Dict[str, float] = {}
        list_data = data.get('result', {}).get('list', [])
        
        for item in list_data:
            symbol = item.get('symbol', '')
            
            # Normalize symbol: convert Bybit format (e.g., BTCUSDT) to BTCUSDT
            # Bybit already returns symbols in BTCUSDT format for spot pairs
            if symbol and 'USDT' in symbol:
                try:
                    # Try turnover24h first, fall back to volume24h
                    volume = float(item.get('turnover24h', 0))
                    if volume == 0:
                        volume = float(item.get('volume24h', 0))
                    
                    if volume > 0:  # Only include symbols with actual volume
                        result[symbol] = volume
                except (ValueError, TypeError):
                    pass
        
        if not result:
            logger.warning('Bybit: No USDT symbols found in response')
            return None
            
        logger.info('Bybit: Fetched %d symbols', len(result))
        return list(result.items())
        
    except Exception as e:
        logger.exception('Error fetching Bybit symbols: %s', e)
        return None


async def fetch_kucoin_symbols() -> Optional[List[Tuple[str, float]]]:
    """Fetch KuCoin spot symbols with 24h volume."""
    if not aiohttp:
        logger.warning('aiohttp not available, skipping KuCoin fetch')
        return None

    try:
        async with aiohttp.ClientSession() as session:
            async with session.get('https://api.kucoin.com/api/v1/market/allTickers', timeout=aiohttp.ClientTimeout(total=10)) as resp:
                if resp.status != 200:
                    logger.warning('KuCoin API returned %s', resp.status)
                    return None
                data = await resp.json()

        result: Dict[str, float] = {}
        tickers = data.get('data', {}).get('ticker', [])
        for item in tickers:
            symbol = item.get('symbol', '')
            if 'USDT' in symbol:
                try:
                    volume = float(item.get('volValue', 0))
                    result[symbol] = volume
                except Exception:
                    pass
        return list(result.items())
    except Exception as e:
        logger.exception('Error fetching KuCoin symbols: %s', e)
        return None


async def fetch_all_symbols() -> Dict[str, List[Tuple[str, float]]]:
    """Fetch symbols from all three exchanges in parallel."""
    results = {}
    tasks = [
        ('binance', fetch_binance_symbols()),
        ('bybit', fetch_bybit_symbols()),
        ('kucoin', fetch_kucoin_symbols()),
    ]
    for name, task in tasks:
        try:
            res = await task
            results[name] = res or []
        except Exception as e:
            logger.exception('Error in %s task: %s', name, e)
            results[name] = []
    return results


def find_common_symbols(binance_list: List[Tuple[str, float]],
                        bybit_list: List[Tuple[str, float]],
                        kucoin_list: List[Tuple[str, float]]) -> List[str]:
    """Find base assets that exist on all three exchanges."""
    b_bases = {normalize_base(s) for s, _ in binance_list}
    bb_bases = {normalize_base(s) for s, _ in bybit_list}
    k_bases = {normalize_base(s) for s, _ in kucoin_list}
    
    common = b_bases & bb_bases & k_bases
    return sorted(list(common))


def select_top_by_volume(binance_list: List[Tuple[str, float]],
                         kucoin_list: List[Tuple[str, float]],
                         common_bases: List[str],
                         top_n: int = 10,
                         limit: bool = True) -> List[str]:
    """Select top N bases by combined volume from Binance + KuCoin.
    
    If limit=False, return ALL common bases sorted by volume (for global mode).
    If limit=True, return top N (default behavior).
    """
    # Build volume map from both exchanges
    volume_map: Dict[str, float] = {}
    
    for symbol, volume in binance_list:
        base = normalize_base(symbol)
        if base in common_bases:
            volume_map[base] = volume_map.get(base, 0) + volume
    
    for symbol, volume in kucoin_list:
        base = normalize_base(symbol)
        if base in common_bases:
            volume_map[base] = volume_map.get(base, 0) + volume
    
    # Sort by volume descending
    sorted_bases = sorted(volume_map.items(), key=lambda x: x[1], reverse=True)
    
    if limit:
        return [base for base, _ in sorted_bases[:top_n]]
    else:
        # Return all common bases sorted by volume (global mode)
        return [base for base, _ in sorted_bases]


if __name__ == '__main__':
    import sys
    sys.path.insert(0, '.')

    async def demo():
        logging.basicConfig(level=logging.INFO)
        print('Fetching symbols from all exchanges...')
        all_syms = await fetch_all_symbols()
        
        for exch, lst in all_syms.items():
            print(f'{exch}: {len(lst or [])} symbols')
        
        binance_list = all_syms.get('binance') or []
        bybit_list = all_syms.get('bybit') or []
        kucoin_list = all_syms.get('kucoin') or []
        
        if binance_list and bybit_list and kucoin_list:
            common = find_common_symbols(binance_list, bybit_list, kucoin_list)
            print(f'Common bases: {len(common)}')
            
            top10 = select_top_by_volume(binance_list, kucoin_list, common, top_n=10)
            print(f'Top 10 by volume: {top10}')

    asyncio.run(demo())
