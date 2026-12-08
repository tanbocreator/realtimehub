"""Redis Stream 读写：公告、历史回放、新消息推送、客户端消息写入。

原样搬自 chat.py（W1 Day 6），行为不变。
"""
from redis.exceptions import ConnectionError as ServerConnectionClosedError
from starlette.websockets import WebSocket, WebSocketDisconnect
from websockets.exceptions import ConnectionClosedError, ConnectionClosedOK

from app.core.redis import get_redis_pool
from app.chat.ws.connection import (
    add_room_user,
    remove_room_user,
    room_users,
)

# ---- Stream 参数（原样搬自 chat.py）----
XREAD_TIMEOUT = 0
XREAD_COUNT = 100
NUM_PREVIOUS = 30
# Stream 保留上限：消费者停机期间消息只在 Stream 缓冲，
# 1000 在长时间停机/高流量下会被裁剪造成永久丢失，提高到 10 万
STREAM_MAX_LEN = 100_000


async def get_chat_history():
    """历史消息查询（占位；W3 起改为查 MySQL message 表做分页）。"""
    pass


async def ws_send_moderator(websocket: WebSocket, chat_info: dict):
    """管理员端：监听多个房间的 Stream，把新消息推给 /ws/moderator 连接。"""
    pool = get_redis_pool()
    # 房间参数可能是逗号分隔的多个房间（如 "chat:1,chat:2"）
    rooms = [r.strip() for r in chat_info["room"].split(",") if r.strip()]
    latest_ids = {f"{r}:stream": "$" for r in rooms}
    ws_connected = True
    print(rooms, latest_ids)
    while pool and ws_connected:
        try:
            events = await pool.xread(
                streams=latest_ids,
                count=XREAD_COUNT,
                block=5000,  # 阻塞 5 秒等待新消息
            )
            for stream, messages in events:
                for e_id, e in messages:
                    e["e_id"] = e_id
                    await websocket.send_json(e)
        except ConnectionClosedError:
            ws_connected = False

        except ConnectionClosedOK:
            ws_connected = False

        except RuntimeError:
            # 连接已关闭后继续 send：优雅停止，不要让异常冒泡
            ws_connected = False


async def ws_send(websocket: WebSocket, chat_info: dict):
    """用户端：先回放最近 NUM_PREVIOUS 条历史，再阻塞监听新消息推给客户端。"""
    pool = get_redis_pool()
    stream_key = f"{chat_info['room']}:stream"
    latest_ids = {stream_key: "$"}
    ws_connected = True
    first_run = True
    while pool and ws_connected:
        try:
            if first_run:
                # 首次：拉取最近历史消息
                events = await pool.xrevrange(
                    name=stream_key,
                    count=NUM_PREVIOUS,
                    min="-",
                    max="+",
                )
                first_run = False
                events.reverse()
                for e_id, e in events:
                    e["e_id"] = e_id
                    await websocket.send_json(e)
            else:
                events = await pool.xread(
                    streams=latest_ids,
                    count=XREAD_COUNT,
                    block=5000,  # 阻塞 5 秒等待新消息
                )
                for stream, messages in events:
                    for e_id, e in messages:
                        e["e_id"] = e_id
                        await websocket.send_json(e)
                        latest_ids = {stream_key: e_id}
        except ConnectionClosedError:
            ws_connected = False

        except ConnectionClosedOK:
            ws_connected = False

        except RuntimeError:
            # Starlette 在连接已关闭后继续 send 会抛 RuntimeError（send after close）
            ws_connected = False

        except ServerConnectionClosedError:
            print("redis server connection closed")
            return


async def ws_recieve(websocket: WebSocket, chat_info: dict):
    """用户端：接收客户端 JSON，把消息 XADD 进房间 Stream。

    函数名拼写 recieve 沿用原项目（不改成 receive），保持调用关系原样。
    """
    ws_connected = False
    pool = get_redis_pool()
    added = await add_room_user(chat_info, pool)

    if added:
        await announce(pool, chat_info, "connected")
        ws_connected = True
    else:
        print("duplicate user error")

    try:
        while ws_connected:
            try:
                data = await websocket.receive_json()
                if type(data) == list and len(data):
                    data = data[0]
                fields = {
                    "uname": chat_info["username"],
                    "msg": data["msg"],
                    "type": "comment",
                    "room": chat_info["room"],
                }
                await pool.xadd(
                    name=f"{chat_info['room']}:stream",
                    fields=fields,
                    id="*",
                    maxlen=STREAM_MAX_LEN,
                )

            except WebSocketDisconnect:
                break

            except ServerConnectionClosedError:
                print("redis server connection closed")
                return

            except ConnectionRefusedError:
                print("redis server connection closed")
                return
    finally:
        # 只清理本连接真正加入的用户：重复连接（added=0）不能删别人的在线记录。
        # 也必须覆盖 ws_send 崩溃导致 gather 取消本协程的情况，否则刷新后
        # 同一账号会被 verify_user_for_room 当成"重复用户"拒绝。
        if added:
            try:
                await remove_room_user(chat_info, pool)
                await announce(pool, chat_info, "disconnected")
            except Exception as exc:  # 清理失败不应掩盖原始异常
                print("cleanup room user failed:", exc)



async def announce(pool, chat_info: dict, action: str):
    """往房间 Stream 里写一条"上线/下线"公告事件。"""
    users = await room_users(chat_info, pool)
    fields = {
        "msg": f"{chat_info['username']} {action}",
        "action": action,
        "type": "announcement",
        "users": ", ".join(users),
        "room": chat_info["room"],
    }

    await pool.xadd(
        name=f"{chat_info['room']}:stream",
        fields=fields,
        id="*",
        maxlen=STREAM_MAX_LEN,
    )
