"""Day 4 示例：应用工厂 + APIRouter。

对应 FastAPI 官方文档 “Bigger Applications - Multiple Files” 章节的最小示例。
启动方式（在 ~/realtimehub 目录下）：
    .venv/bin/uvicorn day4_mini.main:app --reload --host 0.0.0.0 --port 8001
"""

from fastapi import FastAPI

from .routers import users


def create_app() -> FastAPI:
    """应用工厂：把创建和配置 app 的步骤集中在一个函数里。"""
    app = FastAPI(title="Day 4 - Bigger Applications")
    app.include_router(users.router)
    return app


app = create_app()
