"""
Arbitrage Trading System
A production-grade crypto arbitrage scanner for Binance, Bybit, and KuCoin
"""

__version__ = "1.0.0"
__author__ = "Arbitrage Team"

# Make src modules easily importable from root
import sys
from pathlib import Path

# Add project root to path for package imports
_root = Path(__file__).parent
if str(_root) not in sys.path:
    sys.path.insert(0, str(_root))
