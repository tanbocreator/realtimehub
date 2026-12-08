"""W2 Day5 验收测试：注册成功 / 错密码 401。
W9 登录界面：注册自动加入默认房间 + /me 返回当前用户。
"""
import asyncio
import uuid

from sqlalchemy import select

from app.chat.models import Room
from app.chat.service import is_room_member


def _random_phone() -> str:
    """随机 11 位手机号：避免与历史数据冲突（phone 有唯一约束）。"""
    return "1" + "".join(str(uuid.uuid4().int)[:10])


def test_register_success(client):
    """注册成功：201；返回用户信息；响应中绝不出现密码字段。"""

    async def go():
        async with client as c:
            phone = _random_phone()
            resp = await c.post(
                "/api/v1/auth/register",
                json={"phone": phone, "password": "secret123", "nickname": "tester"},
            )
            assert resp.status_code == 201
            body = resp.json()
            assert body["phone"] == phone
            assert body["nickname"] == "tester"
            assert "password" not in body
            assert "password_hash" not in body

    asyncio.run(go())


def test_login_wrong_password_401(client):
    """错密码：登录返回 401。"""

    async def go():
        async with client as c:
            phone = _random_phone()
            await c.post(
                "/api/v1/auth/register",
                json={"phone": phone, "password": "secret123"},
            )
            resp = await c.post(
                "/api/v1/auth/login",
                json={"phone": phone, "password": "wrong-pass"},
            )
            assert resp.status_code == 401

    asyncio.run(go())


def test_register_auto_joins_default_room(client, session_factory):
    """注册成功后自动成为 chat:1 成员，登录后即可直接进房间。"""

    async def go():
        # 确保默认房间存在（测试库为空时也能跑）
        async with session_factory() as db:
            room_id = await db.scalar(select(Room.id).where(Room.name == "chat:1"))
            if room_id is None:
                db.add(Room(name="chat:1"))
                await db.commit()

        async with client as c:
            phone = _random_phone()
            resp = await c.post(
                "/api/v1/auth/register",
                json={"phone": phone, "password": "secret123", "nickname": "joiner"},
            )
            assert resp.status_code == 201
            uid = resp.json()["id"]

        async with session_factory() as db:
            assert await is_room_member(db, "chat:1", uid) is True

    asyncio.run(go())


def test_me_returns_current_user(client):
    """/me：带 Bearer token 返回当前用户；不返回密码字段。"""

    async def go():
        async with client as c:
            phone = _random_phone()
            await c.post(
                "/api/v1/auth/register",
                json={"phone": phone, "password": "secret123", "nickname": "me-test"},
            )
            login = await c.post(
                "/api/v1/auth/login",
                json={"phone": phone, "password": "secret123"},
            )
            assert login.status_code == 200
            token = login.json()["access_token"]

            me = await c.get(
                "/api/v1/auth/me",
                headers={"Authorization": f"Bearer {token}"},
            )
            assert me.status_code == 200
            body = me.json()
            assert body["phone"] == phone
            assert body["nickname"] == "me-test"
            assert "password_hash" not in body

    asyncio.run(go())
