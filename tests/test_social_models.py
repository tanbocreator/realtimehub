# 模型测试：Blog / Follow 可插入与约束（W4 Day1）
import asyncio
import uuid

from sqlalchemy.exc import IntegrityError

from app.auth.models import User
from app.core.security import hash_password
from app.social.models import Blog, Follow


def _phone() -> str:
    return "13" + str(uuid.uuid4().int)[:9]


def test_blog_and_follow_insert(session_factory):
    async def go():
        async with session_factory() as db:
            u1 = User(
                phone=_phone(),
                password_hash=hash_password("x"),
                nickname="a" + uuid.uuid4().hex[:6],
            )
            u2 = User(
                phone=_phone(),
                password_hash=hash_password("x"),
                nickname="b" + uuid.uuid4().hex[:6],
            )
            db.add_all([u1, u2])
            await db.commit()
            await db.refresh(u1)
            await db.refresh(u2)

            blog = Blog(user_id=u1.id, content="好吃", liked_count=0)
            db.add(blog)
            await db.commit()
            await db.refresh(blog)
            assert blog.id is not None

            db.add(Follow(user_id=u1.id, follow_id=u2.id))
            await db.commit()

            # 重复关注 → 联合主键冲突
            db.add(Follow(user_id=u1.id, follow_id=u2.id))
            try:
                await db.commit()
                assert False, "重复关注应触发 IntegrityError"
            except IntegrityError:
                await db.rollback()

    asyncio.run(go())
