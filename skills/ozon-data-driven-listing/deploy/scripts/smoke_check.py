"""End-to-end smoke check for the Ozon workbench HTTP surface.

Run from the project root:
    python scripts/smoke_check.py

Starts the loopback server in-process, exercises the local (non-network)
endpoints, and prints a compact pass/fail table. Generation endpoints are
intentionally skipped: they require credentials and outbound network access.
"""

from __future__ import annotations

import http.client
import json
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.server import build_server  # noqa: E402


def main() -> int:
    server = build_server(port=0)
    host, port = server.server_address[0], server.server_address[1]
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()

    def call(method: str, path: str, payload: dict | None = None) -> tuple[int, str]:
        connection = http.client.HTTPConnection(host, port, timeout=15)
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
        headers = {"Content-Type": "application/json"} if body else {}
        try:
            connection.request(method, path, body=body, headers=headers)
            response = connection.getresponse()
            return response.status, response.read().decode("utf-8")
        finally:
            connection.close()

    checks: list[tuple[str, int, str]] = []

    status, raw = call("GET", "/api/health")
    checks.append(("health", status, raw.strip()))

    status, raw = call("GET", "/api/config")
    config = json.loads(raw) if status == 200 else {}
    checks.append(("config.providers", status, f"{len(config.get('providers', []))} 个提供方"))
    checks.append(("config.routing", status, json.dumps(config.get("routing", {}), ensure_ascii=False)))

    status, raw = call("POST", "/api/scan", {
        "rows": [
            {"candidate_id": "A", "candidate": "收纳箱", "source": "https://ozon.ru/p/1", "collected_at": "2026-09-10"},
            {"candidate_id": "A", "candidate": "收纳箱", "source": "https://ozon.ru/p/1", "collected_at": "2026-09-15"},
            {"candidate_id": "B", "candidate": "Складной нож", "source": "https://ozon.ru/p/2", "collected_at": "2026-09-11"},
        ],
        "market": "RU",
    })
    scan = json.loads(raw) if status == 200 else {}
    checks.append(("scan.counts", status, json.dumps(scan.get("counts", raw), ensure_ascii=False)))

    status, raw = call("POST", "/api/diagnose", {
        "market": "RU", "window": "2026-09-01/2026-09-07",
        "impressions": 5000, "clicks": 120, "cart_adds": 24,
        "orders": 6, "returns": 1, "ad_spend": 300, "ad_revenue": 900,
    })
    diag = json.loads(raw) if status == 200 else {}
    checks.append(("diagnose.symptoms", status, str([item["code"] for item in diag.get("symptoms", [])])))
    checks.append(("diagnose.experiments", status, f"{len(diag.get('experiments', []))} 条实验"))

    status, raw = call("POST", "/api/package", {
        "product": {"article": "SKU-1", "name": "收纳箱", "price_rub": 899, "brand": "MyBrand"},
        "draft": {
            "titles": ["Пластиковый контейнер для хранения вещей объёмом 30 литров с крышкой"],
            "description": "Контейнер для хранения вещей.",
            "rich_content": [],
            "keyword_map": [{"term": "контейнер"}],
        },
        "images": [{"role": "main", "name": "main.png"}],
    })
    pkg = json.loads(raw) if status == 200 else {}
    checks.append(("package.ready", status, str(pkg.get("ready_to_review", raw))))
    checks.append(("package.findings", status, f"{len(pkg.get('findings', []))} 项待确认"))

    status, raw = call("POST", "/api/nope", {})
    checks.append(("unknown route", status, raw.strip()))

    server.shutdown()
    server.server_close()

    width = max(len(name) for name, _, _ in checks)
    for name, code, detail in checks:
        print(f"{name.ljust(width)}  HTTP {code}  {detail}")

    failed = []
    for name, code, _ in checks:
        ok = code == 404 if name == "unknown route" else 200 <= code < 300
        if not ok:
            failed.append(name)
    print("-" * 60)
    print("OK" if not failed else "FAILED: " + ", ".join(failed))
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())
