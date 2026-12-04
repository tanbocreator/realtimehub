# tests/test_redis_pool.py
# W2 Day1：验证共享连接池的生命周期：未初始化→None；
# init 创建（URL 来自 config）；close 释放。
import asyncio

from app.core import config, redis as redis_module


class FakePool:
    """假的 Redis 连接池，记录是否被关闭。"""

    def __init__(self):
        self.closed = False

    async def aclose(self):
        self.closed = True


def test_get_redis_pool_returns_none_before_init():
    """没初始化时，get 返回 None（调用方需判空）。"""
    assert redis_module.get_redis_pool() is None


def test_init_creates_shared_pool(monkeypatch):
    """init 用 config 里的地址创建池，并且全局只此一份。"""
    captured = {}

    async def fake_from_url(url, **kwargs):
        captured["url"] = url
        captured["kwargs"] = kwargs
        return FakePool()

    monkeypatch.setattr(redis_module.aioredis, "from_url", fake_from_url)
    monkeypatch.setattr(config, "REDIS_HOST", "fakehost")
    monkeypatch.setattr(config, "REDIS_PORT", 1234)

    asyncio.run(redis_module.init_redis_pool())

    pool = redis_module.get_redis_pool()
    assert isinstance(pool, FakePool)
    assert captured["url"] == "redis://fakehost:1234"
    # max_connections 等参数来自连接池实现，这里只断言关键 kwargs
    assert captured["kwargs"]["decode_responses"] is True


def test_close_releases_pool(monkeypatch):
    """close 后池被关闭（aclose 被调用），get 重新返回 None。"""
    created = {}

    async def fake_from_url(url, **kwargs):
        pool = FakePool()
        created["pool"] = pool
        return pool

    monkeypatch.setattr(redis_module.aioredis, "from_url", fake_from_url)

    asyncio.run(redis_module.init_redis_pool())
    asyncio.run(redis_module.close_redis_pool())

    assert created["pool"].closed is True
    assert redis_module.get_redis_pool() is None
