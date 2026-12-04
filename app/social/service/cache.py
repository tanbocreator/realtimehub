"""商铺详情缓存（Cache Aside）。"""
import json

from app.social.models import Shop

CACHE_TTL = 3600   # 基础 TTL（Task 4 改为随机）
NULL_TTL = 60      # 防穿透：不存在的 id 也缓存空值 60 秒


async def get_shop_detail(shop_id: int, db, redis) -> dict | None:
    """读缓存；miss 则回源数据库并写缓存；不存在则缓存空值（防穿透）。"""
    key = f"shop:cache:{shop_id}"
    cached = await redis.get(key)
    if cached is not None:
        # 防穿透：空串 = "数据库里确实没有这条记录"（空值缓存命中）
        if cached == "":
            return None
        return json.loads(cached)

    shop = await db.get(Shop, shop_id)
    if shop is None:
        # 防穿透：把"不存在"也缓存起来（短 TTL 60s），避免重复打数据库
        await redis.set(key, "", ex=NULL_TTL)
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
