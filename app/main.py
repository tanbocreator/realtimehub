"""RealtimeHub 应用入口（Day 7 起）。

职责：创建 FastAPI 应用、生命周期（启动期 Redis 连接池）、中间件，
并挂载各业务域的路由。chat.py 已于 Day 7 删除，全部逻辑经此装配。

启动方式（容器内）：
    uvicorn app.main:app --host 0.0.0.0 --port 9080 --reload
"""
import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI
from redis import asyncio as aioredis
from starlette.middleware.base import BaseHTTPMiddleware

from app.chat.router import router as chat_pages_router
from app.chat.ws.connection import cvar_redis
from app.chat.ws.endpoint import router as ws_router
from app.core.config import REDIS_HOST, REDIS_PORT

# 服务监听参数（页面模板也会用到 PORT）
HOST = "0.0.0.0"
PORT = 9080


class CustomHeaderMiddleware(BaseHTTPMiddleware):
    """原项目自带的示例中间件：给所有响应加一个 Custom 头（行为保留）。"""

    def __init__(self, app, header_value='Example'):
        print('__init__')
        super().__init__(app)
        self.header_value = header_value

    async def dispatch(self, request, call_next):
        response = await call_next(request)
        response.headers['Custom'] = self.header_value
        return response


# uvloop：容器内有该依赖时启用（与原 chat.py 行为一致）；
# 宿主机 venv 跑单测时没有 uvloop，则保持默认事件循环，不影响测试。
try:  # pragma: no cover - 环境相关
    import uvloop

    asyncio.set_event_loop_policy(uvloop.EventLoopPolicy())
except ImportError:  # pragma: no cover
    pass


@asynccontextmanager
async def lifespan(app: FastAPI):
    """应用生命周期：启动时建一次 Redis 连接池，关闭时释放（原 chat.py 逻辑）。"""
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


def create_app() -> FastAPI:
    """应用工厂：创建应用并装配中间件与各业务域路由。"""
    app = FastAPI(title="RealtimeHub", lifespan=lifespan)
    app.add_middleware(CustomHeaderMiddleware)   # 保留原自定义响应头行为
    app.include_router(chat_pages_router)        # 页面：/ 与 /moderator
    app.include_router(ws_router)                # WebSocket：/ws 与 /ws/moderator
    # TODO(Day 8/W2): include_router(auth.router) 等后续域的聚合
    return app


# uvicorn 的 "app.main:app" 取的就是这个实例
app = create_app()
