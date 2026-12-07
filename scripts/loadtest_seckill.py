"""W8 Day1：秒杀 HTTP 压测（每个用户一单，测接口侧吞吐与延迟）。

用法（仓库根目录）：
    .venv/bin/python scripts/loadtest_seckill.py \
      --config /tmp/realtimehub_loadtest.json --base-url http://127.0.0.1:9080

口径：
- avg / P95 / QPS 只统计 HTTP 200（queued）的成功请求；
- 只要出现失败（409/410/401/500/连接异常），默认以退出码 1 结束，
  防止"其实全失败了但脚本仍显示成功"；确需容忍时加 --allow-partial。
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
    parser.add_argument(
        "--allow-partial",
        action="store_true",
        help="允许非 200 结果并仍以 0 退出（默认失败即退出 1）",
    )
    args = parser.parse_args()
    cfg = json.loads(Path(args.config).read_text(encoding="utf-8"))

    sem = asyncio.Semaphore(CONCURRENCY)
    ok_latencies: list[float] = []   # 只记录 200，避免失败请求污染延迟/QPS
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
                    elapsed = (time.perf_counter() - t0) * 1000
                    if resp.status_code == 200:
                        counters["ok"] += 1
                        ok_latencies.append(elapsed)
                    elif resp.status_code == 410:
                        counters["sold_out"] += 1
                    elif resp.status_code == 409:
                        counters["already_bought"] += 1
                    else:
                        counters["error"] += 1
                except Exception:
                    counters["error"] += 1

        wall0 = time.perf_counter()
        await asyncio.gather(*(one(t) for t in cfg["tokens"]))
        wall = time.perf_counter() - wall0

    total = len(cfg["tokens"])
    ok = counters["ok"]
    summary = {
        "total": total,
        "ok": ok,
        "sold_out": counters["sold_out"],
        "already_bought": counters["already_bought"],
        "error": counters["error"],
        "avg_ms": round(sum(ok_latencies) / ok, 2) if ok else None,
        "p95_ms": round(_p95(ok_latencies), 2) if ok else None,
        "wall_s": round(wall, 2),
        "qps": round(ok / wall, 1) if wall else 0.0,
    }
    print(json.dumps(summary))

    if not args.allow_partial and (ok != total or counters["error"] > 0):
        raise SystemExit(1)


if __name__ == "__main__":
    asyncio.run(main())
