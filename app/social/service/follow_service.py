"""关注服务（W4 Day2：Set）。"""
from sqlalchemy import delete
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.social.models import Follow


def _key(user_id: int) -> str:
    """Set key：成员=被关注者 id。"""
    return f"follow:{user_id}"


async def follow(user_id: int, target_id: int, db: AsyncSession, redis) -> None:
    """关注：DB 唯一约束兜底 + SADD；自关注抛 ValueError。"""
    if user_id == target_id:
        raise ValueError("cannot follow yourself")

    db.add(Follow(user_id=user_id, follow_id=target_id))
    try:
        await db.commit()
    except IntegrityError:
        # 已关注过：联合主键冲突视为幂等成功
        await db.rollback()

    await redis.sadd(_key(user_id), str(target_id))


async def unfollow(user_id: int, target_id: int, db: AsyncSession, redis) -> None:
    """取关：删 DB 行 + SREM。"""
    await db.execute(
        delete(Follow).where(
            Follow.user_id == user_id, Follow.follow_id == target_id
        )
    )
    await db.commit()
    await redis.srem(_key(user_id), str(target_id))


async def common_follows(user_id: int, other_id: int, redis) -> list[int]:
    """共同关注：SINTER 两个集合，排除请求者本人，升序返回。"""
    raw = await redis.sinter(_key(user_id), _key(other_id))
    return sorted({int(x) for x in raw} - {user_id})
