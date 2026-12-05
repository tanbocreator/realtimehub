# W4 审查修复：社交路由最小鉴权/校验测试（不依赖 Redis 池的路径）
import asyncio

from app.core.security import create_access_token


def test_like_requires_token(client):
    """未登录点赞 → 401。"""

    async def go():
        async with client as c:
            resp = await c.post("/api/v1/blogs/1/like")
            assert resp.status_code == 401

    asyncio.run(go())


def test_self_follow_returns_400(client, session_factory):
    """自关注 → 400（在 Redis 操作之前就被拦截）。"""

    async def go():
        # 借用现成用户：取任意一个昵称以 f 开头的测试用户？直接新建一个
        import uuid

        from app.auth.models import User
        from app.core.security import hash_password

        async with session_factory() as db:
            u = User(
                phone="13" + str(uuid.uuid4().int)[:9],
                password_hash=hash_password("x"),
                nickname="r" + uuid.uuid4().hex[:6],
            )
            db.add(u)
            await db.commit()
            await db.refresh(u)
            uid = u.id

        token = create_access_token(str(uid))
        async with client as c:
            resp = await c.post(
                f"/api/v1/follows/{uid}",
                headers={"Authorization": f"Bearer {token}"},
            )
            assert resp.status_code == 400

    asyncio.run(go())


def test_like_missing_blog_returns_404(client, session_factory):
    """点赞不存在的 blog → 404（存在性检查在 Redis 操作之前）。"""

    async def go():
        import uuid

        from app.auth.models import User
        from app.core.security import hash_password

        async with session_factory() as db:
            u = User(
                phone="13" + str(uuid.uuid4().int)[:9],
                password_hash=hash_password("x"),
                nickname="r" + uuid.uuid4().hex[:6],
            )
            db.add(u)
            await db.commit()
            await db.refresh(u)
            uid = u.id

        token = create_access_token(str(uid))
        async with client as c:
            resp = await c.post(
                "/api/v1/blogs/999999/like",
                headers={"Authorization": f"Bearer {token}"},
            )
            assert resp.status_code == 404

    asyncio.run(go())
