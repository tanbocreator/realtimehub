# 缓存服务基础测试：miss→回源→写缓存→hit 不再查库
import asyncio
import json

from redis import asyncio as aioredis

from app.social.service.cache import get_shop_detail


class FakeShop:
    """假 Shop 行对象（缓存服务只读取属性）。"""

    def __init__(self, id, name="测试商铺"):
        self.id = id
        self.name = name
        self.type_id = 1
        self.address = "测试路 1 号"
        self.x = 120.0
        self.y = 30.0


class FakeDb:
    """只实现 db.get(model, pk)，并计数。"""

    def __init__(self, shop=None):
        self.shop = shop
        self.calls = 0

    async def get(self, model, pk):
        self.calls += 1
        return self.shop if self.shop and self.shop.id == pk else None


def _redis_url():
    return "redis://127.0.0.1:6379/0"


async def _go_scenario(shop_id):
    """跑一次 miss→hit 场景，返回各处观测值。"""
    redis = aioredis.from_url(_redis_url(), decode_responses=True)
    await redis.delete(f"shop:cache:{shop_id}", f"shop:lock:{shop_id}")
    try:
        db = FakeDb(FakeShop(shop_id))
        first = await get_shop_detail(shop_id, db, redis)
        calls_after_first = db.calls
        second = await get_shop_detail(shop_id, db, redis)
        calls_after_second = db.calls
        cached = await redis.get(f"shop:cache:{shop_id}")
        return first, calls_after_first, second, calls_after_second, cached
    finally:
        await redis.delete(f"shop:cache:{shop_id}", f"shop:lock:{shop_id}")
        await redis.aclose()


def test_cache_miss_reads_db_and_writes_cache():
    first, calls_after_first, second, calls_after_second, cached = asyncio.run(
        _go_scenario(93001)
    )
    assert first["name"] == "测试商铺"
    assert calls_after_first == 1                       # 第一次回源
    assert json.loads(cached)["name"] == "测试商铺"      # 缓存已写入
    assert second["name"] == "测试商铺"
    assert calls_after_second == 1                      # 第二次命中缓存，不再查库
