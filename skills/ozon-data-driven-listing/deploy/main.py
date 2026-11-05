"""Cloud entry point for the Ozon workbench.

The publishing runtime injects PORT and requires the process to bind 0.0.0.0.
Run locally with:  python main.py   (or set NO_BROWSER=1 to skip opening a tab)
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from app.server import build_server  # noqa: E402


def main() -> None:
    host = os.getenv("HOST", "").strip() or "0.0.0.0"
    port = int(os.getenv("PORT", "8765"))
    server = build_server(host, port)
    print(f"Ozon workbench listening on http://{host}:{port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
