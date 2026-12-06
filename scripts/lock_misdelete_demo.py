"""W6 Day1：锁误删问题演示（时间线打印）。

用法（仓库根目录）：.venv/bin/python -m scripts.lock_misdelete_demo
"""
import asyncio
import time
import uuid

from redis import asyncio as aioredis

from app.core.config import REDIS_HOST, REDIS_PORT
from app.core.lock import acquire_lock, release_lock, release_lock_naive


def ts() -> str:
    return time.strftime("%H:%M:%S")


async def scenario(redis, key: str, release_fn, title: str) -> None:
    print(f"\n== {title} ==")
    token_a = await acquire_lock(redis, key, ttl_seconds=10)
    print(f"[{ts()}] A 加锁 token={token_a[:8]}…")
    await redis.pexpire(key, 50)                 # 模拟：A 的业务没跑完，锁先到期
    print(f"[{ts()}] A 的业务超时，锁自动过期（模拟）")
    await asyncio.sleep(0.1)
    token_b = await acquire_lock(redis, key, ttl_seconds=10)
    print(f"[{ts()}] B 加锁成功 token={token_b[:8]}…")
    await release_fn(redis, key, token_a)        # A 迟到的释放
    holder = await redis.get(key)
    if holder is None:
        print(f"[{ts()}] A 迟到释放 → 锁被直接删除，B 的锁没了！❌ 误删")
    else:
        print(f"[{ts()}] A 迟到释放 → Lua 比较不一致，B 的锁保留 ✅")
    await release_lock(redis, key, token_b)
    await redis.delete(key)


async def main() -> None:
    redis = await aioredis.from_url(
        f"redis://{REDIS_HOST}:{REDIS_PORT}", decode_responses=True
    )
    key = f"demo:lock:{uuid.uuid4().hex[:8]}"
    try:
        await scenario(redis, key, release_lock_naive, "第 1 版：直接 DEL（错误示范）")
        await scenario(redis, key, release_lock, "第 2 版：Lua 比较 token 再删（正确）")
    finally:
        await redis.aclose()


if __name__ == "__main__":
    asyncio.run(main())
