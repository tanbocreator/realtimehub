"""FastAPI 依赖：按请求提供数据库会话（请求结束自动关闭）。"""
from collections.abc import AsyncGenerator

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.base import AsyncSessionLocal


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """产出一个数据库会话；FastAPI 在请求结束时回收。"""
    async with AsyncSessionLocal() as session:
        yield session
