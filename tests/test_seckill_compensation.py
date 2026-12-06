# W5 Day4/审查修复：按失败原因补偿（瞬态回滚 / DB 售罄对齐 / 已购保留标记 / 取消补偿）
import asyncio
import uuid
from datetime import datetime, timedelta

from redis import asyncio as aioredis
from sqlalchemy.exc import IntegrityError

from app.seckill.service import AlreadyBought, SoldOut, seckill_sync


class FakeSV:
    def __init__(self):
        now = datetime.utcnow()
        self.begin_time = now - timedelta(hours=1)
        self.end_time = now + timedelta(hours=1)


class FakeVoucher:
    def __init__(self, stock):
        self.stock = stock


class _BaseDb:
    """最小会话桩：get 返回假对象，add/rollback 无害。"""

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

    def add(self, obj):
        pass

    async def rollback(self):
        pass


class FailingDb(_BaseDb):
    """模拟 DB 连接故障：execute/commit 抛 RuntimeError。"""

    async def execute(self, *a, **k):
        raise RuntimeError("db down")

    async def commit(self):
        raise RuntimeError("db down")


class FakeResult:
    def __init__(self, rowcount):
        self.rowcount = rowcount


class ZeroStockDb(_BaseDb):
    """DB 库存为 0（与 Redis 不一致）：乐观锁 UPDATE rowcount=0。"""

    async def execute(self, *a, **k):
        return FakeResult(0)

    async def commit(self):
        pass


class IntegrityDb(_BaseDb):
    """提交时订单唯一索引冲突（模拟：用户已有订单，Redis 已购标记丢失）。"""

    async def execute(self, *a, **k):
        return FakeResult(1)

    async def commit(self):
        raise IntegrityError("u", "p", Exception("duplicate"))

    async def scalar(self, *a, **k):
        return 1          # 存在该用户的既有订单


class CancelDb(_BaseDb):
    """提交时任务被取消（CancelledError 属于 BaseException）。"""

    async def execute(self, *a, **k):
        return FakeResult(1)

    async def commit(self):
        raise asyncio.CancelledError()


def _redis():
    return aioredis.from_url("redis://127.0.0.1:6379/0", decode_responses=True)


def _keys(vid):
    return f"seckill:stock:{vid}", f"seckill:order:{vid}"


def test_db_failure_compensates_redis():
    vid = f"c{uuid.uuid4().hex[:8]}"
    stock_key, bought_key = _keys(vid)

    async def go():
        redis = _redis()
        await redis.set(stock_key, 5)
        await redis.delete(bought_key)
        try:
            try:
                await seckill_sync(vid, 999, FailingDb(stock=5), redis)
                assert False, "DB 失败应向上抛出"
            except RuntimeError:
                pass
            assert await redis.get(stock_key) == "5"
            assert await redis.sismember(bought_key, "999") == 0
        finally:
            await redis.delete(stock_key, bought_key)
            await redis.aclose()

    asyncio.run(go())


def test_db_stock_zero_aligns_redis_to_sold_out():
    """Redis 有货、DB 无货：把 Redis 对齐为 0（而不是 INCR 恢复，避免闸门永久失效）。"""
    vid = f"c{uuid.uuid4().hex[:8]}"
    stock_key, bought_key = _keys(vid)

    async def go():
        redis = _redis()
        await redis.set(stock_key, 5)
        await redis.delete(bought_key)
        try:
            try:
                await seckill_sync(vid, 998, ZeroStockDb(stock=0), redis)
                assert False, "应抛 SoldOut"
            except SoldOut:
                pass
            assert await redis.get(stock_key) == "0"   # 对齐 DB：售罄
            assert await redis.sismember(bought_key, "998") == 0
        finally:
            await redis.delete(stock_key, bought_key)
            await redis.aclose()

    asyncio.run(go())


def test_integrity_conflict_keeps_bought_marker():
    """唯一冲突且用户已有订单：恢复库存，但不得撤销该用户的已购标记。"""
    vid = f"c{uuid.uuid4().hex[:8]}"
    stock_key, bought_key = _keys(vid)

    async def go():
        redis = _redis()
        await redis.set(stock_key, 5)
        await redis.delete(bought_key)
        try:
            try:
                await seckill_sync(vid, 997, IntegrityDb(stock=5), redis)
                assert False, "应抛 AlreadyBought"
            except AlreadyBought:
                pass
            assert await redis.get(stock_key) == "5"          # 库存恢复
            assert await redis.sismember(bought_key, "997") == 1  # 已购标记保留
        finally:
            await redis.delete(stock_key, bought_key)
            await redis.aclose()

    asyncio.run(go())


def test_cancelled_task_compensates_and_reraises():
    """任务被取消（CancelledError）：补偿后必须继续向上抛，不能吞掉取消信号。"""
    vid = f"c{uuid.uuid4().hex[:8]}"
    stock_key, bought_key = _keys(vid)

    async def go():
        redis = _redis()
        await redis.set(stock_key, 5)
        await redis.delete(bought_key)
        try:
            try:
                await seckill_sync(vid, 996, CancelDb(stock=5), redis)
                assert False, "应传播 CancelledError"
            except asyncio.CancelledError:
                pass
            assert await redis.get(stock_key) == "5"
            assert await redis.sismember(bought_key, "996") == 0
        finally:
            await redis.delete(stock_key, bought_key)
            await redis.aclose()

    asyncio.run(go())
