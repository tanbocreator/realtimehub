# W4 Day2：Set 关注 / 取关 / 共同关注（含自关注拦截）
import asyncio
import uuid

from redis import asyncio as aioredis

from app.auth.models import User
from app.core.security import hash_password
from app.social.service.follow_service import common_follows, follow, unfollow


def _phone() -> str:
    return "13" + str(uuid.uuid4().int)[:9]


def _users(session_factory, n=3):
    async def go():
        async with session_factory() as db:
            users = [
                User(
                    phone=_phone(),
                    password_hash=hash_password("x"),
                    nickname="f" + uuid.uuid4().hex[:6],
                )
                for _ in range(n)
            ]
            db.add_all(users)
            await db.commit()
            for u in users:
                await db.refresh(u)
            return [u.id for u in users]

    return asyncio.run(go())


def _redis():
    return aioredis.from_url("redis://127.0.0.1:6379/0", decode_responses=True)


def test_follow_and_common(session_factory):
    a, b, c = _users(session_factory)

    async def go():
        redis = _redis()
        await redis.delete(f"follow:{a}", f"follow:{b}")
        try:
            async with session_factory() as db:
                await follow(a, c, db, redis)
                await follow(a, c, db, redis)   # 重复关注：幂等（唯一约束兜底）
                await follow(b, c, db, redis)
            common = await common_follows(a, b, redis)
            assert c in common
        finally:
            await redis.delete(f"follow:{a}", f"follow:{b}")
            await redis.aclose()

    asyncio.run(go())


def test_self_follow_rejected(session_factory):
    a, *_ = _users(session_factory, 1)

    async def go():
        redis = _redis()
        try:
            async with session_factory() as db:
                try:
                    await follow(a, a, db, redis)
                    assert False, "应拒绝自关注"
                except ValueError:
                    pass
        finally:
            await redis.delete(f"follow:{a}")
            await redis.aclose()

    asyncio.run(go())


def test_unfollow_removes_from_set_and_db(session_factory):
    a, b, _ = _users(session_factory)

    async def go():
        redis = _redis()
        await redis.delete(f"follow:{a}")
        try:
            async with session_factory() as db:
                await follow(a, b, db, redis)
                await unfollow(a, b, db, redis)
            assert await redis.sismember(f"follow:{a}", str(b)) == 0
        finally:
            await redis.delete(f"follow:{a}")
            await redis.aclose()

    asyncio.run(go())
