"""RealtimeHub 聊天应用入口（Day 6 状态）。

Day 6：WebSocket 逻辑已拆到 app/chat/ws/：
  - connection.py  连接管理（contextvars / 租户计算 / 房间用户集合 / 入场校验）
  - stream.py      Redis Stream 读写（公告 / 历史回放 / 收发消息）
  - endpoint.py    WS 握手入口（/ws 与 /ws/moderator，APIRouter 形式）

本文件暂保留：应用创建、lifespan（启动期 Redis 连接池）、中间件、
页面路由（/ 与 /moderator）、启动入口。
Day 7 会把剩余内容迁入 app/main.py 并删除本文件。
"""
import asyncio
import os
import socket
from contextlib import asynccontextmanager

import uvloop
from fastapi import FastAPI, Request
from redis import asyncio as aioredis
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.templating import Jinja2Templates

from app.chat.ws.connection import cvar_redis
from app.chat.ws.endpoint import router as ws_router
from app.core.config import REDIS_HOST, REDIS_PORT

PORT = 9080
HOST = "0.0.0.0"


class CustomHeaderMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, header_value='Example'):
        print('__init__')
        super().__init__(app)
        self.header_value = header_value

    async def dispatch(self, request, call_next):
        response = await call_next(request)
        response.headers['Custom'] = self.header_value
        return response


asyncio.set_event_loop_policy(uvloop.EventLoopPolicy())


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup
    try:
        redis_url = f"redis://{REDIS_HOST}:{REDIS_PORT}"
        pool = await aioredis.from_url(
            redis_url,
            encoding='utf-8',
            decode_responses=True,
            max_connections=20
        )
        cvar_redis.set(pool)
        print("Connected to Redis on ", REDIS_HOST, REDIS_PORT)
    except ConnectionRefusedError as e:
        print('cannot connect to redis on:', REDIS_HOST, REDIS_PORT)

    yield

    # Shutdown
    redis = cvar_redis.get()
    if redis:
        await redis.aclose()
        print("closed connection Redis on ", REDIS_HOST, REDIS_PORT)


app = FastAPI(lifespan=lifespan)
app.add_middleware(CustomHeaderMiddleware)
# Day 6：WebSocket 路由从 app/chat/ws/endpoint.py 挂载（与原先 @app.websocket 等价）
app.include_router(ws_router)
templates = Jinja2Templates(directory="templates")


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


@app.get("/")
async def get(request: Request):
    return templates.TemplateResponse("chat.html",
                                      {"request": request,
                                       "ip": get_local_ip(),
                                       "port": PORT})


@app.get("/moderator")
async def get(request: Request):
    return templates.TemplateResponse("moderator_chat.html",
                                      {"request": request,
                                       "ip": get_local_ip(),
                                       "port": PORT})


if __name__ == "__main__":
    import uvicorn
    print(dir(app))
    print(app.url_path_for('websocket_endpoint'))
    uvicorn.run('chat:app', host=HOST, port=PORT, log_level='info', reload=True)
