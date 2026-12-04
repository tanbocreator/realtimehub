"""认证域 HTTP 路由：/api/v1/auth 注册与登录（W2 Day3）。"""
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.schemas import TokenOut, UserLogin, UserOut, UserRegister
from app.auth.service import (
    PhoneAlreadyRegistered,
    authenticate_user,
    register_user,
)
from app.core.security import create_access_token
from app.db.deps import get_db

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
