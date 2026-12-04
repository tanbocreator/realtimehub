# W2 Day 1 学习笔记：配置（pydantic-settings + 连接池单例）

> 记录于 2026-12-04。目标：`app/core/config.py` 改为从 `.env` 读取（带类型校验）；写 `.env.example`、`.env` 进 gitignore；**修 W1 遗留 TODO**：Redis 连接池改为启动建一次、全局复用。

## 一、今天完成了什么

| 任务 | 结果 |
|---|---|
| requirements 追加 W2 依赖 | ✅ pydantic-settings / aiomysql / pymysql / alembic / PyJWT / bcrypt / sqlalchemy[asyncio] |
| 重建 chat 镜像 | ✅ 新依赖进容器 |
| `app/core/config.py` 重写 | ✅ pydantic-settings 的 `Settings` 类（redis/db/jwt 三组配置） |
| `.env` / `.env.example` | ✅ `.env` 不入库（已在 gitignore），`.env.example` 入库做模板 |
| `app/core/redis.py` 重写 | ✅ `init/close/get_redis_pool` 单例；删掉"每次调用新建连接" |
| WS 代码适配 | ✅ `await get_redis_pool()` → `get_redis_pool()`；删除 3 处 `pool.aclose()`（共享池不能由请求协程关闭） |
| `app/main.py` lifespan | ✅ 启动 `init_redis_pool()`，关闭 `close_redis_pool()` |
| 测试 | ✅ 7 passed（config 3 + redis 池 3 + main 1） |
| 行为验证 | ✅ 页面 200、WS 双客户端正常 |

## 二、核心概念

### 1. 配置读取优先级（pydantic-settings）

```
显式传参 > 环境变量 > .env 文件 > 字段默认值
```

- 本机开发：仓库根目录 `.env`（`REDIS_HOST=127.0.0.1`）
- 容器运行：compose 注入的环境变量（`REDIS_HOST=redis`）自动覆盖 `.env`
- 类型自动转换：`REDIS_PORT=6380` 字符串 → `int`，非法值启动直接报错（比 `int(os.getenv())` 更早暴露问题）

### 2. 为什么连接池要"启动建一次、全局复用"？

W1 的 `get_redis_pool()` 每次调用都 `from_url` 新建连接——一个长连接、一次请求、一次校验都建一个，**连接会泄漏、性能差**。W2 修法：

```python
# app/core/redis.py：模块级单例
_pool = None

async def init_redis_pool():  # lifespan 启动时调用一次
    global _pool; _pool = await aioredis.from_url(...)
def get_redis_pool():         # 任何地方同步取用
    return _pool
async def close_redis_pool(): # lifespan 关闭时释放
    global _pool; await _pool.aclose(); _pool = None
```

### 3. 重要坑：共享池不能被请求协程关闭

原代码每个请求函数结尾都有 `await pool.aclose()`——单例模式下若保留，**任意一个连接断开就会把全进程的 Redis 连接关掉**。所以补丁脚本删除了 3 处 `aclose`（stream.py 2 处、connection.py 1 处）。**"谁创建谁关闭"**：池由 lifespan 创建，也只能由 lifespan 关闭。

### 4. .env vs compose 环境变量

同一个配置项在两个环境来源不同：

| 环境 | REDIS_HOST 来源 |
|---|---|
| 本机（venv 跑测试） | `.env` 文件 → 127.0.0.1 |
| 容器（compose 运行） | compose `environment:` → redis（服务名） |

pydantic-settings 的优先级机制让**同一份代码**两边都正确，无需 if-else。

## 三、操作命令

```bash
cd ~/realtimehub
.venv/bin/python -m pytest tests/ -q        # 7 passed
cat .env.example                             # 看配置模板
docker compose up -d                         # 依赖变更后重建容器
docker logs --tail 5 realtimehub-chat        # 看启动日志
```

## 四、验证记录

```
pytest：7 passed
容器日志：Application startup complete.
GET / → 200；GET /moderator → 200
WS 双客户端：消息正常互通
```

## 五、自测清单

- [ ] pydantic-settings 的读取优先级是什么？容器里 REDIS_HOST 从哪来？
- [ ] 为什么连接池要"启动建一次"？之前每次新建有什么问题？
- [ ] 为什么不能保留请求函数里的 `pool.aclose()`？
- [ ] `.env` 为什么不入库？`.env.example` 的作用？
- [ ] `Settings(_env_file=None)` 在测试里是干什么的？

## 六、明日预告（W2 Day 2 · JWT）

- 学：JWT 三段结构（header.payload.signature）、密码为什么要哈希
- 抄：FastAPI 官方 Security 章节
- 做：`app/core/security.py`（bcrypt 哈希 + PyJWT 签发/校验）+ 5 个测试
