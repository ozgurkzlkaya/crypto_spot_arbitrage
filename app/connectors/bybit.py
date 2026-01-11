import logging
import hashlib
import hmac
import time
import urllib.parse
from typing import Any, Dict

from app.connectors.base import BaseConnector

logger = logging.getLogger("app.connectors.bybit")


class BybitConnector(BaseConnector):
    def __init__(self, session, cfg: Dict[str, Any]):
        super().__init__(session, cfg)
        self._time_offset_ms = 0
        self._last_time_sync = 0.0
        self.last_fee_diag = {}

    async def _sync_time(self) -> None:
        now = time.time()
        if now - self._last_time_sync < 60:
            return
        url = f"{self.cfg['rest']}/v5/market/time"
        status, data, _ = await self._request_json_with_status("GET", url)
        if status == 200 and isinstance(data, dict):
            result = data.get("result", {})
            server_sec = result.get("timeSecond") or result.get("timeSecond", None)
            if server_sec:
                server_ms = int(float(server_sec) * 1000)
                local_ms = int(time.time() * 1000)
                self._time_offset_ms = server_ms - local_ms
                self._last_time_sync = now

    def _timestamp_ms(self) -> int:
        return int(time.time() * 1000) + int(self._time_offset_ms)
    async def fetch_symbols(self) -> Dict[str, Dict[str, str]]:
        url = f"{self.cfg['rest']}/v5/market/instruments-info"
        data = await self._request("GET", url, params={"category": "spot"})
        if not data or not isinstance(data, dict):
            return {}
        out = {}
        for item in data.get("result", {}).get("list", []):
            if item.get("status") != "Trading":
                continue
            out[item["symbol"]] = {"base": item["baseCoin"], "quote": item["quoteCoin"]}
        return out

    async def fetch_tickers_24h(self) -> Dict[str, float]:
        url = f"{self.cfg['rest']}/v5/market/tickers"
        data = await self._request("GET", url, params={"category": "spot"})
        if not data or not isinstance(data, dict):
            return {}
        out = {}
        for item in data.get("result", {}).get("list", []):
            out[item["symbol"]] = float(item.get("turnover24h", 0.0))
        return out

    async def fetch_book_top(self, symbol: str) -> Dict[str, Any]:
        url = f"{self.cfg['rest']}/v5/market/orderbook"
        data = await self._request("GET", url, params={"category": "spot", "symbol": symbol, "limit": 1})
        if not data or not isinstance(data, dict):
            return {"bid": 0.0, "ask": 0.0, "bid_qty": 0.0, "ask_qty": 0.0, "error": "request_failed"}
        book = data.get("result", {})
        bids = book.get("b", [])
        asks = book.get("a", [])
        bid = float(bids[0][0]) if bids else 0.0
        ask = float(asks[0][0]) if asks else 0.0
        bid_qty = float(bids[0][1]) if bids else 0.0
        ask_qty = float(asks[0][1]) if asks else 0.0
        return {"bid": bid, "ask": ask, "bid_qty": bid_qty, "ask_qty": ask_qty}

    async def fetch_orderbook(self, symbol: str, limit: int = 50) -> Dict[str, Any]:
        url = f"{self.cfg['rest']}/v5/market/orderbook"
        data = await self._request("GET", url, params={"category": "spot", "symbol": symbol, "limit": limit})
        if not data or not isinstance(data, dict):
            return {"bids": [], "asks": [], "error": "request_failed"}
        book = data.get("result", {})
        return {"bids": book.get("b", []), "asks": book.get("a", [])}

    async def fetch_withdraw_fees(self) -> Dict[str, Any]:
        api_key = self.cfg.get("api_key") or ""
        api_secret = self.cfg.get("api_secret") or ""
        if not api_key or not api_secret:
            if not getattr(self, "_suppress_no_auth_log", False):
                logger.info("Bybit withdraw fees unavailable without auth")
            self.last_fee_diag = {"http_status": None, "retCode": None, "retMsg": "no_auth", "ts_present": False}
            return {}

        await self._sync_time()
        recv_window = "5000"
        ts = str(self._timestamp_ms())
        params = {"api_key": api_key, "timestamp": ts, "recv_window": recv_window}
        query = urllib.parse.urlencode(sorted(params.items()))
        sign_payload = f"{ts}{api_key}{recv_window}{query}"
        signature = hmac.new(api_secret.encode(), sign_payload.encode(), hashlib.sha256).hexdigest()
        url = f"{self.cfg['rest']}/v5/asset/coin/query-info?{query}"
        headers = {
            "X-BAPI-API-KEY": api_key,
            "X-BAPI-TIMESTAMP": ts,
            "X-BAPI-RECV-WINDOW": recv_window,
            "X-BAPI-SIGN": signature,
        }
        status, data, text = await self._request_json_with_status("GET", url, headers=headers)
        if status is None:
            logger.warning("Bybit withdraw fees failed: %s", text)
            self.last_fee_diag = {"http_status": None, "retCode": None, "retMsg": "request_failed", "ts_present": True, "recv_window": recv_window}
            return {}
        ret_code = None
        ret_msg = None
        if isinstance(data, dict):
            ret_code = data.get("retCode")
            ret_msg = data.get("retMsg")
        self.last_fee_diag = {"http_status": status, "retCode": ret_code, "retMsg": ret_msg, "ts_present": True, "recv_window": recv_window}
        if status >= 400 or ret_code not in (0, None):
            logger.warning("Bybit withdraw fees failed: HTTP %s", status)
            logger.debug(
                "Bybit withdraw fees error http_status=%s retCode=%s retMsg=%s",
                status,
                ret_code,
                ret_msg,
            )
            if ret_code in (10002, 10003):
                self._last_time_sync = 0.0
                await self._sync_time()
            return {}
        if logger.isEnabledFor(logging.DEBUG):
            count = len(data.get("result", {}).get("rows", [])) if isinstance(data, dict) else 0
            logger.debug("Bybit withdraw fees ok http_status=%s retCode=%s items=%s", status, ret_code, count)

        out: Dict[str, Any] = {}
        for item in data.get("result", {}).get("rows", []):
            base = item.get("coin")
            chains = item.get("chains") or []
            if not base or not isinstance(chains, list):
                continue
            chain_map: Dict[str, Any] = {}
            for ch in chains:
                fee_val = ch.get("withdrawFee") or ch.get("withdrawalFee") or ch.get("withdrawMinFee")
                chain = ch.get("chain") or ch.get("chainType") or "UNKNOWN"
                try:
                    fee = float(fee_val)
                except Exception:
                    continue
                chain_map[str(chain)] = {"fee": fee, "unit": "coin"}
            if chain_map:
                out[str(base).upper()] = chain_map
        return out
