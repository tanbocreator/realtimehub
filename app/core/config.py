"""应用配置：从环境变量读取。

原样搬自 chat.py 顶部（第 18-19 行），行为不变：
在模块 import 时读取一次，之后不再变化。
"""
import os

# Redis 连接信息：
# - 容器里由 compose 注入 REDIS_HOST=redis / REDIS_PORT=6379
# - 本机直接运行时默认 localhost:6379
REDIS_HOST = os.getenv("REDIS_HOST", "localhost")
REDIS_PORT = int(os.getenv("REDIS_PORT", "6379"))
