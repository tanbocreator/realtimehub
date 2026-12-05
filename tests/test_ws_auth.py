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
    """建用户 + 房间 + 成员关系，返回 (user_id, nickname)。"""

    async def go():
        nickname = "u" + uuid.uuid4().hex[:8]
        async with session_factory() as db:
            user = User(
                phone=_phone(),
                password_hash=hash_password("x"),
                nickname=nickname,
            )
            room = Room(name=room_name)
            db.add_all([user, room])
            await db.commit()
            await db.refresh(user)
            await db.refresh(room)
            db.add(RoomMember(room_id=room.id, user_id=user.id))
            await db.commit()
            return user.id, nickname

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
    user_id, _ = _seed(session_factory, _room())
    token = create_access_token(str(user_id))
    # 进一个没有成员关系的房间
    assert (
        asyncio.run(authenticate_ws(FakeWS(token), {"username": "a", "room": _room()}))
        is None
    )


def test_authenticate_ws_accepts_member(session_factory, monkeypatch):
    monkeypatch.setattr(conn_mod, "AsyncSessionLocal", session_factory)
    name = _room()
    user_id, nickname = _seed(session_factory, name)
    token = create_access_token(str(user_id))
    chat_info = {"username": "客户端随便写的名字", "room": name}
    got = asyncio.run(authenticate_ws(FakeWS(token), chat_info))
    assert got == user_id
    # 身份绑定：显示名必须以账号昵称为准（忽略客户端传的 username）
    assert chat_info["username"] == nickname


def test_authenticate_ws_rejects_expired_token(session_factory, monkeypatch):
    monkeypatch.setattr(conn_mod, "AsyncSessionLocal", session_factory)
    name = _room()
    user_id, _ = _seed(session_factory, name)
    token = create_access_token(str(user_id), expires_minutes=-1)  # 已过期
    assert asyncio.run(authenticate_ws(FakeWS(token), {"username": "a", "room": name})) is None


def test_authenticate_moderator_rejects_without_token(session_factory, monkeypatch):
    """管理员握手：无 token 一律拒绝。"""
    from app.chat.ws.connection import authenticate_moderator

    monkeypatch.setattr(conn_mod, "AsyncSessionLocal", session_factory)
    assert (
        asyncio.run(authenticate_moderator(FakeWS(), {"username": "moderator", "room": "chat:1"}))
        is False
    )


def test_authenticate_moderator_requires_moderator_account(session_factory, monkeypatch):
    """普通账号的 token 不能当管理员。"""
    from app.chat.ws.connection import authenticate_moderator

    monkeypatch.setattr(conn_mod, "AsyncSessionLocal", session_factory)
    name = _room()
    user_id, _ = _seed(session_factory, name)  # 昵称是 uXXXX，不是 moderator
    token = create_access_token(str(user_id))
    assert (
        asyncio.run(authenticate_moderator(FakeWS(token), {"username": "moderator", "room": "chat:1"}))
        is False
    )


def test_authenticate_moderator_accepts_moderator_account(session_factory, monkeypatch):
    """昵称为 moderator 的账号 + 合法房间 → 通过。"""
    from app.chat.ws.connection import authenticate_moderator

    monkeypatch.setattr(conn_mod, "AsyncSessionLocal", session_factory)

    async def create_moderator():
        async with session_factory() as db:
            user = User(
                phone=_phone(), password_hash=hash_password("x"), nickname="moderator"
            )
            db.add(user)
            await db.commit()
            await db.refresh(user)
            return user.id

    user_id = asyncio.run(create_moderator())
    token = create_access_token(str(user_id))
    assert (
        asyncio.run(authenticate_moderator(FakeWS(token), {"username": "x", "room": "chat:1"}))
        is True
    )


def test_authenticate_moderator_rejects_unknown_room(session_factory, monkeypatch):
    """管理员也只允许白名单房间。"""
    from app.chat.ws.connection import authenticate_moderator

    monkeypatch.setattr(conn_mod, "AsyncSessionLocal", session_factory)

    async def create_moderator():
        async with session_factory() as db:
            user = User(
                phone=_phone(), password_hash=hash_password("x"), nickname="moderator"
            )
            db.add(user)
            await db.commit()
            await db.refresh(user)
            return user.id

    user_id = asyncio.run(create_moderator())
    token = create_access_token(str(user_id))
    assert (
        asyncio.run(authenticate_moderator(FakeWS(token), {"username": "x", "room": "chat:9"}))
        is False
    )
