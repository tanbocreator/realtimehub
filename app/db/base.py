"""数据库基础设施（W2 Day3）：async engine / Session 工厂 / ORM Base。

- engine：全局唯一，连接串来自配置（容器里由 compose 注入 mysql:3306）
- AsyncSessionLocal：每次请求按需创建会话
- Base：所有 ORM 模型的基类，metadata 供 Alembic 自动生成迁移
"""
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase

from app.core.config import settings


class Base(DeclarativeBase):
    """所有 ORM 模型的基类。"""


# 全局 engine（echo=True 会打印 SQL，调试时可临时打开）
engine = create_async_engine(settings.database_url, echo=False, pool_pre_ping=True)

# Session 工厂：expire_on_commit=False 避免提交后访问属性触发额外查询
AsyncSessionLocal = async_sessionmaker(
    engine, class_=AsyncSession, expire_on_commit=False
)
