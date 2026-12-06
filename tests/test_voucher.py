# W5 Day5：并发验收——不超卖 / 一人一单
import asyncio
import uuid
from datetime import datetime, timedelta

from redis import asyncio as aioredis
from sqlalchemy import func, select

from app.auth.models import User
from app.core.security import hash_password
from app.seckill.models import Order, SeckillVoucher, Voucher
from app.seckill.service import AlreadyBought, SoldOut, seckill_sync


def _users(session_factory, n):
    async def go():
        async with session_factory() as db:
            users = [
                User(
                    phone="13" + str(uuid.uuid4().int)[:9],
                    password_hash=hash_password("x"),
                    nickname="v" + uuid.uuid4().hex[:6],
                )
                for _ in range(n)
            ]
            db.add_all(users)
            await db.commit()
            for u in users:
                await db.refresh(u)
            return [u.id for u in users]

    return asyncio.run(go())


def _voucher(session_factory, stock):
    async def go():
        async with session_factory() as db:
            v = Voucher(
                shop_id=1,
                title=f"券{uuid.uuid4().hex[:8]}",
                price=1,
                stock=stock,
                type=1,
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


async def _buy(vid, uid, session_factory, redis):
    try:
        async with session_factory() as db:
            await seckill_sync(vid, uid, db, redis)
        return "ok"
    except SoldOut:
        return "sold"
    except AlreadyBought:
        return "dup"


def test_no_oversell_under_concurrency(session_factory):
    """库存 5、20 个不同用户并发抢：恰好 5 成功，DB/Redis 库存归零不为负。"""
    vid = _voucher(session_factory, stock=5)
    uids = _users(session_factory, 20)

    async def go():
        redis = _redis()
        stock_key, bought_key = f"seckill:stock:{vid}", f"seckill:order:{vid}"
        await redis.set(stock_key, 5)
        await redis.delete(bought_key)
        try:
            outcomes = await asyncio.gather(
                *[_buy(vid, uid, session_factory, redis) for uid in uids]
            )
            assert outcomes.count("ok") == 5
            assert outcomes.count("sold") == 15
            assert await redis.get(stock_key) == "0"

            async with session_factory() as db:
                cnt = await db.scalar(
                    select(func.count()).select_from(Order).where(Order.voucher_id == vid)
                )
                voucher = await db.get(Voucher, vid)
            assert cnt == 5
            assert voucher.stock == 0
        finally:
            await redis.delete(stock_key, bought_key)
            await redis.aclose()

    asyncio.run(go())


def test_one_order_per_user(session_factory):
    """同一用户并发抢 5 次：只成功 1 次（Lua 判重 + 唯一索引双保险）。"""
    vid = _voucher(session_factory, stock=10)
    uid = _users(session_factory, 1)[0]

    async def go():
        redis = _redis()
        stock_key, bought_key = f"seckill:stock:{vid}", f"seckill:order:{vid}"
        await redis.set(stock_key, 10)
        await redis.delete(bought_key)
        try:
            outcomes = await asyncio.gather(
                *[_buy(vid, uid, session_factory, redis) for _ in range(5)]
            )
            assert outcomes.count("ok") == 1
            assert outcomes.count("dup") == 4
            assert await redis.get(stock_key) == "9"

            async with session_factory() as db:
                cnt = await db.scalar(
                    select(func.count()).select_from(Order).where(Order.voucher_id == vid)
                )
                voucher = await db.get(Voucher, vid)
            assert cnt == 1
            assert voucher.stock == 9
        finally:
            await redis.delete(stock_key, bought_key)
            await redis.aclose()

    asyncio.run(go())
