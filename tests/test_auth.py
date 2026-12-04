"""W2 Day5 验收测试：注册成功 / 错密码 401。"""
import asyncio
import uuid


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
