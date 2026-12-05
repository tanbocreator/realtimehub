"""连接管理：连接上下文（contextvars）、租户计算、房间用户集合、入场校验。

原样搬自 chat.py（W1 Day 6），行为不变。
"""
import contextvars
import uuid

from app.core.redis import get_redis_pool
from app.auth.models import User
from app.chat.service import is_room_member
from app.core.security import decode_access_token
from app.db.base import AsyncSessionLocal

# ---- 每个 WebSocket 连接一份上下文（原样搬自 chat.py）----
cvar_client_addr = contextvars.ContextVar("client_addr", default=None)
cvar_chat_info = contextvars.ContextVar("chat_info", default=None)
cvar_tenant = contextvars.ContextVar("tenant", default=None)
cvar_redis = contextvars.ContextVar("redis", default=None)

# 允许进入的房间白名单
ALLOWED_ROOMS = ["chat:1", "chat:2", "chat:3"]


async def chat_info_vars(username: str = None, room: str = None):
    """解析 WS 握手 URL 上的 username / room 参数（转为 FastAPI 依赖）。"""
    if username is None and room is None:
        return {"username": str(uuid.uuid4()), "room": "chat:1"}
    return {"username": username, "room": room}


def build_tenant(websocket, chat_info: dict) -> str:
    """租户 ID = 来源主机名(点替换下划线) + ":" + 房间名。

    这是原项目"按客户端来源做多租户隔离"的实现；
    W3 迁移到 room 模型后会替换（见架构 spec 的两阶段演进决策）。
    """
    return ":".join([websocket.url.hostname.replace(".", "_"), chat_info["room"]])


async def verify_user_for_room(chat_info):
    """入场校验：Redis 可用、用户名不重复、房间在白名单内。"""
    verified = True
    pool = get_redis_pool()
    if not pool:
        print("Redis connection failure")
        return False
    # 检查用户名是否已在当前租户的房间用户集合里（防重复登录）
    already_exists = await pool.sismember(
        f"{chat_info['room']}:users", chat_info["username"]
    )
    if already_exists:
        print(chat_info["username"] + " user already_exists in " + chat_info["room"])
        verified = False
    # TODO: 受限用户名 / 受限房间 / 白名单等校验（W3 引入 room_member 后落地）
    if not chat_info["room"] in ALLOWED_ROOMS:
        verified = False
    return verified


async def add_room_user(chat_info: dict, pool):
    """把用户加入当前租户的房间用户集合（Set）。"""
    # added = await pool.sadd(chat_info['room']+":users", chat_info['username'])
    added = await pool.sadd(
        f"{chat_info['room']}:users", chat_info["username"]
    )
    return added


async def remove_room_user(chat_info: dict, pool):
    """把用户从房间用户集合移除。"""
    # removed = await pool.srem(chat_info['room']+":users", chat_info['username'])
    removed = await pool.srem(
        f"{chat_info['room']}:users", chat_info["username"]
    )
    return removed


async def room_users(chat_info: dict, pool):
    """取当前租户房间的在线用户列表。"""
    # users = await pool.smembers(chat_info['room']+":users")
    users = await pool.smembers(f"{chat_info['room']}:users")
    print(len(users))
    return users


async def authenticate_ws(websocket, chat_info: dict) -> int | None:
    """握手鉴权：token 有效且是房间成员才返回 user_id，否则 None。

    独立自建 DB 会话（不依赖请求级依赖），供 accept 之前调用。
    """
    token = websocket.query_params.get("token")
    payload = decode_access_token(token) if token else None
    if payload is None:
        return None
    try:
        user_id = int(payload["sub"])
    except (KeyError, TypeError, ValueError):
        return None
    async with AsyncSessionLocal() as db:
        if not await is_room_member(db, chat_info["room"], user_id):
            return None
        # 身份绑定：显示名以账号昵称为准（忽略客户端传的 username，
        # 防冒充他人/抢占他人用户名；昵称为空时用 user<id> 兜底）
        user = await db.get(User, user_id)
        if user is None:
            return None
        chat_info["username"] = user.nickname or f"user{user_id}"
    return user_id


async def authenticate_moderator(websocket, chat_info: dict) -> bool:
    """管理员握手鉴权：token 有效 + 账号昵称为 moderator + 房间在白名单内。

    说明：真正的角色体系（role 列/管理员表）在 W4 引入；当前用昵称做
    最小化管理员标识，先堵住"无鉴权可读任意 stream"的洞。
    """
    token = websocket.query_params.get("token")
    payload = decode_access_token(token) if token else None
    if payload is None:
        return False
    try:
        user_id = int(payload["sub"])
    except (KeyError, TypeError, ValueError):
        return False

    # 管理员只允许监听白名单房间（可逗号分隔多个）
    rooms = [r.strip() for r in str(chat_info.get("room", "")).split(",") if r.strip()]
    if not rooms or any(r not in ALLOWED_ROOMS for r in rooms):
        return False

    async with AsyncSessionLocal() as db:
        user = await db.get(User, user_id)
        if user is None or user.nickname != "moderator":
            return False
    return True
