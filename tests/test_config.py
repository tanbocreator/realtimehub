# tests/test_config.py
# W2 Day1：验证 pydantic-settings 配置的三种来源：
#   默认值（不读 .env / 无环境变量）/ 环境变量覆盖 / .env 文件读取
# W3 收尾：非 dev 环境必须拒绝默认 JWT 密钥（防伪造 token）
import pytest

from app.core.config import Settings


def test_defaults(monkeypatch):
    """不读 .env、无环境变量时，使用字段默认值。"""
    monkeypatch.delenv("REDIS_HOST", raising=False)
    monkeypatch.delenv("REDIS_PORT", raising=False)
    s = Settings(_env_file=None)          # 禁用 .env，验证纯默认值
    assert s.redis_host == "localhost"
    assert s.redis_port == 6379           # 必须是 int（pydantic 已做类型转换）


def test_env_override(monkeypatch):
    """环境变量优先级高于默认值。"""
    monkeypatch.setenv("REDIS_HOST", "redis")
    monkeypatch.setenv("REDIS_PORT", "6380")
    s = Settings(_env_file=None)
    assert s.redis_host == "redis"
    assert s.redis_port == 6380


def test_env_file_reading(tmp_path, monkeypatch):
    """能从一个 .env 文件读取配置（本机开发的工作方式）。"""
    env = tmp_path / ".env"
    env.write_text("REDIS_HOST=from-dotenv\nREDIS_PORT=6390\n", encoding="utf-8")
    monkeypatch.delenv("REDIS_HOST", raising=False)
    monkeypatch.delenv("REDIS_PORT", raising=False)
    s = Settings(_env_file=str(env))
    assert s.redis_host == "from-dotenv"
    assert s.redis_port == 6390


def test_rejects_default_jwt_secret_outside_dev(monkeypatch):
    """非开发环境（app_env != dev）下必须拒绝默认 JWT 密钥（防伪造 token）。"""
    # 隔离环境变量：CI 会设置 JWT_SECRET，若不删除会覆盖本测试想验证的"默认值"
    monkeypatch.delenv("JWT_SECRET", raising=False)
    with pytest.raises(ValueError):
        Settings(_env_file=None, app_env="prod")
