"""点赞服务（W4 Day1：ZSET 存储 + 计数一致性 + 失败补偿）。"""
import time

from sqlalchemy import func, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.social.models import Blog


def _key(blog_id: int) -> str:
    """ZSET key：成员=user_id，score=点赞时间戳（毫秒）。"""
    return f"blog:liked:{blog_id}"


async def like_blog(blog_id: int, user_id: int, db: AsyncSession, redis) -> int:
    """点赞（幂等）：ZADD NX；只有新增成员才给 liked_count +1。

    DB 写失败时反向 ZREM 补偿，避免"点过但没计数"的永久漂移。
    """
    blog = await db.get(Blog, blog_id)
    if blog is None:
        raise ValueError("blog not found")

    # ZADD NX：成员已存在时返回 0 → 重复点赞不重复计数
    added = await redis.zadd(_key(blog_id), {str(user_id): time.time() * 1000}, nx=True)
    if added:
        try:
            await db.execute(
                update(Blog)
                .where(Blog.id == blog_id)
                .values(liked_count=Blog.liked_count + 1)
            )
            await db.commit()
            await db.refresh(blog)
        except Exception:
            # 补偿：DB 失败 → 反向 ZREM（best-effort），然后向上抛出
            try:
                await redis.zrem(_key(blog_id), str(user_id))
            except Exception as exc:
                print("compensate like zrem failed:", exc)
            raise
    return blog.liked_count


async def unlike_blog(blog_id: int, user_id: int, db: AsyncSession, redis) -> int:
    """取消点赞：ZREM 返回 1 才减 1；DB 失败时按原分数补偿加回。"""
    blog = await db.get(Blog, blog_id)
    if blog is None:
        raise ValueError("blog not found")

    key = _key(blog_id)
    member = str(user_id)
    score = await redis.zscore(key, member)   # 先记原分数，供补偿使用
    removed = await redis.zrem(key, member)
    if removed:
        try:
            await db.execute(
                update(Blog)
                .where(Blog.id == blog_id)
                # GREATEST 防负数：即使数据不一致也不会出现负值
                .values(liked_count=func.greatest(Blog.liked_count - 1, 0))
            )
            await db.commit()
            await db.refresh(blog)
        except Exception:
            try:
                await redis.zadd(
                    key,
                    {member: score if score is not None else time.time() * 1000},
                )
            except Exception as exc:
                print("compensate unlike zadd failed:", exc)
            raise
    return blog.liked_count


async def blog_like_ranking(blog_id: int, redis, top: int = 10) -> list[dict]:
    """点赞排行：ZREVRANGE 按分数（时间）高→低，返回 [{user_id, score}]。"""
    rows = await redis.zrevrange(_key(blog_id), 0, max(top - 1, 0), withscores=True)
    return [{"user_id": int(member), "score": float(score)} for member, score in rows]
