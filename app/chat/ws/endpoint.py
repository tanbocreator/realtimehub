"""WebSocket 握手入口：/ws（用户）与 /ws/moderator（管理员）。

原样搬自 chat.py（W1 Day 6），行为不变；用 APIRouter 组织，
由应用（Day 6 是 chat.py，Day 7 起是 app/main.py）include 后生效。
"""
import asyncio

from fastapi import APIRouter, Depends
from starlette.websockets import WebSocket

from app.chat.ws.connection import (
    build_tenant,
    chat_info_vars,
    cvar_chat_info,
    cvar_tenant,
    verify_user_for_room,
)
from app.chat.ws.stream import ws_recieve, ws_send, ws_send_moderator

router = APIRouter()


@router.websocket("/ws")
async def websocket_endpoint(
    websocket: WebSocket, chat_info: dict = Depends(chat_info_vars)
):
    """用户聊天入口：设上下文 → 校验 → 双协程（收 / 发）并行跑。"""
    # 计算租户 ID 并写入当前连接的上下文（原行为）
    cvar_tenant.set(build_tenant(websocket, chat_info))
    cvar_chat_info.set(chat_info)

    # 校验能否进入房间
    verified = await verify_user_for_room(chat_info)
    # 先 accept 再按校验结果处理（保持原项目行为）
    await websocket.accept()
    if not verified:
        print("failed verification")
        print(chat_info)
        await websocket.close()
    else:
        # 收消息协程 + 推消息协程并行
        await asyncio.gather(
            ws_recieve(websocket, chat_info),
            ws_send(websocket, chat_info),
        )


@router.websocket("/ws/moderator")
async def websocket_moderator_endpoint(
    websocket: WebSocket, chat_info: dict = Depends(chat_info_vars)
):
    """管理员入口：username 必须为 moderator（原行为）。"""
    if not chat_info["username"] == "moderator":
        print("failed verification")
        await websocket.close()
        return

    await websocket.accept()
    # 管理员只读：监听多房间 Stream 并推送
    await asyncio.gather(ws_send_moderator(websocket, chat_info))
