"""Structured JSON logger for arbitrage opportunities.

Logs each opportunity to logs/opportunities.json with auto-rotation at 5000 entries.
Timestamps use timezone +03:00.
"""
import json
import logging
from pathlib import Path
from datetime import datetime, timezone, timedelta
from decimal import Decimal
from typing import Dict, Any, List

logger = logging.getLogger(__name__)

TZ_PLUS3 = timezone(timedelta(hours=3))


class OpportunityLogger:
    def __init__(self, log_dir: str = "logs", max_entries: int = 5000):
        """Initialize opportunity logger.

        Args:
            log_dir: directory to store opportunities.json (default: logs/)
            max_entries: max entries before rotation (default: 5000)
        """
        self.log_dir = Path(log_dir)
        self.log_dir.mkdir(exist_ok=True, parents=True)
        self.log_file = self.log_dir / "opportunities.json"
        self.max_entries = max_entries
        logger.info(f"OpportunityLogger initialized: {self.log_file} (max: {max_entries} entries)")

    def _load_entries(self) -> List[Dict[str, Any]]:
        """Load existing entries from JSON file."""
        if not self.log_file.exists():
            return []
        try:
            with self.log_file.open('r', encoding='utf-8') as f:
                data = json.load(f)
                return data if isinstance(data, list) else []
        except Exception as e:
            logger.warning(f"Error loading opportunities.json: {e}")
            return []

    def _save_entries(self, entries: List[Dict[str, Any]]) -> bool:
        """Save entries to JSON file."""
        try:
            with self.log_file.open('w', encoding='utf-8') as f:
                json.dump(entries, f, indent=2, ensure_ascii=False)
            return True
        except Exception as e:
            logger.error(f"Error saving opportunities.json: {e}")
            return False

    def _rotate_entries(self, entries: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Rotate entries when count exceeds max_entries.

        Backs up current file and keeps only the last max_entries/2 entries.
        """
        if len(entries) <= self.max_entries:
            return entries

        logger.info(
            f"Rotating opportunities.json: {len(entries)} entries > {self.max_entries} max"
        )

        # backup current file
        backup_count = 1
        while (self.log_dir / f"opportunities.{backup_count}.json").exists():
            backup_count += 1
        backup_file = self.log_dir / f"opportunities.{backup_count}.json"

        try:
            self.log_file.rename(backup_file)
            logger.info(f"Backed up to {backup_file}")
        except Exception as e:
            logger.warning(f"Backup failed: {e}")

        # keep only the newer half (to avoid unbounded growth)
        kept_count = self.max_entries // 2
        rotated = entries[-kept_count:]
        logger.info(f"Keeping {len(rotated)} most recent entries")

        return rotated

    def log_opportunity(self, op: Dict[str, Any]) -> bool:
        """Log a single opportunity.

        Args:
            op: opportunity dict with keys: symbol, base, buy_exchange, sell_exchange,
                gross_spread_pct, total_costs_pct, net_profit_pct, score, network, ...

        Returns:
            True if successful, False otherwise
        """
        try:
            # create log entry with timezone +03:00
            timestamp = datetime.now(tz=TZ_PLUS3).isoformat()

            entry = {
                'timestamp': timestamp,
                'symbol': str(op.get('symbol') or op.get('base', 'N/A')),
                'buyExchange': str(op.get('buy_exchange', 'N/A')),
                'sellExchange': str(op.get('sell_exchange', 'N/A')),
                'grossSpreadPct': float(op.get('gross_spread_pct') or 0),
                'totalCostsPct': float(op.get('total_costs_pct') or 0),
                'netProfitPct': float(op.get('net_profit_pct') or 0),
                'score': float(op.get('score') or 0),
                'network': str(op.get('network', 'N/A')),
            }

            # load existing entries
            entries = self._load_entries()

            # add new entry
            entries.append(entry)

            # rotate if needed
            entries = self._rotate_entries(entries)

            # save back to file
            if self._save_entries(entries):
                logger.debug(f"Logged opportunity: {entry['symbol']} {entry['buyExchange']}->{entry['sellExchange']}")
                return True
            else:
                return False

        except Exception as e:
            logger.error(f"Error logging opportunity: {e}")
            return False

    def log_batch(self, opportunities: List[Dict[str, Any]]) -> int:
        """Log multiple opportunities at once.

        Args:
            opportunities: list of opportunity dicts

        Returns:
            Number of successfully logged opportunities
        """
        logged = 0
        for op in opportunities:
            if self.log_opportunity(op):
                logged += 1
        return logged

    def get_recent_entries(self, limit: int = 100) -> List[Dict[str, Any]]:
        """Get the most recent N entries (for debugging/analysis)."""
        entries = self._load_entries()
        return entries[-limit:] if entries else []
