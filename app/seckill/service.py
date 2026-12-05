"""秒杀服务（W5 Day3：Lua 闸门 + 同步订单；Day4 加乐观锁）。"""
from datetime import datetime
from pathlib import Path

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.snowflake import next_order_id
from app.seckill.models import Order, SeckillVoucher, Voucher

LUA_PATH = Path(__file__).parent / "lua" / "seckill.lua"
_lua_sha: str | None = None   # 进程内缓存脚本 SHA，避免每次传输脚本体


class SeckillError(Exception):
    """秒杀业务异常基类。"""


class SoldOut(SeckillError):
    """库存不足。"""


class AlreadyBought(SeckillError):
    """该用户已购买过（一人一单）。"""


class NotActive(SeckillError):
    """不在秒杀活动时间窗内。"""


def _keys(voucher_id: int) -> tuple[str, str]:
    return f"seckill:stock:{voucher_id}", f"seckill:order:{voucher_id}"


async def _run_lua(redis, stock_key: str, bought_key: str, user_id: int) -> int:
    """执行 Lua 原子脚本；NOSCRIPT（Redis 重启）时自动重载。"""
    global _lua_sha
    script = LUA_PATH.read_text(encoding="utf-8")
    if _lua_sha is None:
        _lua_sha = await redis.script_load(script)
    try:
        return await redis.evalsha(_lua_sha, 2, stock_key, bought_key, str(user_id))
    except Exception as exc:
        if "NOSCRIPT" in str(exc):
            _lua_sha = await redis.script_load(script)
            return await redis.evalsha(_lua_sha, 2, stock_key, bought_key, str(user_id))
        raise


async def _compensate(redis, stock_key: str, bought_key: str, user_id: int) -> None:
    """DB 失败时的反向补偿：库存 +1、撤销已购标记（best-effort）。"""
    try:
        await redis.incr(stock_key)
    except Exception as exc:
        print("compensate incr failed:", exc)
    try:
        await redis.srem(bought_key, str(user_id))
    except Exception as exc:
        print("compensate srem failed:", exc)


async def seckill(voucher_id: int, user_id: int, db: AsyncSession, redis) -> dict:
    """抢购：时间窗校验 → Lua 原子闸门 → 同步事务写订单。"""
    # 1) 时间窗校验
    sv = await db.get(SeckillVoucher, voucher_id)
    if sv is None:
        raise NotActive()
    now = datetime.utcnow()
    if not (sv.begin_time <= now <= sv.end_time):
        raise NotActive()

    # 2) Lua 原子闸门：查库存 → 判重 → 扣减 → 标记
    stock_key, bought_key = _keys(voucher_id)
    code = await _run_lua(redis, stock_key, bought_key, user_id)
    if code == -1:
        raise SoldOut()
    if code == -2:
        raise AlreadyBought()

    # 3) 同步事务：扣库存 + 写订单（唯一索引兜底一人一单）
    order_id = next_order_id()
    order = Order(
        id=order_id,
        user_id=user_id,
        voucher_id=voucher_id,
        order_no=str(order_id),
        status="created",
    )
    try:
        voucher = await db.get(Voucher, voucher_id)
        if voucher is None:
            raise NotActive()
        # Task3 先普通扣减；Task4 改为乐观锁条件扣减
        voucher.stock = (voucher.stock or 0) - 1
        db.add(order)
        await db.commit()
    except IntegrityError:
        await db.rollback()
        await _compensate(redis, stock_key, bought_key, user_id)
        raise AlreadyBought()
    except SeckillError:
        await db.rollback()
        await _compensate(redis, stock_key, bought_key, user_id)
        raise
    except Exception:
        await db.rollback()
        await _compensate(redis, stock_key, bought_key, user_id)
        raise

    return {"order_id": order_id, "order_no": str(order_id), "status": "created"}
