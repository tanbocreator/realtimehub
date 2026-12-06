"""秒杀订单消费者（W6 Day3；Day5 修复 I-2/I-3）：stream.orders → 乐观锁写 MySQL → XACK。

独立进程：`python -u -m app.seckill.order_consumer`
- 组 order_persist / worker order-worker-1；组从 0 创建（订单事件按主键幂等，重放安全）
- 先 commit 后 ACK；四态结果（created/duplicate/stock_exhausted/conflict）都会 ACK
- conflict 回补 Redis 库存、stock_exhausted 对齐 Redis 为 0（防止"假成功"扩散）
- 崩溃遗留 Pending 用 XAUTOCLAIM 认领补写
- 生产端不再按 MAXLEN 裁剪；本进程在 Pending 清空后按最后投递 ID 安全裁剪
"""
import asyncio
import logging

from redis import asyncio as aioredis
from redis.exceptions import ResponseError
from sqlalchemy import update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import REDIS_HOST, REDIS_PORT
from app.db.base import AsyncSessionLocal
from app.seckill.models import Order, Voucher
from app.seckill.service import ORDER_STREAM

logger = logging.getLogger(__name__)

GROUP = "order_persist"
CONSUMER = "order-worker-1"
READ_COUNT = 10
BLOCK_MS = 5000
RECLAIM_MIN_IDLE_MS = 10_000


def _stock_key(voucher_id: int) -> str:
    return f"seckill:stock:{voucher_id}"


def _bought_key(voucher_id: int) -> str:
    return f"seckill:order:{voucher_id}"


async def _compensate_stock(
    redis, voucher_id: int, *, reason: str, remove_bought: bool = False,
    user_id: int | None = None,
) -> None:
    """best-effort 回补 Redis 库存（默认保留已购标记，防止反复重试）。"""
    if redis is None:
        return
    try:
        await redis.incr(_stock_key(voucher_id))
    except Exception:
        logger.exception(
            "order compensate incr failed reason=%s voucher=%s", reason, voucher_id
        )
    if remove_bought and user_id is not None:
        try:
            await redis.srem(_bought_key(voucher_id), str(user_id))
        except Exception:
            logger.exception(
                "order compensate srem failed reason=%s voucher=%s user=%s",
                reason, voucher_id, user_id,
            )


async def _align_stock_zero(redis, voucher_id: int, *, reason: str) -> None:
    """DB 已无库存：把 Redis 库存对齐为 0，阻止后续用户继续"假成功"。"""
    if redis is None:
        return
    try:
        await redis.set(_stock_key(voucher_id), 0)
    except Exception:
        logger.exception(
            "order align stock failed reason=%s voucher=%s", reason, voucher_id
        )


async def process_order_event(db: AsyncSession, event: dict, redis=None) -> str:
    """处理一条订单事件，返回 created / duplicate / stock_exhausted / conflict。

    redis 可选：传入时在 conflict / stock_exhausted 场景做库存补偿或对齐。
    """
    try:
        order_id = int(event["order_id"])
        user_id = int(event["user_id"])
        voucher_id = int(event["voucher_id"])
    except (KeyError, TypeError, ValueError):
        logger.error("invalid order event: %s", event)
        return "conflict"

    # 幂等：同一 order_id 已存在 → 重复投递
    existing = await db.get(Order, order_id)
    if existing is not None:
        if existing.user_id == user_id and existing.voucher_id == voucher_id:
            return "duplicate"
        # 雪花 machine_id 冲突等异常：该 order_id 已属于别的用户/券，本事件不能落单
        logger.error(
            "order id collision order=%s existing_user=%s existing_voucher=%s "
            "event_user=%s event_voucher=%s",
            order_id, existing.user_id, existing.voucher_id, user_id, voucher_id,
        )
        # 完整补偿（库存回补 + 撤销已购标记），允许用户用新 ID 重试
        await _compensate_stock(
            redis, voucher_id, reason="order_id_collision",
            remove_bought=True, user_id=user_id,
        )
        return "conflict"

    try:
        # 乐观锁扣库存：DB 实际无货时放弃该事件（ACK，防止无限重试）
        result = await db.execute(
            update(Voucher)
            .where(Voucher.id == voucher_id, Voucher.stock > 0)
            .values(stock=Voucher.stock - 1)
        )
        if result.rowcount == 0:
            await db.rollback()
            # 对齐 Redis 为售罄：否则后续用户仍能过闸门，形成持续"假成功"
            await _align_stock_zero(redis, voucher_id, reason="db_stock_exhausted")
            logger.error(
                "order event stock exhausted voucher=%s order=%s", voucher_id, order_id
            )
            return "stock_exhausted"
        db.add(
            Order(
                id=order_id,
                user_id=user_id,
                voucher_id=voucher_id,
                order_no=str(order_id),
                status="created",
            )
        )
        await db.commit()
    except IntegrityError:
        await db.rollback()
        if await db.get(Order, order_id) is not None:
            return "duplicate"
        # 用户已有其他订单（如 seed 重置已购集合后二次通过闸门）：
        # 本事件不落单，回补闸门扣掉的库存；保留已购标记防止反复尝试
        await _compensate_stock(redis, voucher_id, reason="user_unique_conflict")
        logger.error(
            "order conflict voucher=%s user=%s order=%s",
            voucher_id, user_id, order_id,
        )
        return "conflict"
    return "created"


async def ensure_group(redis, key: str = ORDER_STREAM) -> None:
    """建消费者组；订单事件按主键幂等，从 0 创建可安全重放（与聊天流的 $ 不同）。"""
    try:
        await redis.xgroup_create(key, GROUP, id="0", mkstream=True)
    except ResponseError as exc:
        if "BUSYGROUP" not in str(exc):
            raise


async def trim_stream(redis, key: str = ORDER_STREAM, group: str = GROUP) -> int:
    """安全裁剪历史条目：仅当该组没有 Pending 时，按"最后投递 ID"删除旧消息。

    生产端已不再使用固定 MAXLEN（会删掉未投递事件导致静默丢单）；
    这里只删除"已经投递且全部 ACK"的历史，保留最后一条投递位置。
    """
    summary = await redis.xpending(key, group)
    pending = summary.get("pending", 0) if isinstance(summary, dict) else 0
    if pending:
        return 0
    last_id = None
    for g in await redis.xinfo_groups(key):
        if g.get("name") == group:
            last_id = g.get("last-delivered-id")
            break
    if not last_id or last_id == "0-0":
        return 0
    # 精确裁剪：只删 ID < last_id 的条目，语义可预期
    return await redis.xtrim(key, minid=last_id, approximate=False)


async def reclaim_pending(
    redis, session_factory, min_idle_ms: int = RECLAIM_MIN_IDLE_MS
) -> int:
    """认领已投递未 ACK 的订单事件并补处理（消费者崩溃恢复）。"""
    processed = 0
    start_id = "0-0"
    while True:
        res = await redis.xautoclaim(
            ORDER_STREAM, GROUP, CONSUMER,
            min_idle_time=min_idle_ms, start_id=start_id, count=100,
        )
        cursor, messages = res[0], res[1]
        deleted = res[2] if len(res) > 2 else []
        if deleted:
            # 事件在 Pending 期间被裁剪/删除：订单已无法补写，必须告警
            logger.error("order pending entries lost (trimmed/deleted): %s", deleted)
        for e_id, fields in messages:
            fields = fields or {}
            try:
                async with session_factory() as db:
                    await process_order_event(db, fields, redis)
            except Exception:
                logger.exception("reclaim process failed id=%s", e_id)
                continue
            await redis.xack(ORDER_STREAM, GROUP, e_id)
            processed += 1
        if cursor == "0-0":
            return processed
        start_id = cursor


async def consume_once(redis, session_factory) -> int:
    """读一批事件并处理（返回处理条数）。"""
    resp = await redis.xreadgroup(
        GROUP, CONSUMER, {ORDER_STREAM: ">"}, count=READ_COUNT, block=BLOCK_MS
    )
    if not resp:
        return 0
    processed = 0
    for _stream, messages in resp:
        for e_id, fields in messages:
            fields = fields or {}
            try:
                async with session_factory() as db:
                    status = await process_order_event(db, fields, redis)
            except Exception:
                logger.exception("process order event failed id=%s", e_id)
                continue  # 不 ACK，留给重试
            logger.info("order event %s -> %s", e_id, status)
            await redis.xack(ORDER_STREAM, GROUP, e_id)
            processed += 1
    return processed


async def consume_loop(redis, session_factory) -> None:
    await ensure_group(redis)
    logger.info("order consumer watching %s", ORDER_STREAM)
    while True:
        try:
            await reclaim_pending(redis, session_factory)
        except Exception as exc:
            logger.exception("order reclaim error")
            if "NOGROUP" in str(exc):
                try:
                    await ensure_group(redis)
                except Exception:
                    logger.exception("order regroup failed")
        try:
            processed = await consume_once(redis, session_factory)
            if processed:
                try:
                    await trim_stream(redis)
                except Exception:
                    logger.exception("order trim error")
        except Exception as exc:
            logger.exception("order consume error")
            if "NOGROUP" in str(exc):
                try:
                    await ensure_group(redis)
                except Exception:
                    logger.exception("order regroup failed")
            await asyncio.sleep(2)


async def main() -> None:
    logging.basicConfig(level=logging.INFO)
    redis = await aioredis.from_url(
        f"redis://{REDIS_HOST}:{REDIS_PORT}", encoding="utf-8", decode_responses=True
    )
    try:
        while True:
            try:
                await consume_loop(redis, AsyncSessionLocal)
            except Exception:
                logger.exception("order consumer crashed; restarting")
                await asyncio.sleep(3)
    finally:
        await redis.aclose()


if __name__ == "__main__":
    asyncio.run(main())
