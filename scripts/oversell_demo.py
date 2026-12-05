"""W5 Day1：非原子下单演示——亲眼看到超卖。

纯 Redis 模拟"读库存 → 判断 → 扣减"（无原子性），100 并发后库存会变负。
用法（仓库根目录）：.venv/bin/python -m scripts.oversell_demo
"""
import asyncio
import uuid

from redis import asyncio as aioredis

from app.core.config import REDIS_HOST, REDIS_PORT

INITIAL_STOCK = 10
CONCURRENCY = 100


async def buy(redis, key):
    """非原子流程：GET → 判断 → DECR（两步之间可插入其他命令）。"""
    stock = int(await redis.get(key) or 0)
    await asyncio.sleep(0.001)   # 放大竞态窗口
    if stock > 0:
        await redis.decr(key)
        return True
    return False


async def main():
    redis = await aioredis.from_url(
        f"redis://{REDIS_HOST}:{REDIS_PORT}", decode_responses=True
    )
    key = f"demo:oversell:{uuid.uuid4().hex[:8]}"
    try:
        await redis.set(key, INITIAL_STOCK)
        results = await asyncio.gather(*[buy(redis, key) for _ in range(CONCURRENCY)])
        final = int(await redis.get(key))
        success = sum(1 for r in results if r)
        print(f"初始库存={INITIAL_STOCK} 并发={CONCURRENCY} 成功={success} 最终库存={final}")
        if final < 0 or success > INITIAL_STOCK:
            print("=> 发生超卖：卖出的券数超过了库存！")
        else:
            print("=> 本次未超卖（竞态未触发，可重跑）")
    finally:
        await redis.delete(key)
        await redis.aclose()


if __name__ == "__main__":
    asyncio.run(main())
