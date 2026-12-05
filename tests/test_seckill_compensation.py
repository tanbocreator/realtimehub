# W5 Day4：DB 失败/库存不一致时的 Redis 补偿
import asyncio
import uuid
from datetime import datetime, timedelta

from redis import asyncio as aioredis

from app.seckill.service import SoldOut, seckill


class FakeSV:
    """假的活动时间窗（当前在窗口内）。"""

    def __init__(self):
        now = datetime.utcnow()
        self.begin_time = now - timedelta(hours=1)
        self.end_time = now + timedelta(hours=1)


class FakeVoucher:
    def __init__(self, stock):
        self.stock = stock


class FailingDb:
    """get 返回假对象；execute/commit 抛错（模拟 DB 故障）。"""

    def __init__(self, stock):
        self._sv = FakeSV()
        self._v = FakeVoucher(stock)

    async def get(self, model, pk):
        from app.seckill.models import SeckillVoucher, Voucher

        if model is SeckillVoucher:
            return self._sv
        if model is Voucher:
            return self._v
        return None

    async def execute(self, *args, **kwargs):
        raise RuntimeError("db down")

    async def commit(self):
        raise RuntimeError("db down")

    async def rollback(self):
        pass

    def add(self, obj):
        pass


class FakeResult:
    rowcount = 0


class ZeroStockDb:
    """DB 库存为 0（与 Redis 不一致）；（伪）乐观锁 UPDATE 返回 rowcount=0。"""

    def __init__(self):
        self._sv = FakeSV()
        self._v = FakeVoucher(0)

    async def get(self, model, pk):
        from app.seckill.models import SeckillVoucher, Voucher

        if model is SeckillVoucher:
            return self._sv
        if model is Voucher:
            return self._v
        return None

    async def execute(self, *args, **kwargs):
        return FakeResult()

    async def commit(self):
        pass

    async def rollback(self):
        pass

    def add(self, obj):
        pass


def _redis():
    return aioredis.from_url("redis://127.0.0.1:6379/0", decode_responses=True)


def test_db_failure_compensates_redis():
    """DB 写失败：Redis 库存回滚 +1、已购集合不含该用户。"""
    vid = f"c{uuid.uuid4().hex[:8]}"
    stock_key, bought_key = f"seckill:stock:{vid}", f"seckill:order:{vid}"

    async def go():
        redis = _redis()
        await redis.set(stock_key, 5)
        await redis.delete(bought_key)
        try:
            try:
                await seckill(vid, 999, FailingDb(stock=5), redis)
                assert False, "DB 失败应向上抛出"
            except RuntimeError:
                pass
            assert await redis.get(stock_key) == "5"
            assert await redis.sismember(bought_key, "999") == 0
        finally:
            await redis.delete(stock_key, bought_key)
            await redis.aclose()

    asyncio.run(go())


def test_db_stock_zero_raises_sold_out_and_compensates():
    """Redis 有货但 DB 库存为 0（不一致）：乐观锁 rowcount=0 → SoldOut 并补偿。"""
    vid = f"c{uuid.uuid4().hex[:8]}"
    stock_key, bought_key = f"seckill:stock:{vid}", f"seckill:order:{vid}"

    async def go():
        redis = _redis()
        await redis.set(stock_key, 5)
        await redis.delete(bought_key)
        try:
            try:
                await seckill(vid, 998, ZeroStockDb(), redis)
                assert False, "应抛 SoldOut"
            except SoldOut:
                pass
            # 补偿：Redis 库存恢复、已购撤销
            assert await redis.get(stock_key) == "5"
            assert await redis.sismember(bought_key, "998") == 0
        finally:
            await redis.delete(stock_key, bought_key)
            await redis.aclose()

    asyncio.run(go())
