"""秒杀域路由（W5）：优惠券秒杀。"""
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import get_current_user
from app.auth.models import User
from app.core.redis import get_redis_pool
from app.db.deps import get_db
from app.seckill.service import (
    AlreadyBought,
    NotActive,
    ServiceUnavailable,
    SoldOut,
    seckill_async,
)

router = APIRouter(tags=["seckill"])


@router.post("/api/v1/vouchers/seckill/{voucher_id}")
async def seckill_voucher(
    voucher_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """秒杀抢券（需登录）：409 已购 / 410 售罄 / 400 非活动期。"""
    try:
        result = await seckill_async(voucher_id, user.id, db, get_redis_pool())
    except AlreadyBought:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="already purchased"
        )
    except SoldOut:
        raise HTTPException(
            status_code=status.HTTP_410_GONE, detail="sold out"
        )
    except NotActive:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="seckill not active"
        )
    except ServiceUnavailable:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="seckill stock not ready",
        )
    return result
