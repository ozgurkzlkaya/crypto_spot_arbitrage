"""Orderbook parsers converting exchange-specific messages to a common format.

Functions:
 - parse_binance_depth(msg)
 - parse_kucoin_depth(msg)

Both return a dict with keys: exchange, symbol, bids, asks, ts
Bids/asks are lists of tuples (price: float, qty: float).
Invalid or suspicious lines are filtered out (price<=0, qty<=0,
price == 0.1, qty >= 300000).
"""
from typing import Any, Dict, List, Tuple, Optional
import logging

logger = logging.getLogger(__name__)

_kucoin_cache: Dict[str, Dict[str, Dict[float, float]]] = {}


def _safe_pair(pair: List[Any]) -> Optional[Tuple[float, float]]:
    """Convert a [price, qty, ...] entry to (price, qty) or None if invalid."""
    try:
        if len(pair) < 2:
            return None
        p = float(pair[0])
        q = float(pair[1])
    except Exception:
        return None

    # Basic sanity filters
    if p <= 0 or q <= 0:
        return None
    # Filter known-bad patterns: price == 0.1 (dummy) or extremely large volume
    if abs(p - 0.1) < 1e-12:
        return None
    if q >= 300000:
        return None
    return (p, q)


def parse_binance_depth(msg: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Parse a Binance depth/orderbook message into common format.

    Expected fields (typical):
      - 's' : symbol
      - 'b' : bids list of [price, qty]
      - 'a' : asks list of [price, qty]
      - 'E' : event timestamp

    Returns None if msg doesn't contain expected structure.
    """
    try:
        symbol = msg.get("s")
        bids_raw = msg.get("b", [])
        asks_raw = msg.get("a", [])
        ts = msg.get("E")

        if not symbol or not isinstance(bids_raw, list) or not isinstance(asks_raw, list):
            logger.debug("parse_binance_depth: missing fields or wrong types")
            return None

        bids: List[Tuple[float, float]] = []
        asks: List[Tuple[float, float]] = []

        for entry in bids_raw:
            pair = _safe_pair(entry)
            if pair:
                bids.append(pair)

        for entry in asks_raw:
            pair = _safe_pair(entry)
            if pair:
                asks.append(pair)

        return {
            "exchange": "binance",
            "symbol": symbol,
            "bids": bids,
            "asks": asks,
            "ts": ts,
        }

    except Exception as e:
        logger.exception("parse_binance_depth failed: %s", e)
        return None


def parse_kucoin_depth(msg: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Parse a KuCoin depth message into common format.

    KuCoin depth messages often have a wrapper with 'data' and inside 'changes':
      data = msg['data']
      data['changes'] -> {'bids': [[price, size, ...], ...], 'asks': [...]}

    We filter out suspicious lines: price == 0.1 or qty >= 300000 or non-positive values.
    """
    try:
        data = msg.get("data") if isinstance(msg, dict) else None
        if not data or not isinstance(data, dict):
            logger.debug("parse_kucoin_depth: missing data field")
            return None

        symbol = data.get("symbol")
        ts = data.get("time")
        changes = data.get("changes", {})

        bids_raw = changes.get("bids", [])
        asks_raw = changes.get("asks", [])

        book = _kucoin_cache.setdefault(symbol, {"bids": {}, "asks": {}})

        for entry in bids_raw:
            try:
                if len(entry) < 2:
                    continue
                p = float(entry[0])
                q = float(entry[1])
            except Exception:
                continue
            if p <= 0:
                continue
            if abs(p - 0.1) < 1e-12:
                continue
            if q <= 0:
                book["bids"].pop(p, None)
                continue
            if q >= 300000:
                continue
            book["bids"][p] = q

        for entry in asks_raw:
            try:
                if len(entry) < 2:
                    continue
                p = float(entry[0])
                q = float(entry[1])
            except Exception:
                continue
            if p <= 0:
                continue
            if abs(p - 0.1) < 1e-12:
                continue
            if q <= 0:
                book["asks"].pop(p, None)
                continue
            if q >= 300000:
                continue
            book["asks"][p] = q

        if not book["bids"] and not book["asks"]:
            return None

        bids = sorted(book["bids"].items(), key=lambda x: x[0], reverse=True)[:20]
        asks = sorted(book["asks"].items(), key=lambda x: x[0])[:20]

        return {
            "exchange": "kucoin",
            "symbol": symbol,
            "bids": bids,
            "asks": asks,
            "ts": ts,
        }

    except Exception as e:
        logger.exception("parse_kucoin_depth failed: %s", e)
        return None


def parse_bybit_depth(msg: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Parse a Bybit depth message into common format.

    Bybit WebSocket message structure:
      {
        "topic": "orderbook.50.BTCUSDT",
        "type": "snapshot|delta",
        "ts": timestamp,
        "data": {
          "s": "BTCUSDT",
          "b": [[price, size], ...],
          "a": [[price, size], ...]
        }
      }

    We filter out suspicious lines: price <= 0, qty <= 0, price == 0.1, or qty >= 300000.
    """
    try:
        data = msg.get("data") if isinstance(msg, dict) else None
        if data is None and isinstance(msg, dict) and "result" in msg:
            data = msg.get("result")
        if isinstance(data, list) and data:
            for item in data:
                if isinstance(item, dict):
                    data = item
                    break
        if not data or not isinstance(data, dict):
            logger.debug("parse_bybit_depth: missing data field")
            return None

        symbol = data.get("s") or data.get("symbol")
        ts = msg.get("ts")
        bids_raw = data.get("b", [])
        asks_raw = data.get("a", [])

        if not symbol or not isinstance(bids_raw, list) or not isinstance(asks_raw, list):
            logger.debug("parse_bybit_depth: missing fields or wrong types")
            return None

        bids: List[Tuple[float, float]] = []
        asks: List[Tuple[float, float]] = []

        for entry in bids_raw:
            pair = _safe_pair(entry)
            if pair:
                bids.append(pair)

        for entry in asks_raw:
            pair = _safe_pair(entry)
            if pair:
                asks.append(pair)

        return {
            "exchange": "bybit",
            "symbol": symbol,
            "bids": bids,
            "asks": asks,
            "ts": ts,
        }

    except Exception as e:
        logger.exception("parse_bybit_depth failed: %s", e)
        return None
        return None
