# 历史消息接口鉴权（W3 收尾）：无 token 401 / 非成员 403 / 成员 200
import asyncio
import uuid

from sqlalchemy import select

from app.auth.models import User
from app.chat.models import Room, RoomMember
from app.core.security import create_access_token, hash_password


def _phone() -> str:
    return "13" + str(uuid.uuid4().int)[:9]


def _nickname() -> str:
    return "n" + uuid.uuid4().hex[:6]


def test_history_requires_token(client):
    """不带 Authorization 头：401。"""

    async def go():
        async with client as c:
            resp = await c.get("/api/v1/chat/rooms/chat:1/messages")
            assert resp.status_code == 401

    asyncio.run(go())


def test_history_rejects_non_member(client, session_factory):
    """有合法 token 但不是房间成员：403。"""

    async def go():
        async with session_factory() as db:
            user = User(
                phone=_phone(), password_hash=hash_password("x"), nickname=_nickname()
            )
            db.add(user)
            await db.commit()
            await db.refresh(user)
            user_id = user.id
        token = create_access_token(str(user_id))
        async with client as c:
            resp = await c.get(
                "/api/v1/chat/rooms/chat:1/messages",
                headers={"Authorization": f"Bearer {token}"},
            )
            assert resp.status_code == 403

    asyncio.run(go())


def test_history_allows_member(client, session_factory):
    """房间成员：200（返回历史列表）。"""

    async def go():
        async with session_factory() as db:
            user = User(
                phone=_phone(), password_hash=hash_password("x"), nickname=_nickname()
            )
            db.add(user)
            await db.commit()
            await db.refresh(user)

            room = await db.scalar(select(Room).where(Room.name == "chat:1"))
            if room is None:
                room = Room(name="chat:1")
                db.add(room)
                await db.commit()
                await db.refresh(room)
            db.add(RoomMember(room_id=room.id, user_id=user.id))
            await db.commit()
            user_id = user.id

        token = create_access_token(str(user_id))
        async with client as c:
            resp = await c.get(
                "/api/v1/chat/rooms/chat:1/messages",
                headers={"Authorization": f"Bearer {token}"},
            )
            assert resp.status_code == 200
            assert isinstance(resp.json(), list)

    asyncio.run(go())
