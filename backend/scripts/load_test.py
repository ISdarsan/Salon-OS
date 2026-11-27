"""Measured load test of the read endpoints against the LOCAL demo stack (`scripts/dev.ps1 start`). Local only.

It signs in as the demo Admin through the stand-in identity provider, finds every parameterless list/summary GET of the organization in
the API's own OpenAPI document, calls each once (the "warm-up", which also records anything that is not a 200), then drives the working
ones with N concurrent clients for a fixed time and prints, per endpoint and overall, the request count, errors, p50, p95 and the
slowest response. It also checks that every list refuses or caps an absurd `limit` (pagination is bounded).

    backend\\.venv\\Scripts\\python.exe backend\\scripts\\load_test.py [--clients 8] [--seconds 30] [--json out.json]

Refuses to run against anything but 127.0.0.1. It sends synthetic demo data only and writes nothing (GET requests only).
"""

from __future__ import annotations

import argparse
import itertools
import json
import statistics
import threading
import time
from typing import Any
from urllib.parse import urlparse

import httpx2 as httpx

API = "http://127.0.0.1:8010"
IDP = "http://127.0.0.1:54409"


def local_only(url: str) -> None:
    if urlparse(url).hostname != "127.0.0.1":
        raise SystemExit(f"Refused: {url} is not this computer.")


def pct(values: list[float], q: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(round(q * (len(ordered) - 1))))]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--clients", type=int, default=8)
    parser.add_argument("--seconds", type=int, default=30)
    parser.add_argument("--json")
    args = parser.parse_args()
    for url in (API, IDP):
        local_only(url)

    session = httpx.get(f"{IDP}/dev/session", params={"account": "admin"}, timeout=10).json()
    token = session["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    me = httpx.get(f"{API}/api/v1/me", headers=headers, timeout=10).json()
    org = (me.get("organizations") or [{}])[0].get("id") or me.get("organization_id")
    if not org:
        org = httpx.get(f"{API}/api/v1/organizations", headers=headers, timeout=10).json()[0]["id"]
    spec = httpx.get(f"{API}/openapi.json", timeout=20).json()

    targets: list[str] = []
    list_targets: list[str] = []
    for path, item in spec["paths"].items():
        op = item.get("get")
        if not op or "{organization_id}" not in path:
            continue
        rest = path.replace("{organization_id}", "")
        if "{" in rest:
            continue  # needs another id
        params = op.get("parameters", [])
        if any(p.get("required") and p["in"] == "query" for p in params):
            continue
        real = path.replace("{organization_id}", org)
        targets.append(real)
        if any(p["name"] == "limit" for p in params):
            list_targets.append(real)

    base = httpx.Client(base_url=API, headers=headers, timeout=60)
    working: list[str] = []
    not_ok: dict[str, int] = {}
    for path in targets:
        status = base.get(path).status_code
        if status == 200:
            working.append(path)
        else:
            not_ok[path] = status

    # pagination is bounded: an absurd limit is refused (422) or capped, never honoured
    unbounded: list[str] = []
    for path in list_targets:
        response = base.get(path, params={"limit": 1_000_000})
        if response.status_code == 200:
            body = response.json()
            rows = body.get("items") if isinstance(body, dict) else body
            if isinstance(rows, list) and len(rows) > 1000:
                unbounded.append(path)

    latencies: dict[str, list[float]] = {p: [] for p in working}
    errors: dict[str, int] = {p: 0 for p in working}
    lock = threading.Lock()
    stop = time.monotonic() + args.seconds
    cycle = itertools.cycle(working)

    def client(index: int) -> None:
        mine = httpx.Client(base_url=API, headers=headers, timeout=60)
        while time.monotonic() < stop:
            with lock:
                path = next(cycle)
            began = time.perf_counter()
            try:
                status = mine.get(path).status_code
            except Exception:  # noqa: BLE001 - a transport failure counts as an error
                status = 599
            took = (time.perf_counter() - began) * 1000
            with lock:
                latencies[path].append(took)
                if status != 200:
                    errors[path] += 1

    began_all = time.monotonic()
    threads = [threading.Thread(target=client, args=(i,)) for i in range(args.clients)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    elapsed = time.monotonic() - began_all

    rows: list[dict[str, Any]] = []
    for path in working:
        values = latencies[path]
        rows.append(
            {
                "path": path.replace(org, "{org}"),
                "requests": len(values),
                "errors": errors[path],
                "p50_ms": round(statistics.median(values), 1) if values else 0,
                "p95_ms": round(pct(values, 0.95), 1),
                "max_ms": round(max(values), 1) if values else 0,
            }
        )
    everything = [v for vals in latencies.values() for v in vals]
    summary = {
        "clients": args.clients,
        "seconds": round(elapsed, 1),
        "endpoints_measured": len(working),
        "endpoints_not_200_at_warmup": {k.replace(org, "{org}"): v for k, v in not_ok.items()},
        "requests": len(everything),
        "requests_per_second": round(len(everything) / elapsed, 1),
        "errors": sum(errors.values()),
        "p50_ms": round(statistics.median(everything), 1) if everything else 0,
        "p95_ms": round(pct(everything, 0.95), 1),
        "p99_ms": round(pct(everything, 0.99), 1),
        "unbounded_limit": unbounded,
    }
    print(json.dumps(summary, indent=2))
    print("\nslowest endpoints by p95:")
    for row in sorted(rows, key=lambda r: r["p95_ms"], reverse=True)[:12]:
        print(
            f"  p95 {row['p95_ms']:>8} ms  p50 {row['p50_ms']:>7}  max {row['max_ms']:>8}  n={row['requests']:<5} err={row['errors']}  {row['path']}"
        )
    if args.json:
        with open(args.json, "w", encoding="utf-8") as handle:
            json.dump({"summary": summary, "endpoints": rows}, handle, indent=2)


if __name__ == "__main__":
    main()
