# W4 Day4：persist_event 的幂等与过滤（消费者落库核心）
import asyncio
import uuid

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
