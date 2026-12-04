# tests/test_config.py
# 验证 config 模块：默认值 + 环境变量覆盖（读取时机 = import 时，与原 chat.py 一致）
import importlib

from app.core import config


def test_defaults(monkeypatch):
    monkeypatch.delenv("REDIS_HOST", raising=False)
    monkeypatch.delenv("REDIS_PORT", raising=False)
    importlib.reload(config)          # 重新 import，模拟"进程启动时重新读 env"
    assert config.REDIS_HOST == "localhost"
    assert config.REDIS_PORT == 6379  # 注意必须是 int，不是字符串


def test_env_override(monkeypatch):
    monkeypatch.setenv("REDIS_HOST", "redis")
    monkeypatch.setenv("REDIS_PORT", "6380")
    importlib.reload(config)
    assert config.REDIS_HOST == "redis"
    assert config.REDIS_PORT == 6380
