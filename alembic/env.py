"""Alembic 环境（W2 Day3）：连接串取自应用配置，metadata 取自 Base。

迁移用同步驱动 pymysql（Alembic 不支持 async 驱动）；应用运行时仍是 aiomysql。
Day4 生成第二个迁移前，把聊天域模型也 import 进来（见 docs 说明）。
"""
from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool

from app.core.config import settings
from app.db.base import Base

# 让模型注册进 Base.metadata（Day3：仅 user 表）
import app.auth.models  # noqa: F401
import app.chat.models  # noqa: F401
import app.social.models  # noqa: F401
import app.seckill.models  # noqa: F401

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# 用同步驱动跑迁移（把 +aiomysql 换成 +pymysql）
config.set_main_option(
    "sqlalchemy.url", settings.database_url.replace("+aiomysql", "+pymysql")
)

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    """离线模式：只生成 SQL，不连库。"""
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """在线模式：连接数据库执行迁移。"""
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
