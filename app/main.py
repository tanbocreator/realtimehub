"""应用工厂骨架。

Day 5 只建立入口，不接线；Day 6 会把 chat.py 的页面路由（/、/moderator）、
WebSocket 端点（/ws、/ws/moderator）与中间件逐步迁入这里。
"""
from fastapi import FastAPI


def create_app() -> FastAPI:
    """创建并配置 FastAPI 应用。"""
    app = FastAPI(title="RealtimeHub")
    # TODO(Day 6): include_router(...) 迁入 chat.py 的路由与 WS 端点
    return app
