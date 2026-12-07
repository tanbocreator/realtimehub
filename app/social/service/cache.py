"""商铺详情缓存（Cache Aside）。"""
import asyncio
import json
import random

from app.core.lock import acquire_lock, release_lock
from app.social.models import Shop

NULL_TTL = 60               # 防穿透：不存在的 id 缓存空值 60 秒
LOCK_TTL = 10               # 防击穿：重建互斥锁 10 秒
LOCK_RETRY_INTERVAL = 0.05  # 未抢到锁：重试间隔 50ms
LOCK_RETRY_TIMEOUT = 9.0    # 未抢到锁：最长等待 9 秒（接近锁 TTL，慢回源时也不会集体降级）


def _cache_ttl() -> int:
    """防雪崩：TTL = 3600 + 随机(0,300) 秒，打散过期时间。"""
    return 3600 + random.randint(0, 300)


async def get_shop_detail(shop_id: int, db, redis) -> dict | None:
    """读缓存；miss 时用互斥锁保护"回源+重建"，其余请求等待缓存就绪。"""
    key = f"shop:cache:{shop_id}"
    cached = await redis.get(key)
    if cached is not None:
        return _decode(cached)

    # ---------- 防击穿：抢重建锁 ----------
    lock_key = f"shop:lock:{shop_id}"
    token = await acquire_lock(redis, lock_key, LOCK_TTL)
    got_lock = token is not None

    if got_lock:
        # 抢到锁：由我回源并重建缓存
        try:
            return await _rebuild_cache(shop_id, db, redis, key)
        finally:
            # 只释放自己的锁（Lua 原子比较删除，W6 由 core.lock 提供）
            await release_lock(redis, lock_key, token)

    # 没抢到锁：等待对方重建完成 → 每 50ms 重读缓存，最长 9 秒（LOCK_RETRY_TIMEOUT）
    waited = 0.0
    while waited < LOCK_RETRY_TIMEOUT:
        await asyncio.sleep(LOCK_RETRY_INTERVAL)
        waited += LOCK_RETRY_INTERVAL
        cached = await redis.get(key)
        if cached is not None:
            return _decode(cached)

    # 降级：等待超时 → 直接查库返回，但【不写缓存】
    # （避免多个降级请求各自重建，重复打数据库）
    return await _load_shop(shop_id, db)


def _decode(cached: str) -> dict | None:
    """缓存值解码：空串表示"不存在"（空值缓存命中）。"""
    if cached == "":
        return None
    return json.loads(cached)


async def _load_shop(shop_id: int, db) -> dict | None:
    """回源数据库，返回详情 dict（不存在返回 None）。"""
    shop = await db.get(Shop, shop_id)
    if shop is None:
        return None
    return {
        "id": shop.id,
        "name": shop.name,
        "type_id": shop.type_id,
        "address": shop.address,
        "x": shop.x,
        "y": shop.y,
    }


async def _rebuild_cache(shop_id: int, db, redis, key: str) -> dict | None:
    """回源并写缓存；不存在则写空值缓存（防穿透）。"""
    data = await _load_shop(shop_id, db)
    if data is None:
        await redis.set(key, "", ex=NULL_TTL)
        return None
    await redis.set(key, json.dumps(data), ex=_cache_ttl())   # 防雪崩：随机 TTL
    return data
