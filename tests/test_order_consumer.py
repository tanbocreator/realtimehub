# W6 Day3：订单事件处理四态（created / duplicate / stock_exhausted / conflict）
import asyncio
import uuid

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
