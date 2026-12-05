# W4 Day4：persist_event 的幂等与过滤 + 滞留消息认领（消费者核心）
import asyncio
import uuid

from redis import asyncio as aioredis
from sqlalchemy import func, select

from app.chat.consumer import persist_event
from app.chat.models import Message


def _room() -> str:
    return f"w4room:{uuid.uuid4().hex[:8]}"


def test_comment_event_persisted(session_factory):
    async def go():
        eid = f"{uuid.uuid4().int}-0"
        async with session_factory() as db:
            ok = await persist_event(
                db,
                _room(),
                {"uname": "alice", "msg": "hi", "type": "comment", "e_id": eid},
            )
            assert ok is True
            cnt = await db.scalar(
                select(func.count()).select_from(Message).where(Message.e_id == eid)
            )
            assert cnt == 1

    asyncio.run(go())


def test_duplicate_event_ignored(session_factory):
    async def go():
        room = _room()
        eid = f"{uuid.uuid4().int}-0"
        event = {"uname": "a", "msg": "x", "type": "comment", "e_id": eid}
        async with session_factory() as db:
            assert await persist_event(db, room, event) is True
            assert await persist_event(db, room, event) is False   # 重复投递
            cnt = await db.scalar(
                select(func.count()).select_from(Message).where(Message.room_id == room)
            )
            assert cnt == 1

    asyncio.run(go())


def test_non_comment_event_skipped(session_factory):
    async def go():
        room = _room()
        async with session_factory() as db:
            ok = await persist_event(
                db,
                room,
                {"msg": "alice connected", "type": "announcement", "e_id": f"{uuid.uuid4().int}-0"},
            )
            assert ok is False
            cnt = await db.scalar(
                select(func.count()).select_from(Message).where(Message.room_id == room)
            )
            assert cnt == 0

    asyncio.run(go())


def test_reclaim_pending_processes_stranded_messages(session_factory):
    """模拟"已投递未 ACK 就崩溃"：reclaim_pending 应补处理并清空 Pending。"""
    from app.chat.consumer import reclaim_pending

    async def go():
        redis = aioredis.from_url("redis://127.0.0.1:6379/0", decode_responses=True)
        room = f"w4claim:{uuid.uuid4().hex[:8]}"
        key = f"{room}:stream"
        await redis.delete(key)
        try:
            await redis.xgroup_create(key, "message_persist", id="0", mkstream=True)
            e_id = await redis.xadd(
                key, {"uname": "alice", "msg": "stranded", "type": "comment"}
            )
            # 模拟：消费者取走但没 ACK（随后崩溃）
            await redis.xreadgroup("message_persist", "worker-1", {key: ">"}, count=10)
            assert (await redis.xpending(key, "message_persist"))["pending"] == 1
            # min_idle=0：立即认领（生产用默认 10s）
            n = await reclaim_pending(redis, session_factory, room, min_idle_ms=0)
            assert n >= 1
            assert (await redis.xpending(key, "message_persist"))["pending"] == 0
            async with session_factory() as db:
                cnt = await db.scalar(
                    select(func.count()).select_from(Message).where(Message.e_id == e_id)
                )
                assert cnt == 1
        finally:
            await redis.delete(key)
            await redis.aclose()

    asyncio.run(go())
