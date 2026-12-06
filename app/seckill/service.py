"""秒杀服务（W5；含审查加固：NOSCRIPT 回退、按原因补偿、缺 key 语义、可观测性）。"""
import asyncio
import logging
from datetime import datetime
from pathlib import Path

from redis.exceptions import NoScriptError
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.snowflake import next_order_id
from app.seckill.models import Order, SeckillVoucher, Voucher

logger = logging.getLogger(__name__)

LUA_PATH = Path(__file__).parent / "lua" / "seckill.lua"
# W6 Day5 修复 I-1：闸门 + XADD 合并成一个原子脚本
LUA_ORDER_PATH = Path(__file__).parent / "lua" / "seckill_order.lua"
# 秒杀订单流（W6 异步下单：生产者 XADD / 消费者组 order_persist）
ORDER_STREAM = "stream.orders"
# 模块导入时缓存脚本内容，避免每请求同步磁盘 IO
LUA_TEXT = LUA_PATH.read_text(encoding="utf-8")
LUA_ORDER_TEXT = LUA_ORDER_PATH.read_text(encoding="utf-8")
_lua_sha: str | None = None         # 进程内缓存脚本 SHA（闸门）
_lua_order_sha: str | None = None   # 进程内缓存脚本 SHA（闸门+入队）


class SeckillError(Exception):
    """秒杀业务异常基类。"""


class SoldOut(SeckillError):
    """库存不足。"""


class AlreadyBought(SeckillError):
    """该用户已购买过（一人一单）。"""


class NotActive(SeckillError):
    """不在秒杀活动时间窗内。"""


class ServiceUnavailable(SeckillError):
    """库存未预热 / Redis 数据丢失等系统状态（不是业务售罄）。"""


def _keys(voucher_id: int) -> tuple[str, str]:
    return f"seckill:stock:{voucher_id}", f"seckill:order:{voucher_id}"


async def _run_lua(redis, stock_key: str, bought_key: str, user_id: int) -> int:
    """执行 Lua 原子脚本；脚本缓存丢失（NoScriptError）时自动重载。

    注意：redis-py 的 NoScriptError 消息是 "No matching script. Please use EVAL."，
    不含 "NOSCRIPT" 字样——必须按异常类型捕获。
    """
    global _lua_sha
    if _lua_sha is None:
        _lua_sha = await redis.script_load(LUA_TEXT)
    try:
        return await redis.evalsha(_lua_sha, 2, stock_key, bought_key, str(user_id))
    except NoScriptError:
        _lua_sha = await redis.script_load(LUA_TEXT)
        return await redis.evalsha(_lua_sha, 2, stock_key, bought_key, str(user_id))


async def _run_lua_order(
    redis,
    stock_key: str,
    bought_key: str,
    stream_key: str,
    user_id: int,
    order_id: int,
    voucher_id: int,
) -> int:
    """执行"闸门 + 入队"原子脚本；脚本缓存丢失（NoScriptError）时自动重载。

    闸门扣减与 XADD 在同一个 Lua 脚本内完成，客户端断连/超时/取消都不会留下
    "已扣库存但事件未入队"的中间状态（W6 审查 I-1 修复）。
    """
    global _lua_order_sha
    keys = (stock_key, bought_key, stream_key)
    args = (str(user_id), str(order_id), str(voucher_id))
    if _lua_order_sha is None:
        _lua_order_sha = await redis.script_load(LUA_ORDER_TEXT)
    try:
        return await redis.evalsha(_lua_order_sha, 3, *keys, *args)
    except NoScriptError:
        _lua_order_sha = await redis.script_load(LUA_ORDER_TEXT)
        return await redis.evalsha(_lua_order_sha, 3, *keys, *args)


async def _safe_rollback(db: AsyncSession) -> None:
    try:
        await db.rollback()
    except Exception:
        logger.exception("seckill rollback failed")


async def _compensate_full(
    redis, stock_key: str, bought_key: str, user_id: int, *, reason: str
) -> None:
    """瞬态失败：库存 +1、撤销已购标记（best-effort，分步记录日志）。"""
    try:
        await redis.incr(stock_key)
    except Exception:
        logger.exception("compensate incr failed reason=%s stock=%s", reason, stock_key)
    try:
        await redis.srem(bought_key, str(user_id))
    except Exception:
        logger.exception(
            "compensate srem failed reason=%s bought=%s user=%s",
            reason, bought_key, user_id,
        )


async def _align_sold_out(
    redis, stock_key: str, bought_key: str, user_id: int
) -> None:
    """DB 已无库存：把 Redis 对齐为售罄（置 0 + 撤标记），而不是 INCR 恢复。"""
    try:
        await redis.set(stock_key, 0)
    except Exception:
        logger.exception("align stock failed stock=%s", stock_key)
    try:
        await redis.srem(bought_key, str(user_id))
    except Exception:
        logger.exception("align srem failed bought=%s user=%s", bought_key, user_id)


async def _has_existing_order(
    db: AsyncSession, user_id: int, voucher_id: int
) -> bool:
    """唯一冲突时判断：该用户是否已有该券的订单（区分"重复购买"与会话异常）。"""
    try:
        row = await db.scalar(
            select(Order.id).where(
                Order.user_id == user_id, Order.voucher_id == voucher_id
            )
        )
        return row is not None
    except Exception:
        logger.exception(
            "check existing order failed user=%s voucher=%s", user_id, voucher_id
        )
        return False


async def seckill_sync(voucher_id: int, user_id: int, db: AsyncSession, redis) -> dict:
    """抢购：时间窗校验 → Lua 原子闸门 → 乐观锁事务写订单（失败按原因补偿）。"""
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
    if code == -3:
        # 库存 key 不存在：未预热/Redis 丢数据——系统状态，不能伪装成售罄
        logger.error("seckill stock key missing: %s", stock_key)
        raise ServiceUnavailable()

    # 3) 乐观锁事务：条件扣库存 + 插订单（唯一索引兜底一人一单）
    order_id = next_order_id()
    order = Order(
        id=order_id,
        user_id=user_id,
        voucher_id=voucher_id,
        order_no=str(order_id),
        status="created",
    )
    compensated = False
    try:
        result = await db.execute(
            update(Voucher)
            .where(Voucher.id == voucher_id, Voucher.stock > 0)
            .values(stock=Voucher.stock - 1)
        )
        if result.rowcount == 0:
            # DB 实际无货（与 Redis 不一致）：对齐 Redis 为售罄，拒绝请求
            await _align_sold_out(redis, stock_key, bought_key, user_id)
            compensated = True
            raise SoldOut()
        db.add(order)
        await db.commit()
    except IntegrityError:
        await _safe_rollback(db)
        if not compensated:
            if await _has_existing_order(db, user_id, voucher_id):
                # 用户已有订单：恢复库存，但保留"已购"标记（不得撤销闸门防线）
                try:
                    await redis.incr(stock_key)
                except Exception:
                    logger.exception("integrity incr failed stock=%s", stock_key)
            else:
                await _compensate_full(
                    redis, stock_key, bought_key, user_id, reason="integrity"
                )
        raise AlreadyBought()
    except asyncio.CancelledError:
        # 请求被取消/进程被杀：补偿后必须继续传播取消信号
        await _safe_rollback(db)
        if not compensated:
            await _compensate_full(
                redis, stock_key, bought_key, user_id, reason="cancelled"
            )
        raise
    except SeckillError:
        await _safe_rollback(db)
        if not compensated:
            await _compensate_full(
                redis, stock_key, bought_key, user_id, reason="lua_db_mismatch"
            )
        raise
    except Exception:
        await _safe_rollback(db)
        if not compensated:
            await _compensate_full(
                redis, stock_key, bought_key, user_id, reason="db_error"
            )
        raise

    # 雪花 ID 超出 JS 安全整数范围：以字符串返回，避免前端精度丢失
    return {"order_id": str(order_id), "order_no": str(order_id), "status": "created"}


async def seckill_async(voucher_id: int, user_id: int, db: AsyncSession, redis) -> dict:
    """异步抢购：时间窗校验（只读）→ 生成 order_id → Lua 原子闸门+入队 → 立即返回。

    与同步版 seckill_sync() 的区别：闸门通过后不扣 DB 库存、不插订单，
    只把事件写入 stream.orders，由 order_consumer 异步落库（削峰）。
    闸门与入队在同一 Lua 脚本内完成，不存在"扣了库存却没入队"的窗口。
    """
    sv = await db.get(SeckillVoucher, voucher_id)
    if sv is None:
        raise NotActive()
    now = datetime.utcnow()
    if not (sv.begin_time <= now <= sv.end_time):
        raise NotActive()

    # 先生成雪花 ID：时钟异常在这里抛出，此时尚未修改任何状态
    order_id = next_order_id()
    stock_key, bought_key = _keys(voucher_id)
    code = await _run_lua_order(
        redis, stock_key, bought_key, ORDER_STREAM, user_id, order_id, voucher_id
    )
    if code == -1:
        raise SoldOut()
    if code == -2:
        raise AlreadyBought()
    if code == -3:
        logger.error("seckill stock key missing: %s", stock_key)
        raise ServiceUnavailable()
    return {"order_id": str(order_id), "status": "queued"}
