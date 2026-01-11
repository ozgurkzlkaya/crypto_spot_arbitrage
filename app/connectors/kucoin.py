import base64
import hashlib
import hmac
import logging
import time
from typing import Any, Dict

from app.connectors.base import BaseConnector

logger = logging.getLogger("app.connectors.kucoin")


class KucoinConnector(BaseConnector):
    def __init__(self, session, cfg: Dict[str, Any]):
        super().__init__(session, cfg)
        self._time_offset_ms = 0
        self._last_time_sync = 0.0
        self.last_fee_diag = {}

    async def _sync_time(self) -> None:
        now = time.time()
        if now - self._last_time_sync < 60:
            return
        url = f"{self.cfg['rest']}/api/v1/timestamp"
        status, data, _ = await self._request_json_with_status("GET", url)
        if status == 200 and isinstance(data, dict) and data.get("data"):
            server_ms = int(data.get("data"))
            local_ms = int(time.time() * 1000)
            self._time_offset_ms = server_ms - local_ms
            self._last_time_sync = now

    def _timestamp_ms(self) -> str:
        return str(int(time.time() * 1000) + int(self._time_offset_ms))
    async def fetch_symbols(self) -> Dict[str, Dict[str, str]]:
        url = f"{self.cfg['rest']}/api/v2/symbols"
        data = await self._request("GET", url)
        if not data or not isinstance(data, dict):
            return {}
        out = {}
        for item in data.get("data", []):
            if not item.get("enableTrading"):
                continue
            out[item["symbol"]] = {"base": item["baseCurrency"], "quote": item["quoteCurrency"]}
        return out

    async def fetch_tickers_24h(self) -> Dict[str, float]:
        url = f"{self.cfg['rest']}/api/v1/market/allTickers"
        data = await self._request("GET", url)
        if not data or not isinstance(data, dict):
            return {}
        out = {}
        for item in data.get("data", {}).get("ticker", []):
            out[item["symbol"]] = float(item.get("volValue", 0.0))
        return out

    async def fetch_book_top(self, symbol: str) -> Dict[str, Any]:
        url = f"{self.cfg['rest']}/api/v1/market/orderbook/level1"
        data = await self._request("GET", url, params={"symbol": symbol})
        if not data or not isinstance(data, dict):
            return {"bid": 0.0, "ask": 0.0, "bid_qty": 0.0, "ask_qty": 0.0, "error": "request_failed"}
        item = data.get("data", {})
        return {
            "bid": float(item.get("bestBid", 0.0)),
            "ask": float(item.get("bestAsk", 0.0)),
            "bid_qty": float(item.get("bestBidSize", 0.0)),
            "ask_qty": float(item.get("bestAskSize", 0.0)),
        }

    async def fetch_orderbook(self, symbol: str, limit: int = 50) -> Dict[str, Any]:
        url = f"{self.cfg['rest']}/api/v1/market/orderbook/level2_20"
        data = await self._request("GET", url, params={"symbol": symbol})
        if not data or not isinstance(data, dict):
            return {"bids": [], "asks": [], "error": "request_failed"}
        book = data.get("data", {})
        return {"bids": book.get("bids", []), "asks": book.get("asks", [])}

    async def fetch_withdraw_fees(self) -> Dict[str, Any]:
        api_key = self.cfg.get("api_key") or ""
        api_secret = self.cfg.get("api_secret") or ""
        api_pass = self.cfg.get("api_passphrase") or ""
        if not api_key or not api_secret or not api_pass:
            if not getattr(self, "_suppress_no_auth_log", False):
                logger.info("KuCoin withdraw fees unavailable without auth")
            self.last_fee_diag = {"http_status": None, "code": None, "msg": "no_auth", "ts_present": False}
            return {}

        await self._sync_time()
        path = "/api/v3/currencies"
        url = f"{self.cfg['rest']}{path}"
        ts = self._timestamp_ms()
        prehash = f"{ts}GET{path}"
        sign = base64.b64encode(hmac.new(api_secret.encode(), prehash.encode(), hashlib.sha256).digest()).decode()
        passphrase = base64.b64encode(hmac.new(api_secret.encode(), api_pass.encode(), hashlib.sha256).digest()).decode()
        headers = {
            "KC-API-KEY": api_key,
            "KC-API-SIGN": sign,
            "KC-API-TIMESTAMP": ts,
            "KC-API-PASSPHRASE": passphrase,
            "KC-API-KEY-VERSION": "2",
        }
        status, data, text = await self._request_json_with_status("GET", url, headers=headers)
        code = data.get("code") if isinstance(data, dict) else None
        msg = data.get("msg") if isinstance(data, dict) else None
        self.last_fee_diag = {"http_status": status, "code": code, "msg": msg, "ts_present": True}
        if status is None or status >= 400:
            logger.warning("KuCoin withdraw fees failed: HTTP %s", status)
            return {}
        if code not in (None, "200000"):
            logger.warning("KuCoin withdraw fees failed: code=%s", code)
            logger.debug("KuCoin withdraw fees error code=%s msg=%s", code, msg)
            return {}
        out: Dict[str, Any] = {}
        for item in data.get("data", []):
            base = str(item.get("currency", "")).upper()
            chains = item.get("chains") or []
            if not base or not isinstance(chains, list):
                continue
            chain_map: Dict[str, Any] = {}
            for chain in chains:
                if not isinstance(chain, dict):
                    continue
                chain_name = (
                    chain.get("chain")
                    or chain.get("name")
                    or chain.get("chainName")
                    or ""
                )
                fee_val = (
                    chain.get("withdrawalMinFee")
                    or chain.get("withdrawMinFee")
                    or chain.get("withdrawFee")
                    or chain.get("withdrawMinFee")
                )
                try:
                    fee = float(fee_val)
                except Exception:
                    continue
                if not chain_name:
                    chain_name = "UNKNOWN"
                chain_map[str(chain_name)] = {"fee": fee, "unit": "coin"}
            if chain_map:
                out[base] = chain_map
        if not out:
            logger.info("KuCoin withdraw fees response missing fee fields or empty")
        return out
