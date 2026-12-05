"""秒杀域 ORM 模型（W5 Day1）：voucher / seckill_voucher / order。"""
from decimal import Decimal
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    DateTime,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class Voucher(Base):
    """优惠券（普通券 + 秒杀券共用；type=1 表示秒杀券）。"""

    __tablename__ = "voucher"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    shop_id: Mapped[int | None] = mapped_column(Integer, index=True, nullable=True)
    title: Mapped[str] = mapped_column(String(100), nullable=False)
    price: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=0, nullable=False)
    stock: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    # 0 普通券 / 1 秒杀券
    type: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), nullable=False
    )


class SeckillVoucher(Base):
    """秒杀券的活动时间窗（与 voucher 一对一）。"""

    __tablename__ = "seckill_voucher"

    voucher_id: Mapped[int] = mapped_column(Integer, primary_key=True, nullable=False)
    begin_time: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    end_time: Mapped[datetime] = mapped_column(DateTime, nullable=False)


class Order(Base):
    """订单：id 为雪花值（应用生成），非数据库自增。"""

    __tablename__ = "order"
    # 一人一单的数据库兜底：同一用户同一券只能有一张订单
    __table_args__ = (
        UniqueConstraint("user_id", "voucher_id", name="uq_order_user_voucher"),
    )

    id: Mapped[int] = mapped_column(
        BigInteger, primary_key=True, autoincrement=False
    )
    user_id: Mapped[int] = mapped_column(Integer, index=True, nullable=False)
    voucher_id: Mapped[int] = mapped_column(Integer, index=True, nullable=False)
    order_no: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="created", nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), nullable=False
    )
