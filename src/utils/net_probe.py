import asyncio
import logging
import socket
import ssl
from typing import Dict, Optional


def probe_host(host: str, port: int, sni: Optional[str] = None, ipv4_only: bool = False) -> Dict[str, str]:
    info = {"host": host, "port": str(port), "status": "unknown"}
    addrs = []
    try:
        family = socket.AF_INET if ipv4_only else 0
        addrs = socket.getaddrinfo(host, port, family=family, type=socket.SOCK_STREAM)
        info["dns"] = ",".join({addr[4][0] for addr in addrs})
    except Exception as e:
        info["status"] = f"dns_error:{e}"
        return info

    sock = None
    try:
        sock = socket.create_connection((host, port), timeout=5)
        info["tcp"] = "ok"
    except Exception as e:
        info["status"] = f"tcp_error:{e}"
        return info

    try:
        ctx = ssl.create_default_context()
        ssock = ctx.wrap_socket(sock, server_hostname=sni or host)
        ssock.do_handshake()
        info["status"] = "tls_ok"
        info["tls_version"] = ssock.version() or ""
        cipher = ssock.cipher()
        if cipher:
            info["cipher"] = cipher[0]
        cert = ssock.getpeercert()
        if cert:
            subject = cert.get("subject", "")
            issuer = cert.get("issuer", "")
            info["cert_subject"] = str(subject)
            info["cert_issuer"] = str(issuer)
        ssock.close()
        return info
    except ssl.SSLError as e:
        info["status"] = f"tls_error:{e}"
        try:
            sock.close()
        except Exception:
            pass
        banner = b""
        http_resp = b""
        try:
            plain = socket.create_connection((host, port), timeout=3)
            plain.settimeout(1)
            try:
                banner = plain.recv(256)
            except Exception:
                banner = b""
            try:
                req = f"GET / HTTP/1.1\r\nHost: {host}\r\nUser-Agent: net-probe\r\nConnection: close\r\n\r\n".encode("ascii")
                plain.sendall(req)
                plain.settimeout(2)
                http_resp = plain.recv(512)
            except Exception:
                http_resp = b""
            plain.close()
        except Exception:
            pass
        if banner:
            info["raw_banner"] = repr(banner[:256])
            info["raw_banner_text"] = banner[:256].decode("latin-1", "replace")
        if http_resp:
            info["raw_http"] = repr(http_resp[:512])
            info["raw_http_text"] = http_resp[:512].decode("latin-1", "replace")
        return info
    finally:
        try:
            if sock:
                sock.close()
        except Exception:
            pass


async def run_preflight(logger: logging.Logger, ipv4_only: bool = False) -> None:
    targets = [
        ("stream.binance.com", 9443, None),
        ("stream.bybit.com", 443, None),
        ("api.kucoin.com", 443, None),
        ("ws-api.kucoin.com", 443, None),
    ]
    logger.info("Net preflight starting")
    for host, port, sni in targets:
        result = await asyncio.to_thread(probe_host, host, port, sni, ipv4_only)
        logger.info(
            "Net preflight %s:%s status=%s dns=%s tcp=%s tls=%s cipher=%s",
            host,
            port,
            result.get("status"),
            result.get("dns", ""),
            result.get("tcp", ""),
            result.get("tls_version", ""),
            result.get("cipher", ""),
        )
        if result.get("raw_banner"):
            logger.info("Net preflight %s:%s raw_banner=%s", host, port, result["raw_banner"])
            logger.info("Net preflight %s:%s raw_banner_text=%s", host, port, result["raw_banner_text"])
        if result.get("raw_http"):
            logger.info("Net preflight %s:%s raw_http=%s", host, port, result["raw_http"])
            logger.info("Net preflight %s:%s raw_http_text=%s", host, port, result["raw_http_text"])
    logger.info("Net preflight done")
