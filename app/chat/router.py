"""聊天域路由：页面（/、/moderator）+ 历史消息 API（W2 Day4）。"""
import os
import socket

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.templating import Jinja2Templates

from app.auth.deps import get_current_user
from app.auth.models import User
from app.chat.models import Message
from app.chat.service import is_room_member
from app.db.deps import get_db

# 页面模板（相对仓库根目录的 templates/ 查找）
router = APIRouter()
templates = Jinja2Templates(directory="templates")

# 页面里展示的服务端口（原样搬自 chat.py）
PORT = 9080


def get_local_ip():
    """
    copy and paste from
    https://stackoverflow.com/questions/166506/finding-local-ip-addresses-using-pythons-stdlib
    """
    if os.environ.get('CHAT_HOST_IP', False):
        return os.environ['CHAT_HOST_IP']
    try:
        ip = [l for l in (
            [ip for ip in socket.gethostbyname_ex(socket.gethostname())[2] if
             not ip.startswith("127.")][:1], [
                [(s.connect(('8.8.8.8', 53)), s.getsockname()[0], s.close()) for s
                 in
                 [socket.socket(socket.AF_INET, socket.SOCK_DGRAM)]][0][1]]) if l][
            0][
            0]
    except OSError as e:
        print(e)
        return '127.0.0.1'

    return ip


@router.get("/")
async def chat_page(request: Request):
    """聊天页面（原 / 路由行为不变）。"""
    return templates.TemplateResponse("chat.html",
                                      {"request": request,
                                       "ip": get_local_ip(),
                                       "port": PORT})


@router.get("/moderator")
async def moderator_page(request: Request):
    """管理员页面（原 /moderator 行为不变）。"""
    return templates.TemplateResponse("moderator_chat.html",
                                      {"request": request,
                                       "ip": get_local_ip(),
                                       "port": PORT})


@router.get("/api/v1/chat/rooms/{room}/messages")
async def list_messages(
    room: str,
    limit: int = 20,
    before_id: int | None = None,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """历史消息分页（W2 Day4）：从 MySQL 读，按 id 倒序。

    - limit：返回条数（1~100，默认 20）
    - before_id：游标翻页（取 id 小于它的更早消息）
    """
    # W3 收尾：历史消息只对房间成员可见（与 WS 鉴权一致）
    if not await is_room_member(db, room, user.id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="not a room member"
        )

    stmt = (
        select(Message)
        .where(Message.room_id == room)
        .order_by(Message.id.desc())
        .limit(min(max(limit, 1), 100))
    )
    if before_id is not None:
        stmt = stmt.where(Message.id < before_id)
    rows = (await db.scalars(stmt)).all()
    return [
        {
            "id": m.id,
            "room": m.room_id,
            "username": m.username,
            "msg": m.content,
            "created_at": m.created_at.isoformat() if m.created_at else None,
        }
        for m in rows
    ]
