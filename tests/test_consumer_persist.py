# W4 Day4：persist_event 的幂等与过滤 + 滞留消息认领（消费者核心）
import asyncio
import uuid

from redis import asyncio as aioredis
from sqlalchemy import func, select

from app.chat.consumer import CONSUMER, GROUP, persist_event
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
            await redis.xgroup_create(key, GROUP, id="0", mkstream=True)
            e_id = await redis.xadd(
                key, {"uname": "alice", "msg": "stranded", "type": "comment"}
            )
            # 模拟：消费者取走但没 ACK（随后崩溃）
            await redis.xreadgroup(GROUP, CONSUMER, {key: ">"}, count=10)
            assert (await redis.xpending(key, GROUP))["pending"] == 1
            # min_idle=0：立即认领（生产用默认 10s）
            n = await reclaim_pending(redis, session_factory, room, min_idle_ms=0)
            assert n >= 1
            assert (await redis.xpending(key, GROUP))["pending"] == 0
            async with session_factory() as db:
                cnt = await db.scalar(
                    select(func.count()).select_from(Message).where(Message.e_id == e_id)
                )
                assert cnt == 1
        finally:
            await redis.delete(key)
            await redis.aclose()

    asyncio.run(go())


def test_group_creation_skips_history(session_factory):
    """组应以 $ 创建：不重放 Stream 历史（避免与旧同步落库行产生重复）。"""
    from app.chat.consumer import CONSUMER, GROUP, ensure_group

    async def go():
        redis = aioredis.from_url("redis://127.0.0.1:6379/0", decode_responses=True)
        room = f"w4replay:{uuid.uuid4().hex[:8]}"
        key = f"{room}:stream"
        await redis.delete(key)
        try:
            # 先写一条"历史"事件，然后建组
            await redis.xadd(
                key, {"uname": "alice", "msg": "old history", "type": "comment"}
            )
            await ensure_group(redis, key)
            resp = await redis.xreadgroup(GROUP, CONSUMER, {key: ">"}, count=10)
            assert not resp        # $ 建组：历史不应被投递
        finally:
            await redis.delete(key)
            await redis.aclose()

    asyncio.run(go())


def test_permanent_error_event_is_dropped(session_factory):
    """永久性落库错误（超长内容触发 DataError）：返回 False（调用方会 ACK），不无限重试。"""
    async def go():
        room = _room()
        huge = "x" * 70000        # 超过 MySQL TEXT 64KB、严格模式报 DataError
        async with session_factory() as db:
            ok = await persist_event(
                db,
                room,
                {"uname": "alice", "msg": huge, "type": "comment", "e_id": f"{uuid.uuid4().int}-0"},
            )
            assert ok is False
            cnt = await db.scalar(
                select(func.count()).select_from(Message).where(Message.room_id == room)
            )
            assert cnt == 0

    asyncio.run(go())
