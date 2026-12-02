"""用户相关路由：用 APIRouter 分组，统一前缀 /users，统一标签 users。"""

from fastapi import APIRouter

# APIRouter 是"迷你版 FastAPI"：
#   - 它能收集路由（跟 FastAPI 用法几乎一样：@router.get(...)）
#   - 但它自己不能监听请求，必须被主 app 用 include_router() 挂上去
# 两个常用参数：
#   prefix="/users"  → 本文件所有路由自动加这个前缀，
#                      所以下面的 "/" 实际路径是 /users/
#   tags=["users"]   → 在 /docs 页面里按 "users" 分组显示（方便找接口）
router = APIRouter(prefix="/users", tags=["users"])


# ⚠️ 重要：路由是"按注册顺序"匹配的！
# "/me" 必须写在 "/{username}" 前面。
# 否则访问 /users/me 时会先命中动态路由，把 "me" 当成 username 值，
# 返回 {"username": "me"} 而不是"当前用户"。
@router.get("/")
async def read_users():
    """GET /users/ ：返回用户列表（演示用假数据）。

    返回 list[dict]，FastAPI 会自动序列化成 JSON 数组：
    [{"username":"Rick"},{"username":"Morty"}]
    """
    return [{"username": "Rick"}, {"username": "Morty"}]


@router.get("/me")
async def read_user_me():
    """GET /users/me ：返回"当前登录用户"（演示用假数据）。

    真实项目里，这里会从请求头的 token / cookie 中解析出当前用户身份。
    现在先写死一个假用户，等 W2 做 JWT 认证时再替换成真逻辑。
    """
    return {"username": "fakecurrentuser"}


@router.get("/{username}")
async def read_user(username: str):
    """GET /users/{username} ：路径参数示例。

    {username} 是路径参数占位符：
      - 浏览器访问 /users/rick 时，FastAPI 自动把 "rick" 传给参数 username
      - 函数参数名要和占位符同名（所以这里写 username: str）
      - 类型标注 str 会让 FastAPI 自动校验并生成文档
    """
    return {"username": username}
