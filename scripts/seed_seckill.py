"""W5：创建演示秒杀券并预热库存（幂等）。

用法（仓库根目录）：.venv/bin/python -m scripts.seed_seckill
"""
import asyncio
from datetime import datetime, timedelta

from redis import asyncio as aioredis
from sqlalchemy import select

from app.core.config import REDIS_HOST, REDIS_PORT
from app.db.base import AsyncSessionLocal
from app.seckill.models import SeckillVoucher, Voucher

TITLE = "演示秒杀券"


async def main():
    async with AsyncSessionLocal() as db:
        voucher = await db.scalar(select(Voucher).where(Voucher.title == TITLE))
        if voucher is None:
            voucher = Voucher(shop_id=1, title=TITLE, price=9.90, stock=100, type=1)
            db.add(voucher)
            await db.commit()
            await db.refresh(voucher)
            now = datetime.utcnow()
            db.add(
                SeckillVoucher(
                    voucher_id=voucher.id,
                    begin_time=now - timedelta(hours=1),
                    end_time=now + timedelta(hours=2),
                )
            )
            await db.commit()
        else:
            # 已存在：不改 DB 库存（保留现状）
            pass

    redis = await aioredis.from_url(
        f"redis://{REDIS_HOST}:{REDIS_PORT}", decode_responses=True
    )
    try:
        await redis.set(f"seckill:stock:{voucher.id}", voucher.stock)
        await redis.delete(f"seckill:order:{voucher.id}")
        print(f"voucher_id={voucher.id} stock={voucher.stock}（Redis 库存已预热）")
    finally:
        await redis.aclose()


if __name__ == "__main__":
    asyncio.run(main())
