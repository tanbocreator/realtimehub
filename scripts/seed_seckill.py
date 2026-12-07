"""W5：创建演示秒杀券并预热库存（幂等，含活动期 TTL）。

用法（仓库根目录）：.venv/bin/python -m scripts.seed_seckill
"""
import asyncio
from datetime import datetime, timedelta

from redis import asyncio as aioredis
from sqlalchemy import select

from app.core.config import REDIS_HOST, REDIS_PORT
from app.db.base import AsyncSessionLocal, engine
from app.seckill.models import SeckillVoucher, Voucher

TITLE = "演示秒杀券"


async def _seed():
    end_time = None
    async with AsyncSessionLocal() as db:
        voucher = await db.scalar(select(Voucher).where(Voucher.title == TITLE))
        if voucher is None:
            voucher = Voucher(shop_id=1, title=TITLE, price=9.90, stock=100, type=1)
            db.add(voucher)
            await db.commit()
            await db.refresh(voucher)
            now = datetime.utcnow()
            end_time = now + timedelta(hours=2)
            db.add(
                SeckillVoucher(
                    voucher_id=voucher.id,
                    begin_time=now - timedelta(hours=1),
                    end_time=end_time,
                )
            )
            await db.commit()
        else:
            # 已存在：刷新活动时间窗（便于反复演示），保留当前库存
            sv = await db.get(SeckillVoucher, voucher.id)
            now = datetime.utcnow()
            if sv is None:
                sv = SeckillVoucher(
                    voucher_id=voucher.id,
                    begin_time=now - timedelta(hours=1),
                    end_time=now + timedelta(hours=2),
                )
                db.add(sv)
            else:
                sv.begin_time = now - timedelta(hours=1)
                sv.end_time = now + timedelta(hours=2)
            await db.commit()
            end_time = sv.end_time

    redis = await aioredis.from_url(
        f"redis://{REDIS_HOST}:{REDIS_PORT}", decode_responses=True
    )
    try:
        stock_key = f"seckill:stock:{voucher.id}"
        await redis.set(stock_key, voucher.stock)
        # 活动期 TTL：结束时间 + 300 秒宽限（spec §4.2）
        if end_time is not None:
            ttl = max(int((end_time - datetime.utcnow()).total_seconds()) + 300, 60)
            await redis.expire(stock_key, ttl)
        await redis.delete(f"seckill:order:{voucher.id}")
        print(f"voucher_id={voucher.id} stock={voucher.stock}（Redis 库存已预热）")
    finally:
        await redis.aclose()


async def main() -> None:
    """入口：无论成功还是异常，都释放数据库引擎连接。"""
    try:
        await _seed()
    finally:
        await engine.dispose()


if __name__ == "__main__":

    asyncio.run(main())
