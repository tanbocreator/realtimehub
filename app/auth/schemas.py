"""认证域 Pydantic 模型（请求 / 响应契约）。"""
from pydantic import BaseModel, Field


class UserRegister(BaseModel):
    """注册请求：手机号 + 密码（长度做基本校验），昵称可选。"""

    phone: str = Field(min_length=5, max_length=20)
    password: str = Field(min_length=6, max_length=64)
    nickname: str | None = None


class UserLogin(BaseModel):
    """登录请求。"""

    phone: str
    password: str


class UserOut(BaseModel):
    """用户信息响应：绝不返回 password_hash！"""

    id: int
    phone: str
    nickname: str | None = None

    model_config = {"from_attributes": True}


class TokenOut(BaseModel):
    """登录成功响应：JWT。"""

    access_token: str
    token_type: str = "bearer"
