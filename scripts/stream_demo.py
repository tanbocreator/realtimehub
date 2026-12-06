"""W6 Day2：最小生产者(XADD) + 消费者组(XREADGROUP) 演示。

用法（仓库根目录）：.venv/bin/python -m scripts.stream_demo
"""
import asyncio
import uuid

from redis import asyncio as aioredis

from app.core.config import REDIS_HOST, REDIS_PORT


async def main() -> None:
    redis = await aioredis.from_url(
        f"redis://{REDIS_HOST}:{REDIS_PORT}", decode_responses=True
    )
    key = f"demo:orders:{uuid.uuid4().hex[:8]}"
    group = "g1"
    try:
        # 1) 建消费者组（0 = 从流头开始，MKSTREAM = 流不存在也建）
        await redis.xgroup_create(key, group, id="0", mkstream=True)
        print(f"[1] XGROUP CREATE {group} on {key}")

        # 2) 生产者写入 3 条
        for i in range(3):
            mid = await redis.xadd(key, {"order": f"o{i}"})
            print(f"[2] XADD 生产者写入 {mid}")

        # 3) 消费者 c1 用 > 读未投递的 2 条
        resp = await redis.xreadgroup(group, "c1", {key: ">"}, count=2)
        print(f"[3] 消费者 c1 读 2 条: {[(s, msgs) for s, msgs in resp]}")

        # 4) 未 ACK → Pending
        pending = await redis.xpending(key, group)
        print(f"[4] XPENDING（未 ACK）: {pending}")

        # 5) ACK 一条 → Pending 减一
        first_id = resp[0][1][0][0]
        await redis.xack(key, group, first_id)
        pending = await redis.xpending(key, group)
        print(f"[5] XACK {first_id} 后 XPENDING: {pending}")

        print("[6] 结论：不 ACK 的消息留在 Pending；ACK 后才算消费完成（至少一次投递）")
    finally:
        await redis.delete(key)
        await redis.aclose()


if __name__ == "__main__":
    asyncio.run(main())
