#!/usr/bin/env python
"""Start live arbitrage scanner with proper path handling."""

import sys
import os

# Add current directory to Python path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# Import and run the scanner
from src.scanner.ws_feed_wiring import main
import asyncio

if __name__ == '__main__':
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\n✓ Scanner stopped by user")
    except Exception as e:
        print(f"✗ Error: {e}")
        raise
