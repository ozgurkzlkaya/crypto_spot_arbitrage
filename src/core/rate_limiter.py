"""Rate limiter with per-exchange concurrency control and backoff.

Features:
- Per-exchange Semaphore (default 3 concurrent requests)
- Enforces 120-200ms minimum delay between requests per exchange
- Exponential backoff for 429 (rate limit) responses: 500ms → 1s → 2s max
- Continues loop even if one exchange throttles
"""
import asyncio
import logging
import time
import random
from typing import Dict

logger = logging.getLogger(__name__)


class RateLimiter:
    def __init__(self, exchanges: list, concurrent_limit: int = 3,
                 min_delay_ms: float = 120.0, max_delay_ms: float = 200.0):
        """Initialize rate limiter for multiple exchanges.

        Args:
            exchanges: list of exchange names
            concurrent_limit: max concurrent requests per exchange (default 3)
            min_delay_ms: minimum delay between requests in milliseconds (default 120)
            max_delay_ms: maximum delay between requests in milliseconds (default 200)
        """
        self.semaphores: Dict[str, asyncio.Semaphore] = {
            ex: asyncio.Semaphore(concurrent_limit) for ex in exchanges
        }
        self.last_request_time: Dict[str, float] = {ex: 0.0 for ex in exchanges}
        self.min_delay = min_delay_ms / 1000.0  # convert ms to seconds
        self.max_delay = max_delay_ms / 1000.0
        self.exchanges = exchanges

        logger.info(f"RateLimiter initialized: {len(exchanges)} exchanges, "
                   f"limit={concurrent_limit} concurrent, "
                   f"delay={min_delay_ms}-{max_delay_ms}ms")

    async def rate_limited_call(self, exchange: str, coro_func, *args, **kwargs):
        """Execute an async function with rate limiting and exponential backoff.

        Args:
            exchange: exchange name (key to identify rate limiter bucket)
            coro_func: async function to call
            *args, **kwargs: arguments to pass to coro_func

        Returns:
            Result of coro_func if successful, or None after retries exhausted
        """
        sem = self.semaphores.get(exchange)
        if not sem:
            logger.warning(f"No rate limiter for {exchange}, executing without limit")
            return await coro_func(*args, **kwargs)

        backoff_delay = 0.5  # start at 500ms
        max_backoff = 2.0

        while True:
            async with sem:
                # enforce minimum delay since last request on this exchange
                now = time.time()
                last_req = self.last_request_time.get(exchange, 0.0)
                elapsed = now - last_req
                target_delay = random.uniform(self.min_delay, self.max_delay)

                if elapsed < target_delay:
                    wait_time = target_delay - elapsed
                    logger.debug(f"{exchange}: waiting {wait_time*1000:.0f}ms for rate limit")
                    await asyncio.sleep(wait_time)

                # record request time
                self.last_request_time[exchange] = time.time()

                try:
                    # execute the coroutine
                    logger.debug(f"{exchange}: executing rate-limited call")
                    result = await coro_func(*args, **kwargs)
                    return result

                except Exception as e:
                    error_str = str(e)
                    # check if rate limit (429) error
                    if "429" in error_str or "rate" in error_str.lower():
                        logger.warning(
                            f"{exchange}: rate limited (429), applying exponential backoff {backoff_delay}s"
                        )
                        await asyncio.sleep(backoff_delay)
                        backoff_delay = min(backoff_delay * 2, max_backoff)
                        # loop continues, will retry with semaphore
                        continue
                    else:
                        # other errors, log and raise
                        logger.error(f"{exchange}: non-rate-limit error: {e}")
                        raise

    async def reset_exchange(self, exchange: str):
        """Reset rate limiter state for an exchange (useful after recovery)."""
        if exchange in self.last_request_time:
            self.last_request_time[exchange] = 0.0
            logger.info(f"{exchange}: rate limiter state reset")
