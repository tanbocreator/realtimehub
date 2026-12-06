# W6 Day3：秒杀接口（异步版）——闸门成功后入队；错误码语义不变
import asyncio
import uuid
from datetime import datetime, timedelta

from sqlalchemy import func, select

from app.auth.models import User
from app.core.redis import close_redis_pool, get_redis_pool, init_redis_pool
from app.core.security import create_access_token, hash_password
from app.seckill.models import Order, SeckillVoucher, Voucher
from app.seckill.order_consumer import process_order_event


def _user(session_factory):
    async def go():
        async with session_factory() as db:
            u = User(
                phone="13" + str(uuid.uuid4().int)[:9],
                password_hash=hash_password("x"),
                nickname="s" + uuid.uuid4().hex[:6],
            )
            db.add(u)
            await db.commit()
            await db.refresh(u)
            return u.id

    return asyncio.run(go())


def _voucher(session_factory, stock=5, active=True):
    async def go():
        async with session_factory() as db:
            v = Voucher(
                shop_id=1, title=f"券{uuid.uuid4().hex[:8]}", price=1, stock=stock, type=1
            )
            db.add(v)
            await db.commit()
            await db.refresh(v)
            now = datetime.utcnow()
            begin = now - timedelta(hours=1) if active else now + timedelta(hours=1)
            end = now + timedelta(hours=1) if active else now + timedelta(hours=2)
            db.add(SeckillVoucher(voucher_id=v.id, begin_time=begin, end_time=end))
            await db.commit()
            return v.id

    return asyncio.run(go())


async def _prewarm(vid, stock):
    redis = get_redis_pool()
    await redis.set(f"seckill:stock:{vid}", stock)
    await redis.delete(f"seckill:order:{vid}")


def _auth(uid):
    return {"Authorization": f"Bearer {create_access_token(str(uid))}"}


async def _consume(order_id, uid, vid, session_factory):
    event = {"order_id": str(order_id), "user_id": str(uid), "voucher_id": str(vid)}
    async with session_factory() as db:
        return await process_order_event(db, event)


def test_seckill_success_queues_and_consumer_creates_order(client, session_factory):
    vid = _voucher(session_factory, stock=5)
    uid = _user(session_factory)

    async def go():
        await init_redis_pool()
        try:
            await _prewarm(vid, 5)
            async with client as c:
                resp = await c.post(
                    f"/api/v1/vouchers/seckill/{vid}", headers=_auth(uid)
                )
            assert resp.status_code == 200
            body = resp.json()
            assert body["status"] == "queued"
            assert isinstance(body["order_id"], str) and body["order_id"].isdigit()

            # 异步：此刻订单尚未落库；模拟消费者处理后应落库
            # （若后台 order-consumer 抢先消费，这里会是 duplicate——均视为落库成功）
            assert await _consume(body["order_id"], uid, vid, session_factory) in (
                "created",
                "duplicate",
            )
            async with session_factory() as db:
                cnt = await db.scalar(
                    select(func.count()).select_from(Order).where(Order.voucher_id == vid)
                )
                v = await db.get(Voucher, vid)
            assert cnt == 1
            assert v.stock == 4
        finally:
            await close_redis_pool()

    asyncio.run(go())


def test_seckill_duplicate_returns_409(client, session_factory):
    vid = _voucher(session_factory, stock=5)
    uid = _user(session_factory)

    async def go():
        await init_redis_pool()
        try:
            await _prewarm(vid, 5)
            async with client as c:
                first = await c.post(
                    f"/api/v1/vouchers/seckill/{vid}", headers=_auth(uid)
                )
                assert first.status_code == 200
                await _consume(first.json()["order_id"], uid, vid, session_factory)
                second = await c.post(
                    f"/api/v1/vouchers/seckill/{vid}", headers=_auth(uid)
                )
                assert second.status_code == 409
            async with session_factory() as db:
                cnt = await db.scalar(
                    select(func.count()).select_from(Order).where(Order.voucher_id == vid)
                )
                assert cnt == 1
        finally:
            await close_redis_pool()

    asyncio.run(go())


def test_seckill_sold_out_returns_410(client, session_factory):
    vid = _voucher(session_factory, stock=0)
    uid = _user(session_factory)

    async def go():
        await init_redis_pool()
        try:
            await _prewarm(vid, 0)
            async with client as c:
                resp = await c.post(
                    f"/api/v1/vouchers/seckill/{vid}", headers=_auth(uid)
                )
                assert resp.status_code == 410
        finally:
            await close_redis_pool()

    asyncio.run(go())


def test_seckill_not_active_returns_400(client, session_factory):
    vid = _voucher(session_factory, stock=5, active=False)
    uid = _user(session_factory)

    async def go():
        await init_redis_pool()
        try:
            async with client as c:
                resp = await c.post(
                    f"/api/v1/vouchers/seckill/{vid}", headers=_auth(uid)
                )
                assert resp.status_code == 400
        finally:
            await close_redis_pool()

    asyncio.run(go())


def test_seckill_missing_stock_key_returns_503(client, session_factory):
    vid = _voucher(session_factory, stock=5)
    uid = _user(session_factory)

    async def go():
        await init_redis_pool()
        try:
            redis = get_redis_pool()
            await redis.delete(f"seckill:stock:{vid}", f"seckill:order:{vid}")
            async with client as c:
                resp = await c.post(
                    f"/api/v1/vouchers/seckill/{vid}", headers=_auth(uid)
                )
                assert resp.status_code == 503
        finally:
            await close_redis_pool()

    asyncio.run(go())
