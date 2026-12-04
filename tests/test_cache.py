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


def test_missing_shop_caches_empty_string_and_skips_db():
    """不存在的 shop：首次回源查库，写入空串缓存；再次请求不再查库（防穿透）。"""

    async def go():
        redis = aioredis.from_url(_redis_url(), decode_responses=True)
        await redis.delete("shop:cache:93002", "shop:lock:93002")
        try:
            db = FakeDb(None)                       # 数据库里没有这条
            first = await get_shop_detail(93002, db, redis)
            assert first is None
            assert await redis.get("shop:cache:93002") == ""   # 空值缓存
            ttl = await redis.ttl("shop:cache:93002")
            assert 0 < ttl <= 60
            calls_after_first = db.calls
            second = await get_shop_detail(93002, db, redis)
            assert second is None
            assert db.calls == calls_after_first    # 第二次没查库
        finally:
            await redis.delete("shop:cache:93002", "shop:lock:93002")
            await redis.aclose()

    asyncio.run(go())


class SlowFakeDb(FakeDb):
    """回源慢 20ms：放大并发窗口，验证只有一个请求重建缓存。"""

    async def get(self, model, pk):
        await asyncio.sleep(0.02)
        return await super().get(model, pk)


def test_concurrent_misses_only_one_db_query():
    """20 个并发 miss：互斥锁保证数据库只被查 1 次，锁事后释放。"""

    async def go():
        redis = aioredis.from_url(_redis_url(), decode_responses=True)
        await redis.delete("shop:cache:93003", "shop:lock:93003")
        try:
            db = SlowFakeDb(FakeShop(93003))
            results = await asyncio.gather(
                *[get_shop_detail(93003, db, redis) for _ in range(20)]
            )
            assert all(r and r["id"] == 93003 for r in results)
            assert db.calls == 1                                # 互斥锁：只回源一次
            assert await redis.exists("shop:lock:93003") == 0   # 锁已释放
        finally:
            await redis.delete("shop:cache:93003", "shop:lock:93003")
            await redis.aclose()

    asyncio.run(go())


def test_cache_ttl_is_randomized():
    """正常缓存 TTL 应在 [3600, 3900] 区间（3600 + random(0,300)）。"""

    async def go():
        redis = aioredis.from_url(_redis_url(), decode_responses=True)
        ttls = []
        try:
            for i in range(5):
                sid = 94000 + i
                await redis.delete(f"shop:cache:{sid}", f"shop:lock:{sid}")
                db = FakeDb(FakeShop(sid))
                await get_shop_detail(sid, db, redis)
                ttls.append(await redis.ttl(f"shop:cache:{sid}"))
        finally:
            for i in range(5):
                sid = 94000 + i
                await redis.delete(f"shop:cache:{sid}", f"shop:lock:{sid}")
            await redis.aclose()
        assert all(3600 <= t <= 3900 for t in ttls)
        assert len(set(ttls)) > 1        # 5 个 TTL 不应全相同（随机生效）

    asyncio.run(go())


class VerySlowFakeDb(FakeDb):
    """回源 1.2 秒：超过 1 秒的旧等待上限，验证慢回源下仍然只查库一次。"""

    async def get(self, model, pk):
        await asyncio.sleep(1.2)
        return await super().get(model, pk)


def test_slow_source_beyond_one_second_still_single_flight():
    """回源 >1 秒时，等待方不应提前降级各自查库（spec：数据库只被查 1 次）。"""

    async def go():
        redis = aioredis.from_url(_redis_url(), decode_responses=True)
        await redis.delete("shop:cache:93004", "shop:lock:93004")
        try:
            db = VerySlowFakeDb(FakeShop(93004))
            results = await asyncio.gather(
                *[get_shop_detail(93004, db, redis) for _ in range(5)]
            )
            assert all(r and r["id"] == 93004 for r in results)
            assert db.calls == 1
        finally:
            await redis.delete("shop:cache:93004", "shop:lock:93004")
            await redis.aclose()

    asyncio.run(go())
