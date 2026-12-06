"""W7 Day1 压测准备：创建独立商铺/用户/券并预热 Redis。

用法（仓库根目录）：
    PYTHONPATH=. .venv/bin/python scripts/loadtest_setup.py

输出：
    /tmp/realtimehub_loadtest.json -> {"shop_id": int, "voucher_id": int, "tokens": [str, ...]}
"""
import asyncio
import json
import uuid
from datetime import datetime, timedelta
from pathlib import Path

from redis import asyncio as aioredis

from app.auth.models import User
from app.core.config import REDIS_HOST, REDIS_PORT
from app.core.security import create_access_token, hash_password
from app.db.base import AsyncSessionLocal, engine
from app.seckill.models import SeckillVoucher, Voucher
from app.social.models import Shop

N_USERS = 300          # 秒杀压测用户数 = 券库存
STOCK = 300
OUT = Path("/tmp/realtimehub_loadtest.json")


async def main() -> None:
    pw = hash_password("x")   # 复用同一个密码哈希，压测不经过密码校验
    async with AsyncSessionLocal() as db:
        # 1) 独立压测商铺（用于商铺详情热缓存压测）
        shop = Shop(
            name="压测商铺-" + uuid.uuid4().hex[:8],
            type_id=1,
            address="压测地址",
        )
        db.add(shop)
        await db.commit()
        await db.refresh(shop)

        # 2) 300 个独立用户（每个 token 只能下一次单）
        users = [
            User(
                phone="19" + str(uuid.uuid4().int)[:9],
                password_hash=pw,
                nickname="lt" + uuid.uuid4().hex[:6],
            )
            for _ in range(N_USERS)
        ]
        db.add_all(users)
        await db.commit()

        # 3) 一张 stock=300 的券（UTC 活动窗口，避开时区坑）
        v = Voucher(
            shop_id=shop.id,
            title="压测券-" + uuid.uuid4().hex[:8],
            price=1,
            stock=STOCK,
            type=1,
        )
        db.add(v)
        await db.commit()
        await db.refresh(v)
        now = datetime.utcnow()
        db.add(
            SeckillVoucher(
                voucher_id=v.id,
                begin_time=now - timedelta(hours=1),
                end_time=now + timedelta(hours=2),
            )
        )
        await db.commit()

        tokens = [create_access_token(str(u.id)) for u in users]
        shop_id, voucher_id = shop.id, v.id

    # 4) 预热 Redis 库存，清空本券已购集合
    redis = aioredis.from_url(
        f"redis://{REDIS_HOST}:{REDIS_PORT}", encoding="utf-8", decode_responses=True
    )
    await redis.set(f"seckill:stock:{voucher_id}", STOCK)
    await redis.delete(f"seckill:order:{voucher_id}")
    await redis.aclose()
    await engine.dispose()

    # 5) 供 locust / 秒杀压测脚本读取
    OUT.write_text(
        json.dumps(
            {"shop_id": shop_id, "voucher_id": voucher_id, "tokens": tokens}
        ),
        encoding="utf-8",
    )
    print(
        json.dumps(
            {"shop_id": shop_id, "voucher_id": voucher_id, "tokens": len(tokens)}
        )
    )


asyncio.run(main())
