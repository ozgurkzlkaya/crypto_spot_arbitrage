import logging
import hashlib
import hmac
import time
import urllib.parse
from typing import Any, Dict, List, Optional

from app.connectors.base import BaseConnector

logger = logging.getLogger("app.connectors.binance")


class BinanceConnector(BaseConnector):
    def __init__(self, session, cfg: Dict[str, Any]):
        super().__init__(session, cfg)
        self._time_offset_ms = 0
        self._last_time_sync = 0.0
        self.last_fee_diag = {}

    def _exchange_info_urls(self) -> List[str]:
        cfg_url = self.cfg.get("rest")
        bases = [
            "https://api.binance.com",
            "https://api1.binance.com",
            "https://api2.binance.com",
            "https://api3.binance.com",
            "https://api4.binance.com",
            "https://data-api.binance.vision",
        ]
        if cfg_url and cfg_url not in bases:
            return [cfg_url] + bases
        return bases

    async def _sync_time(self) -> None:
        now = time.time()
        if now - self._last_time_sync < 60:
            return
        url = f"{self.cfg['rest']}/api/v3/time"
        status, data, _ = await self._request_json_with_status("GET", url)
        if status == 200 and isinstance(data, dict) and data.get("serverTime"):
            server_ms = int(data.get("serverTime"))
            local_ms = int(time.time() * 1000)
            self._time_offset_ms = server_ms - local_ms
            self._last_time_sync = now

    def _timestamp_ms(self) -> int:
        return int(time.time() * 1000) + int(self._time_offset_ms)
    async def fetch_symbols(self) -> Dict[str, Dict[str, str]]:
        last_err: Optional[Exception] = None
        data = None
        for base in self._exchange_info_urls():
            url = f"{base}/api/v3/exchangeInfo"
            try:
                data = await self._request("GET", url)
                if not data or not isinstance(data, dict):
                    raise RuntimeError("exchangeInfo empty response")
                if isinstance(data, dict):
                    break
            except Exception as e:
                last_err = e
                logger.warning("exchangeInfo failed for %s: %s", base, e)
                continue
        if data is None:
            raise RuntimeError("Binance exchangeInfo failed across all base URLs") from last_err
        out = {}
        for s in data.get("symbols", []):
            if s.get("status") != "TRADING":
                continue
            out[s["symbol"]] = {"base": s["baseAsset"], "quote": s["quoteAsset"]}
        return out

    async def fetch_tickers_24h(self) -> Dict[str, float]:
        url = f"{self.cfg['rest']}/api/v3/ticker/24hr"
        data = await self._request("GET", url)
        if not data or not isinstance(data, list):
            return {}
        out = {}
        for item in data:
            out[item["symbol"]] = float(item.get("quoteVolume", 0.0))
        return out

    async def fetch_book_top(self, symbol: str) -> Dict[str, Any]:
        url = f"{self.cfg['rest']}/api/v3/ticker/bookTicker"
        data = await self._request("GET", url, params={"symbol": symbol})
        if not data or not isinstance(data, dict):
            return {"bid": 0.0, "ask": 0.0, "bid_qty": 0.0, "ask_qty": 0.0, "error": "request_failed"}
        return {
            "bid": float(data.get("bidPrice", 0.0)),
            "ask": float(data.get("askPrice", 0.0)),
            "bid_qty": float(data.get("bidQty", 0.0)),
            "ask_qty": float(data.get("askQty", 0.0)),
        }

    async def fetch_orderbook(self, symbol: str, limit: int = 50) -> Dict[str, Any]:
        url = f"{self.cfg['rest']}/api/v3/depth"
        data = await self._request("GET", url, params={"symbol": symbol, "limit": limit})
        if not data or not isinstance(data, dict):
            return {"bids": [], "asks": [], "error": "request_failed"}
        return {"bids": data.get("bids", []), "asks": data.get("asks", [])}

    async def fetch_withdraw_fees(self) -> Dict[str, Any]:
        api_key = self.cfg.get("api_key") or ""
        api_secret = self.cfg.get("api_secret") or ""
        if not api_key or not api_secret:
            if not getattr(self, "_suppress_no_auth_log", False):
                logger.info("Binance withdraw fees unavailable without auth")
            return {}

        await self._sync_time()
        recv_window = int(self.cfg.get("recv_window", 10000))
        ts = self._timestamp_ms()
        params = {"timestamp": ts, "recvWindow": recv_window}
        query = urllib.parse.urlencode(params)
        signature = hmac.new(api_secret.encode(), query.encode(), hashlib.sha256).hexdigest()
        url = f"{self.cfg['rest']}/sapi/v1/capital/config/getall?{query}&signature={signature}"
        headers = {"X-MBX-APIKEY": api_key}
        status, data, text = await self._request_json_with_status("GET", url, headers=headers)
        code = data.get("code") if isinstance(data, dict) else None
        msg = data.get("msg") if isinstance(data, dict) else None
        self.last_fee_diag = {
            "http_status": status,
            "code": code,
            "msg": msg,
            "ts_present": True,
            "recv_window": recv_window,
        }
        if status is None or status >= 400:
            logger.warning("Binance withdraw fees failed: HTTP %s", status)
            logger.debug(
                "Binance withdraw fees error code=%s msg=%s ts_present=%s recv_window=%s",
                code,
                msg,
                True,
                recv_window,
            )
            if code == -1021:
                self._last_time_sync = 0.0
                await self._sync_time()
            return {}
        if not isinstance(data, list):
            logger.warning("Binance withdraw fees failed: invalid payload")
            return {}
        if logger.isEnabledFor(logging.DEBUG):
            logger.debug("Binance withdraw fees ok http_status=%s recv_window=%s", status, recv_window)

        out: Dict[str, Any] = {}
        for coin in data:
            base = coin.get("coin")
            networks = coin.get("networkList") or []
            if not base or not isinstance(networks, list):
                continue
            chain_map: Dict[str, Any] = {}
            for net in networks:
                fee_val = net.get("withdrawFee")
                chain = net.get("network") or net.get("name") or "UNKNOWN"
                try:
                    fee = float(fee_val)
                except Exception:
                    continue
                chain_map[str(chain)] = {"fee": fee, "unit": "coin"}
            if chain_map:
                out[str(base).upper()] = chain_map
        return out
