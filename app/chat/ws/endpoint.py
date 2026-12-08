"""WebSocket 握手入口：/ws（用户）与 /ws/moderator（管理员）。

原样搬自 chat.py（W1 Day 6），行为不变；用 APIRouter 组织，
由应用（Day 6 是 chat.py，Day 7 起是 app/main.py）include 后生效。
"""
import asyncio

from fastapi import APIRouter, Depends
from starlette.websockets import WebSocket

from app.chat.ws.connection import (
    authenticate_moderator,
    authenticate_ws,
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

    # W3 Day1：握手鉴权（token 有效 + 房间成员），不通过直接拒绝（客户端 403）
    user_id = await authenticate_ws(websocket, chat_info)
    if user_id is None:
        await websocket.close()   # accept 之前关闭 → 握手被拒
        return

    # 校验能否进入房间
    verified = await verify_user_for_room(chat_info)
    # 先 accept 再按校验结果处理（保持原项目行为）
    await websocket.accept()
    if not verified:
        print("failed verification")
        print(chat_info)
        try:
            # 明确告诉客户端原因；客户端会展示在空状态/状态栏里
            await websocket.send_json(
                {
                    "type": "error",
                    "msg": "该账号已在房间中，请关闭其他窗口后重试",
                }
            )
        except RuntimeError:
            pass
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
    # W3 收尾：管理员必须带 token 且账号昵称为 moderator（角色表 W4 引入）
    if not await authenticate_moderator(websocket, chat_info):
        print("failed moderator verification")
        await websocket.close()
        return

    await websocket.accept()
    # 管理员只读：监听多房间 Stream 并推送
    await asyncio.gather(ws_send_moderator(websocket, chat_info))
