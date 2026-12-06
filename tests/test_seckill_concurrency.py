# W6 Day4/Day5：200 并发抢 50 库存——异步闸门不超卖 + 消费落库一致性验收
# Day5 修复 M-1：使用独立 stream，避免与后台 order-consumer 容器竞争导致 flaky
import asyncio
import uuid
from datetime import datetime, timedelta

from sqlalchemy import func, select

from app.auth.models import User
from app.core.redis import close_redis_pool, get_redis_pool, init_redis_pool
from app.core.security import hash_password
from app.seckill import service as seckill_service
from app.seckill.models import Order, SeckillVoucher, Voucher
from app.seckill.order_consumer import process_order_event
from app.seckill.service import SoldOut, seckill_async

N_USERS = 200
STOCK = 50
CONCURRENCY = 50


def _prepare(session_factory):
    """建 1 张 50 库存券 + 200 个独立用户（复用同一密码哈希，避免 bcrypt 拖慢）。"""
    async def go():
        pw = hash_password("x")
        async with session_factory() as db:
            v = Voucher(
                shop_id=1,
                title="并发券" + uuid.uuid4().hex[:6],
                price=1,
                stock=STOCK,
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
            users = [
                User(
                    phone="13" + str(uuid.uuid4().int)[:9],
                    password_hash=pw,
                    nickname="c" + uuid.uuid4().hex[:6],
                )
                for _ in range(N_USERS)
            ]
            db.add_all(users)
            await db.commit()
            return v.id, [u.id for u in users]

    return asyncio.run(go())


async def _drain(redis, vid, session_factory, stream):
    """把本券的事件全部消费一遍（独立 stream，无并发消费者，结果可确定）。"""
    statuses = []
    events = await redis.xrange(stream)
    for _eid, fields in events:
        if fields.get("voucher_id") != str(vid):
            continue
        async with session_factory() as db:
            statuses.append(await process_order_event(db, fields))
    return statuses


def test_200_concurrent_gate_50_stock_and_persist(session_factory, monkeypatch):
    vid, uids = _prepare(session_factory)
    stream = "stream.orders.test." + uuid.uuid4().hex
    monkeypatch.setattr(seckill_service, "ORDER_STREAM", stream)

    stock_key, bought_key = f"seckill:stock:{vid}", f"seckill:order:{vid}"

    async def go():
        await init_redis_pool()
        try:
            redis = get_redis_pool()
            await redis.set(stock_key, STOCK)
            await redis.delete(bought_key)

            sem = asyncio.Semaphore(CONCURRENCY)
            ok = []
            sold = []

            async def one(uid):
                async with sem:
                    try:
                        async with session_factory() as db:
                            r = await seckill_async(vid, uid, db, redis)
                        ok.append(r)
                    except SoldOut:
                        sold.append(uid)

            await asyncio.gather(*(one(uid) for uid in uids))

            # ① 闸门层：恰好 50 个成功、150 个售罄；order_id 互不相同；Redis 库存归零
            assert len(ok) == STOCK
            assert len(sold) == N_USERS - STOCK
            assert len({r["order_id"] for r in ok}) == STOCK
            assert await redis.get(stock_key) == "0"

            # ② 消费层：本券事件条数 = 50，且全部 created（独立流，无并发消费者）
            statuses = await _drain(redis, vid, session_factory, stream)
            assert len(statuses) == STOCK
            assert statuses == ["created"] * STOCK

            # ③ 数据库终态：订单 50 行、库存 0、每个用户恰好 1 单
            async with session_factory() as db:
                cnt = await db.scalar(
                    select(func.count()).select_from(Order).where(Order.voucher_id == vid)
                )
                v = await db.get(Voucher, vid)
                rows = (
                    await db.execute(
                        select(Order.user_id, func.count())
                        .where(Order.voucher_id == vid)
                        .group_by(Order.user_id)
                    )
                ).all()
            assert cnt == STOCK
            assert v.stock == 0
            assert len(rows) == STOCK
            assert all(n == 1 for _uid, n in rows)
        finally:
            redis = get_redis_pool()
            await redis.delete(stock_key, bought_key, stream)
            await close_redis_pool()

    asyncio.run(go())
