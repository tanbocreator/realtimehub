# W6 Day3/Day5：订单事件处理四态（created / duplicate / stock_exhausted / conflict）
# Day5 修复 I-2：conflict 回补 Redis 库存、stock_exhausted 对齐 Redis 为 0
import asyncio
import uuid

from redis import asyncio as aioredis
from sqlalchemy import func, select

from app.core.snowflake import next_order_id
from app.seckill.models import Order, Voucher
from app.seckill.order_consumer import process_order_event


def _voucher(session_factory, stock=5):
    async def go():
        async with session_factory() as db:
            v = Voucher(
                shop_id=1, title=f"券{uuid.uuid4().hex[:8]}", price=1, stock=stock, type=1
            )
            db.add(v)
            await db.commit()
            await db.refresh(v)
            return v.id

    return asyncio.run(go())


def _redis():
    return aioredis.from_url("redis://127.0.0.1:6379/0", decode_responses=True)


def _event(oid, uid, vid):
    return {"order_id": str(oid), "user_id": str(uid), "voucher_id": str(vid)}


def test_created(session_factory):
    vid = _voucher(session_factory, stock=5)
    uid = uuid.uuid4().int % 10**9
    event = _event(next_order_id(), uid, vid)

    async def go():
        async with session_factory() as db:
            assert await process_order_event(db, event) == "created"
            cnt = await db.scalar(
                select(func.count()).select_from(Order).where(Order.voucher_id == vid)
            )
            assert cnt == 1
            v = await db.get(Voucher, vid)
            assert v.stock == 4

    asyncio.run(go())


def test_duplicate_event_is_idempotent(session_factory):
    vid = _voucher(session_factory, stock=5)
    uid = uuid.uuid4().int % 10**9
    event = _event(next_order_id(), uid, vid)

    async def go():
        async with session_factory() as db:
            assert await process_order_event(db, event) == "created"
            assert await process_order_event(db, event) == "duplicate"
            cnt = await db.scalar(
                select(func.count()).select_from(Order).where(Order.voucher_id == vid)
            )
            assert cnt == 1
            v = await db.get(Voucher, vid)
            assert v.stock == 4          # 库存只扣一次

    asyncio.run(go())


def test_stock_exhausted(session_factory):
    vid = _voucher(session_factory, stock=0)
    uid = uuid.uuid4().int % 10**9
    event = _event(next_order_id(), uid, vid)

    async def go():
        async with session_factory() as db:
            assert await process_order_event(db, event) == "stock_exhausted"
            cnt = await db.scalar(
                select(func.count()).select_from(Order).where(Order.voucher_id == vid)
            )
            assert cnt == 0

    asyncio.run(go())


def test_user_unique_conflict(session_factory):
    """用户已有订单（不同 order_id 的事件到达）：conflict，不新增订单。"""
    vid = _voucher(session_factory, stock=5)
    uid = uuid.uuid4().int % 10**9

    async def go():
        async with session_factory() as db:
            db.add(
                Order(
                    id=next_order_id(),
                    user_id=uid,
                    voucher_id=vid,
                    order_no=str(next_order_id()),
                    status="created",
                )
            )
            await db.commit()
        event = _event(next_order_id(), uid, vid)
        async with session_factory() as db:
            assert await process_order_event(db, event) == "conflict"
            cnt = await db.scalar(
                select(func.count()).select_from(Order).where(Order.voucher_id == vid)
            )
            assert cnt == 1
            v = await db.get(Voucher, vid)
            assert v.stock == 5          # 冲突回滚，库存未扣

    asyncio.run(go())


def test_conflict_restores_redis_stock(session_factory):
    """W6 审查 I-2 回归：用户已有订单时，闸门扣掉的 Redis 库存要回补，已购标记保留。"""
    vid = _voucher(session_factory, stock=5)
    uid = uuid.uuid4().int % 10**9

    async def go():
        redis = _redis()
        stock_key, bought_key = f"seckill:stock:{vid}", f"seckill:order:{vid}"
        try:
            # 模拟：用户已有订单；闸门已放行并扣了 1（Redis 库存 5 -> 4，标记已写）
            async with session_factory() as db:
                db.add(
                    Order(
                        id=next_order_id(),
                        user_id=uid,
                        voucher_id=vid,
                        order_no=str(next_order_id()),
                        status="created",
                    )
                )
                await db.commit()
            await redis.set(stock_key, 4)
            await redis.sadd(bought_key, str(uid))

            event = _event(next_order_id(), uid, vid)
            async with session_factory() as db:
                assert await process_order_event(db, event, redis) == "conflict"

            assert await redis.get(stock_key) == "5"                 # 库存已回补
            assert await redis.sismember(bought_key, str(uid)) == 1  # 标记保留
        finally:
            await redis.delete(stock_key, bought_key)
            await redis.aclose()

    asyncio.run(go())


def test_stock_exhausted_aligns_redis_to_zero(session_factory):
    """W6 审查 I-2 回归：DB 无货时把 Redis 库存对齐为 0，阻止后续"假成功"。"""
    vid = _voucher(session_factory, stock=0)
    uid = uuid.uuid4().int % 10**9

    async def go():
        redis = _redis()
        stock_key = f"seckill:stock:{vid}"
        try:
            await redis.set(stock_key, 5)   # 漂移：Redis 仍显示有货
            event = _event(next_order_id(), uid, vid)
            async with session_factory() as db:
                assert await process_order_event(db, event, redis) == "stock_exhausted"
            assert await redis.get(stock_key) == "0"
        finally:
            await redis.delete(stock_key)
            await redis.aclose()

    asyncio.run(go())


def test_order_id_collision_compensates(session_factory):
    """W6 审查 M-3 回归：同一 order_id 属于别的用户时按 conflict 处理并完整补偿。"""
    vid = _voucher(session_factory, stock=5)
    other_uid = uuid.uuid4().int % 10**9
    uid = uuid.uuid4().int % 10**9
    oid = next_order_id()

    async def go():
        redis = _redis()
        stock_key, bought_key = f"seckill:stock:{vid}", f"seckill:order:{vid}"
        try:
            async with session_factory() as db:
                db.add(
                    Order(
                        id=oid,
                        user_id=other_uid,
                        voucher_id=vid,
                        order_no=str(oid),
                        status="created",
                    )
                )
                await db.commit()
            await redis.set(stock_key, 4)
            await redis.sadd(bought_key, str(uid))

            event = _event(oid, uid, vid)
            async with session_factory() as db:
                assert await process_order_event(db, event, redis) == "conflict"

            assert await redis.get(stock_key) == "5"                 # 回补
            assert await redis.sismember(bought_key, str(uid)) == 0  # 撤销标记，允许重试
        finally:
            await redis.delete(stock_key, bought_key)
            await redis.aclose()

    asyncio.run(go())
