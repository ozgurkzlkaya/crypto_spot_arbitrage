"""Async WebSocket arbitrage scanner between Binance, Bybit, and KuCoin.

This module provides `WSArbitrageScanner` which consumes parsed orderbook
updates (common format) from three exchanges and reports top arbitrage
opportunities with 6-directional spread calculation.

Common orderbook format expected:
{
  'exchange': 'binance'|'kucoin'|'bybit',
  'symbol': 'BTCUSDT' or 'BTC-USDT',
  'bids': [(price, qty), ...],
  'asks': [(price, qty), ...],
  'ts': timestamp
}

6-directional spreads (sell_bid - buy_ask):
  B->K = kucoin_bid - binance_ask
  K->B = binance_bid - kucoin_ask
  B->Y = bybit_bid - binance_ask
  Y->B = binance_bid - bybit_ask
  K->Y = bybit_bid - kucoin_ask
  Y->K = kucoin_bid - bybit_ask

Net profit calculation:
  best_spread = max(all 6 spreads)
  fee = best_spread_price * 0.001 * 2 (0.1% for each exchange)
  slippage = 0.5$
  net_profit = best_spread - fees - slippage

Usage:
  scanner = WSArbitrageScanner()
  await scanner.run(binance_feed, kucoin_feed, bybit_feed)

The module is defensive and production-oriented: handles invalid inputs,
logs errors, and returns graceful results.
"""
from __future__ import annotations

import asyncio
import logging
import time
from typing import Any, AsyncIterable, Dict, List, Optional, Tuple

from src.utils.symbols import normalize_symbol, base_from_symbol

logger = logging.getLogger("src.scanner.ws_arbitrage_scanner")


def best_bid_ask(book: Dict[str, Any]) -> Optional[Tuple[float, float]]:
    """Return (best_bid, best_ask) from parsed orderbook or None if invalid."""
    try:
        bids = book.get('bids') or []
        asks = book.get('asks') or []
        if not bids or not asks:
            return None
        best_bid = max((p for p, q in bids), default=None)
        best_ask = min((p for p, q in asks), default=None)
        if best_bid is None or best_ask is None:
            return None
        return float(best_bid), float(best_ask)
    except Exception:
        return None


class WSArbitrageScanner:
    def __init__(self, 
                 common_assets: Optional[List[str]] = None,
                 fee_pct: float = 0.001,      # 0.1% per exchange
                 slippage_usd: float = 0.5,    # $0.5 slippage
                 slippage_rate: float = 0.0,   # percent-of-notional slippage
                 threshold_bps_major: float = 0.00015,
                 threshold_bps_other: float = 0.00030,
                 allow_partial: bool = True,
                 debug_opps: bool = False,
                 assume_notional_usd: float = 100.0):
        """Create scanner.
        
        Args:
            common_assets: List of base assets to track (from REST API intersection)
            fee_pct: Commission as decimal (0.001 = 0.1%)
            slippage_usd: Slippage in USD
        """
        if not common_assets:
            raise ValueError("common_assets required")

        self.fee_pct = self._normalize_rate(fee_pct)
        self.slippage_usd = slippage_usd
        self.slippage_rate = self._normalize_rate(slippage_rate)
        self.threshold_bps_major = threshold_bps_major
        self.threshold_bps_other = threshold_bps_other
        self.allow_partial = allow_partial
        self.debug_opps = debug_opps
        self.assume_notional_usd = assume_notional_usd
        
        # List of common assets from REST API (normalized: ETH, BTC, XRP, etc.)
        # Normalize to uppercase base symbols for consistent mapping
        self.common_assets = set(s.upper() for s in common_assets) if common_assets else set()
        # Map base -> set of exchanges from which we've received live data
        self._live_map: Dict[str, set] = {base: set() for base in self.common_assets}
        
        # Track latest orderbook for each exchange (keyed by normalized base)
        self._latest: Dict[str, Dict[str, Dict[str, Any]]] = {
            'binance': {},
            'kucoin': {},
            'bybit': {}
        }
        self._opportunities: Dict[str, Dict[str, Any]] = {}
        self._last_anomaly_log_ts: Dict[str, float] = {}
        self._last_common_log_ts: float = 0.0
        self._last_seen_ts: Dict[str, Dict[str, float]] = {
            "binance": {},
            "kucoin": {},
            "bybit": {},
        }
        self._last_ingest_log_ts: Dict[str, float] = {}
        self._last_opp_debug_ts: Dict[str, float] = {}
        
        # Thread-safe lock for updates
        self._lock = asyncio.Lock()
        
        logger.info('WSArbitrageScanner initialized with %d common assets', 
                   len(self.common_assets))

    def _calc_spreads(self,
                      binance_bid: float, binance_ask: float,
                      kucoin_bid: float, kucoin_ask: float,
                      bybit_bid: float, bybit_ask: float) -> Dict[str, float]:
        """Calculate 6 directional spreads and return dict with all."""
        spreads = {
            'B->K': kucoin_bid - binance_ask,  # Buy Binance, sell KuCoin
            'K->B': binance_bid - kucoin_ask,  # Buy KuCoin, sell Binance
            'B->Y': bybit_bid - binance_ask,   # Buy Binance, sell Bybit
            'Y->B': binance_bid - bybit_ask,   # Buy Bybit, sell Binance
            'K->Y': bybit_bid - kucoin_ask,    # Buy KuCoin, sell Bybit
            'Y->K': kucoin_bid - bybit_ask,    # Buy Bybit, sell KuCoin
        }
        return spreads

    @staticmethod
    def _normalize_rate(rate: float) -> float:
        try:
            r = float(rate)
        except Exception:
            return 0.0
        if r > 0.01:
            return r / 100.0
        return r

    def _estimate_net_quote(self, buy_ask: float, sell_bid: float) -> Dict[str, float]:
        notional = max(0.0, float(self.assume_notional_usd))
        if buy_ask <= 0 or sell_bid <= 0 or notional <= 0:
            return {
                "qty": 0.0,
                "buy_notional": 0.0,
                "sell_notional": 0.0,
                "gross_quote": 0.0,
                "fee_quote": 0.0,
                "slippage_quote": 0.0,
                "net_quote": 0.0,
            }
        qty = notional / buy_ask
        buy_notional = buy_ask * qty
        sell_notional = sell_bid * qty
        gross_quote = (sell_bid - buy_ask) * qty
        fee_quote = (buy_notional * self.fee_pct) + (sell_notional * self.fee_pct)
        slippage_quote = (buy_notional + sell_notional) * self.slippage_rate
        net_quote = gross_quote - fee_quote - slippage_quote - self.slippage_usd
        return {
            "qty": qty,
            "buy_notional": buy_notional,
            "sell_notional": sell_notional,
            "gross_quote": gross_quote,
            "fee_quote": fee_quote,
            "slippage_quote": slippage_quote,
            "net_quote": net_quote,
        }

    async def _record_book(self, book: Dict[str, Any]) -> None:
        """Record orderbook update and evaluate if all 3 exchanges have data.
        
        Only records orderbooks for assets in common_assets list (from REST API).
        """
        exchange = book.get('exchange')
        symbol = book.get('symbol')
        if not exchange or not symbol:
            return

        symbol = normalize_symbol(symbol)
        base = book.get("base") or base_from_symbol(symbol)
        book["symbol"] = symbol
        book["base"] = base

        def _maybe_log_ingest(updated: bool) -> None:
            if not logger.isEnabledFor(logging.DEBUG):
                return
            now = time.time()
            last = self._last_ingest_log_ts.get(exchange, 0.0)
            if now - last >= 2.0:
                logger.debug(
                    "INGEST %s symbol=%s base=%s updated=%s",
                    exchange,
                    symbol,
                    base,
                    updated,
                )
                self._last_ingest_log_ts[exchange] = now
        
        # DEBUG: Check if common_assets is populated
        if not self.common_assets:
            logger.warning('common_assets is EMPTY! Exchange: %s, Symbol: %s, Normalized: %s',
                          exchange, symbol, base)
            _maybe_log_ingest(False)
            return
        
        # Only track if in common assets list from REST API
        if base not in self.common_assets:
            if logger.isEnabledFor(logging.DEBUG):
                now = time.time()
                last = self._last_ingest_log_ts.get(f"{exchange}_not_common", 0.0)
                if now - last >= 5.0:
                    logger.debug("DROP(not_common) %s symbol=%s base=%s", exchange, symbol, base)
                    self._last_ingest_log_ts[f"{exchange}_not_common"] = now
            _maybe_log_ingest(False)
            return
        if not base.isalnum() or not (2 <= len(base) <= 10):
            _maybe_log_ingest(False)
            return

        # Use lock to make updates thread-safe
        async with self._lock:
            existing = self._latest.get(exchange, {}).get(base)
            if existing:
                bids = book.get('bids') or []
                asks = book.get('asks') or []
                if not bids:
                    book['bids'] = existing.get('bids') or []
                if not asks:
                    book['asks'] = existing.get('asks') or []
            if not book.get('bids') or not book.get('asks'):
                _maybe_log_ingest(False)
                return
            self._latest.setdefault(exchange, {})[base] = book
            # Update live map
            self._live_map.setdefault(base, set()).add(exchange)
            self._last_seen_ts.setdefault(exchange, {})[base] = time.time()
            _maybe_log_ingest(True)

            ex_count = sum(
                1 for ex in ("binance", "kucoin", "bybit")
                if base in self._latest.get(ex, {})
            )
            if (self.allow_partial and ex_count >= 2) or (not self.allow_partial and ex_count == 3):
                try:
                    self._evaluate(base)
                except Exception:
                    logger.exception('Evaluation failed for %s', base)

    def _maybe_log_opportunity_debug(self, base: str, info: str) -> None:
        if not self.debug_opps or not logger.isEnabledFor(logging.DEBUG):
            return
        now = time.time()
        last = self._last_opp_debug_ts.get(base, 0.0)
        if now - last >= 1.0:
            logger.debug("[OPP_DEBUG] %s %s", base, info)
            self._last_opp_debug_ts[base] = now

    def _evaluate(self, base: str) -> None:
        """Evaluate arbitrage opportunity for a base asset."""
        try:
            if base not in self.common_assets:
                self._maybe_log_opportunity_debug(base, "reject=not_common")
                return
            bbook = self._latest.get('binance', {}).get(base)
            kbook = self._latest.get('kucoin', {}).get(base)
            bybook = self._latest.get('bybit', {}).get(base)

            bb = best_bid_ask(bbook) if bbook else None
            kb = best_bid_ask(kbook) if kbook else None
            byb = best_bid_ask(bybook) if bybook else None
            
            available = []
            if bb:
                available.append(("binance", bb))
            if kb:
                available.append(("kucoin", kb))
            if byb:
                available.append(("bybit", byb))
            if len(available) < 2:
                self._maybe_log_opportunity_debug(base, "reject=missing_book")
                return
            
            binance_bid, binance_ask = bb if bb else (0.0, 0.0)
            kucoin_bid, kucoin_ask = kb if kb else (0.0, 0.0)
            bybit_bid, bybit_ask = byb if byb else (0.0, 0.0)

            majors = {"BTC", "ETH", "SOL", "XRP"}
            anomaly_reasons: List[str] = []

            def _check_spread(ex_name: str, bid: float, ask: float) -> None:
                if bid <= 0 or ask <= 0:
                    anomaly_reasons.append(f"{ex_name} invalid bid/ask")
                    return
                mid = (bid + ask) / 2.0
                spread = ask - bid
                if mid <= 0 or spread <= 0:
                    anomaly_reasons.append(f"{ex_name} invalid mid/spread")
                    return
                spread_pct = spread / mid
                if spread_pct > 0.02:
                    anomaly_reasons.append(
                        f"{ex_name} bid={bid:.6f} ask={ask:.6f} mid={mid:.6f} spread={spread:.6f} pct={spread_pct:.6f}"
                    )
                    return
                if base in majors and spread_pct > 0.008:
                    anomaly_reasons.append(
                        f"{ex_name} bid={bid:.6f} ask={ask:.6f} mid={mid:.6f} spread={spread:.6f} pct={spread_pct:.6f}"
                    )
                    return
                if mid > 1000 and spread > 50:
                    anomaly_reasons.append(
                        f"{ex_name} bid={bid:.6f} ask={ask:.6f} mid={mid:.6f} spread={spread:.6f} pct={spread_pct:.6f}"
                    )

            if bb:
                _check_spread("binance", binance_bid, binance_ask)
            if kb:
                _check_spread("kucoin", kucoin_bid, kucoin_ask)
            if byb:
                _check_spread("bybit", bybit_bid, bybit_ask)

            if not anomaly_reasons:
                mids = []
                if bb:
                    mids.append((binance_bid + binance_ask) / 2.0)
                if kb:
                    mids.append((kucoin_bid + kucoin_ask) / 2.0)
                if byb:
                    mids.append((bybit_bid + bybit_ask) / 2.0)
                if len(mids) >= 2:
                    mids_sorted = sorted(mids)
                    mid_ref = mids_sorted[len(mids_sorted) // 2]
                    if mid_ref > 0:
                        devs = [abs(m - mid_ref) / mid_ref for m in mids]
                        worst = max(devs)
                        dev_limit = 0.005 if base in majors else 0.015
                        if worst > dev_limit:
                            anomaly_reasons.append(
                                f"mid_dev worst={worst:.6f} limit={dev_limit:.6f}"
                            )

            if anomaly_reasons:
                now = time.time()
                last = self._last_anomaly_log_ts.get(base, 0.0)
                if now - last >= 10.0:
                    for reason in anomaly_reasons:
                        logger.warning("[ANOMALY] %s %s", base, reason)
                    logger.warning(
                        "[BBO] %s binance(%0.6f/%0.6f) bybit(%0.6f/%0.6f) kucoin(%0.6f/%0.6f)",
                        base, binance_bid, binance_ask, bybit_bid, bybit_ask, kucoin_bid, kucoin_ask
                    )
                    self._last_anomaly_log_ts[base] = now
                self._maybe_log_opportunity_debug(base, f"reject=anomaly reasons={anomaly_reasons}")
                return

            if bb and kb and byb:
                spreads = self._calc_spreads(
                    binance_bid, binance_ask,
                    kucoin_bid, kucoin_ask,
                    bybit_bid, bybit_ask
                )
                best_dir, best_spread = max(spreads.items(), key=lambda kv: kv[1])
            else:
                spreads = {}
                buy_ex, buy_vals = min(available, key=lambda x: x[1][1])
                sell_ex, sell_vals = max(available, key=lambda x: x[1][0])
                if buy_ex == sell_ex:
                    self._maybe_log_opportunity_debug(base, "reject=buy_sell_same")
                    return
                buy_ask = buy_vals[1]
                sell_bid = sell_vals[0]
                best_spread = sell_bid - buy_ask
                best_dir = f"{buy_ex}->{sell_ex}"
            if best_spread <= 0:
                self._maybe_log_opportunity_debug(base, "reject=negative_spread")
                return

            # ---- define execution legs BEFORE net calc (fix UnboundLocalError) ----
            if bb and kb and byb:
                direction_map = {
                    "B->K": ("binance", "kucoin", binance_ask, kucoin_bid),
                    "K->B": ("kucoin", "binance", kucoin_ask, binance_bid),
                    "B->Y": ("binance", "bybit", binance_ask, bybit_bid),
                    "Y->B": ("bybit", "binance", bybit_ask, binance_bid),
                    "K->Y": ("kucoin", "bybit", kucoin_ask, bybit_bid),
                    "Y->K": ("bybit", "kucoin", bybit_ask, kucoin_bid),
                }
                direction = best_dir
                buy_ex, sell_ex, buy_ask, sell_bid = direction_map[best_dir]
                coverage = "FULL"
            else:
                direction = best_dir
                buy_ex, buy_vals = min(available, key=lambda x: x[1][1])
                sell_ex, sell_vals = max(available, key=lambda x: x[1][0])
                buy_ask = buy_vals[1]
                sell_bid = sell_vals[0]
                coverage = "PARTIAL"

            if bb and kb and byb:
                reference_price = (binance_bid + binance_ask + 
                                 kucoin_bid + kucoin_ask + 
                                 bybit_bid + bybit_ask) / 6
            else:
                reference_price = (buy_ask + sell_bid) / 2

            threshold_bps = self.threshold_bps_major if base in majors else self.threshold_bps_other
            if reference_price > 0 and (best_spread / reference_price) < threshold_bps:
                self._maybe_log_opportunity_debug(
                    base,
                    f"reject=threshold spread={best_spread:.6f} ref={reference_price:.6f} "
                    f"bps={(best_spread / reference_price):.6f} threshold={threshold_bps:.6f}",
                )
                return
            
            net_detail = self._estimate_net_quote(buy_ask, sell_bid)
            net_profit = net_detail["net_quote"]
            if net_profit <= 0:
                self._maybe_log_opportunity_debug(
                    base,
                    "reject=net_profit<=0 "
                    f"gross_quote={net_detail['gross_quote']:.10f} ({net_detail['gross_quote']:.4e}) "
                    f"fee_quote={net_detail['fee_quote']:.10f} ({net_detail['fee_quote']:.4e}) "
                    f"slip_quote={net_detail['slippage_quote']:.10f} ({net_detail['slippage_quote']:.4e}) "
                    f"net_quote={net_detail['net_quote']:.10f} ({net_detail['net_quote']:.4e}) "
                    f"fee_rate={self.fee_pct:.10f} slip_rate={self.slippage_rate:.10f} "
                    f"notional={self.assume_notional_usd:.2f}",
                )
                return

            # (direction/coverage/buy_ask/sell_bid already set above)

            if bb and kb and byb:
                now = time.time()
                b_age = now - self._last_seen_ts.get("binance", {}).get(base, now)
                k_age = now - self._last_seen_ts.get("kucoin", {}).get(base, now)
                y_age = now - self._last_seen_ts.get("bybit", {}).get(base, now)
                gross_pct = (best_spread / reference_price) if reference_price > 0 else 0.0
                self._maybe_log_opportunity_debug(
                    base,
                    "ok "
                    f"buy={buy_ex} sell={sell_ex} buy_ask={buy_ask:.10f} sell_bid={sell_bid:.10f} "
                    f"gross_pct={gross_pct:.10f} "
                    f"fee_rate={self.fee_pct:.10f} slip_rate={self.slippage_rate:.10f} "
                    f"gross_quote={net_detail['gross_quote']:.10f} ({net_detail['gross_quote']:.4e}) "
                    f"fee_quote={net_detail['fee_quote']:.10f} ({net_detail['fee_quote']:.4e}) "
                    f"slip_quote={net_detail['slippage_quote']:.10f} ({net_detail['slippage_quote']:.4e}) "
                    f"net_quote={net_detail['net_quote']:.10f} ({net_detail['net_quote']:.4e}) "
                    f"notional={self.assume_notional_usd:.2f} ages={b_age:.2f}/{k_age:.2f}/{y_age:.2f}",
                )

            self._opportunities[base] = {
                'base': base,
                'binance_bid': binance_bid,
                'binance_ask': binance_ask,
                'kucoin_bid': kucoin_bid,
                'kucoin_ask': kucoin_ask,
                'bybit_bid': bybit_bid,
                'bybit_ask': bybit_ask,
                'spreads': spreads,
                'best_spread': best_spread,
                'net_profit': net_profit,
                'net_profit_est': net_profit,
                'reference_price': reference_price,
                'direction': direction,
                'buy_exchange': buy_ex,
                'sell_exchange': sell_ex,
                'buy_ask': buy_ask,
                'sell_bid': sell_bid,
                'coverage': coverage,
                'ts': time.time(),
            }
        except Exception as e:
            logger.exception('Error evaluating %s: %s', base, e)

    async def run(self,
                  binance_feed: Optional[AsyncIterable[Dict[str, Any]]] = None,
                  kucoin_feed: Optional[AsyncIterable[Dict[str, Any]]] = None,
                  bybit_feed: Optional[AsyncIterable[Dict[str, Any]]] = None,
                  timeout: float = 2.0) -> None:
        """Run the scanner with continuous opportunity reporting.

        Args:
            binance_feed: Async iterable yielding Binance orderbook updates
            kucoin_feed: Async iterable yielding KuCoin orderbook updates
            bybit_feed: Async iterable yielding Bybit orderbook updates
            timeout: Time between reports (seconds)
        """
        if not binance_feed or not kucoin_feed or not bybit_feed:
            raise ValueError('All three feeds (Binance, KuCoin, Bybit) are required')

        async def consume(feed: AsyncIterable[Dict[str, Any]], exchange: str):
            """Consume from a feed and record orderbooks."""
            try:
                async for msg in feed:
                    try:
                        if not isinstance(msg, dict):
                            continue
                        await self._record_book(msg)
                    except Exception:
                        logger.exception('Error processing message from %s', exchange)
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception('Feed consumer for %s failed', exchange)

        # Start consumers for all three exchanges
        task_b = asyncio.create_task(consume(binance_feed, 'binance'))
        task_k = asyncio.create_task(consume(kucoin_feed, 'kucoin'))
        task_by = asyncio.create_task(consume(bybit_feed, 'bybit'))

        # Start reporter task
        async def reporter():
            """Report opportunities every timeout seconds."""
            while True:
                try:
                    await asyncio.sleep(timeout)
                    self._report()
                except asyncio.CancelledError:
                    raise
                except Exception:
                    logger.exception('Reporter failed')

        task_reporter = asyncio.create_task(reporter())

        async def debug_state():
            """Periodic debug snapshot of feed coverage."""
            while True:
                try:
                    interval = 2.0 if logger.isEnabledFor(logging.DEBUG) else 5.0
                    await asyncio.sleep(interval)
                    async with self._lock:
                        b_count = len(self._latest.get('binance', {}))
                        k_count = len(self._latest.get('kucoin', {}))
                        by_count = len(self._latest.get('bybit', {}))
                        full_count = sum(
                            1 for base in self.common_assets
                            if base in self._latest.get('binance', {})
                            and base in self._latest.get('kucoin', {})
                            and base in self._latest.get('bybit', {})
                        )
                        eth_sources = {
                            ex: ('ETH' in self._latest.get(ex, {}))
                            for ex in ('binance', 'kucoin', 'bybit')
                        }
                        if logger.isEnabledFor(logging.DEBUG):
                            for base in sorted(self.common_assets):
                                b_book = self._latest.get('binance', {}).get(base)
                                k_book = self._latest.get('kucoin', {}).get(base)
                                y_book = self._latest.get('bybit', {}).get(base)

                                b_vals = best_bid_ask(b_book) if b_book else None
                                k_vals = best_bid_ask(k_book) if k_book else None
                                y_vals = best_bid_ask(y_book) if y_book else None

                                b_seen = self._last_seen_ts.get("binance", {}).get(base)
                                k_seen = self._last_seen_ts.get("kucoin", {}).get(base)
                                y_seen = self._last_seen_ts.get("bybit", {}).get(base)

                                def _fmt(vals, seen):
                                    if not vals:
                                        return "MISSING"
                                    age = (time.time() - seen) if seen else None
                                    age_str = f" age={age:.2f}s" if age is not None else ""
                                    return f"{vals[0]:.6f}/{vals[1]:.6f}{age_str}"

                                b_str = _fmt(b_vals, b_seen)
                                k_str = _fmt(k_vals, k_seen)
                                y_str = _fmt(y_vals, y_seen)

                                logger.debug(
                                    "[SNAPSHOT][%s] binance=%s bybit=%s kucoin=%s",
                                    base,
                                    b_str,
                                    y_str,
                                    k_str,
                                )
                    logger.info(
                        'Coverage snapshot: binance=%d kucoin=%d bybit=%d full=%d eth=%s',
                        b_count, k_count, by_count, full_count, eth_sources
                    )
                except asyncio.CancelledError:
                    raise
                except Exception:
                    logger.exception('Debug state snapshot failed')

        task_debug = asyncio.create_task(debug_state())

        # One-time startup summary after 15 seconds to show live data progress
        async def startup_summary(delay: float = 15.0):
            try:
                await asyncio.sleep(delay)
                total = len(self.common_assets)
                full = sum(
                    1 for base in self.common_assets
                    if base in self._latest.get('binance', {})
                    and base in self._latest.get('kucoin', {})
                    and base in self._latest.get('bybit', {})
                )
                seen_any = sum(1 for base in self.common_assets if len(self._live_map.get(base, set())) >= 1)
                partial = max(0, seen_any - full)
                logger.info('Startup summary (after %ss): %s total, %s full, %s partial', delay, total, full, partial)
            except asyncio.CancelledError:
                return

        task_startup = asyncio.create_task(startup_summary())

        # Wait for feed tasks to complete or be cancelled
        try:
            await asyncio.gather(task_b, task_k, task_by)
        except asyncio.CancelledError:
            logger.info('Scanner cancelled')
        finally:
            task_b.cancel()
            task_k.cancel()
            task_by.cancel()
            task_reporter.cancel()
            task_debug.cancel()
            task_startup.cancel()
            await asyncio.gather(task_b, task_k, task_by, task_reporter, task_debug, return_exceptions=True)

    def _report(self) -> None:
        """Print current top opportunities."""
        # Sort by net profit descending
        opps = list(self._opportunities.values())
        opps.sort(key=lambda x: x.get('net_profit', 0.0), reverse=True)

        # Total common assets passed from REST API
        common_count = len(self.common_assets)

        full_ready = 0
        seen_any = 0
        for base in self.common_assets:
            exchs = self._live_map.get(base, set())
            if len(exchs) >= 1:
                seen_any += 1
            if (base in self._latest.get('binance', {}) and 
                base in self._latest.get('kucoin', {}) and 
                base in self._latest.get('bybit', {})):
                full_ready += 1
        partial_ready = max(0, seen_any - full_ready)

        now = time.time()
        if now - self._last_common_log_ts >= 30.0:
            logger.info(
                "[COMMON] total=%d tracked_binance=%d tracked_bybit=%d tracked_kucoin=%d full_ready=%d",
                common_count,
                len(self._latest.get('binance', {})),
                len(self._latest.get('bybit', {})),
                len(self._latest.get('kucoin', {})),
                full_ready
            )
            self._last_common_log_ts = now

        print(f"\nFound {common_count} common assets ({full_ready} full, {partial_ready} partial)")
        print('=' * 70)
        print('Top 10 Opportunities:')
        print('-' * 70)
        if not opps:
            print("No opportunities yet (opps=0).")
        else:
            for i, o in enumerate(opps[:10], start=1):
                base = o['base']
                spread = o['best_spread']
                net = o['net_profit']
                coverage = o.get('coverage', 'FULL')
                print(f"{i:2d}. {base:8s} | Spread: ${spread:7.4f} | Net Profit: ${net:7.4f} | {coverage}")

        print('=' * 70)
        print('Top 3 Best Opportunities:')
        medals = ['#1', '#2', '#3']
        for i, o in enumerate(opps[:3]):
            coverage = o.get('coverage', 'FULL')
            print(f"{medals[i]} {o['base']:8s} - ${o['net_profit']:.4f} net profit ({coverage})")
        print('=' * 70)


async def async_generator_from_list(items: List[Dict[str, Any]], delay: float = 0.05):
    """Utility: turn a list into an async iterable (simulated feed)."""
    for it in items:
        await asyncio.sleep(delay)
        yield it


if __name__ == '__main__':
    # Quick demo using the parsers
    from src.utils.orderbook_parsers import parse_binance_depth, parse_kucoin_depth, parse_bybit_depth

    binance_msg = {
        "s": "BTCUSDT",
        "b": [["30000.5", "0.5"], ["29999", "1"]],
        "a": [["30001.0", "0.4"]],
        "E": 1670000000000
    }
    kucoin_msg = {
        "data": {
            "symbol": "BTC-USDT",
            "time": 1670000001000,
            "changes": {
                "bids": [["29999", "1"], ["30000", "0.2"]],
                "asks": [["30001", "0.3"]]
            }
        }
    }
    bybit_msg = {
        "topic": "orderbook.50.BTCUSDT",
        "ts": 1670000002000,
        "data": {
            "s": "BTCUSDT",
            "b": [["30000", "0.6"]],
            "a": [["30001.5", "0.4"]]
        }
    }

    async def demo():
        b_parsed = parse_binance_depth(binance_msg)
        k_parsed = parse_kucoin_depth(kucoin_msg)
        by_parsed = parse_bybit_depth(bybit_msg)

        if not b_parsed or not k_parsed or not by_parsed:
            print("Demo parse failed")
            return

        print("SCANNER DEMO START")
        scanner = WSArbitrageScanner(common_assets=["BTC"])

        # Run scanner in background so reporter has time to print.
        task = asyncio.create_task(
            scanner.run(
                binance_feed=async_generator_from_list([b_parsed] * 200, delay=0.02),
                kucoin_feed=async_generator_from_list([k_parsed] * 200, delay=0.02),
                bybit_feed=async_generator_from_list([by_parsed] * 200, delay=0.02),
                timeout=0.5,
            )
        )

        # Keep the process alive long enough for multiple reporter ticks
        await asyncio.sleep(2.0)

        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass

    asyncio.run(demo())
