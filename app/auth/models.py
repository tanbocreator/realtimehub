"""认证域 ORM 模型：user 表（W2 Day3，第一个迁移）。"""
from datetime import datetime

from sqlalchemy import DateTime, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class User(Base):
    """用户表：手机号登录；密码只存 bcrypt 哈希。"""

    __tablename__ = "user"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    # 手机号唯一：数据库层兜底防重复注册
    phone: Mapped[str] = mapped_column(
        String(20), unique=True, index=True, nullable=False
    )
    nickname: Mapped[str | None] = mapped_column(String(50), nullable=True)
    # bcrypt 哈希（60 字符左右，留 255 余量）
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), nullable=False
    )
