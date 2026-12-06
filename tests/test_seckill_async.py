# W6 Day3：异步闸门——通过后只写 stream.orders 并立即返回 queued
import asyncio
import uuid
from datetime import datetime, timedelta

from redis import asyncio as aioredis

from app.seckill.models import SeckillVoucher, Voucher
from app.seckill.service import (
    ORDER_STREAM,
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


def test_queue_success_writes_event(session_factory):
    vid = _voucher(session_factory)
    uid = uuid.uuid4().int % 10**9

    async def go():
        redis = _redis()
        stock_key, bought_key = f"seckill:stock:{vid}", f"seckill:order:{vid}"
        await redis.set(stock_key, 5)
        await redis.delete(bought_key)
        try:
            before = await redis.xlen(ORDER_STREAM)
            async with session_factory() as db:
                result = await seckill_async(vid, uid, db, redis)
            after = await redis.xlen(ORDER_STREAM)
            assert result["status"] == "queued"
            assert result["order_id"].isdigit()
            assert after == before + 1
            last = (await redis.xrevrange(ORDER_STREAM, "+", "-", count=1))[0]
            fields = last[1]
            assert fields["order_id"] == result["order_id"]
            assert fields["user_id"] == str(uid)
            assert fields["voucher_id"] == str(vid)
            assert await redis.get(stock_key) == "4"   # 闸门已扣 Redis 库存
        finally:
            await redis.delete(stock_key, bought_key)
            await redis.aclose()

    asyncio.run(go())


def test_duplicate_user_rejected_before_enqueue(session_factory):
    vid = _voucher(session_factory)
    uid = uuid.uuid4().int % 10**9

    async def go():
        redis = _redis()
        stock_key, bought_key = f"seckill:stock:{vid}", f"seckill:order:{vid}"
        await redis.set(stock_key, 5)
        await redis.delete(bought_key)
        try:
            before = await redis.xlen(ORDER_STREAM)
            async with session_factory() as db:
                await seckill_async(vid, uid, db, redis)
            try:
                async with session_factory() as db:
                    await seckill_async(vid, uid, db, redis)
                assert False, "重复应抛 AlreadyBought"
            except AlreadyBought:
                pass
            assert await redis.xlen(ORDER_STREAM) == before + 1   # 只入队一次
        finally:
            await redis.delete(stock_key, bought_key)
            await redis.aclose()

    asyncio.run(go())


def test_sold_out_not_enqueued(session_factory):
    vid = _voucher(session_factory, stock=0)
    uid = uuid.uuid4().int % 10**9

    async def go():
        redis = _redis()
        stock_key, bought_key = f"seckill:stock:{vid}", f"seckill:order:{vid}"
        await redis.set(stock_key, 0)
        await redis.delete(bought_key)
        try:
            before = await redis.xlen(ORDER_STREAM)
            try:
                async with session_factory() as db:
                    await seckill_async(vid, uid, db, redis)
                assert False, "应抛 SoldOut"
            except SoldOut:
                pass
            assert await redis.xlen(ORDER_STREAM) == before
        finally:
            await redis.delete(stock_key, bought_key)
            await redis.aclose()

    asyncio.run(go())


def test_missing_stock_key_raises_unavailable(session_factory):
    vid = _voucher(session_factory)
    uid = uuid.uuid4().int % 10**9

    async def go():
        redis = _redis()
        await redis.delete(f"seckill:stock:{vid}", f"seckill:order:{vid}")
        try:
            try:
                async with session_factory() as db:
                    await seckill_async(vid, uid, db, redis)
                assert False, "应抛 ServiceUnavailable"
            except ServiceUnavailable:
                pass
        finally:
            await redis.aclose()

    asyncio.run(go())
