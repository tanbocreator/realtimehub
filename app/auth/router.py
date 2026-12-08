"""认证域 HTTP 路由：注册、登录、当前用户（W2 Day3；W9 增加 /me）。

- 注册：创建用户后自动加入默认聊天房间（chat:1），登录即可直接聊天
- 登录：校验密码，签发 JWT（前端保存，不展示给用户）
- /me：刷新页面后用于恢复会话，避免前端自己解析 JWT
"""
import logging

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import get_current_user
from app.auth.models import User
from app.auth.schemas import TokenOut, UserLogin, UserOut, UserRegister
from app.auth.service import (
    PhoneAlreadyRegistered,
    authenticate_user,
    register_user,
)
from app.chat.service import DEFAULT_ROOM, join_room
from app.core.security import create_access_token
from app.db.deps import get_db

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])


@router.post("/register", response_model=UserOut, status_code=201)
async def register(data: UserRegister, db: AsyncSession = Depends(get_db)):
    """注册：手机号唯一；密码只存 bcrypt 哈希；响应不含任何密码字段。"""
    try:
        user = await register_user(db, data)
    except PhoneAlreadyRegistered:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="phone already registered"
        )

    # 注册后自动加入默认房间：失败不影响注册（例如房间尚未初始化）
    try:
        await join_room(db, DEFAULT_ROOM, user.id)
    except Exception:
        logger.exception("auto join default room failed user=%s", user.id)
    return user


@router.post("/login", response_model=TokenOut)
async def login(data: UserLogin, db: AsyncSession = Depends(get_db)):
    """登录：校验密码；成功签发 JWT（sub=user_id）。"""
    user = await authenticate_user(db, data)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="invalid phone or password",
        )
    token = create_access_token(str(user.id))
    return TokenOut(access_token=token)


@router.get("/me", response_model=UserOut)
async def me(user: User = Depends(get_current_user)):
    """当前登录用户：前端用它恢复会话，不需要自己解析 JWT。"""
    return user
