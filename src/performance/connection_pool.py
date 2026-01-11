"""
Connection Pool Manager
- HTTP connection pooling
- WebSocket connection management
- Connection reuse
"""

import asyncio
import logging
from typing import Dict, Any, Optional
import aiohttp
from datetime import datetime, timedelta

logger = logging.getLogger(__name__)

class ConnectionPool:
    """HTTP ve WebSocket connection pool yönetimi"""
    
    def __init__(self, config: Dict[str, Any]):
        self.config = config
        self.max_connections = config.get('performance', {}).get('max_connections', 100)
        self.connection_timeout = config.get('performance', {}).get('connection_timeout', 30)
        self.keepalive_timeout = config.get('performance', {}).get('keepalive_timeout', 60)
        
        # Connection pools per exchange
        self.http_sessions = {}
        self.ws_connections = {}
        
        # Connection stats
        self.connection_stats = {
            'total_created': 0,
            'total_reused': 0,
            'total_closed': 0,
            'active_connections': 0
        }
        
        logger.info("[ConnectionPool] Initialized")
        logger.info(f"  Max connections: {self.max_connections}")
        logger.info(f"  Connection timeout: {self.connection_timeout}s")
    
    async def get_http_session(self, exchange: str) -> aiohttp.ClientSession:
        """HTTP session al (pool'dan veya yeni oluştur)"""
        if exchange not in self.http_sessions or self.http_sessions[exchange].closed:
            # Yeni session oluştur
            connector = aiohttp.TCPConnector(
                limit=self.max_connections,
                limit_per_host=20,
                ttl_dns_cache=300,
                keepalive_timeout=self.keepalive_timeout
            )
            
            timeout = aiohttp.ClientTimeout(
                total=self.connection_timeout,
                connect=10,
                sock_read=20
            )
            
            session = aiohttp.ClientSession(
                connector=connector,
                timeout=timeout,
                headers={'User-Agent': 'ArbitrageBot/1.0'}
            )
            
            self.http_sessions[exchange] = session
            self.connection_stats['total_created'] += 1
            self.connection_stats['active_connections'] += 1
            
            logger.info(f"[ConnectionPool] New HTTP session created for {exchange}")
        else:
            self.connection_stats['total_reused'] += 1
        
        return self.http_sessions[exchange]
    
    async def close_http_session(self, exchange: str):
        """HTTP session kapat"""
        if exchange in self.http_sessions:
            await self.http_sessions[exchange].close()
            del self.http_sessions[exchange]
            self.connection_stats['total_closed'] += 1
            self.connection_stats['active_connections'] -= 1
            logger.info(f"[ConnectionPool] HTTP session closed for {exchange}")
    
    async def close_all_sessions(self):
        """Tüm session'ları kapat"""
        for exchange in list(self.http_sessions.keys()):
            await self.close_http_session(exchange)
        
        logger.info("[ConnectionPool] All sessions closed")
    
    def get_stats(self) -> Dict[str, Any]:
        """Connection pool istatistikleri"""
        return {
            'connection_stats': self.connection_stats.copy(),
            'active_sessions': len(self.http_sessions),
            'reuse_rate': (
                self.connection_stats['total_reused'] / 
                max(1, self.connection_stats['total_created'] + self.connection_stats['total_reused'])
            ) * 100
        }
