"""
Watchdog - Monitors system health and restarts if needed
"""

import asyncio
import logging
from typing import Optional, Callable
from datetime import datetime, timedelta

logger = logging.getLogger(__name__)

class Watchdog:
    def __init__(self, config, notifier=None):
        """
        Initialize watchdog
        
        Args:
            config: Configuration dict
            notifier: Notifier instance for alerts
        """
        self.config = config
        self.notifier = notifier
        self.heartbeat_interval = 30  # seconds
        self.max_no_heartbeat = 90  # seconds before restart
        self.last_heartbeat = datetime.now()
        self.is_running = False
        self.restart_callback = None
        self.restart_count = 0
        self.max_restarts = 3  # Max auto-restarts before manual intervention
        
    def heartbeat(self):
        """Record heartbeat from monitored system"""
        self.last_heartbeat = datetime.now()
        logger.debug(f"[Watchdog] Heartbeat at {self.last_heartbeat.isoformat()}")
    
    async def start(self, restart_callback: Optional[Callable] = None):
        """
        Start watchdog monitoring
        
        Args:
            restart_callback: Async function to call for restart
        """
        self.is_running = True
        self.restart_callback = restart_callback
        logger.info(f"[Watchdog] Started - checking every {self.heartbeat_interval}s")
        
        while self.is_running:
            await asyncio.sleep(self.heartbeat_interval)
            await self._check_health()
    
    async def _check_health(self):
        """Check system health"""
        now = datetime.now()
        time_since_heartbeat = (now - self.last_heartbeat).total_seconds()
        
        if time_since_heartbeat > self.max_no_heartbeat:
            logger.critical(f"[Watchdog] NO HEARTBEAT for {time_since_heartbeat:.0f}s - System appears stuck!")
            
            # Send alert
            if self.notifier:
                await self.notifier.send(
                    f"🚨 WATCHDOG ALERT 🚨\n\n"
                    f"No heartbeat for {time_since_heartbeat:.0f}s\n"
                    f"Last heartbeat: {self.last_heartbeat.isoformat()}\n"
                    f"System appears stuck or crashed",
                    level="critical"
                )
            
            # Attempt restart if callback provided
            if self.restart_callback and self.restart_count < self.max_restarts:
                logger.warning(f"[Watchdog] Attempting auto-restart (attempt {self.restart_count + 1}/{self.max_restarts})")
                try:
                    await self.restart_callback()
                    self.restart_count += 1
                    self.heartbeat()  # Reset heartbeat after restart
                except Exception as e:
                    logger.error(f"[Watchdog] Restart failed: {e}")
            else:
                if self.restart_count >= self.max_restarts:
                    logger.critical(f"[Watchdog] Max restarts reached - MANUAL INTERVENTION REQUIRED")
                    if self.notifier:
                        await self.notifier.send(
                            f"🚨 CRITICAL: MAX RESTARTS REACHED 🚨\n\n"
                            f"System has restarted {self.restart_count} times\n"
                            f"Manual intervention required",
                            level="critical"
                        )
                    self.is_running = False
        else:
            logger.debug(f"[Watchdog] Health check OK ({time_since_heartbeat:.0f}s since last heartbeat)")
    
    def stop(self):
        """Stop watchdog"""
        self.is_running = False
        logger.info("[Watchdog] Stopped")
    
    def reset_restart_count(self):
        """Reset restart counter (after manual intervention)"""
        self.restart_count = 0
        logger.info("[Watchdog] Restart counter reset")
    
    def get_status(self) -> dict:
        """Get watchdog status"""
        now = datetime.now()
        time_since_heartbeat = (now - self.last_heartbeat).total_seconds()
        
        return {
            'running': self.is_running,
            'last_heartbeat': self.last_heartbeat.isoformat(),
            'time_since_heartbeat_sec': time_since_heartbeat,
            'healthy': time_since_heartbeat < self.max_no_heartbeat,
            'restart_count': self.restart_count,
            'max_restarts': self.max_restarts
        }

