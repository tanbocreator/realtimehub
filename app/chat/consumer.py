"""聊天消息异步落库消费者（W4 Day4）。

独立进程：`python -m app.chat.consumer`
- 对 chat:1/2/3 的 Stream 各建消费者组 message_persist
- XREADGROUP 读新消息 → persist_event 写 MySQL → XACK（先 commit 后 ack）
- 重复投递被 (room_id, e_id) 唯一索引幂等吸收
"""
import asyncio

from redis import asyncio as aioredis
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.chat.models import Message
from app.chat.ws.connection import ALLOWED_ROOMS
from app.core.config import REDIS_HOST, REDIS_PORT
from app.db.base import AsyncSessionLocal

GROUP = "message_persist"
CONSUMER = "worker-1"
READ_COUNT = 10
BLOCK_MS = 5000


async def persist_event(db: AsyncSession, room_id: str, event: dict) -> bool:
    """把一条 Stream 事件写入 message 表：仅 comment 落库；重复 e_id 幂等。"""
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
        # 唯一索引兜底：重复投递直接忽略（at-least-once → 业务幂等）
        await db.rollback()
        return False
    return True


async def ensure_group(redis, stream_key: str) -> None:
    """建消费者组；组已存在（BUSYGROUP）视为正常（重启场景）。"""
    try:
        await redis.xgroup_create(stream_key, GROUP, id="0", mkstream=True)
    except Exception as exc:  # redis.exceptions.ResponseError: BUSYGROUP ...
        if "BUSYGROUP" not in str(exc):
            raise


async def reclaim_pending(
    redis, session_factory, room: str, min_idle_ms: int = 10_000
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
            key, GROUP, CONSUMER, min_idle_time=min_idle_ms,
            start_id=start_id, count=100,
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
        if cursor == "0-0" or not messages:
            return processed
        start_id = cursor


async def consume_room(redis, session_factory, room: str) -> None:
    """单房间消费循环：读新消息 → 落库 → ACK（先 commit 后 ack，宁可重复不可丢）。"""
    key = f"{room}:stream"
    await ensure_group(redis, key)
    print(f"[consumer] watching {key}")
    while True:
        # 先认领滞留消息（崩溃恢复；生产 min_idle=10s，避免误抢在途消息）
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
                # 落库成功 / 重复 / 非 comment 都要 ACK，避免公告类事件永留 Pending
                await redis.xack(key, GROUP, e_id)


async def main() -> None:
    redis = await aioredis.from_url(
        f"redis://{REDIS_HOST}:{REDIS_PORT}",
        encoding="utf-8",
        decode_responses=True,
    )
    try:
        await asyncio.gather(
            *[consume_room(redis, AsyncSessionLocal, room) for room in ALLOWED_ROOMS]
        )
    finally:
        await redis.aclose()


if __name__ == "__main__":
    asyncio.run(main())
