"""社交域路由（W3）：商铺详情。"""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.redis import get_redis_pool
from app.db.deps import get_db
from app.social.service.cache import get_shop_detail

router = APIRouter(prefix="/api/v1/shops", tags=["social"])


@router.get("/{shop_id}")
async def shop_detail(shop_id: int, db: AsyncSession = Depends(get_db)):
    """商铺详情（缓存三兄弟的实战点）。"""
    # 注意：依赖应用 lifespan 初始化过 Redis 连接池（生产路径天然满足）
    data = await get_shop_detail(shop_id, db, get_redis_pool())
    if data is None:
        raise HTTPException(status_code=404, detail="shop not found")
    return data
