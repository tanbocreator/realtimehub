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


class FailingDb:
    """模拟 DB 在 execute/commit 阶段故障（Redis 已写成功的场景）。"""

    def __init__(self, blog):
        self.blog = blog

    async def get(self, model, pk):
        return self.blog

    async def execute(self, *args, **kwargs):
        raise RuntimeError("db down")

    async def commit(self):
        raise RuntimeError("db down")

    async def refresh(self, obj):
        pass


def test_like_compensates_redis_when_db_fails(session_factory):
    """ZADD 成功后 DB 失败：必须反向 ZREM 补偿，否则永远"点过但没计数"。"""
    ids, bid = _seed(session_factory)

    async def go():
        redis = _redis()
        await redis.delete(ZSET.format(bid=bid))
        try:
            async with session_factory() as db:
                blog = await db.get(Blog, bid)
            failing = FailingDb(blog)
            try:
                await like_blog(bid, ids[0], failing, redis)
                assert False, "DB 失败应向上抛出"
            except RuntimeError:
                pass
            # 补偿断言：ZSET 里不能留下"幽灵点赞"
            assert await redis.zscore(ZSET.format(bid=bid), str(ids[0])) is None
        finally:
            await redis.delete(ZSET.format(bid=bid))
            await redis.aclose()

    asyncio.run(go())


def test_unlike_compensates_redis_when_db_fails(session_factory):
    """ZREM 成功后 DB 失败：要按原分数把成员加回去。"""
    ids, bid = _seed(session_factory)

    async def go():
        redis = _redis()
        key = ZSET.format(bid=bid)
        await redis.delete(key)
        try:
            await redis.zadd(key, {str(ids[0]): 123456.0})
            async with session_factory() as db:
                blog = await db.get(Blog, bid)
            failing = FailingDb(blog)
            try:
                await unlike_blog(bid, ids[0], failing, redis)
                assert False, "DB 失败应向上抛出"
            except RuntimeError:
                pass
            # 补偿断言：原分数成员被加回
            assert await redis.zscore(key, str(ids[0])) == 123456.0
        finally:
            await redis.delete(key)
            await redis.aclose()

    asyncio.run(go())


def test_concurrent_likes_count_once(session_factory):
    """10 个并发点赞（同一用户）：ZADD NX 原子 → 计数只加 1。"""
    ids, bid = _seed(session_factory)

    async def go():
        redis = _redis()
        key = ZSET.format(bid=bid)
        await redis.delete(key)
        try:
            async def one():
                async with session_factory() as db:
                    return await like_blog(bid, ids[0], db, redis)

            await asyncio.gather(*[one() for _ in range(10)])
            async with session_factory() as db:
                blog = await db.get(Blog, bid)
            assert blog.liked_count == 1        # DB 最终计数只加 1
            assert await redis.zcard(key) == 1  # ZSET 只有一个成员
        finally:
            await redis.delete(key)
            await redis.aclose()

    asyncio.run(go())
