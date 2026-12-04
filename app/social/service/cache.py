"""商铺详情缓存（Cache Aside 基础版）。"""
import json

from app.social.models import Shop

CACHE_TTL = 3600   # 基础 TTL（Task 4 改为随机）


async def get_shop_detail(shop_id: int, db, redis) -> dict | None:
    """读缓存；miss 则回源数据库并写缓存。"""
    key = f"shop:cache:{shop_id}"
    cached = await redis.get(key)
    if cached is not None:
        return json.loads(cached)

    shop = await db.get(Shop, shop_id)
    if shop is None:
        return None

    data = {
        "id": shop.id,
        "name": shop.name,
        "type_id": shop.type_id,
        "address": shop.address,
        "x": shop.x,
        "y": shop.y,
    }
    await redis.set(key, json.dumps(data), ex=CACHE_TTL)
    return data
