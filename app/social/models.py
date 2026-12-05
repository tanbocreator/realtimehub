"""社交域 ORM 模型（W3 Day2 起）。"""
from datetime import datetime

from sqlalchemy import DateTime, Float, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class Shop(Base):
    """商铺表（详情缓存的目标数据）。"""

    __tablename__ = "shop"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    type_id: Mapped[int | None] = mapped_column(Integer, index=True, nullable=True)
    address: Mapped[str | None] = mapped_column(String(255), nullable=True)
    x: Mapped[float | None] = mapped_column(Float, nullable=True)   # 经纬度（W4 GEO 用）
    y: Mapped[float | None] = mapped_column(Float, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), nullable=False
    )


class Blog(Base):
    """点评（W4 Day1：点赞与排行依附于此）。"""

    __tablename__ = "blog"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(Integer, index=True, nullable=False)
    shop_id: Mapped[int | None] = mapped_column(Integer, index=True, nullable=True)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    liked_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), nullable=False
    )


class Follow(Base):
    """关注关系（W4 Day2：Set 的事实来源；联合主键防重复）。"""

    __tablename__ = "follow"

    user_id: Mapped[int] = mapped_column(Integer, primary_key=True, nullable=False)
    follow_id: Mapped[int] = mapped_column(Integer, primary_key=True, nullable=False)
