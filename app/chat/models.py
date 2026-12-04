"""聊天域 ORM 模型（W2 Day4）：Room / RoomMember / Message。

说明（两阶段演进的中间态）：
- 当前 WS 仍按"租户字符串"区分房间（如 "chat:1"），所以 Message.room_id
  先存这个字符串；W3 迁移到 room 表 + JWT 鉴权后再换成外键。
- Room / RoomMember 先建立表结构，W3 启用手握鉴权与成员校验。
"""
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    DateTime,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class Room(Base):
    """聊天房间（W3 起启用）。"""

    __tablename__ = "room"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    owner_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), nullable=False
    )


class RoomMember(Base):
    """房间成员关系（W3 启用的成员校验依据）。"""

    __tablename__ = "room_member"
    __table_args__ = (UniqueConstraint("room_id", "user_id", name="uq_room_member"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    room_id: Mapped[int] = mapped_column(Integer, index=True, nullable=False)
    user_id: Mapped[int] = mapped_column(Integer, index=True, nullable=False)
    role: Mapped[str] = mapped_column(String(20), default="member", nullable=False)
    joined_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), nullable=False
    )


class Message(Base):
    """聊天消息（W2 Day4 起同步落库；W4 改为异步消费者落库）。

    id 用 BIGINT 自增：过渡期方案；W5 引入雪花 ID 后可迁移。
    """

    __tablename__ = "message"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    room_id: Mapped[str] = mapped_column(String(100), index=True, nullable=False)
    username: Mapped[str] = mapped_column(String(50), index=True, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, index=True, server_default=func.now(), nullable=False
    )
