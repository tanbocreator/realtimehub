# Day 6 学习笔记：拆 ws（WebSocket 三模块化）

> 记录于 2026-12-04。目标：把 chat.py 的 WebSocket 逻辑拆到 `app/chat/ws/`（握手 / 流读写 / 连接管理），页面模板挂载保持可用，行为不变。

## 一、今天完成了什么

| 任务 | 结果 |
|---|---|
| `app/chat/__init__.py` | ✅ 聊天业务域包 |
| `app/chat/ws/connection.py` | ✅ 连接管理：contextvars、租户计算、房间用户集合、入场校验 |
| `app/chat/ws/stream.py` | ✅ Stream 读写：公告、历史回放（最近30条）、XREAD 循环、收发消息 |
| `app/chat/ws/endpoint.py` | ✅ WS 握手入口：`/ws` 与 `/ws/moderator`（APIRouter） |
| `chat.py` 瘦身 | ✅ 只保留：应用创建、lifespan、中间件、页面路由、启动入口 |
| 行为验证 | ✅ 页面 200；用户 WS 消息互通；管理员 WS 连接成功；5 个测试全过 |

## 二、拆分后的结构（按业务域分包）

```
app/chat/
├── __init__.py
└── ws/
    ├── __init__.py
    ├── connection.py   # 连接管理（"谁在连、属于哪个房间、能不能进"）
    ├── stream.py       # 数据通路（"消息怎么读写 Redis Stream"）
    └── endpoint.py     # 握手入口（"/ws 和 /ws/moderator 路由"）
chat.py                 # 临时保留的应用入口（Day 7 删除）
```

**三模块职责划分：**

| 模块 | 管什么 | 关键函数 |
|---|---|---|
| connection.py | 连接身份与状态 | `chat_info_vars`（解析参数）、`build_tenant`（算租户）、`verify_user_for_room`（入场校验）、`add/remove_room_user`（在线集合） |
| stream.py | 消息读写 | `announce`（上下线公告）、`ws_send`（历史回放+新消息推送）、`ws_recieve`（收消息写流）、`ws_send_moderator`（多房间监听） |
| endpoint.py | 握手与路由 | `websocket_endpoint`（/ws）、`websocket_moderator_endpoint`（/ws/moderator） |

## 三、核心概念

### 1. 为什么这么拆？

按"一条消息的生命周期"切：**进来**（endpoint 握手）→ **写入**（stream.py XADD）→ **分发**（stream.py XREAD）→ **连接状态**（connection.py 在线集合/校验）。每个文件只回答一个问题，改哪里一目了然。

### 2. contextvars：每个连接一份"随身上下文"

WebSocket 长连接里要反复用到"当前用户是谁、哪个房间、租户 ID"。原项目用 `contextvars.ContextVar` 存这些值——它们是**随异步任务传递的上下文**，不同连接互不串扰（比全局变量安全，比层层传参省事）：

```python
cvar_tenant.set(build_tenant(websocket, chat_info))  # 握手时写入
cvar_tenant.get()                                     # 收发时随时读取
```

### 3. APIRouter 也能挂 WebSocket

Day 4 学的 `@router.get(...)` 同样适用于 `@router.websocket(...)`。`endpoint.py` 定义 `router`，`chat.py`（Day 7 后是 main.py）用 `app.include_router(ws_router)` 挂载——**路径不变**（/ws、/ws/moderator），行为不变。

### 4. "行为不变"怎么验证？

三件套：① 页面 `GET /`、`/moderator` 200；② 双客户端 WS 收发（含历史回放）；③ 管理员 WS 能连。每次拆完都跑一遍，和 Day 5 的基线对照。

## 四、操作命令

```bash
cd ~/realtimehub
.venv/bin/python -m pytest tests/ -q      # 测试
curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:9080/   # 页面

# 容器内跑双客户端 WS 测试（脚本在 /tmp/ws_test.py）
docker exec realtimehub-chat python /tmp/ws_test.py
# 管理员 WS 冒烟
docker exec realtimehub-chat python /tmp/moderator_test.py
```

## 五、自测清单

- [ ] connection / stream / endpoint 三个模块各自负责什么？
- [ ] contextvars 解决了什么问题？为什么不用普通全局变量？
- [ ] `@router.websocket` 和 `@app.websocket` 的区别？include_router 后路径会变吗？
- [ ] 拆完后怎么验证"行为不变"？三件套是哪三个？
- [ ] 为什么 `ws_recieve` 保留这个拼写没改？（提示：原样搬，不改行为）

## 六、明日预告（Day 7 · W1 验收）

- 把 chat.py 剩余内容（应用工厂、lifespan、中间件、页面路由、get_local_ip）迁入 `app/main.py` / `app/chat/router.py`
- **删除 chat.py**，启动方式改为 `uvicorn app.main:app`
- 两个窗口聊天验收；`git log` ≥ 6 条小提交；口述每个文件负责什么、为什么这么拆
