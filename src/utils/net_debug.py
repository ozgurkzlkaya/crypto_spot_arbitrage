import logging
import os
import ssl
import sys


def dump_net_env(logger: logging.Logger) -> None:
    logger.info("Python: %s", sys.version.replace("\n", " "))
    logger.info("OpenSSL: %s", ssl.OPENSSL_VERSION)
    for key in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY"):
        value = os.environ.get(key)
        logger.info("ENV %s=%s", key, value if value is not None else "unset")


def clear_proxy_env() -> None:
    for key in ("HTTP_PROXY", "http_proxy", "HTTPS_PROXY", "https_proxy", "ALL_PROXY", "all_proxy"):
        if key in os.environ:
            os.environ.pop(key, None)
    no_proxy = "binance.com,bybit.com,kucoin.com"
    os.environ["NO_PROXY"] = no_proxy
    os.environ["no_proxy"] = no_proxy
