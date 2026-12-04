# tests/test_main.py
# 骨架冒烟测试：工厂能返回配置好的 FastAPI 实例
from fastapi import FastAPI

from app.main import create_app


def test_create_app_returns_fastapi_instance():
    app = create_app()
    assert isinstance(app, FastAPI)
    assert app.title == "RealtimeHub"
