"""W6 Day4：同步 vs 异步下单延迟基准（信号量限制并发连接数）。

用法（仓库根目录，需 Redis/MySQL 已启动）：
    .venv/bin/python -m scripts.bench_seckill [N]     # 默认 N=1000

对比两个场景（各自独立的券和用户）：
- 同步版 seckill_sync：Lua 闸门 + 乐观锁写 MySQL（完整下单链路）
- 异步版 seckill_async：Lua 闸门 + XADD 入队即返回（落库由 order-consumer 后台消化）

注意：这里只测"接口侧"延迟。异步版的事件会被运行中的 consumer 容器异步消费，
那部分开销不计入接口延迟——这正是削峰的意义。
"""
import asyncio
import sys
import time
import uuid
from datetime import datetime, timedelta

from redis import asyncio as aioredis

from app.auth.models import User
from app.core.config import REDIS_HOST, REDIS_PORT
from app.core.security import hash_password
from app.db.base import AsyncSessionLocal, engine
from app.seckill.models import SeckillVoucher, Voucher
from app.seckill.service import (
    AlreadyBought,
    SoldOut,
    seckill_async,
    seckill_sync,
)

N = int(sys.argv[1]) if len(sys.argv) > 1 else 1000
CONCURRENCY = 50


def _p95(values: list[float]) -> float:
    """P95：排序后取 95% 位置的值。"""
    s = sorted(values)
    return s[min(len(s) - 1, int(round(0.95 * (len(s) - 1))))]


async def _create_users(batch: int) -> list[int]:
    """批量建用户（复用同一个密码哈希，基准不经过鉴权，避免 bcrypt 拖慢准备阶段）。"""
    pw = hash_password("x")
    async with AsyncSessionLocal() as db:
        users = [
            User(
                phone="13" + str(uuid.uuid4().int)[:9],
                password_hash=pw,
                nickname="b" + uuid.uuid4().hex[:6],
            )
            for _ in range(batch)
        ]
        db.add_all(users)
        await db.commit()
        return [u.id for u in users]


async def _create_voucher(stock: int) -> int:
    """建一张库存充足的演示券（UTC 活动窗口）。"""
    async with AsyncSessionLocal() as db:
        v = Voucher(
            shop_id=1,
            title="基准券" + uuid.uuid4().hex[:6],
            price=1,
            stock=stock,
            type=1,
        )
        db.add(v)
        await db.commit()
        await db.refresh(v)
        now = datetime.utcnow()
        db.add(
            SeckillVoucher(
                voucher_id=v.id,
                begin_time=now - timedelta(hours=1),
                end_time=now + timedelta(hours=1),
            )
        )
        await db.commit()
        return v.id


async def _run_scenario(name, fn, vid, uids, redis):
    """并发跑一个场景，打印 avg / P95 / max / 总耗时。"""
    sem = asyncio.Semaphore(CONCURRENCY)
    latencies: list[float] = []
    counters = {"ok": 0, "sold": 0, "dup": 0, "error": 0}

    async def one(uid: int):
        async with sem:  # 限制同时处理中的请求数（连接数保护）
            t0 = time.perf_counter()
            try:
                async with AsyncSessionLocal() as db:
                    await fn(vid, uid, db, redis)
                counters["ok"] += 1
            except SoldOut:
                counters["sold"] += 1
            except AlreadyBought:
                counters["dup"] += 1
            except Exception as exc:  # 仅打印，不中断基准
                counters["error"] += 1
                print("error:", type(exc).__name__, exc)
            latencies.append((time.perf_counter() - t0) * 1000)

    wall0 = time.perf_counter()
    await asyncio.gather(*(one(uid) for uid in uids))
    wall = time.perf_counter() - wall0

    avg = sum(latencies) / len(latencies)
    print(
        f"[{name}] N={len(uids)} 并发={CONCURRENCY} "
        f"成功={counters['ok']} 售罄={counters['sold']} "
        f"重复={counters['dup']} 错误={counters['error']}"
    )
    print(
        f"         avg={avg:.2f}ms  P95={_p95(latencies):.2f}ms  "
        f"max={max(latencies):.1f}ms  总耗时={wall:.2f}s"
    )
    return avg, _p95(latencies)


async def main():
    redis = aioredis.from_url(
        f"redis://{REDIS_HOST}:{REDIS_PORT}", encoding="utf-8", decode_responses=True
    )
    try:
        print(f"准备 {N} 用户 ×2 场景 + 2 张券（stock={N}）...")
        uids_sync = await _create_users(N)
        uids_async = await _create_users(N)
        vid_sync = await _create_voucher(stock=N)
        vid_async = await _create_voucher(stock=N)

        await redis.set(f"seckill:stock:{vid_sync}", N)
        await redis.delete(f"seckill:order:{vid_sync}")
        await redis.set(f"seckill:stock:{vid_async}", N)
        await redis.delete(f"seckill:order:{vid_async}")

        print(f"\n=== 场景 1：同步下单（Lua 闸门 + MySQL 事务落库）===")
        await _run_scenario("sync", seckill_sync, vid_sync, uids_sync, redis)

        print(f"\n=== 场景 2：异步下单（Lua 闸门 + XADD 即返回）===")
        await _run_scenario("async", seckill_async, vid_async, uids_async, redis)

        print(
            "\n说明：异步版事件由 order-consumer 在后台异步落库，"
            "其数据库写入开销不在上述接口延迟内（削峰收益）。"
        )
    finally:
        await redis.aclose()
        await engine.dispose()  # 关闭全局引擎连接，避免事件循环关闭后的清理噪音


if __name__ == "__main__":
    asyncio.run(main())
