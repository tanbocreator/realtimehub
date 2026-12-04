"""应用配置（W2 Day1：用 pydantic-settings 从 .env / 环境变量读取）。

读取优先级（从高到低）：
    显式传参 > 环境变量 > .env 文件 > 字段默认值

- 本机开发：仓库根目录 .env（不入库，模板见 .env.example）
- 容器运行：compose 注入的环境变量（如 REDIS_HOST=redis）自动覆盖 .env
"""
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """全部配置项集中在这里；新增配置 = 加一个带默认值的字段。"""

    model_config = SettingsConfigDict(
        env_file=".env",          # 本机开发时从当前目录的 .env 读取
        env_file_encoding="utf-8",
        extra="ignore",           # 忽略 .env 里不属于本类的多余变量
    )

    # ---- Redis ----
    redis_host: str = "localhost"
    redis_port: int = 6379

    # ---- 数据库（W2 Day3 起使用）----
    # 本机开发默认连 127.0.0.1:3307（compose 映射的宿主机端口）
    database_url: str = "mysql+aiomysql://app:apppass@127.0.0.1:3307/realtimehub"

    # ---- JWT（W2 Day2 起使用）----
    jwt_secret: str = "dev-secret-change-me"
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 60


# 单例：整个进程共享一份配置对象
settings = Settings()

# 兼容旧代码的模块级常量（chat/ws 等仍按 REDIS_HOST / REDIS_PORT 使用）
REDIS_HOST = settings.redis_host
REDIS_PORT = settings.redis_port
