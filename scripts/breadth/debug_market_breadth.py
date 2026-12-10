"""One-shot live market breadth snapshot, meant for debugging.

Start the HTTP server instead when you need the real request flow::

    uvicorn main:app --host 127.0.0.1 --port 8000

This script skips FastAPI on purpose, so a breakpoint inside
``app/services/market_service.py`` is hit right after launch:

    .venv\\Scripts\\python.exe scripts\\breadth\\debug_market_breadth.py

Remember the service caches for 30 seconds (``@lru_cache`` keyed by a time
bucket), so two runs within the same 30s window return the first result
without touching the network.
"""

import json
import sys
import traceback
from pathlib import Path

# Allow ``python scripts/breadth/debug_market_breadth.py`` from anywhere.
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from app.services.market_service import (  # noqa: E402
    get_historical_market_breadth,
    get_live_market_breadth,
)


def main(argv: list[str]) -> int:
    live = "--history" not in argv
    try:
        snapshot = get_live_market_breadth() if live else get_historical_market_breadth()
    except Exception:
        traceback.print_exc()
        return 1
    print(json.dumps(snapshot, ensure_ascii=False, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
