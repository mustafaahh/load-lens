import asyncio
import time
from typing import List

import httpx

from loadlens.metrics import percentile
from loadlens.traffic import offered_requests


async def run_load(scenario, base_url: str) -> dict:
    rng = __import__("random").Random(scenario.seed)
    duration = scenario.duration_s
    pattern = scenario.pattern
    params = scenario.pattern_params

    results = []
    per_second = []
    per_server = {}
    sem = asyncio.Semaphore(500)

    async def one_request(client: httpx.AsyncClient):
        async with sem:
            start = time.perf_counter()
            try:
                resp = await client.get(f"{base_url}/work", timeout=3.0)
                elapsed_ms = (time.perf_counter() - start) * 1000.0
                server = resp.headers.get("X-Server", "unknown")
                ok = resp.status_code < 500
                return {"latency_ms": elapsed_ms, "server": server, "ok": ok}
            except httpx.HTTPError:
                elapsed_ms = (time.perf_counter() - start) * 1000.0
                return {"latency_ms": elapsed_ms, "server": "unknown", "ok": False}

    async with httpx.AsyncClient() as client:
        for t in range(duration):
            count = offered_requests(pattern, params, t, rng)
            tasks = []
            for _ in range(count):
                tasks.append(asyncio.create_task(one_request(client)))
            second_results = await asyncio.gather(*tasks)
            results.extend(second_results)

            latencies = [r["latency_ms"] for r in second_results if r["ok"]]
            errors = sum(1 for r in second_results if not r["ok"])
            total = len(second_results) or 1
            p50 = percentile(latencies, 50) if latencies else 0.0
            p95 = percentile(latencies, 95) if latencies else 0.0
            p99 = percentile(latencies, 99) if latencies else 0.0
            per_second.append({
                "t": t,
                "offered_rps": count,
                "served_rps": len(latencies),
                "error_rate": errors / total,
                "p50_ms": p50,
                "p95_ms": p95,
                "p99_ms": p99,
            })

            for r in second_results:
                per_server[r["server"]] = per_server.get(r["server"], 0) + 1

    total_requests = len(results)
    total_errors = sum(1 for r in results if not r["ok"])
    latencies = [r["latency_ms"] for r in results if r["ok"]]

    per_server_share = {
        srv: (cnt / total_requests if total_requests else 0.0)
        for srv, cnt in per_server.items()
    }

    return {
        "total_requests": total_requests,
        "error_rate": (total_errors / total_requests) if total_requests else 0.0,
        "p50_ms": percentile(latencies, 50) if latencies else 0.0,
        "p95_ms": percentile(latencies, 95) if latencies else 0.0,
        "p99_ms": percentile(latencies, 99) if latencies else 0.0,
        "per_server": per_server_share,
        "per_second": per_second,
    }
