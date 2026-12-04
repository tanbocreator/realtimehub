# Day 5 学习笔记：拆 core（配置与 Redis 连接池搬家）

> 记录于 2026-12-03/04。目标：按 W1 Day 5 计划建立 `app/` 包骨架与 `app/core/{config,redis}.py`，把 `chat.py` 的配置读取与 Redis 连接池**原样搬过去、不改逻辑**，并用测试证明行为不变。

## 一、今天完成了什么

| 任务 | 结果 |
|---|---|
| 测试基建 | ✅ venv 安装 pytest 9.2.0 + redis==5.0.8（与容器 requirements 对齐） |
| `app/` 包骨架（`__init__.py` ×2） | ✅ Python 包结构建立 |
| `app/core/config.py` | ✅ 从 chat.py 原样搬出环境变量读取（REDIS_HOST/REDIS_PORT） |
| `app/core/redis.py` | ✅ 原样搬出 `get_redis_pool()`，保留"每次调用新建连接"行为 + W2 TODO |
| `app/main.py` 应用工厂骨架 | ✅ `create_app()` 只建实例，Day 6 再接线 |
| `chat.py` 改造 | ✅ 删 env 两行 + 删本地 get_redis_pool，改从 app.core 导入；**其余一律未动** |
| 测试 | ✅ 5 个测试全过（config 2 + redis 2 + main 1） |
| 行为验证 | ✅ 热重载正常、页面 200、WS 双端收发、Stream 正常 |

**提交记录（3 个）：**
```
1eb71cb Day 5: add app package skeleton and core config
4fae9bd Day 5: move redis pool helper into app/core
4c7df64 Day 5: add app factory skeleton
59af60a Day 5: use app.core config and redis helper from chat.py
```

## 二、新结构

```
app/
├── __init__.py
├── main.py            # 应用工厂（骨架，Day 6 接线）
└── core/
    ├── __init__.py
    ├── config.py      # 环境变量读取（Redis 地址）
    └── redis.py       # get_redis_pool()（原样搬自 chat.py）
tests/
├── test_config.py     # 默认值 + env 覆盖
├── test_redis_pool.py # URL 拼接 + 连接失败返回 None（fake from_url，不依赖真 Redis）
└── test_main.py       # 工厂冒烟测试
chat.py                # 仍负责运行逻辑，但配置/连接池改为从 app.core 导入
```

## 三、核心概念

### 1. 为什么配置要集中？

散落在各文件的 `os.getenv` 有三个问题：改一处漏一处、测试没法统一注入、以后换成 `.env`/pydantic-settings 要全文搜索。集中到 `app/core/config.py` 后，**唯一来源**，W2 Day 1 会再升级成 `pydantic-settings`（带类型校验）。

### 2. "每次调用新建连接"的问题（W2 要修）

原项目 `get_redis_pool()` 每次被调用都 `from_url` 新建连接——一个 WS 连接、一次请求都建一个，连接会泄漏、性能差。**Day 5 只搬家不改逻辑**（保持行为不变是 W1 的规矩），代码里留了 `TODO(W2)`；W2 Day 1 会改成启动时建一次、全局复用（lifespan 管理）。

### 3. 测试驱动：先红灯再绿灯

每个模块都是"先写失败的测试 → 跑出红 → 最小实现 → 跑绿 → 提交"。红灯的输出本身就是验收证据（`ModuleNotFoundError: No module named 'app'` → 实现后 `2 passed`）。

### 4. 两种 import 方式的区别（测试能工作的关键）

```python
from app.core import config          # 拿到"模块对象"，函数里用 config.REDIS_HOST（调用时才取值，可被 monkeypatch 替换）
from app.core.config import REDIS_HOST  # 拿到"值"的拷贝（import 时固定，之后改模块属性无效）
```

`app/core/redis.py` 用第一种（`config.REDIS_HOST`），所以测试能 `monkeypatch.setattr(config, "REDIS_HOST", "fakehost")` 验证 URL 拼接。

### 5. 应用工厂骨架的意义

`app/main.py` 现在只是 `create_app()` 返回空 FastAPI——这是给 Day 6 留的接线点：把 chat.py 的路由/WS/模板迁进来，`include_router` 逐个挂载。骨架先建立，测试先覆盖"能创建"。

## 四、操作命令

```bash
cd ~/realtimehub
# 跑全部测试
.venv/bin/python -m pytest tests/ -v

# 装开发依赖（需要代理 + v2rayN 运行）
http_proxy=http://192.168.172.1:10808 https_proxy=http://192.168.172.1:10808 \
  ~/.local/bin/uv pip install --python .venv/bin/python pytest "redis==5.0.8"
```

## 五、验证记录（行为不变证据）

- 热重载日志：`Application startup complete.`（容器自动重启成功）
- 页面：`GET /` 200、`GET /moderator` 200（与改动前基线一致）
- WS 双客户端：alice/bob 连接公告 + 历史回放 + 新消息互达
- Redis：`127_0_0_1:chat:1:stream`、`192_168_172_130:chat:1:stream` 等 key 正常

## 六、自测清单

- [ ] 配置集中后，"唯一来源"体现在哪？
- [ ] `get_redis_pool()` 每次调用新建连接会有什么问题？W2 打算怎么修？
- [ ] `from app.core import config` 和 `from app.core.config import REDIS_HOST` 有什么区别？为什么测试要用前者？
- [ ] 为什么 Day 5 不改逻辑只搬家？"行为不变"怎么验证的？
- [ ] `app/main.py` 现在的骨架是给谁用的？

## 七、明日预告（Day 6）

拆 ws：把 chat.py 的 WebSocket 部分搬到 `app/chat/ws/`（endpoint 握手 / stream 读写 / connection 连接管理），页面模板挂载保持可用——按已定的"按业务域分包"结构，聊天域从 Day 6 起有自己的领地。
