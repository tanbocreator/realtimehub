"""秒杀订单消费者（W6 Day3）：stream.orders → 乐观锁写 MySQL → XACK。

独立进程：`python -u -m app.seckill.order_consumer`
- 组 order_persist / worker order-worker-1；组从 0 创建（订单事件按主键幂等，重放安全）
- 先 commit 后 ACK；四态结果（created/duplicate/stock_exhausted/conflict）都会 ACK
- 崩溃遗留 Pending 用 XAUTOCLAIM 认领补写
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


async def process_order_event(db: AsyncSession, event: dict) -> str:
    """处理一条订单事件，返回 created / duplicate / stock_exhausted / conflict。"""
    try:
        order_id = int(event["order_id"])
        user_id = int(event["user_id"])
        voucher_id = int(event["voucher_id"])
    except (KeyError, TypeError, ValueError):
        logger.error("invalid order event: %s", event)
        return "conflict"

    # 幂等：同一 order_id 已存在 → 重复投递
    if await db.get(Order, order_id) is not None:
        return "duplicate"

    try:
        # 乐观锁扣库存：DB 实际无货时放弃该事件（ACK，防止无限重试）
        result = await db.execute(
            update(Voucher)
            .where(Voucher.id == voucher_id, Voucher.stock > 0)
            .values(stock=Voucher.stock - 1)
        )
        if result.rowcount == 0:
            await db.rollback()
            logger.warning(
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
        for e_id, fields in messages:
            fields = fields or {}
            try:
                async with session_factory() as db:
                    await process_order_event(db, fields)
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
                    status = await process_order_event(db, fields)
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
            await consume_once(redis, session_factory)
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
