"""认证域业务逻辑：注册 / 登录（W2 Day3）。"""
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.models import User
from app.auth.schemas import UserLogin, UserRegister
from app.core.security import hash_password, verify_password


class PhoneAlreadyRegistered(Exception):
    """手机号已注册（注册接口据此返回 409）。"""


async def register_user(db: AsyncSession, data: UserRegister) -> User:
    """注册：手机号查重 → 哈希密码 → 入库。

    这里先查一次 + 数据库 unique 约束双重兜底（并发时后者生效）。
    """
    existing = await db.scalar(select(User).where(User.phone == data.phone))
    if existing:
        raise PhoneAlreadyRegistered(data.phone)

    user = User(
        phone=data.phone,
        nickname=data.nickname,
        password_hash=hash_password(data.password),
    )
    db.add(user)
    await db.commit()
    await db.refresh(user)  # 取回自增 id / 默认值
    return user


async def authenticate_user(db: AsyncSession, data: UserLogin) -> User | None:
    """登录校验：用户不存在或密码不匹配都返回 None（不暴露具体原因）。"""
    user = await db.scalar(select(User).where(User.phone == data.phone))
    if user is None:
        return None
    if not verify_password(data.password, user.password_hash):
        return None
    return user
