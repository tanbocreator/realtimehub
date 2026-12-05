# W4 Day1：ZSET 点赞语义（幂等 / 未点取消 / 排行顺序）
import asyncio
import uuid

from redis import asyncio as aioredis

from app.auth.models import User
from app.core.security import hash_password
from app.social.models import Blog
from app.social.service.like_service import blog_like_ranking, like_blog, unlike_blog

ZSET = "blog:liked:{bid}"


def _phone() -> str:
    return "13" + str(uuid.uuid4().int)[:9]


def _seed(session_factory):
    """建 3 个用户 + 1 篇点评，返回 (user_ids, blog_id)。"""

    async def go():
        async with session_factory() as db:
            users = [
                User(
                    phone=_phone(),
                    password_hash=hash_password("x"),
                    nickname="l" + uuid.uuid4().hex[:6],
                )
                for _ in range(3)
            ]
            db.add_all(users)
            await db.commit()
            for u in users:
                await db.refresh(u)
            blog = Blog(user_id=users[0].id, content="测试点评", liked_count=0)
            db.add(blog)
            await db.commit()
            await db.refresh(blog)
            return [u.id for u in users], blog.id

    return asyncio.run(go())


def _redis():
    return aioredis.from_url("redis://127.0.0.1:6379/0", decode_responses=True)


def test_like_is_idempotent_and_counts(session_factory):
    ids, bid = _seed(session_factory)

    async def go():
        redis = _redis()
        await redis.delete(ZSET.format(bid=bid))
        try:
            async with session_factory() as db:
                c1 = await like_blog(bid, ids[0], db, redis)
                c2 = await like_blog(bid, ids[0], db, redis)   # 重复点赞
            assert c1 == 1 and c2 == 1                          # 幂等：计数不涨
            ranking = await blog_like_ranking(bid, redis, top=10)
            assert [r["user_id"] for r in ranking] == [ids[0]]
        finally:
            await redis.delete(ZSET.format(bid=bid))
            await redis.aclose()

    asyncio.run(go())


def test_unlike_without_like_keeps_count_non_negative(session_factory):
    ids, bid = _seed(session_factory)

    async def go():
        redis = _redis()
        await redis.delete(ZSET.format(bid=bid))
        try:
            async with session_factory() as db:
                c = await unlike_blog(bid, ids[0], db, redis)   # 从未点过
            assert c == 0                                       # 不能减成负数
        finally:
            await redis.delete(ZSET.format(bid=bid))
            await redis.aclose()

    asyncio.run(go())


def test_ranking_orders_by_score_desc(session_factory):
    ids, bid = _seed(session_factory)

    async def go():
        redis = _redis()
        await redis.delete(ZSET.format(bid=bid))
        try:
            async with session_factory() as db:
                for uid in ids:                                 # 顺序点赞 → 后点的分数大
                    await like_blog(bid, uid, db, redis)
                    await asyncio.sleep(0.002)                   # 确保毫秒时间戳不同
            ranking = await blog_like_ranking(bid, redis, top=10)
            assert [r["user_id"] for r in ranking] == [ids[2], ids[1], ids[0]]
        finally:
            await redis.delete(ZSET.format(bid=bid))
            await redis.aclose()

    asyncio.run(go())
