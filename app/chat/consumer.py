"""聊天消息异步落库消费者（W4 Day4，含 Day5 可靠性加固）。

独立进程：`python -u -m app.chat.consumer`
- 对 chat:1/2/3 各建消费者组 message_persist（**从 $ 开始**：不重放历史，
  避免与旧同步落库行产生重复）
- XREADGROUP 读新消息 → persist_event 写 MySQL → XACK（先 commit 后 ack）
- 重复投递被 (room_id, e_id) 唯一索引幂等吸收
- 消费者崩溃遗留的 Pending 用 XAUTOCLAIM 认领补处理
- 每个房间独立监督循环：单房间异常不会拖垮其他房间
"""
import asyncio

from redis import asyncio as aioredis
from redis.exceptions import ResponseError
from sqlalchemy.exc import DataError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.chat.models import Message
from app.chat.ws.connection import ALLOWED_ROOMS
from app.core.config import REDIS_HOST, REDIS_PORT
from app.db.base import AsyncSessionLocal

GROUP = "message_persist"
CONSUMER = "worker-1"
READ_COUNT = 10
BLOCK_MS = 5000
RECLAIM_MIN_IDLE_MS = 10_000


async def persist_event(db: AsyncSession, room_id: str, event: dict) -> bool:
    """把一条 Stream 事件写入 message 表。

    - 非 comment 事件：不落库（返回 False，调用方仍会 ACK）
    - 重复 e_id：唯一索引兜底，返回 False
    - 永久性错误（如超长内容 DataError）：记录并返回 False（ACK 掉，
      避免每 10 秒无限重试、Pending 永久堆积）
    - 其他异常（连接类等）：向上抛出，不 ACK，等待重试
    """
    if event.get("type") != "comment":
        return False

    msg = Message(
        room_id=room_id,
        username=event.get("uname") or "unknown",
        content=str(event.get("msg", "")),
        e_id=event.get("e_id"),
    )
    db.add(msg)
    try:
        await db.commit()
    except IntegrityError:
        # (room_id, e_id) 唯一索引：重复投递直接忽略
        await db.rollback()
        return False
    except DataError as exc:
        # 永久性错误不可重试：丢弃该事件（ACK），记录便于排查
        await db.rollback()
        print("[consumer] drop invalid event:", exc)
        return False
    return True


async def ensure_group(redis, stream_key: str) -> None:
    """建消费者组（从 $ 开始，仅新消息）；组已存在（BUSYGROUP）视为正常。"""
    try:
        await redis.xgroup_create(stream_key, GROUP, id="$", mkstream=True)
    except ResponseError as exc:
        if "BUSYGROUP" not in str(exc):
            raise


async def reclaim_pending(
    redis, session_factory, room: str, min_idle_ms: int = RECLAIM_MIN_IDLE_MS
) -> int:
    """认领"已投递未 ACK"的滞留消息并补处理（消费者崩溃恢复）。

    XREADGROUP 的 `>` 不会重投 Pending 消息，必须 XAUTOCLAIM 认领。
    min_idle_ms 默认 10 秒：避免误抢正在处理中的消息。
    """
    key = f"{room}:stream"
    processed = 0
    start_id = "0-0"
    while True:
        res = await redis.xautoclaim(
            key, GROUP, CONSUMER,
            min_idle_time=min_idle_ms, start_id=start_id, count=100,
        )
        cursor, messages = res[0], res[1]
        for e_id, fields in messages:
            fields = fields or {}
            fields["e_id"] = e_id
            try:
                async with session_factory() as db:
                    await persist_event(db, room, fields)
            except Exception as exc:
                print("[consumer] reclaim persist error:", exc)
                continue
            await redis.xack(key, GROUP, e_id)
            processed += 1
        # 仅以游标回到 0-0 作为结束（本轮可能扫到条目但认领 0 条）
        if cursor == "0-0":
            return processed
        start_id = cursor


async def consume_room(redis, session_factory, room: str) -> None:
    """单房间消费循环：读新消息 → 落库 → ACK（先 commit 后 ack）。"""
    key = f"{room}:stream"
    await ensure_group(redis, key)
    print(f"[consumer] watching {key}")
    while True:
        # 先认领滞留消息（崩溃恢复）
        try:
            await reclaim_pending(redis, session_factory, room)
        except Exception as exc:
            print("[consumer] reclaim error:", exc)
        try:
            resp = await redis.xreadgroup(
                groupname=GROUP,
                consumername=CONSUMER,
                streams={key: ">"},
                count=READ_COUNT,
                block=BLOCK_MS,
            )
        except Exception as exc:
            print("[consumer] read error:", exc)
            if "NOGROUP" in str(exc):
                # 流/组被重建（Redis 重置、组被删）：立即重建组后继续
                try:
                    await ensure_group(redis, key)
                    continue
                except Exception as exc2:
                    print("[consumer] regroup failed:", exc2)
            await asyncio.sleep(2)
            continue
        if not resp:
            continue
        for _stream, messages in resp:
            for e_id, fields in messages:
                fields["e_id"] = e_id
                try:
                    async with session_factory() as db:
                        await persist_event(db, room, fields)
                except Exception as exc:
                    print("[consumer] persist error:", exc)
                    continue  # 不 ACK，留给重试
                # 落库成功 / 重复 / 非 comment / 永久错误都已处理 → ACK
                await redis.xack(key, GROUP, e_id)


async def supervise(redis, session_factory, room: str) -> None:
    """房间级监督：单房间异常（Redis 抖动/编码错误等）不影响其他房间。"""
    while True:
        try:
            await consume_room(redis, session_factory, room)
        except Exception as exc:
            print(f"[consumer] room {room} crashed:", exc)
            await asyncio.sleep(3)


async def main() -> None:
    redis = await aioredis.from_url(
        f"redis://{REDIS_HOST}:{REDIS_PORT}",
        encoding="utf-8",
        decode_responses=True,
    )
    try:
        await asyncio.gather(
            *[supervise(redis, AsyncSessionLocal, room) for room in ALLOWED_ROOMS]
        )
    finally:
        await redis.aclose()


if __name__ == "__main__":
    asyncio.run(main())
