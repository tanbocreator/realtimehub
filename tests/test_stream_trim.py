# W6 Day5：Stream 安全裁剪——有 Pending 时不删；无 Pending 时按最后投递 ID 裁剪
import asyncio
import uuid

from redis import asyncio as aioredis

from app.seckill.order_consumer import trim_stream


def _redis():
    return aioredis.from_url("redis://127.0.0.1:6379/0", decode_responses=True)


def test_trim_only_when_no_pending():
    async def go():
        redis = _redis()
        key = "stream.trim.test." + uuid.uuid4().hex
        group = "g"
        try:
            await redis.xgroup_create(key, group, id="0", mkstream=True)
            await redis.xadd(key, {"n": "1"})
            await redis.xadd(key, {"n": "2"})
            await redis.xadd(key, {"n": "3"})

            # 只投递第一条（未 ACK）：存在 Pending，不允许裁剪
            resp = await redis.xreadgroup(group, "c", {key: ">"}, count=1)
            first_id = resp[0][1][0][0]
            assert await trim_stream(redis, key=key, group=group) == 0
            assert await redis.xlen(key) == 3

            # ACK 第一条，再读并 ACK 剩余两条 → Pending 清空后才能裁剪
            await redis.xack(key, group, first_id)
            resp = await redis.xreadgroup(group, "c", {key: ">"}, count=10)
            for eid, _fields in resp[0][1]:
                await redis.xack(key, group, eid)

            trimmed = await trim_stream(redis, key=key, group=group)
            assert trimmed == 2          # 删除已确认的 1、2，保留最后投递的 3
            assert await redis.xlen(key) == 1
        finally:
            await redis.delete(key)
            await redis.aclose()

    asyncio.run(go())
