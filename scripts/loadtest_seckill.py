"""W7 Day1：秒杀 HTTP 压测（每个用户一单，测接口侧吞吐与延迟）。

用法（仓库根目录）：
    .venv/bin/python scripts/loadtest_seckill.py \
      --config /tmp/realtimehub_loadtest.json --base-url http://127.0.0.1:9080

说明：300 个 token 对应 300 个独立用户；全部请求打完后，
后台 order-consumer 会继续异步落库（落库不属于接口延迟）。
"""
import argparse
import asyncio
import json
import time
from pathlib import Path

import httpx

CONCURRENCY = 50   # 同时处理中的请求数（连接数保护）


def _p95(values: list[float]) -> float:
    """排序后取 95% 位置的值。"""
    s = sorted(values)
    return s[min(len(s) - 1, int(round(0.95 * (len(s) - 1))))]


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", default="/tmp/realtimehub_loadtest.json")
    parser.add_argument("--base-url", default="http://127.0.0.1:9080")
    args = parser.parse_args()
    cfg = json.loads(Path(args.config).read_text(encoding="utf-8"))

    sem = asyncio.Semaphore(CONCURRENCY)
    latencies: list[float] = []
    counters = {"ok": 0, "sold_out": 0, "already_bought": 0, "error": 0}

    async with httpx.AsyncClient(base_url=args.base_url, timeout=15) as client:
        async def one(token: str):
            async with sem:
                t0 = time.perf_counter()
                try:
                    resp = await client.post(
                        f"/api/v1/vouchers/seckill/{cfg['voucher_id']}",
                        headers={"Authorization": f"Bearer {token}"},
                    )
                    if resp.status_code == 200:
                        counters["ok"] += 1
                    elif resp.status_code == 410:
                        counters["sold_out"] += 1
                    elif resp.status_code == 409:
                        counters["already_bought"] += 1
                    else:
                        counters["error"] += 1
                except Exception:
                    counters["error"] += 1
                finally:
                    latencies.append((time.perf_counter() - t0) * 1000)

        wall0 = time.perf_counter()
        await asyncio.gather(*(one(t) for t in cfg["tokens"]))
        wall = time.perf_counter() - wall0

    total = len(cfg["tokens"])
    print(
        json.dumps(
            {
                "total": total,
                "ok": counters["ok"],
                "sold_out": counters["sold_out"],
                "already_bought": counters["already_bought"],
                "error": counters["error"],
                "avg_ms": round(sum(latencies) / len(latencies), 2),
                "p95_ms": round(_p95(latencies), 2),
                "wall_s": round(wall, 2),
                "qps": round(total / wall, 1),
            }
        )
    )


if __name__ == "__main__":
    asyncio.run(main())
