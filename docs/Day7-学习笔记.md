# Day 7 学习笔记：W1 验收（应用入口迁移 + 删除 chat.py）

> 记录于 2026-12-04。目标（W1 最后一天）：把 chat.py 剩余内容迁入 `app/main.py`，删除 chat.py，启动方式改为 `uvicorn app.main:app`，完成 W1 验收。

## 一、今天完成了什么

| 任务 | 结果 |
|---|---|
| `app/chat/router.py` | ✅ 页面路由 `/` 与 `/moderator`（模板 + get_local_ip 原样搬入） |
| `app/main.py` 重写 | ✅ 应用工厂 + lifespan（启动期 Redis 连接池）+ 中间件 + 装配全部路由 |
| 启动命令切换 | ✅ Dockerfile 与 compose 均改为 `uvicorn app.main:app --host 0.0.0.0 --port 9080 --reload` |
| 删除 chat.py | ✅ `git rm chat.py`，仓库不再有单文件应用 |
| 权限修复 | ✅ 容器 root 生成的 `__pycache__` 挡住宿主机测试 → `sudo chown -R tanbo:tanbo app tests` |
| venv 补依赖 | ✅ jinja2==3.1.4（宿主机跑测试需要） |
| W1 验收 | ✅ 5 tests passed；页面 200；用户 WS 互通；管理员 WS 连接成功；git log ≥ 6 条 |

## 二、W1 最终结构（按业务域分包的雏形）

```
app/
├── __init__.py
├── main.py                # 应用入口：工厂 + lifespan + 中间件 + 路由装配
├── core/
│   ├── config.py          # 配置（W2 Day1 升级为 pydantic-settings）
│   └── redis.py           # Redis 连接工具（W2 Day1 修"每次新建连接"TODO）
└── chat/                  # 【域】聊天
    ├── __init__.py
    ├── router.py          # 页面：/ 与 /moderator
    └── ws/
        ├── connection.py  # 连接管理（contextvars/租户/在线集合/入场校验）
        ├── stream.py      # Stream 读写（公告/历史/收发）
        └── endpoint.py    # WS 握手（/ws、/ws/moderator）
tests/                     # test_config / test_redis_pool / test_main
templates/                 # chat.html / moderator_chat.html（原样保留）
```

chat.py（400 行单文件）→ 拆分完成，**行为完全不变**。

## 三、核心概念

### 1. main.py = 装配车间

```python
app = create_app()   # 工厂：FastAPI(title, lifespan) + add_middleware + include_router × N
```
`uvicorn app.main:app` 的含义：导入 `app.main` 模块，取模块里的 `app` 对象。以后每个新域（auth/social/seckill）都是在这里加一行 `include_router`。

### 2. 容器重建 vs 热重载

- 改 **Python 代码** → 容器内 uvicorn `--reload` 自动热重载（volume 挂载）
- 改 **启动命令/Dockerfile/compose** → 必须 `docker compose up -d` 重建容器才生效

### 3. 权限坑：容器里的 root

容器默认以 root 运行，import 时在挂载目录里生成 root 所有的 `__pycache__`，导致宿主机（tanbo 用户）跑测试时 `Permission denied`。解法：`sudo chown -R tanbo:tanbo app tests`；或跑测试加 `-B` 不写字节码。

### 4. uvloop 的可选导入

容器镜像里有 uvloop（requirements），宿主机 venv 没有。`app/main.py` 用 try/except 包住 `import uvloop`：有就用（与原来一致），没有就跳过（测试不受影响）。

## 四、验收记录（W1 完结）

```
.venv/bin/python -m pytest tests/ -q      → 5 passed
GET / → 200；GET /moderator → 200
用户 WS：alice/bob 消息互通 ✓
管理员 WS：连接成功 ✓
git log：Day1-7 共 12+ 条小提交 ✓
```

## 五、自测清单（W1 收官题）

- [ ] chat.py 被拆成了哪几个文件？每个文件负责什么？
- [ ] `uvicorn app.main:app` 里冒号前后各指什么？
- [ ] 改代码和改启动命令，哪种要重建容器？
- [ ] 为什么宿主机跑测试会 Permission denied？怎么修？
- [ ] 口述一遍"浏览器 → WS → chat/ws/stream → Redis Stream → 另一个浏览器"在**新结构**里的文件路径

## 六、明日预告（W2 Day 1 · 配置）

- 学 `pydantic-settings`：`app/core/config.py` 改为从 `.env` 读取（带类型校验）
- 写 `.env.example`；`.env` 进 `.gitignore`（已在）
- **修 W1 遗留 TODO**：Redis 连接池挪进 lifespan，启动建一次、全局复用
