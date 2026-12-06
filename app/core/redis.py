"""Redis 连接池（W2 Day1：启动建一次、全局复用，修复 W1 遗留 TODO）。

- init_redis_pool(): 应用启动（lifespan）时调用一次，创建全局连接池
- get_redis_pool():  同步函数，返回共享连接池（未初始化时返回 None）
- close_redis_pool(): 应用关闭时调用，释放连接池

注意：调用方拿到池后**不要**自己 aclose——池是全局共享的，
关闭后所有连接都会失效。
"""
from redis import asyncio as aioredis

from app.core import config

# 全局唯一连接池（模块级单例）
_pool = None


async def init_redis_pool() -> None:
    """创建全局 Redis 连接池（应用启动时调用一次）。"""
    global _pool
    redis_url = f"redis://{config.REDIS_HOST}:{config.REDIS_PORT}"
    _pool = await aioredis.from_url(
        redis_url,
        encoding="utf-8",
        decode_responses=True,
        max_connections=config.REDIS_MAX_CONNECTIONS,
    )
    print("Connected to Redis on ", config.REDIS_HOST, config.REDIS_PORT)


async def close_redis_pool() -> None:
    """关闭全局连接池（应用关闭时调用）。"""
    global _pool
    if _pool is not None:
        await _pool.aclose()
        _pool = None
        print("closed connection Redis on ", config.REDIS_HOST, config.REDIS_PORT)


def get_redis_pool():
    """返回共享连接池；未初始化时返回 None（调用方需判空）。"""
    return _pool
