# authenticate_ws 的拒绝/通过场景（不依赖 starlette 的具体关闭表现）
# 测试数据用 uuid 生成 phone / 房间名，保证可重复执行；
# 需要查库的用例把 AsyncSessionLocal 注入为 NullPool 工厂，
# 避免应用 engine 的连接池跨事件循环复用（每个测试各自 asyncio.run）。
import asyncio
import uuid

from app.auth.models import User
from app.chat.models import Room, RoomMember
from app.chat.ws import connection as conn_mod
from app.chat.ws.connection import authenticate_ws
from app.core.security import create_access_token, hash_password


class FakeWS:
    """只需要 query_params 的假 websocket。"""

    def __init__(self, token=None):
        self.query_params = {} if token is None else {"token": token}


def _phone() -> str:
    return "13" + str(uuid.uuid4().int)[:9]


def _room() -> str:
    return f"w3room:{uuid.uuid4().hex[:8]}"


def _seed(session_factory, room_name):
    """建用户 + 房间 + 成员关系，返回 user_id。"""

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
            return user.id

    return asyncio.run(go())


def test_authenticate_ws_rejects_missing_token(session_factory, monkeypatch):
    monkeypatch.setattr(conn_mod, "AsyncSessionLocal", session_factory)
    assert asyncio.run(authenticate_ws(FakeWS(), {"username": "a", "room": _room()})) is None


def test_authenticate_ws_rejects_bad_token(session_factory, monkeypatch):
    monkeypatch.setattr(conn_mod, "AsyncSessionLocal", session_factory)
    assert (
        asyncio.run(authenticate_ws(FakeWS("not-a-token"), {"username": "a", "room": _room()}))
        is None
    )


def test_authenticate_ws_rejects_non_member(session_factory, monkeypatch):
    monkeypatch.setattr(conn_mod, "AsyncSessionLocal", session_factory)
    user_id = _seed(session_factory, _room())
    token = create_access_token(str(user_id))
    # 进一个没有成员关系的房间
    assert (
        asyncio.run(authenticate_ws(FakeWS(token), {"username": "a", "room": _room()}))
        is None
    )


def test_authenticate_ws_accepts_member(session_factory, monkeypatch):
    monkeypatch.setattr(conn_mod, "AsyncSessionLocal", session_factory)
    name = _room()
    user_id = _seed(session_factory, name)
    token = create_access_token(str(user_id))
    got = asyncio.run(authenticate_ws(FakeWS(token), {"username": "a", "room": name}))
    assert got == user_id


def test_authenticate_ws_rejects_expired_token(session_factory, monkeypatch):
    monkeypatch.setattr(conn_mod, "AsyncSessionLocal", session_factory)
    name = _room()
    user_id = _seed(session_factory, name)
    token = create_access_token(str(user_id), expires_minutes=-1)  # 已过期
    assert asyncio.run(authenticate_ws(FakeWS(token), {"username": "a", "room": name})) is None
