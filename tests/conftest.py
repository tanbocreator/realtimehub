"""pytest 公共夹具（W2 Day3/Day5）：测试数据库与异步 HTTP 客户端。

要点：
- 测试用独立的 engine + NullPool：每个连接都新建，
  避免 SQLAlchemy 连接池跨事件循环复用的问题（测试里用 asyncio.run 各开各的循环）。
- get_db 依赖被替换成测试会话，接口测试不会污染应用自身的 engine。
"""
import asyncio

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.config import settings
from app.db.base import Base
from app.db.deps import get_db
from app.main import app

# 测试专用 engine：NullPool 保证连接不跨事件循环复用
test_engine = create_async_engine(settings.database_url, poolclass=NullPool)
TestSession = async_sessionmaker(test_engine, expire_on_commit=False)


@pytest.fixture(scope="session", autouse=True)
def prepare_db():
    """测试会话开始：建表（幂等，已有则跳过）；结束：释放连接。"""
    # 确保所有模型都注册进 Base.metadata（否则 create_all 会漏表）
    from app.auth import models as _auth_models  # noqa: F401
    from app.chat import models as _chat_models  # noqa: F401

    async def create_all():
        async with test_engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        await test_engine.dispose()

    asyncio.run(create_all())
    yield
    asyncio.run(test_engine.dispose())


@pytest.fixture()
def client():
    """接口测试客户端：get_db 换成测试会话。"""

    async def override_get_db():
        async with TestSession() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    yield AsyncClient(transport=ASGITransport(app=app), base_url="http://test")
    app.dependency_overrides.pop(get_db, None)


@pytest.fixture()
def session_factory():
    """给服务层测试用的会话工厂（NullPool，每测试自建会话）。"""
    return TestSession
