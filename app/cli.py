import argparse
import asyncio
import json
import logging
import os
import statistics
import time
from collections import deque
from pathlib import Path
from typing import Deque, Dict, List, Optional, Tuple

import aiohttp

from app.config import load_config, apply_overrides
from app.connectors.binance import BinanceConnector
from app.connectors.bybit import BybitConnector
from app.connectors.kucoin import KucoinConnector
from app.core.cost_model import compute_best_net_opportunity
from app.core.filters import apply_filters
from app.core.ranker import rank_opportunities
from app.core.scanner import compute_gross_opportunities
from app.core.types import GrossOpportunity, NetOpportunity
from app.caching.disk_cache import DiskCache
from app.utils.logger import get_logger
from app.utils.time import now_ts

logger = get_logger("app.cli")

# Optional: load .env if present (for local dev)
try:
    from dotenv import load_dotenv
except Exception:
    load_dotenv = None


def _load_env_file() -> None:
    """
    Loads .env early so load_config() can see env vars (API keys etc.).
    - Prefers CWD/.env (when you run from project root)
    - Falls back to repo root next to this file (app/cli.py -> project root)
    """
    if load_dotenv is None:
        return

    cwd_env = Path(os.getcwd()) / ".env"
    if cwd_env.exists():
        load_dotenv(dotenv_path=str(cwd_env), override=False)
        return

    repo_env = Path(__file__).resolve().parents[1] / ".env"
    if repo_env.exists():
        load_dotenv(dotenv_path=str(repo_env), override=False)


async def _fetch_universe(connectors, quotes_allowed, excluded_bases):
    cache_dir = Path(".cache")
    cache_dir.mkdir(parents=True, exist_ok=True)
    symbols = {}
    for name, conn in connectors.items():
        cache_path = cache_dir / f"symbols_{name}.json"
        try:
            symbols[name] = await conn.fetch_symbols()
            payload = {"ts": now_ts(), "data": symbols[name]}
            cache_path.write_text(json.dumps(payload), encoding="utf-8")
        except Exception as e:
            cached = None
            if cache_path.exists():
                try:
                    payload = json.loads(cache_path.read_text(encoding="utf-8"))
                    ts = float(payload.get("ts", 0))
                    data = payload.get("data")
                    if isinstance(data, dict) and (time.time() - ts) <= 86400:
                        cached = data
                except Exception:
                    cached = None
            if cached is not None:
                logger.warning("Using cached symbols for %s after fetch failure: %s", name, e)
                symbols[name] = cached
            else:
                raise

    filtered = {}
    for name, sym_map in symbols.items():
        keep = {}
        for symbol, info in sym_map.items():
            base = info["base"].strip().upper()
            quote = info["quote"].strip().upper()
            if quote not in quotes_allowed:
                continue
            if base in excluded_bases:
                continue
            key = f"{base}/{quote}"
            keep[key] = {"base": base, "quote": quote, "symbol": symbol}
        filtered[name] = keep

    common = set(filtered["binance"].keys())
    common &= set(filtered["bybit"].keys())
    common &= set(filtered["kucoin"].keys())
    return filtered, sorted(common)


def _top_fee_chains(fee_map: dict, buy_ex: str, base: str, buy_ask: float) -> str:
    ex_map = fee_map.get(buy_ex, {}) if isinstance(fee_map, dict) else {}
    coin_map = ex_map.get(base, {})
    entries = []
    if isinstance(coin_map, dict):
        for chain, val in coin_map.items():
            if isinstance(val, dict):
                fee_val = val.get("fee")
                unit = val.get("unit", "coin")
            else:
                fee_val = val
                unit = "coin"
            try:
                fee_num = float(fee_val)
            except Exception:
                continue
            fee_usdt = fee_num * buy_ask if unit == "coin" else fee_num
            entries.append((str(chain), fee_usdt))
    if not entries:
        return ""
    entries.sort(key=lambda x: x[1])
    top = entries[:3]
    return ",".join([f"{c}:{f:.4f}" for c, f in top])


def _fmt_net_line(op: NetOpportunity) -> str:
    fee_total_pct = op.buy_fee_pct + op.sell_fee_pct
    return (
        f"{op.symbol} {op.buy_exchange}->{op.sell_exchange} "
        f"n={op.notional_usdt:.0f} "
        f"buy={op.buy_ask:.6f} sell={op.sell_bid:.6f} "
        f"spread_pct={op.gross_spread_pct:.4f} "
        f"fee_total_pct={fee_total_pct:.4f} slip_total_pct={op.total_slippage_pct:.4f} "
        f"withdraw_usdt={op.withdraw_fee_usdt:.4f} "
        f"required_gross_pct={op.required_gross_pct:.4f} headroom_pct={op.headroom_pct:.4f} "
        f"net_usdt={op.net_profit_usdt:.4f} net_pct={op.net_profit_pct:.4f}"
    )


def _fmt_debug_summary(net: NetOpportunity) -> str:
    fee_total_pct = net.buy_fee_pct + net.sell_fee_pct
    return (
        f"DBG {net.symbol} | gross_usdt={net.gross_usdt:.4f} fee_usdt={net.fee_total_usdt:.4f} "
        f"slip_usdt={net.slip_total_usdt:.4f} wd_usdt={net.withdraw_fee_usdt:.4f} "
        f"net_before={net.net_before_withdraw_usdt:.4f} net_after={net.net_profit_usdt:.4f} "
        f"| gross_pct={net.gross_spread_pct:.4f}% fee_pct={fee_total_pct:.4f}% "
        f"slip_pct={net.total_slippage_pct:.4f}% required={net.required_gross_pct:.4f}% "
        f"headroom={net.headroom_pct:.4f}%"
    )


class OpportunityTracker:
    def __init__(self, history_k: int) -> None:
        self._hits: Dict[Tuple[str, str, str], int] = {}
        self._hist: Dict[Tuple[str, str, str], Deque[float]] = {}
        self._history_k = max(1, int(history_k))
        self._seen: set = set()

    def start_loop(self) -> None:
        self._seen = set()

    def mark(self, key: Tuple[str, str, str], gross_pct: float) -> None:
        self._seen.add(key)
        self._hits[key] = self._hits.get(key, 0) + 1
        hist = self._hist.get(key)
        if hist is None:
            hist = deque(maxlen=self._history_k)
            self._hist[key] = hist
        hist.append(float(gross_pct))

    def end_loop(self) -> None:
        for key in list(self._hits.keys()):
            if key not in self._seen:
                self._hits[key] = 0

    def hits(self, key: Tuple[str, str, str]) -> int:
        return self._hits.get(key, 0)

    def jitter(self, key: Tuple[str, str, str]) -> Optional[float]:
        hist = self._hist.get(key)
        if not hist or len(hist) < 2:
            return None
        return max(hist) - min(hist)

    def std(self, key: Tuple[str, str, str]) -> Optional[float]:
        hist = self._hist.get(key)
        if not hist or len(hist) < 2:
            return None
        return statistics.pstdev(hist)


def _print_top_gross(opps: List[GrossOpportunity], top_n: int, pretty: bool = False) -> None:
    print(f"\nTOP {top_n} GROSS")
    print("=" * 90)
    if not pretty:
        print("sym        buy_ex   buy_ask    sell_ex  sell_bid   gross_pct  buy_age  sell_age")
        print("-" * 90)
        for op in opps[:top_n]:
            print(
                f"{op.symbol:<10} {op.buy_exchange:<8} {op.buy_ask:>9.6f} "
                f"{op.sell_exchange:<8} {op.sell_bid:>9.6f} "
                f"{op.gross_spread_pct:>9.4f}% {op.buy_age_ms:>7} {op.sell_age_ms:>8}"
            )
        return
    print("sym        buy_ex   buy_ask    sell_ex  sell_bid   gross_pct  buy_age  sell_age  fill_pct")
    print("-" * 90)
    for op in opps[:top_n]:
        print(
            f"{op.symbol:<10} {op.buy_exchange:<8} {op.buy_ask:>9.6f} "
            f"{op.sell_exchange:<8} {op.sell_bid:>9.6f} "
            f"{op.gross_spread_pct:>9.4f}% {op.buy_age_ms:>7} {op.sell_age_ms:>8} "
            f"{'-':>8}"
        )


def _print_top_net(opps: List[NetOpportunity], top_n: int, assume_inventory: bool = False) -> None:
    header = f"TOP {top_n} NET (net_profit_usdt > 0 only)"
    if assume_inventory:
        header = f"TOP {top_n} NET (inventory mode)"
    print("\n" + header)
    print("=" * 110)
    if not opps:
        print("(no net opportunities passed filters)")
        return
    for i, op in enumerate(opps[:top_n], start=1):
        flags = ",".join(op.flags) if op.flags else "OK"
        fee_total_pct = op.buy_fee_pct + op.sell_fee_pct
        print(
            f"{op.symbol} | {op.buy_exchange}->{op.sell_exchange} | buy={op.buy_ask:.6f} sell={op.sell_bid:.6f} "
            f"| gross={op.gross_spread_pct:.4f}% | fee_total={fee_total_pct:.4f}% "
            f"| slip_total={op.total_slippage_pct:.4f}% | required={op.required_gross_pct:.4f}% "
            f"| headroom={op.headroom_pct:.4f}% | net={op.net_profit_usdt:.4f} ({op.net_profit_pct:.4f}%)"
        )
        print(f"[{i}] {op.symbol} buy={op.buy_exchange} sell={op.sell_exchange} notional={op.notional_usdt:.2f}")
        print(
            f"    buy_ask={op.buy_ask:.6f} sell_bid={op.sell_bid:.6f} "
            f"gross_pct={op.gross_spread_pct:.4f}%"
        )
        print(
            f"    fee_buy={op.buy_fee_pct:.4f}% fee_sell={op.sell_fee_pct:.4f}% "
            f"fee_total={fee_total_pct:.4f}% "
            f"slip_buy={op.slip_buy_pct:.4f}% slip_sell={op.sell_slip_pct:.4f}% "
            f"slip_total={op.total_slippage_pct:.4f}%"
        )
        print(
            f"    withdraw_fee_usdt={op.withdraw_fee_usdt:.4f} (source={op.fee_source}, chain={op.fee_chain}) "
            f"required_gross_pct={op.required_gross_pct:.4f}% headroom_pct={op.headroom_pct:.4f}%"
        )
        print(
            f"    net_profit_usdt={op.net_profit_usdt:.4f} net_profit_pct={op.net_profit_pct:.4f}%"
        )
        print(f"    flags=[{flags}] score={op.score:.4f}")


async def _print_thresholds(cfg: dict, pretty: bool = False) -> None:
    risk = cfg.get("risk", {})
    scanning = cfg.get("scanning", {})
    slippage = cfg.get("slippage", {})
    fee_mode = risk.get("fee_mode", "taker")
    if not pretty:
        print(
            "THRESHOLDS "
            f"min_gross={risk.get('min_gross_spread_pct')} "
            f"min_net_pct={risk.get('min_net_profit_pct')} "
            f"min_net_usdt={risk.get('min_net_profit_usdt')} "
            f"max_slip_pct={risk.get('max_total_slippage_pct')} "
            f"max_withdraw_ratio_pct={risk.get('max_withdraw_ratio_pct')} "
            f"stale_ms={scanning.get('stale_price_max_ms')} "
            f"depth_limit={slippage.get('orderbook_depth_limit', slippage.get('depth_levels'))} "
            f"assume_inventory={bool(risk.get('assume_inventory'))} "
            f"fee_mode={fee_mode}"
        )
        return
    rows = [
        ("min_gross_spread_pct", risk.get("min_gross_spread_pct")),
        ("min_net_profit_pct", risk.get("min_net_profit_pct")),
        ("min_net_profit_usdt", risk.get("min_net_profit_usdt")),
        ("max_total_slippage_pct", risk.get("max_total_slippage_pct")),
        ("max_withdraw_ratio_pct", risk.get("max_withdraw_ratio_pct")),
        ("stale_price_max_ms", scanning.get("stale_price_max_ms")),
        ("orderbook_depth_limit", slippage.get("orderbook_depth_limit", slippage.get("depth_levels"))),
        ("assume_inventory", bool(risk.get("assume_inventory"))),
        ("fee_mode", fee_mode),
    ]
    width = max(len(k) for k, _ in rows)
    print("THRESHOLDS")
    for key, val in rows:
        print(f"  {key:<{width}} : {val}")


def _print_pretty_reject(kind: str, net: NetOpportunity, reason: str, chain_info: str = "") -> None:
    print(f"[{net.symbol}] REASON={reason}")
    print(f"  notional_usdt={net.notional_usdt:.4f}")
    print(f"  gross_pct={net.gross_spread_pct:.4f} gross_usdt={net.gross_usdt:.4f}")
    print(f"  fee_total_pct={(net.buy_fee_pct + net.sell_fee_pct):.4f} fee_usdt={net.fee_total_usdt:.4f}")
    print(f"  slip_total_pct={net.total_slippage_pct:.4f} slip_usdt={net.slip_total_usdt:.4f}")
    print(
        f"  withdraw_usdt={net.withdraw_fee_usdt:.4f} "
        f"withdraw_ratio_pct={net.withdraw_ratio_pct:.4f}"
    )
    print(
        f"  required_gross_pct={net.required_gross_pct:.4f} "
        f"headroom_pct={net.headroom_pct:.4f}"
    )
    print(
        f"  net_before={net.net_before_withdraw_usdt:.4f} "
        f"net_after={net.net_profit_usdt:.4f}"
    )
    print(
        f"  buy: ex={net.buy_exchange} best={net.buy_best_ask:.6f} avg={net.buy_avg_price:.6f} "
        f"lvls={net.buy_levels_used} fill_pct={net.buy_fill_pct:.4f} slip_pct={net.buy_slip_pct:.4f}"
    )
    print(
        f"  sell: ex={net.sell_exchange} best={net.sell_best_bid:.6f} avg={net.sell_avg_price:.6f} "
        f"lvls={net.sell_levels_used} fill_pct={net.sell_fill_pct:.4f} slip_pct={net.sell_slip_pct:.4f}"
    )
    print(
        f"  ages={net.buy_age_ms}/{net.sell_age_ms} fill_pct={net.depth_fill_pct:.4f}"
        f"{chain_info}"
    )


def _print_reject_summary(reject_counts: dict, rejects: List[NetOpportunity]) -> None:
    if not reject_counts:
        return
    parts = [f"{k}={v}" for k, v in sorted(reject_counts.items(), key=lambda kv: kv[1], reverse=True)[:5]]
    print("REJECT_COUNTS_TOP5: " + " ".join(parts))
    low_vol_count = reject_counts.get("LOW_VOL_WARN", 0) + reject_counts.get("FILTER_LOW_VOL", 0)
    key_counts = {
        "GROSS_TOO_LOW": reject_counts.get("GROSS_TOO_LOW", 0),
        "NET_BEFORE_WITHDRAW_NEG": reject_counts.get("NET_BEFORE_WITHDRAW_NEG", 0),
        "INSUFFICIENT_DEPTH": reject_counts.get("INSUFFICIENT_DEPTH", 0),
        "LOW_VOL_WARN": low_vol_count,
    }
    print(
        "REJECT_COUNTS_KEY: "
        f"GROSS_TOO_LOW={key_counts['GROSS_TOO_LOW']} "
        f"NET_BEFORE_WITHDRAW_NEG={key_counts['NET_BEFORE_WITHDRAW_NEG']} "
        f"INSUFFICIENT_DEPTH={key_counts['INSUFFICIENT_DEPTH']} "
        f"LOW_VOL_WARN={key_counts['LOW_VOL_WARN']}"
    )
    if rejects:
        top = sorted(rejects, key=lambda x: x.gross_spread_pct, reverse=True)[:5]
        print("TOP_REJECTS:")
        for op in top:
            reason = op.decision_reason or "REJECT"
            print(
                f"  {op.symbol:<10} REASON={reason:<24} gross_pct={op.gross_spread_pct:>7.4f}% "
                f"net_after={op.net_profit_usdt:>9.4f}"
            )


def _print_explain_table(kind: str, net: NetOpportunity, reason: str) -> None:
    print(f"{kind} {net.symbol} REASON={reason}")
    print(
        f"  PnL gross_usdt={net.gross_usdt:.6f} fee_usdt={net.fee_total_usdt:.6f} "
        f"slip_usdt={net.slip_total_usdt:.6f} withdraw_usdt={net.withdraw_fee_usdt:.6f} "
        f"net_before={net.net_before_withdraw_usdt:.6f} net_after={net.net_profit_usdt:.6f}"
    )
    print(
        f"  Fill buy_best={net.buy_best_ask:.6f} buy_avg={net.buy_avg_price:.6f} "
        f"buy_lvls={net.buy_levels_used} buy_slip_pct={net.buy_slip_pct:.6f} "
        f"sell_best={net.sell_best_bid:.6f} sell_avg={net.sell_avg_price:.6f} "
        f"sell_lvls={net.sell_levels_used} sell_slip_pct={net.sell_slip_pct:.6f} "
        f"fill_pct={net.depth_fill_pct:.4f}"
    )


async def run_scan(args) -> None:
    if args.assume_inventory and (getattr(args, "preset", None) in (None, "MEDIUM")):
        args.preset = "MEDIUM_INV"
        logger.info("Inventory mode: using preset MEDIUM_INV")
    cfg = load_config(args.config)
    cfg = apply_overrides(cfg, args)
    cfg.setdefault("risk", {})
    cfg["risk"]["assume_inventory"] = bool(args.assume_inventory)
    if args.min_headroom_pct is not None:
        cfg["risk"]["min_headroom_pct"] = float(args.min_headroom_pct)
    scanning_cfg = cfg.get("scanning", {})
    loops_cfg = int(scanning_cfg.get("loops_default", 1))
    sleep_cfg = int(scanning_cfg.get("sleep_ms_default", 0))

    loops = int(getattr(args, "loops", None) or loops_cfg)
    sleep_ms = int(getattr(args, "sleep_ms", None) or sleep_cfg)
    tracker = OpportunityTracker(args.spread_hist_k)

    if args.explain or args.debug:
        await _print_thresholds(cfg, pretty=args.pretty)
    show_discovery = bool(args.show_discovery or args.debug)

    async with aiohttp.ClientSession() as session:
        def _merge_scan_cfg(ex_cfg: dict) -> dict:
            merged = dict(ex_cfg)
            merged["request_timeout_s"] = cfg["scanning"].get("request_timeout_s", 8)
            merged["retry_backoff_ms"] = cfg["scanning"].get("retry_backoff_ms", [250, 750, 1500])
            return merged

        connectors = {
            "binance": BinanceConnector(session, _merge_scan_cfg(cfg["exchanges"]["binance"])),
            "bybit": BybitConnector(session, _merge_scan_cfg(cfg["exchanges"]["bybit"])),
            "kucoin": KucoinConnector(session, _merge_scan_cfg(cfg["exchanges"]["kucoin"])),
        }

        cache = DiskCache(
            cfg["withdraw_fees"]["cache_path"],
            cfg["withdraw_fees"]["cache_ttl_hours"],
        )
        fee_cache = cache.get("withdraw_fees") or {}

        for loop_idx in range(loops):
            tracker.start_loop()
            if loops > 1:
                print(f"\nSCAN LOOP {loop_idx + 1}/{loops}")

            filtered, common = await _fetch_universe(
                connectors,
                cfg["quotes_allowed"],
                set(cfg["excluded_bases"]),
            )
            logger.info("Common symbols after filters: %d", len(common))

            volumes = {
                "binance": await connectors["binance"].fetch_tickers_24h(),
                "bybit": await connectors["bybit"].fetch_tickers_24h(),
                "kucoin": await connectors["kucoin"].fetch_tickers_24h(),
            }

            try:
                gross = await compute_gross_opportunities(
                    connectors=connectors,
                    filtered=filtered,
                    common=common,
                    scanning_cfg=cfg["scanning"],
                    volumes=volumes,
                    cfg=cfg,
                )
            except Exception as e:
                logger.warning("compute_gross_opportunities failed: %s", e)
                await asyncio.sleep(0.5)
                continue

            presets = cfg.get("presets", {})
            active = cfg.get("active_preset") or presets.get("active_preset", "")
            min_gross = (
                cfg.get("risk", {}).get("min_gross_spread_pct")
                or cfg.get("scanning", {}).get("min_gross_spread_pct")
                or presets.get(active, {}).get("min_gross_spread_pct")
                or 0.0
            )

            fee_mode = cfg.get("risk", {}).get("fee_mode", "taker")
            fee_key = "maker_fee_pct" if fee_mode == "maker" else "taker_fee_pct"
            fees = []
            for ex in ("binance", "bybit", "kucoin"):
                ex_cfg = cfg.get("exchanges", {}).get(ex, {})
                val = ex_cfg.get(fee_key) or ex_cfg.get("taker_fee_pct")
                if val is None:
                    continue
                try:
                    rate = float(val)
                except Exception:
                    continue
                if rate > 0.01:
                    rate = rate / 100.0
                fees.append(rate * 100.0)
            if fees:
                baseline_fee_pct = max(fees) * 2
            else:
                baseline_fee_pct = 0.2
            if fee_mode == "taker":
                min_headroom_pct = float(cfg.get("risk", {}).get("min_headroom_pct_taker", 0.01))
            else:
                min_headroom_pct = float(cfg.get("risk", {}).get("min_headroom_pct_maker", 0.02))
            effective_min_gross = max(float(min_gross), baseline_fee_pct + min_headroom_pct)

            max_gross = cfg.get("risk", {}).get("max_gross_spread_pct")
            if max_gross is not None:
                try:
                    max_gross_val = float(max_gross)
                    gross = [g for g in gross if g.gross_spread_pct <= max_gross_val]
                except Exception:
                    max_gross_val = None
            else:
                max_gross_val = None

            gross = [g for g in gross if g.gross_spread_pct >= effective_min_gross]
            logger.info(
                "Gross kept after gross band min=%.4f max=%.4f (baseline=%.4f headroom=%.4f) filter: %d",
                effective_min_gross,
                max_gross_val if max_gross_val is not None else -1.0,
                baseline_fee_pct,
                min_headroom_pct,
                len(gross),
            )

            gross.sort(key=lambda x: x.gross_spread_pct, reverse=True)
            if args.discovery_top_k is not None:
                discovery_k = int(args.discovery_top_k)
            else:
                discovery_k = int(cfg["scanning"].get("discovery_top_k", cfg["scanning"]["top_gross"]))
            discovery = gross[:discovery_k]
            if show_discovery:
                print(f"\nTOP DISCOVERY (gross candidates, k={discovery_k})")
                _print_top_gross(discovery, cfg["scanning"]["top_gross"], pretty=args.pretty)

            top_gross = [g for g in discovery if g.gross_spread_pct >= effective_min_gross]
            top_gross = top_gross[: cfg["scanning"]["top_gross"]]

            net_candidates: List[NetOpportunity] = []
            reject_counts = {}
            rejects: List[NetOpportunity] = []

            for op in top_gross:
                try:
                    net = await compute_best_net_opportunity(op, connectors, cfg, cache)
                except Exception:
                    net = None
                    if args.debug:
                        print(f"NET_SKIP {op.symbol} reason=REQUEST_FAILED")
                    reject_counts["REQUEST_FAILED"] = reject_counts.get("REQUEST_FAILED", 0) + 1
                    continue
                if not net:
                    if args.debug:
                        print(f"NET_SKIP {op.symbol} reason=vwap_or_book_missing")
                    reject_counts["VWAP_OR_BOOK_MISSING"] = reject_counts.get("VWAP_OR_BOOK_MISSING", 0) + 1
                    continue

                key = (net.symbol, net.buy_exchange, net.sell_exchange)
                tracker.mark(key, net.gross_spread_pct)
                if tracker.hits(key) < args.persist_min_hits:
                    reason = "PERSISTENCE_LOW"
                    if args.debug:
                        if args.pretty:
                            _print_pretty_reject("NET_REJECT", net, reason)
                        else:
                            print(f"NET_REJECT {net.symbol} REASON={reason}")
                        print(_fmt_debug_summary(net))
                    reject_counts[reason] = reject_counts.get(reason, 0) + 1
                    rejects.append(net)
                    continue

                if args.spread_max_jitter is not None:
                    jitter = tracker.jitter(key)
                    if jitter is not None and jitter > args.spread_max_jitter:
                        reason = "SPREAD_UNSTABLE"
                        if args.debug:
                            if args.pretty:
                                _print_pretty_reject("NET_REJECT", net, reason)
                            else:
                                print(f"NET_REJECT {net.symbol} REASON={reason} jitter={jitter:.4f}")
                            print(_fmt_debug_summary(net))
                        reject_counts[reason] = reject_counts.get(reason, 0) + 1
                        rejects.append(net)
                        continue
                elif args.spread_max_std is not None:
                    std = tracker.std(key)
                    if std is not None and std > args.spread_max_std:
                        reason = "SPREAD_UNSTABLE"
                        if args.debug:
                            if args.pretty:
                                _print_pretty_reject("NET_REJECT", net, reason)
                            else:
                                print(f"NET_REJECT {net.symbol} REASON={reason} std={std:.4f}")
                            print(_fmt_debug_summary(net))
                        reject_counts[reason] = reject_counts.get(reason, 0) + 1
                        rejects.append(net)
                        continue

                max_fee = cfg.get("risk", {}).get("max_withdraw_fee_usdt")
                if max_fee is not None and net.withdraw_fee_usdt > float(max_fee):
                    if args.debug:
                        reason = "WITHDRAW_FEE_EXCEEDED"
                        if args.explain_table:
                            _print_explain_table("WITHDRAW_FEE_SKIP", net, reason)
                        elif args.pretty:
                            chain_info = f" chain={net.fee_chain} source={net.fee_source}"
                            _print_pretty_reject("WITHDRAW_FEE_SKIP", net, reason, chain_info=chain_info)
                        else:
                            print(
                                f"WITHDRAW_FEE_SKIP {op.symbol} fee_usdt={net.withdraw_fee_usdt:.4f} "
                                f"chain={net.fee_chain} source={net.fee_source}"
                            )
                        print(_fmt_debug_summary(net))
                    reject_counts["WITHDRAW_FEE_EXCEEDED"] = reject_counts.get("WITHDRAW_FEE_EXCEEDED", 0) + 1
                    continue

                if "LOW_DEPTH_WARN" in net.flags:
                    headroom_gate = float(cfg.get("risk", {}).get("min_headroom_pct", 0.0)) * 1.5
                    if net.headroom_pct < headroom_gate:
                        reason = "LOW_DEPTH_AND_LOW_HEADROOM"
                        if args.debug:
                            if args.pretty:
                                _print_pretty_reject("NET_REJECT", net, reason)
                            else:
                                print(f"NET_REJECT {net.symbol} REASON={reason}")
                            print(_fmt_debug_summary(net))
                        reject_counts[reason] = reject_counts.get(reason, 0) + 1
                        rejects.append(net)
                        continue

                if "LOW_VOL_WARN" in net.flags:
                    min_net_usdt = float(cfg.get("risk", {}).get("min_net_profit_usdt", 0.0))
                    if net.notional_usdt >= 500 and net.net_profit_usdt < (min_net_usdt * 2):
                        reason = "LOW_VOL_AND_LOW_NET"
                        if args.debug:
                            if args.pretty:
                                _print_pretty_reject("NET_REJECT", net, reason)
                            else:
                                print(f"NET_REJECT {net.symbol} REASON={reason}")
                            print(_fmt_debug_summary(net))
                        reject_counts[reason] = reject_counts.get(reason, 0) + 1
                        rejects.append(net)
                        continue

                if not apply_filters(net, cfg):
                    reason = net.decision_reason or "FILTER_REJECT"
                    if args.debug:
                        if args.explain_table:
                            _print_explain_table("NET_REJECT", net, reason)
                        elif args.pretty:
                            _print_pretty_reject("NET_REJECT", net, reason)
                        else:
                            print(
                                "NET_REJECT "
                                f"{op.symbol} REASON={reason} gross_usdt={net.gross_usdt:.6f} "
                                f"fee_usdt={net.fee_total_usdt:.6f} slip_usdt={net.slip_total_usdt:.6f} "
                                f"withdraw_usdt={net.withdraw_fee_usdt:.6f} "
                                f"required_gross_pct={net.required_gross_pct:.6f} headroom_pct={net.headroom_pct:.6f} "
                                f"net_before={net.net_before_withdraw_usdt:.6f} "
                                f"net_after={net.net_profit_usdt:.6f} "
                                f"buy_best={net.buy_best_ask:.6f} buy_avg={net.buy_avg_price:.6f} "
                                f"buy_lvls={net.buy_levels_used} buy_fill_usdt={net.buy_filled_usdt:.4f} "
                                f"buy_fill_pct={net.buy_fill_pct:.4f} buy_slip_pct={net.buy_slip_pct:.6f} "
                                f"sell_best={net.sell_best_bid:.6f} sell_avg={net.sell_avg_price:.6f} "
                                f"sell_lvls={net.sell_levels_used} sell_fill_usdt={net.sell_filled_usdt:.4f} "
                                f"sell_fill_pct={net.sell_fill_pct:.4f} sell_slip_pct={net.sell_slip_pct:.6f} "
                                f"ages={net.buy_age_ms}/{net.sell_age_ms} fill_pct={net.depth_fill_pct:.2f}"
                            )
                        print(_fmt_debug_summary(net))
                    reject_counts[reason] = reject_counts.get(reason, 0) + 1
                    rejects.append(net)
                    continue

                if net.net_profit_usdt <= 0:
                    if args.debug:
                        chain_info = _top_fee_chains(fee_cache, net.buy_exchange, net.base, net.buy_ask)
                        chain_part = f" top_chains={chain_info}" if chain_info else ""
                        fee_total_pct = net.buy_fee_pct + net.sell_fee_pct
                        withdraw_ratio_pct = (
                            (net.withdraw_fee_usdt / net.notional_usdt * 100.0) if net.notional_usdt > 0 else 0.0
                        )
                        reason = "NET_AFTER_WITHDRAW_NEG"
                        if args.explain_table:
                            _print_explain_table("NET_NEG_SKIP", net, reason)
                            if chain_part:
                                print(f"  top_chains={chain_info}")
                        elif args.pretty:
                            _print_pretty_reject("NET_NEG_SKIP", net, reason, chain_info=chain_part)
                        else:
                            print(
                                f"NET_NEG_SKIP {op.symbol} REASON=NET_AFTER_WITHDRAW_NEG "
                                f"gross_usdt={net.gross_usdt:.6f} fee_usdt={net.fee_total_usdt:.6f} "
                                f"slip_usdt={net.slip_total_usdt:.6f} "
                                f"fee_total_pct={fee_total_pct:.6f} slip_total_pct={net.total_slippage_pct:.6f} "
                                f"withdraw_fee_usdt={net.withdraw_fee_usdt:.6f} "
                                f"withdraw_fee_ratio_pct={withdraw_ratio_pct:.6f} "
                                f"required_gross_pct={net.required_gross_pct:.6f} headroom_pct={net.headroom_pct:.6f} "
                                f"net_before={net.net_before_withdraw_usdt:.6f} "
                                f"net_after={net.net_profit_usdt:.6f} "
                                f"buy_best={net.buy_best_ask:.6f} buy_avg={net.buy_avg_price:.6f} "
                                f"buy_lvls={net.buy_levels_used} buy_fill_usdt={net.buy_filled_usdt:.4f} "
                                f"buy_fill_pct={net.buy_fill_pct:.4f} buy_slip_pct={net.buy_slip_pct:.6f} "
                                f"sell_best={net.sell_best_bid:.6f} sell_avg={net.sell_avg_price:.6f} "
                                f"sell_lvls={net.sell_levels_used} sell_fill_usdt={net.sell_filled_usdt:.4f} "
                                f"sell_fill_pct={net.sell_fill_pct:.4f} sell_slip_pct={net.sell_slip_pct:.6f} "
                                f"fee_source={net.fee_source} fee_chain={net.fee_chain} "
                                f"fill_pct={net.depth_fill_pct:.2f}"
                                f"{chain_part}"
                            )
                        print(_fmt_debug_summary(net))
                    reject_counts["NET_AFTER_WITHDRAW_NEG"] = reject_counts.get("NET_AFTER_WITHDRAW_NEG", 0) + 1
                    rejects.append(net)
                    continue

                net_candidates.append(net)

            tracker.end_loop()

            ranked = rank_opportunities(net_candidates, cfg["ranking"]["weights"])
            if not ranked:
                print("No NET passed (reason breakdown below)")
            else:
                print("\nNET OPPORTUNITIES SUMMARY")
                print("=" * 110)
                for i, op in enumerate(ranked[: cfg["scanning"]["top_net"]], start=1):
                    print(f"[{i}] " + _fmt_net_line(op))
            _print_top_net(ranked, cfg["scanning"]["top_net"], assume_inventory=args.assume_inventory)
            _print_reject_summary(reject_counts, rejects)

            if sleep_ms > 0 and loop_idx < loops - 1:
                await asyncio.sleep(sleep_ms / 1000.0)


async def run_fees_refresh(args) -> None:
    if getattr(args, "quote", None):
        logger.warning("Ignoring --quote for fees refresh (not applicable).")
    cfg = load_config(args.config)

    print("Auth presence:")
    _print_auth_check(cfg)

    cache = DiskCache(
        cfg["withdraw_fees"]["cache_path"],
        cfg["withdraw_fees"]["cache_ttl_hours"],
    )
    fee_map = cache.get("withdraw_fees") or {}
    if not isinstance(fee_map, dict):
        fee_map = {}

    results = {}

    async with aiohttp.ClientSession() as session:
        def _merge_scan_cfg(ex_cfg: dict) -> dict:
            merged = dict(ex_cfg)
            merged["request_timeout_s"] = cfg["scanning"].get("request_timeout_s", 8)
            merged["retry_backoff_ms"] = cfg["scanning"].get("retry_backoff_ms", [250, 750, 1500])
            return merged

        connectors = {
            "binance": BinanceConnector(session, _merge_scan_cfg(cfg["exchanges"]["binance"])),
            "bybit": BybitConnector(session, _merge_scan_cfg(cfg["exchanges"]["bybit"])),
            "kucoin": KucoinConnector(session, _merge_scan_cfg(cfg["exchanges"]["kucoin"])),
        }
        for name, conn in connectors.items():
            if args.exchange != "all" and name != args.exchange:
                continue
            ex_cfg = cfg.get("exchanges", {}).get(name, {})
            auth_present = bool(ex_cfg.get("api_key")) and bool(ex_cfg.get("api_secret"))
            if name == "kucoin":
                auth_present = auth_present and bool(ex_cfg.get("api_passphrase"))

            existing = fee_map.get(name, {})
            used_cache = bool(existing)
            if used_cache:
                setattr(conn, "_suppress_no_auth_log", True)

            fees = await conn.fetch_withdraw_fees()
            fetched_from_api = bool(fees)
            if fetched_from_api:
                fee_map.setdefault(name, {})
                for base, chains in (fees or {}).items():
                    fee_map[name][base] = chains

            results[name] = {
                "fetched_from_api": fetched_from_api,
                "used_cache": used_cache,
                "auth_present": auth_present,
                "diag": getattr(conn, "last_fee_diag", {}),
            }

            if not fetched_from_api and not used_cache and not auth_present:
                logger.info("%s withdraw fees unavailable without auth", name)

        cache.set("withdraw_fees", fee_map)

        print("Withdraw fee cache refreshed:")
        for name in [n for n in ("binance", "bybit", "kucoin") if n in results]:
            fees = fee_map.get(name, {}) if isinstance(fee_map, dict) else {}
            bases = len(fees) if isinstance(fees, dict) else 0
            chain_count = sum(len(v) for v in fees.values() if isinstance(v, dict)) if isinstance(fees, dict) else 0
            example_base = next(iter(fees.keys()), None) if isinstance(fees, dict) else None
            res = results.get(name, {})
            fetched = bool(res.get("fetched_from_api"))
            used_cache = bool(res.get("used_cache"))
            no_data = not fetched and not used_cache

            print(
                f"  {name}: bases={bases} chains={chain_count} "
                f"example_base={example_base} fetched_from_api={fetched} used_cache={used_cache} no_data={no_data}"
            )

            if args.debug and no_data:
                diag = res.get("diag", {})
                print(f"  {name}: no fee data returned diag={diag}")

            if args.debug and res.get("auth_present") and not fetched:
                diag = res.get("diag", {})
                print(f"  {name}: api fetch failed diag={diag}")


def _print_auth_check(cfg: dict) -> None:
    exch = cfg.get("exchanges", {})
    b = exch.get("binance", {})
    y = exch.get("bybit", {})
    k = exch.get("kucoin", {})
    print(f"binance: key_present={bool(b.get('api_key'))} secret_present={bool(b.get('api_secret'))}")
    print(f"bybit: key_present={bool(y.get('api_key'))} secret_present={bool(y.get('api_secret'))}")
    print(
        f"kucoin: key_present={bool(k.get('api_key'))} "
        f"secret_present={bool(k.get('api_secret'))} pass_present={bool(k.get('api_passphrase'))}"
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd", required=True)

    scan = sub.add_parser("scan")
    scan.add_argument("--config", default="config.yaml")
    scan.add_argument("--preset", default=None)
    scan.add_argument("--quote", default=None)
    scan.add_argument("--notional", type=float, default=None)
    scan.add_argument("--top-gross", type=int, default=None)
    scan.add_argument("--top-net", type=int, default=None)
    scan.add_argument("--fee-mode", choices=["taker", "maker"], default=None)
    scan.add_argument("--debug", action="store_true")
    scan.add_argument("--assume-inventory", action="store_true")
    scan.add_argument("--explain", action="store_true")
    scan.add_argument("--pretty", action="store_true")
    scan.add_argument("--explain-table", action="store_true")
    scan.add_argument("--discovery-top-k", type=int, default=None)
    scan.add_argument("--show-discovery", action="store_true")
    scan.add_argument("--loops", type=int, default=None)
    scan.add_argument("--sleep-ms", type=int, default=None)

    fees = sub.add_parser("fees")
    fees_sub = fees.add_subparsers(dest="fees_cmd", required=True)
    refresh = fees_sub.add_parser("refresh")
    refresh.add_argument("--config", default="config.yaml")
    refresh.add_argument("--exchange", choices=["binance", "bybit", "kucoin", "all"], default="all")
    refresh.add_argument("--debug", action="store_true")
    refresh.add_argument("--quote", default=None)

    auth = sub.add_parser("auth")
    auth_sub = auth.add_subparsers(dest="auth_cmd", required=True)
    check = auth_sub.add_parser("check")
    check.add_argument("--config", default="config.yaml")

    args = parser.parse_args()

    # Load .env early so load_config can see env vars (API keys etc.)
    _load_env_file()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    if args.cmd == "scan":
        try:
            asyncio.run(run_scan(args))
        except (KeyboardInterrupt, asyncio.CancelledError):
            logger.info("Scan cancelled by user")
    elif args.cmd == "fees" and args.fees_cmd == "refresh":
        asyncio.run(run_fees_refresh(args))
    elif args.cmd == "auth" and args.auth_cmd == "check":
        cfg = load_config(args.config)
        _print_auth_check(cfg)


if __name__ == "__main__":
    main()
