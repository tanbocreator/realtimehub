# Day 5：拆 core（config + redis）Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 按 W1 Day 5 计划建立 `app/` 包骨架与 `app/core/{config,redis}.py`，把 `chat.py` 的配置读取与 Redis 连接池"原样搬过去、不改逻辑"，并让 `chat.py` 改用新模块继续正常工作。

**Architecture:** 新建 `app/` 包（Python package），`app/core/config.py` 集中环境变量读取，`app/core/redis.py` 提供 `get_redis_pool()`（原样搬自 chat.py，保留"每次调用新建连接"的历史行为并加 TODO），`app/main.py` 只放应用工厂骨架（Day 6 再迁入路由）。`chat.py` 仍负责运行逻辑，但改为从 `app.core` 导入。

**Tech Stack:** Python 3.11（`~/realtimehub/.venv`）、FastAPI、redis-py 5.0.8、pytest。

**Spec:** `C:\Users\tanbo\OneDrive\Desktop\Realtimehub\边学边干-学习路线(8周).md`（W1 · Day 5 一节；虚拟机内项目位于 `/home/tanbo/realtimehub`）

## Global Constraints

- 运行环境：虚拟机（`ssh realtimehub-vm`，即 `tanbo@192.168.172.130`），项目根 `/home/tanbo/realtimehub`
- Python 一律用项目 venv：`/home/tanbo/realtimehub/.venv/bin/python`
- **虚拟机无直连外网**：所有 uv/pip/git 网络操作必须带代理 `http_proxy=http://192.168.172.1:10808 https_proxy=http://192.168.172.1:10808`，且 Windows 侧 v2rayN 必须运行
- **行为不变**：本阶段只做"搬家"，chat 页面/WS 收发/流 key/事件类型与改动前完全一致；**不引入新运行时依赖**（chat 容器的 requirements 不动，venv 只加开发依赖 pytest 与 redis）
- 所有新增/修改代码必须有**中文注释**（项目约定）
- 每个 Task 结束必须 `git commit`（提交信息英文一行 + 空行 + `Co-Authored-By: Claude Code <noreply@anthropic.com>`）
- 推送（`git push`）可能因代理抖动失败，失败时重试最多 4 次（每次 `timeout 60 git push`）

## Review Focus

- 环境变量读取时机：容器里 `REDIS_HOST=redis/REDIS_PORT=6379` 由 compose 注入；搬移后若读取时机或默认值变化，容器内将连不上 Redis → Task 4 用真实 WS 收发验证
- 热重载安全：chat 容器挂载仓库目录并以 `reload=True` 运行；`chat.py` 改坏会让容器 CrashLoop → Task 4 必须检查 `docker logs` 出现 "Application startup complete"
- 模板路径：页面依赖相对路径 `templates`（工作目录必须为仓库根）→ Task 3/4 不触碰模板与工作目录，并验证 `GET /` 为 200
- 双端版本一致：测试在宿主机 venv、应用在容器运行，redis 包版本不同可能掩盖问题 → Task 1 固定 `redis==5.0.8`（与 requirements.txt 一致）
- 双连接池共存：lifespan 的启动期连接池（max_connections=20）与 `get_redis_pool()` 并存；搬家时误删/误改 lifespan 会改变行为 → Task 4 明确只删"env 读取两行 + get_redis_pool 函数体"，其余不动
- 提交粒度：每个 Task 独立可回滚；Task 4 是唯一修改运行中应用文件的 Task，提交前必须完成容器内验证

---

### Task 1: 测试基建 + app 包骨架 + `app/core/config.py`

**Files:**
- Create: `app/__init__.py`
- Create: `app/core/__init__.py`
- Create: `app/core/config.py`
- Create: `tests/test_config.py`

**Interfaces:**
- Consumes: 无
- Produces: `app.core.config.REDIS_HOST: str`（默认 `"localhost"`）、`app.core.config.REDIS_PORT: int`（默认 `6379`）——与 chat.py 原行为一致

- [ ] **Step 1: 安装开发依赖（venv 内）**

```bash
cd /home/tanbo/realtimehub
http_proxy=http://192.168.172.1:10808 https_proxy=http://192.168.172.1:10808 \
  ~/.local/bin/uv pip install --python .venv/bin/python pytest "redis==5.0.8"
.venv/bin/python -m pytest --version
```
Expected: 打印 pytest 版本（如 `pytest 8.x`）

- [ ] **Step 2: 写失败的测试 `tests/test_config.py`**

```python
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
```

- [ ] **Step 3: 运行测试，确认失败**

Run: `cd /home/tanbo/realtimehub && .venv/bin/python -m pytest tests/test_config.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'app'`

- [ ] **Step 4: 实现包骨架与 config**

`app/__init__.py`（空包，一行注释）：
```python
"""RealtimeHub 应用包（Day 5 起逐步从 chat.py 拆出）。"""
```

`app/core/__init__.py`（空包，一行注释）：
```python
"""核心基础设施：配置、Redis 等。"""
```

`app/core/config.py`：
```python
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
```

- [ ] **Step 5: 运行测试，确认通过**

Run: `cd /home/tanbo/realtimehub && .venv/bin/python -m pytest tests/test_config.py -v`
Expected: PASS — `2 passed`

- [ ] **Step 6: 提交**

```bash
cd /home/tanbo/realtimehub
git add app/ tests/
git commit -m "Day 5: add app package skeleton and core config

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

---

### Task 2: `app/core/redis.py` —— 连接池（原样搬自 chat.py）

**Files:**
- Create: `app/core/redis.py`
- Create: `tests/test_redis_pool.py`

**Interfaces:**
- Consumes: `app.core.config.REDIS_HOST` / `REDIS_PORT`（模块属性，**调用时读取**，测试可 monkeypatch）
- Produces: `app.core.redis.get_redis_pool()` → `async def`，返回 `redis.asyncio.Redis` 实例；连接失败（`ConnectionRefusedError`）时打印并返回 `None`——与 chat.py 原函数语义一致

- [ ] **Step 1: 写失败的测试 `tests/test_redis_pool.py`**

```python
# tests/test_redis_pool.py
# 单元测试：不依赖真实 Redis，用 fake from_url 捕获参数
import asyncio

from app.core import config, redis as redis_module


class FakePool:
    """假的 Redis 连接对象，仅用于断言返回类型。"""


def test_get_redis_pool_uses_config(monkeypatch):
    captured = {}

    async def fake_from_url(url, **kwargs):
        captured["url"] = url
        captured["kwargs"] = kwargs
        return FakePool()

    # 替换 redis.asyncio.from_url，断言 URL 由 config 拼出、参数原样传递
    monkeypatch.setattr(redis_module.aioredis, "from_url", fake_from_url)
    monkeypatch.setattr(config, "REDIS_HOST", "fakehost")
    monkeypatch.setattr(config, "REDIS_PORT", 1234)

    pool = asyncio.run(redis_module.get_redis_pool())

    assert isinstance(pool, FakePool)
    assert captured["url"] == "redis://fakehost:1234"
    assert captured["kwargs"] == {"encoding": "utf-8", "decode_responses": True}


def test_get_redis_pool_returns_none_on_connection_refused(monkeypatch):
    async def fake_from_url(url, **kwargs):
        raise ConnectionRefusedError()

    monkeypatch.setattr(redis_module.aioredis, "from_url", fake_from_url)

    assert asyncio.run(redis_module.get_redis_pool()) is None
```

- [ ] **Step 2: 运行测试，确认失败**

Run: `.venv/bin/python -m pytest tests/test_redis_pool.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'app.core.redis'`（或 ImportError）

- [ ] **Step 3: 实现 `app/core/redis.py`**

```python
"""Redis 连接工具（原样搬自 chat.py 的 get_redis_pool，行为不变）。"""
from redis import asyncio as aioredis

from app.core import config


async def get_redis_pool():
    """按当前配置创建一个 Redis 连接。

    注意：这是"每次调用新建连接"的历史实现（原样搬来，不改逻辑）。
    """
    # TODO(W2): 每次调用都会新建连接（连接泄漏/性能问题），
    # W2 会改成应用启动时建一次、全局复用（lifespan 管理）。
    try:
        redis_url = f"redis://{config.REDIS_HOST}:{config.REDIS_PORT}"
        pool = await aioredis.from_url(
            redis_url,
            encoding="utf-8",
            decode_responses=True,
        )
        return pool
    except ConnectionRefusedError:
        print("cannot connect to redis on:", config.REDIS_HOST, config.REDIS_PORT)
        return None
```

- [ ] **Step 4: 运行测试，确认通过**

Run: `.venv/bin/python -m pytest tests/test_redis_pool.py -v`
Expected: PASS — `2 passed`

- [ ] **Step 5: 提交**

```bash
cd /home/tanbo/realtimehub
git add app/core/redis.py tests/test_redis_pool.py
git commit -m "Day 5: move redis pool helper into app/core

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

---

### Task 3: `app/main.py` 应用工厂骨架（不接线）

**Files:**
- Create: `app/main.py`
- Create: `tests/test_main.py`

**Interfaces:**
- Consumes: 无（本阶段空骨架）
- Produces: `app.main.create_app() -> fastapi.FastAPI`，`app.title == "RealtimeHub"`；Day 6 将在其中 `include_router` 并迁入模板/中间件

- [ ] **Step 1: 写失败的测试 `tests/test_main.py`**

```python
# tests/test_main.py
# 骨架冒烟测试：工厂能返回配置好的 FastAPI 实例
from fastapi import FastAPI

from app.main import create_app


def test_create_app_returns_fastapi_instance():
    app = create_app()
    assert isinstance(app, FastAPI)
    assert app.title == "RealtimeHub"
```

- [ ] **Step 2: 运行测试，确认失败**

Run: `.venv/bin/python -m pytest tests/test_main.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'app.main'`

- [ ] **Step 3: 实现 `app/main.py`**

```python
"""应用工厂骨架。

Day 5 只建立入口，不接线；Day 6 会把 chat.py 的页面路由（/、/moderator）、
WebSocket 端点（/ws、/ws/moderator）与中间件逐步迁入这里。
"""
from fastapi import FastAPI


def create_app() -> FastAPI:
    """创建并配置 FastAPI 应用。"""
    app = FastAPI(title="RealtimeHub")
    # TODO(Day 6): include_router(...) 迁入 chat.py 的路由与 WS 端点
    return app
```

- [ ] **Step 4: 运行测试，确认通过**

Run: `.venv/bin/python -m pytest tests/test_main.py -v`
Expected: PASS — `1 passed`

- [ ] **Step 5: 提交**

```bash
cd /home/tanbo/realtimehub
git add app/main.py tests/test_main.py
git commit -m "Day 5: add app factory skeleton

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

---

### Task 4: `chat.py` 改用 `app.core`（行为不变）

**Files:**
- Modify: `chat.py`（① 删除第 18-19 行 env 读取；② 顶部 import 区新增两行；③ 删除 `get_redis_pool` 函数定义）
- 运行验证：chat 容器（挂载仓库、reload 热重载）

**Interfaces:**
- Consumes: `app.core.config.REDIS_HOST/REDIS_PORT`、`app.core.redis.get_redis_pool`
- Produces: 运行中的 chat 服务行为不变（页面/WS/流）；`chat.py` 不再自行读取 env、不再自带 `get_redis_pool`

- [ ] **Step 1: 记录改动前基线**

```bash
cd /home/tanbo/realtimehub
curl -s -o /dev/null -w "GET / -> %{http_code}\n" http://127.0.0.1:9080/
curl -s -o /dev/null -w "GET /moderator -> %{http_code}\n" http://127.0.0.1:9080/moderator
docker exec realtimehub-chat python /tmp/ws_test.py 2>&1 | head -6
```
Expected: 两个 `200`；WS 脚本输出 alice/bob 各自收到 `"hello from day3 test"`

- [ ] **Step 2: 修改 `chat.py`（只动这三处）**

① 删除顶部两行：
```python
REDIS_HOST = os.getenv('REDIS_HOST', 'localhost')
REDIS_PORT = int(os.getenv('REDIS_PORT', '6379'))
```

② 在 import 区末尾（`from redis.exceptions import ...` 之后）新增：
```python
# 配置与 Redis 连接池已搬到 app/core（Day 5）；chat.py 只负责运行逻辑
from app.core.config import REDIS_HOST, REDIS_PORT
from app.core.redis import get_redis_pool
```

③ 删除整个函数定义（从 `async def get_redis_pool():` 到其 `return None` 结束）：

```python
async def get_redis_pool():
    try:
        redis_url = f"redis://{REDIS_HOST}:{REDIS_PORT}"
        pool = await aioredis.from_url(
            redis_url,
            encoding='utf-8',
            decode_responses=True
        )
        return pool
    except ConnectionRefusedError as e:
        print('cannot connect to redis on:', REDIS_HOST, REDIS_PORT)
        return None
```

**明确保留、不要动**：lifespan 内的启动期连接池（`max_connections=20`）、`get_local_ip`、contextvars、所有路由/WS 端点、`templates` 相关代码。`from redis import asyncio as aioredis` 这行 import 仍需保留（lifespan 用到）。

- [ ] **Step 3: 等待热重载并检查日志**

热重载由容器内 uvicorn 自动完成（`/code` 挂载 + `reload=True`），约 2-5 秒。

```bash
sleep 5
docker logs --tail 8 realtimehub-chat
```
Expected: 日志出现 `Application startup complete.`（若出现 Traceback / ImportError，修好再继续）

- [ ] **Step 4: 验证行为不变（对照 Step 1 基线）**

```bash
curl -s -o /dev/null -w "GET / -> %{http_code}\n" http://127.0.0.1:9080/
curl -s -o /dev/null -w "GET /moderator -> %{http_code}\n" http://127.0.0.1:9080/moderator
docker exec realtimehub-chat python /tmp/ws_test.py 2>&1 | head -6
docker exec realtimehub-redis redis-cli KEYS '*stream*'
```
Expected: 两个 `200`；WS 脚本两客户端都能收到消息；stream key 存在且消息数增加

- [ ] **Step 5: 全量测试 + 提交**

```bash
cd /home/tanbo/realtimehub
.venv/bin/python -m pytest tests/ -v
git add chat.py
git commit -m "Day 5: use app.core config and redis helper from chat.py

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```
Expected: `5 passed`（config 2 + redis 2 + main 1）；提交成功

- [ ] **Step 6: 推送（失败重试）**

```bash
cd /home/tanbo/realtimehub
for i in 1 2 3 4; do
  out=$(timeout 60 git push 2>&1); rc=$?
  echo "[推送 $i] rc=$rc | $(echo "$out" | tail -1)"
  echo "$out" | grep -q "main -> main" && break
  sleep 3
done
```
Expected: 某次出现 `main -> main`

---

### Task 5: 阶段总结文档 `docs/Day5-学习笔记.md`

**Files:**
- Create: `docs/Day5-学习笔记.md`

**Interfaces:**
- Consumes: Task 1-4 的产出与验证结果
- Produces: 阶段文档（项目约定：每阶段一份，随仓库提交）

- [ ] **Step 1: 撰写 `docs/Day5-学习笔记.md`**

必含小节（内容基于本计划实际执行结果）：
1. **今天完成了什么**（表格：app 包骨架 / config / redis 搬家 / chat.py 改造 / 测试 5 个）
2. **新结构图**（`app/`、`tests/`、`chat.py` 职责说明）
3. **核心概念**：为什么配置要集中；"每次请求新建连接"的问题与 W2 TODO；测试驱动开发（先写失败测试）；`from app.core import config` 与 `from app.core.config import X` 的区别（前者调用时取属性、可 monkeypatch）
4. **操作命令**：跑测试 `.venv/bin/python -m pytest tests/ -v`；验证服务 curl/WS
5. **今天踩的坑**（若有）
6. **自测清单**（3-5 问）
7. **明日预告 Day 6**：拆 ws（`app/ws/endpoint.py`、`app/ws/stream.py`、`app/ws/connection.py`）

- [ ] **Step 2: 提交**

```bash
cd /home/tanbo/realtimehub
git add docs/Day5-学习笔记.md
git commit -m "Day 5: add stage summary notes

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```
