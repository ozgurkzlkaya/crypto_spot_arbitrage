import asyncio
import logging
from typing import Any, Dict, Optional

import aiohttp

logger = logging.getLogger("app.connectors.base")


class BaseConnector:
    def __init__(self, session: aiohttp.ClientSession, cfg: Dict[str, Any]):
        self.session = session
        self.cfg = cfg
        self.rate_limit = cfg.get("rate_limit_per_sec", 5)
        self._lock = asyncio.Lock()
        self._last_ts = 0.0

    async def _rate_limit(self) -> None:
        async with self._lock:
            now = asyncio.get_running_loop().time()
            min_interval = 1.0 / max(1.0, float(self.rate_limit))
            wait = (self._last_ts + min_interval) - now
            if wait > 0:
                await asyncio.sleep(wait)
            self._last_ts = asyncio.get_running_loop().time()

    async def _request(self, method: str, url: str, params: Optional[Dict[str, Any]] = None):
        retries = int(self.cfg.get("retries", 3))
        timeout_s = float(self.cfg.get("request_timeout_s", 8))
        backoff_ms = self.cfg.get("retry_backoff_ms", [250, 750, 1500])
        backoff_schedule = [max(0.0, float(v) / 1000.0) for v in backoff_ms]
        timeout = aiohttp.ClientTimeout(total=timeout_s, connect=5, sock_read=max(1, int(timeout_s - 2)))
        for attempt in range(1, retries + 1):
            try:
                await self._rate_limit()
                async with self.session.request(method, url, params=params, timeout=timeout) as resp:
                    content_type = resp.headers.get("Content-Type", "")
                    data = None
                    text = None
                    if "application/json" in content_type:
                        try:
                            data = await resp.json()
                        except aiohttp.ContentTypeError:
                            text = await resp.text()
                        except Exception:
                            text = await resp.text()
                    else:
                        try:
                            text = await resp.text()
                        except Exception:
                            text = None

                    if resp.status == 429:
                        retry_after = resp.headers.get("Retry-After")
                        if retry_after:
                            try:
                                wait = min(10.0, max(0.0, float(retry_after)))
                                await asyncio.sleep(wait)
                            except Exception:
                                pass
                        raise RuntimeError(f"HTTP {resp.status}")
                    if resp.status >= 500 or "application/json" not in content_type:
                        snippet = (text or "")[:200]
                        raise RuntimeError(f"HTTP {resp.status} non-json: {snippet}")
                    if resp.status >= 400:
                        logger.warning("Request failed %s %s: HTTP %s", method, url, resp.status)
                        return None
                    if data is None:
                        return None
                    return data
            except (aiohttp.ClientError, asyncio.TimeoutError, aiohttp.ContentTypeError, RuntimeError) as e:
                logger.warning(
                    "Request failed %s %s (attempt %d/%d): %s (%s)",
                    method,
                    url,
                    attempt,
                    retries,
                    e,
                    type(e).__name__,
                )
                wait = backoff_schedule[min(attempt - 1, len(backoff_schedule) - 1)]
                await asyncio.sleep(wait)
        return None

    async def _request_json_with_status(
        self,
        method: str,
        url: str,
        params: Optional[Dict[str, Any]] = None,
        headers: Optional[Dict[str, str]] = None,
    ):
        timeout_s = float(self.cfg.get("request_timeout_s", 8))
        timeout = aiohttp.ClientTimeout(total=timeout_s, connect=5, sock_read=max(1, int(timeout_s - 2)))
        try:
            await self._rate_limit()
            async with self.session.request(method, url, params=params, headers=headers, timeout=timeout) as resp:
                text = None
                data = None
                try:
                    data = await resp.json()
                except Exception:
                    try:
                        text = await resp.text()
                    except Exception:
                        text = None
                return resp.status, data, text
        except Exception as e:
            return None, None, str(e)

    async def _request_raw(
        self,
        method: str,
        url: str,
        params: Optional[Dict[str, Any]] = None,
        headers: Optional[Dict[str, str]] = None,
    ):
        timeout_s = float(self.cfg.get("request_timeout_s", 8))
        timeout = aiohttp.ClientTimeout(total=timeout_s, connect=5, sock_read=max(1, int(timeout_s - 2)))
        try:
            await self._rate_limit()
            async with self.session.request(method, url, params=params, headers=headers, timeout=timeout) as resp:
                try:
                    data = await resp.json()
                except Exception:
                    try:
                        data = await resp.text()
                    except Exception:
                        data = None
                return resp.status, data
        except Exception as e:
            return None, {"error": str(e), "error_type": type(e).__name__}
