"""Redis 连接工具（原样搬自 chat.py 的 get_redis_pool，行为不变）。"""
from redis import asyncio as aioredis

from app.core import config


async def get_redis_pool():
    """按当前配置创建一个 Redis 连接。

    注意：这是"每次调用新建连接"的历史实现（原样搬来，不改逻辑）。
    """
    # TODO(W2): 每次调用都会新建连接（连接泄漏/性能问题），
    # W2 会改成应用启动时建一次、全局复用（lifespan 管理）。
    try:
        redis_url = f"redis://{config.REDIS_HOST}:{config.REDIS_PORT}"
        pool = await aioredis.from_url(
            redis_url,
            encoding="utf-8",
            decode_responses=True,
        )
        return pool
    except ConnectionRefusedError:
        print("cannot connect to redis on:", config.REDIS_HOST, config.REDIS_PORT)
        return None
