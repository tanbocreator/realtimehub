"""社交域 REST 路由（W4）：点评点赞 / 排行（关注路由在 Day2 追加）。"""
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import get_current_user
from app.auth.models import User
from app.core.redis import get_redis_pool
from app.db.deps import get_db
from app.social.service.follow_service import common_follows, follow, unfollow
from app.social.service.like_service import blog_like_ranking, like_blog, unlike_blog

router = APIRouter(tags=["social"])


@router.post("/api/v1/blogs/{blog_id}/like")
async def like(
    blog_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """点赞（需登录）；返回最新点赞数。"""
    try:
        count = await like_blog(blog_id, user.id, db, get_redis_pool())
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="blog not found"
        )
    return {"liked_count": count}


@router.post("/api/v1/blogs/{blog_id}/unlike")
async def unlike(
    blog_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """取消点赞（需登录）；返回最新点赞数。"""
    try:
        count = await unlike_blog(blog_id, user.id, db, get_redis_pool())
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="blog not found"
        )
    return {"liked_count": count}


@router.get("/api/v1/blogs/{blog_id}/likes")
async def likes(blog_id: int, top: int = 10):
    """点赞排行（公开）：按时间倒序的点赞用户。"""
    ranking = await blog_like_ranking(
        blog_id, get_redis_pool(), top=min(max(top, 1), 100)
    )
    return {"ranking": ranking}


@router.post("/api/v1/follows/{target_id}", status_code=204)
async def follow_user(
    target_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """关注某人（需登录）；自关注返回 400。"""
    try:
        await follow(user.id, target_id, db, get_redis_pool())
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="cannot follow yourself"
        )


@router.delete("/api/v1/follows/{target_id}", status_code=204)
async def unfollow_user(
    target_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """取关（需登录）。"""
    await unfollow(user.id, target_id, db, get_redis_pool())


@router.get("/api/v1/follows/{other_id}/common")
async def common(other_id: int, user: User = Depends(get_current_user)):
    """共同关注（需登录）：SINTER 两个集合，排除本人。"""
    result = await common_follows(user.id, other_id, get_redis_pool())
    return {"common": result}
