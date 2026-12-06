# W6 Day3/Day5：异步闸门——通过后原子地写 stream.orders 并立即返回 queued
import asyncio
import uuid
from datetime import datetime, timedelta

from redis import asyncio as aioredis

from app.seckill import service as seckill_service
from app.seckill.models import SeckillVoucher, Voucher
from app.seckill.service import (
    AlreadyBought,
    ServiceUnavailable,
    SoldOut,
    seckill_async,
)


def _voucher(session_factory, stock=5):
    async def go():
        async with session_factory() as db:
            v = Voucher(
                shop_id=1, title=f"券{uuid.uuid4().hex[:8]}", price=1, stock=stock, type=1
            )
            db.add(v)
            await db.commit()
            await db.refresh(v)
            now = datetime.utcnow()
            db.add(
                SeckillVoucher(
                    voucher_id=v.id,
                    begin_time=now - timedelta(hours=1),
                    end_time=now + timedelta(hours=1),
                )
            )
            await db.commit()
            return v.id

    return asyncio.run(go())


def _redis():
    return aioredis.from_url("redis://127.0.0.1:6379/0", decode_responses=True)


def _use_stream(monkeypatch) -> str:
    """每个测试用独立 stream，避免与后台 order-consumer 容器相互干扰。"""
    stream = "stream.orders.test." + uuid.uuid4().hex
    monkeypatch.setattr(seckill_service, "ORDER_STREAM", stream)
    return stream


class _NoDirectXadd:
    """包装真实 Redis：禁止直接 XADD（入队必须发生在 Lua 脚本内部）。"""

    def __init__(self, real):
        self._real = real

    def __getattr__(self, name):
        return getattr(self._real, name)

    async def xadd(self, *args, **kwargs):
        raise AssertionError("XADD 必须由 Lua 脚本原子执行，不能在闸门后单独调用")


def test_queue_success_writes_event(session_factory, monkeypatch):
    vid = _voucher(session_factory)
    uid = uuid.uuid4().int % 10**9
    stream = _use_stream(monkeypatch)

    async def go():
        redis = _redis()
        stock_key, bought_key = f"seckill:stock:{vid}", f"seckill:order:{vid}"
        await redis.set(stock_key, 5)
        await redis.delete(bought_key)
        try:
            before = await redis.xlen(stream)
            async with session_factory() as db:
                result = await seckill_async(vid, uid, db, redis)
            after = await redis.xlen(stream)
            assert result["status"] == "queued"
            assert result["order_id"].isdigit()
            assert after == before + 1
            last = (await redis.xrevrange(stream, "+", "-", count=1))[0]
            fields = last[1]
            assert fields["order_id"] == result["order_id"]
            assert fields["user_id"] == str(uid)
            assert fields["voucher_id"] == str(vid)
            assert await redis.get(stock_key) == "4"   # 闸门已扣 Redis 库存
        finally:
            await redis.delete(stock_key, bought_key, stream)
            await redis.aclose()

    asyncio.run(go())


def test_gate_and_enqueue_are_atomic(session_factory, monkeypatch):
    """W6 审查 I-1 回归：闸门与 XADD 必须是同一个 Lua 脚本，不能在客户端分两步。"""
    vid = _voucher(session_factory)
    uid = uuid.uuid4().int % 10**9
    stream = _use_stream(monkeypatch)

    async def go():
        redis = _redis()
        stock_key, bought_key = f"seckill:stock:{vid}", f"seckill:order:{vid}"
        await redis.set(stock_key, 5)
        await redis.delete(bought_key)
        try:
            # 若 seckill_async 在闸门后单独调用 xadd，包装器会直接失败
            async with session_factory() as db:
                result = await seckill_async(vid, uid, db, _NoDirectXadd(redis))
            assert result["status"] == "queued"
            assert await redis.xlen(stream) == 1        # 事件已由 Lua 脚本原子写入
            assert await redis.get(stock_key) == "4"    # 库存只在脚本内扣减
        finally:
            await redis.delete(stock_key, bought_key, stream)
            await redis.aclose()

    asyncio.run(go())


def test_duplicate_user_rejected_before_enqueue(session_factory, monkeypatch):
    vid = _voucher(session_factory)
    uid = uuid.uuid4().int % 10**9
    stream = _use_stream(monkeypatch)

    async def go():
        redis = _redis()
        stock_key, bought_key = f"seckill:stock:{vid}", f"seckill:order:{vid}"
        await redis.set(stock_key, 5)
        await redis.delete(bought_key)
        try:
            before = await redis.xlen(stream)
            async with session_factory() as db:
                await seckill_async(vid, uid, db, redis)
            try:
                async with session_factory() as db:
                    await seckill_async(vid, uid, db, redis)
                assert False, "重复应抛 AlreadyBought"
            except AlreadyBought:
                pass
            assert await redis.xlen(stream) == before + 1   # 只入队一次
        finally:
            await redis.delete(stock_key, bought_key, stream)
            await redis.aclose()

    asyncio.run(go())


def test_sold_out_not_enqueued(session_factory, monkeypatch):
    vid = _voucher(session_factory, stock=0)
    uid = uuid.uuid4().int % 10**9
    stream = _use_stream(monkeypatch)

    async def go():
        redis = _redis()
        stock_key, bought_key = f"seckill:stock:{vid}", f"seckill:order:{vid}"
        await redis.set(stock_key, 0)
        await redis.delete(bought_key)
        try:
            before = await redis.xlen(stream)
            try:
                async with session_factory() as db:
                    await seckill_async(vid, uid, db, redis)
                assert False, "应抛 SoldOut"
            except SoldOut:
                pass
            assert await redis.xlen(stream) == before
        finally:
            await redis.delete(stock_key, bought_key, stream)
            await redis.aclose()

    asyncio.run(go())


def test_missing_stock_key_raises_unavailable(session_factory, monkeypatch):
    vid = _voucher(session_factory)
    uid = uuid.uuid4().int % 10**9
    stream = _use_stream(monkeypatch)

    async def go():
        redis = _redis()
        stock_key, bought_key = f"seckill:stock:{vid}", f"seckill:order:{vid}"
        await redis.delete(stock_key, bought_key)
        try:
            try:
                async with session_factory() as db:
                    await seckill_async(vid, uid, db, redis)
                assert False, "应抛 ServiceUnavailable"
            except ServiceUnavailable:
                pass
        finally:
            await redis.delete(stream)
            await redis.aclose()

    asyncio.run(go())
