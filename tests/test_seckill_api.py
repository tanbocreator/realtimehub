# W5 Day3：秒杀接口（Lua 闸门 + 同步订单）的错误映射与成功路径
import asyncio
import uuid
from datetime import datetime, timedelta

from sqlalchemy import func, select

from app.auth.models import User
from app.core.redis import close_redis_pool, get_redis_pool, init_redis_pool
from app.core.security import create_access_token, hash_password
from app.seckill.models import Order, SeckillVoucher, Voucher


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


def test_seckill_success_creates_order(client, session_factory):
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
                assert body["status"] == "created"
                # 雪花 ID 超出 JS 安全整数范围：必须以字符串返回
                assert isinstance(body["order_id"], str)
                assert body["order_id"].isdigit()
                assert body["order_no"] == body["order_id"]
            async with session_factory() as db:
                cnt = await db.scalar(
                    select(func.count()).select_from(Order).where(Order.voucher_id == vid)
                )
                assert cnt == 1
                v = await db.get(Voucher, vid)
                assert v.stock == 4
            assert await get_redis_pool().get(f"seckill:stock:{vid}") == "4"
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
    """库存未预热 / Redis 丢数据：503（系统状态），不能伪装成 410 售罄。"""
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
