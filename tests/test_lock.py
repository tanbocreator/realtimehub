# W6 Day1：分布式锁 acquire/release 语义 + 误删复现
import asyncio
import uuid

from redis import asyncio as aioredis

from app.core.lock import acquire_lock, release_lock, release_lock_naive


def _redis():
    return aioredis.from_url("redis://127.0.0.1:6379/0", decode_responses=True)


def _key():
    return f"test:lock:{uuid.uuid4().hex[:8]}"


def test_acquire_and_second_acquire_fails():
    async def go():
        redis = _redis()
        key = _key()
        try:
            token = await acquire_lock(redis, key, ttl_seconds=10)
            assert token is not None
            assert await acquire_lock(redis, key, ttl_seconds=10) is None
            assert await release_lock(redis, key, token) is True
            assert await redis.get(key) is None
        finally:
            await redis.delete(key)
            await redis.aclose()

    asyncio.run(go())


def test_release_only_own_lock():
    async def go():
        redis = _redis()
        key = _key()
        try:
            token_a = await acquire_lock(redis, key, ttl_seconds=10)
            assert await release_lock(redis, key, "someone-else") is False
            assert await redis.get(key) == token_a       # 别人的锁未被删
            assert await release_lock(redis, key, token_a) is True
        finally:
            await redis.delete(key)
            await redis.aclose()

    asyncio.run(go())


def test_naive_release_deletes_others_lock():
    """误删复现：A 的锁过期 → B 拿锁 → A 用 naive 释放 → 把 B 的锁删了。"""

    async def go():
        redis = _redis()
        key = _key()
        try:
            token_a = await acquire_lock(redis, key, ttl_seconds=10)
            await redis.pexpire(key, 30)                 # 模拟 A 的锁即将过期
            await asyncio.sleep(0.05)
            token_b = await acquire_lock(redis, key, ttl_seconds=10)
            assert token_b is not None and token_b != token_a
            await release_lock_naive(redis, key, token_a)  # A 迟到的释放
            assert await redis.get(key) is None           # ← B 的锁被误删（错误行为被复现）
        finally:
            await redis.delete(key)
            await redis.aclose()

    asyncio.run(go())


def test_lua_release_preserves_others_lock_after_expiry():
    """正确版：同样的时序，A 迟到的 release_lock 不应删掉 B 的锁。"""

    async def go():
        redis = _redis()
        key = _key()
        try:
            token_a = await acquire_lock(redis, key, ttl_seconds=10)
            await redis.pexpire(key, 30)
            await asyncio.sleep(0.05)
            token_b = await acquire_lock(redis, key, ttl_seconds=10)
            assert await release_lock(redis, key, token_a) is False
            assert await redis.get(key) == token_b
        finally:
            await redis.delete(key)
            await redis.aclose()

    asyncio.run(go())
