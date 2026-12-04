# 服务层测试：is_room_member 对四种情况的判断
# 测试数据用 uuid 生成 phone / 房间名，保证可重复执行（唯一约束不冲突）
import asyncio
import uuid

from app.auth.models import User
from app.chat.models import Room, RoomMember
from app.chat.service import is_room_member
from app.core.security import hash_password


def _phone() -> str:
    return "13" + str(uuid.uuid4().int)[:9]


def _room() -> str:
    return f"w3room:{uuid.uuid4().hex[:8]}"


def _setup(session_factory, room_name):
    """建一个用户 + 一个房间 + 成员关系，返回 (user_id, room_id)。"""

    async def go():
        async with session_factory() as db:
            user = User(phone=_phone(), password_hash=hash_password("x"))
            room = Room(name=room_name)
            db.add_all([user, room])
            await db.commit()
            await db.refresh(user)
            await db.refresh(room)
            db.add(RoomMember(room_id=room.id, user_id=user.id))
            await db.commit()
            return user.id, room.id

    return asyncio.run(go())


def test_member_of_room_is_true(session_factory):
    name = _room()
    user_id, _ = _setup(session_factory, name)

    async def go():
        async with session_factory() as db:
            return await is_room_member(db, name, user_id)

    assert asyncio.run(go()) is True


def test_non_member_is_false(session_factory):
    name = _room()
    user_id, _ = _setup(session_factory, name)

    async def go():
        async with session_factory() as db:
            # 房间存在，但传一个不存在的用户 id
            return await is_room_member(db, name, user_id + 999999)

    assert asyncio.run(go()) is False


def test_unknown_room_is_false(session_factory):
    name = _room()
    user_id, _ = _setup(session_factory, name)

    async def go():
        async with session_factory() as db:
            return await is_room_member(db, f"w3room:{uuid.uuid4().hex[:8]}", user_id)

    assert asyncio.run(go()) is False


def test_unknown_user_is_false(session_factory):
    name = _room()
    _setup(session_factory, name)

    async def go():
        async with session_factory() as db:
            return await is_room_member(db, name, 99999999)

    assert asyncio.run(go()) is False
