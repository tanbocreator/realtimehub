"""用户相关路由：用 APIRouter 分组，统一前缀 /users，统一标签 users。"""

from fastapi import APIRouter

router = APIRouter(prefix="/users", tags=["users"])


# 注意顺序：/me 必须写在 /{username} 前面，
# 否则 "/me" 会先被 /{username} 匹配走（FastAPI 按注册顺序匹配）。
@router.get("/")
async def read_users():
    return [{"username": "Rick"}, {"username": "Morty"}]


@router.get("/me")
async def read_user_me():
    return {"username": "fakecurrentuser"}


@router.get("/{username}")
async def read_user(username: str):
    return {"username": username}
