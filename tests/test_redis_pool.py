# tests/test_redis_pool.py
# 单元测试：不依赖真实 Redis，用 fake from_url 捕获参数
import asyncio

from app.core import config, redis as redis_module


class FakePool:
    """假的 Redis 连接对象，仅用于断言返回类型。"""


def test_get_redis_pool_uses_config(monkeypatch):
    captured = {}

    async def fake_from_url(url, **kwargs):
        captured["url"] = url
        captured["kwargs"] = kwargs
        return FakePool()

    # 替换 redis.asyncio.from_url，断言 URL 由 config 拼出、参数原样传递
    monkeypatch.setattr(redis_module.aioredis, "from_url", fake_from_url)
    monkeypatch.setattr(config, "REDIS_HOST", "fakehost")
    monkeypatch.setattr(config, "REDIS_PORT", 1234)

    pool = asyncio.run(redis_module.get_redis_pool())

    assert isinstance(pool, FakePool)
    assert captured["url"] == "redis://fakehost:1234"
    assert captured["kwargs"] == {"encoding": "utf-8", "decode_responses": True}


def test_get_redis_pool_returns_none_on_connection_refused(monkeypatch):
    async def fake_from_url(url, **kwargs):
        raise ConnectionRefusedError()

    monkeypatch.setattr(redis_module.aioredis, "from_url", fake_from_url)

    assert asyncio.run(redis_module.get_redis_pool()) is None
