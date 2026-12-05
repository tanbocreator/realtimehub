# W5 Day2/审查修复：Lua 脚本语义（对真实 Redis 执行）
import asyncio
import uuid
from pathlib import Path

from redis import asyncio as aioredis

LUA_PATH = Path(__file__).resolve().parents[1] / "app" / "seckill" / "lua" / "seckill.lua"


def _lua() -> str:
    return LUA_PATH.read_text(encoding="utf-8")


def test_lua_codes_and_effects():
    """0=成功且库存-1、加入已购；-1=售罄；-2=已购。"""

    async def go():
        redis = aioredis.from_url("redis://127.0.0.1:6379/0", decode_responses=True)
        vid = f"t{uuid.uuid4().hex[:8]}"
        stock, bought = f"seckill:stock:{vid}", f"seckill:order:{vid}"
        await redis.set(stock, 1)
        await redis.delete(bought)
        try:
            assert await redis.eval(_lua(), 2, stock, bought, "100") == 0
            assert await redis.get(stock) == "0"
            assert await redis.sismember(bought, "100") == 1
            assert await redis.eval(_lua(), 2, stock, bought, "101") == -1
            await redis.set(stock, 5)
            assert await redis.eval(_lua(), 2, stock, bought, "100") == -2
        finally:
            await redis.delete(stock, bought)
            await redis.aclose()

    asyncio.run(go())


def test_lua_never_negative_stock():
    """库存只有 1：两个并发请求只能成功一个，库存不会为负。"""

    async def go():
        redis = aioredis.from_url("redis://127.0.0.1:6379/0", decode_responses=True)
        vid = f"t{uuid.uuid4().hex[:8]}"
        stock, bought = f"seckill:stock:{vid}", f"seckill:order:{vid}"
        await redis.set(stock, 1)
        await redis.delete(bought)
        try:
            r1, r2 = await asyncio.gather(
                redis.eval(_lua(), 2, stock, bought, "201"),
                redis.eval(_lua(), 2, stock, bought, "202"),
            )
            assert sorted([r1, r2]) == [-1, 0]
            assert await redis.get(stock) == "0"
        finally:
            await redis.delete(stock, bought)
            await redis.aclose()

    asyncio.run(go())


def test_missing_stock_key_returns_minus3():
    """库存 key 不存在（未预热/Redis 丢数据）→ -3，与真正售罄(-1)区分。"""

    async def go():
        redis = aioredis.from_url("redis://127.0.0.1:6379/0", decode_responses=True)
        vid = f"t{uuid.uuid4().hex[:8]}"
        stock, bought = f"seckill:stock:{vid}", f"seckill:order:{vid}"
        await redis.delete(stock, bought)
        try:
            assert await redis.eval(_lua(), 2, stock, bought, "300") == -3
        finally:
            await redis.delete(stock, bought)
            await redis.aclose()

    asyncio.run(go())


def test_noscript_fallback_reloads_script():
    """Redis 重启/SCRIPT FLUSH 后（脚本缓存丢失）：服务应自动重载并继续工作。"""

    async def go():
        from app.seckill import service

        redis = aioredis.from_url("redis://127.0.0.1:6379/0", decode_responses=True)
        vid = f"t{uuid.uuid4().hex[:8]}"
        stock, bought = f"seckill:stock:{vid}", f"seckill:order:{vid}"
        await redis.set(stock, 1)
        await redis.delete(bought)
        try:
            service._lua_sha = None
            assert await service._run_lua(redis, stock, bought, 1) == 0   # 首次加载
            await redis.script_flush()                                     # 模拟 Redis 重启
            assert await service._run_lua(redis, stock, bought, 2) == -1  # 自动重载（库存已 0）
        finally:
            await redis.delete(stock, bought)
            await redis.aclose()

    asyncio.run(go())
