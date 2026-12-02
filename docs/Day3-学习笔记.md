# Day 3 学习笔记：跑通聊天项目（WebSocket + Redis Streams）

> 记录于 2026-12-02。目标：把 `redis-streams-fastapi-chat` 原项目跑起来，两个浏览器窗口互发消息，亲眼看到消息进 Redis Stream。

## 一、今天学到了什么

### 1. HTTP vs WebSocket（为什么聊天要用 WebSocket）

- **HTTP**：客户端问一次、服务器答一次，答完连接就结束了（"请求-响应"模型）
- **WebSocket**：一次握手后建立**长连接**，双方可以随时主动发消息（"双向管道"）
- 聊天需要"服务器主动推消息给用户"，所以用 WebSocket，而不是让浏览器每秒轮询

### 2. 项目结构（一个文件讲清整个应用）

```
chat.py                    # 整个后端：FastAPI 应用 + 2 个页面路由 + 2 个 WS 端点 + Redis 读写
templates/
  chat.html                # 用户聊天页（表单：用户名/房间 → 连 /ws 发消息）
  moderator_chat.html      # 管理员页（/moderator：看所有消息、发公告、踢人）
Dockerfile                 # 构建镜像（python:3.11-alpine + 依赖）
requirements.txt           # 依赖清单（fastapi/uvicorn/websockets/redis…）
docker-compose.yml         # 编排：chat（本应用）+ redis + mysql
```

关键代码位置：

| 功能 | 位置（chat.py） |
|---|---|
| 页面 `/`、`/moderator` | `@app.get(...)` |
| 用户聊天 WS | `@app.websocket("/ws")` |
| 管理员 WS | `@app.websocket("/ws/moderator")` |
| 发消息写流 | `pool.xadd(name=tenant+":stream", fields=…)` |
| 读新消息 | `pool.xread({stream: "$"}, block=0)` 循环 |
| 历史消息 | 连接时读最近 `NUM_PREVIOUS=30` 条 |

### 3. Redis Streams（今天的主角）

- **Stream** 是一个"只追加的消息日志"，每条消息有唯一 ID：`<毫秒时间戳>-<序号>`（如 `1796176078695-0`）
- 常用命令：

| 命令 | 作用 |
|---|---|
| `XADD key * field value …` | 追加一条消息（`*` 自动生成 ID） |
| `XREAD BLOCK 0 STREAMS key $` | **阻塞等待**新消息（`$` = 只要新的） |
| `XRANGE key - +` / `XREVRANGE key + -` | 正序/倒序读历史 |
| `XTRIM key MAXLEN 1000` | 只保留最近 N 条（项目里 `STREAM_MAX_LEN=1000`） |

- **和 List 的区别**：List 是队列，读走就没了；Stream 支持多个消费者各自读取、保留历史、可按 ID 回放——聊天记录天然适合

### 4. 多租户设计（为什么 key 带 IP 前缀）

项目按"客户端来源 IP + 房间"做隔离，所以流的 key 是：

```
127_0_0_1:chat:1:stream      ← 在容器内/本机测试时
192_168_172_1:chat:1:stream  ← Windows 浏览器连过来时（源 IP 是 VMnet8 里的 192.168.172.1）
```

- 查真实 key：`KEYS '*stream*'`
- 在线用户集合同理：`<前缀>:chat:1:users`
- ⚠️ 所以计划里写的 `XREVRANGE chat:1:stream` 要换成带前缀的完整 key

### 5. Docker Compose 编排要点

- `chat` 服务里 `REDIS_HOST=redis` —— **容器里连 Redis 用服务名，不是 localhost**
- `depends_on: redis: condition: service_healthy` —— 等 Redis 健康后再启动 chat
- `volumes: - .:/code` + 应用内 `reload=True` —— **改宿主机上的 chat.py 会热重载**
- 端口：`0.0.0.0:9080:9080`（对外，Windows 可访问）；redis 只绑 `127.0.0.1`

### 6. Docker 构建与网络（今天最大的坑）

- BuildKit 构建时的 `RUN` 步骤**不会**继承宿主机/Docker 守护进程的代理环境
- 正确做法：Dockerfile 里声明 `ARG http_proxy` + `ENV`，值通过 `docker compose build.args` ← `.env` 的 `BUILD_PROXY` 传入
- `.env` 含代理地址 → **已 gitignore，不入库**；`.env.example` 入库当模板
- Dockerfile 里换了清华镜像源（Alpine apk + PyPI），构建更稳

---

## 二、消息流转图（这张图必须能自己画出来）

```
浏览器 A ──ws──► FastAPI /ws ──XADD──►  Redis Stream
（alice）        （chat.py）            <IP前缀>:chat:1:stream
                                             │
浏览器 B ◄──ws── FastAPI /ws ◄──XREAD BLOCK──┘
（bob）
```

1. 两个浏览器分别建立 WebSocket 长连接（`/ws?username=alice&room=chat:1`）
2. alice 发消息：`ws.send({"msg": "hello"})` → 服务端 `XADD` 写入 Stream
3. 每个连接的读循环用 `XREAD BLOCK` 监听同一个 Stream，有新事件就推给各自的浏览器
4. 任何人连接/断开也会产生 `announcement` 事件写进同一个 Stream

---

## 三、怎么操作（完整流程）

### 1. 启动服务

```bash
cd ~/realtimehub
docker compose up -d          # 启动（chat + redis + mysql）
docker ps                     # 确认 realtimehub-chat 是 Up
```

前提：**v2rayN 在 Windows 上运行**（如果需要重新构建镜像的话；日常运行不需要）。

### 2. 浏览器双开（Windows 侧）

- 窗口 A：`http://192.168.172.130:9080` → 用户名 `alice`，房间 `chat:1` → Connect
- 窗口 B：同地址 → 用户名 `bob`，房间 `chat:1` → Connect
- 互发消息，两边同时看到
- 管理员页：`http://192.168.172.130:9080/moderator`

### 3. 在 Redis 里看消息（验收核心）

```bash
# 找到真实的流 key（带 IP 前缀）
docker exec realtimehub-redis redis-cli KEYS '*stream*'

# 看最近 5 条（最新的在前）
docker exec realtimehub-redis redis-cli XREVRANGE 192_168_172_1:chat:1:stream + - COUNT 5

# 正序看全部
docker exec realtimehub-redis redis-cli XRANGE 192_168_172_1:chat:1:stream - +

# 看房间在线用户
docker exec realtimehub-redis redis-cli SMEMBERS 192_168_172_1:chat:1:users
```

每条消息长这样：

```
1796176170996-0        ← e_id（时间戳-序号）
uname  alice
msg    hello from day3 test
type   comment
room   chat:1
```

### 4. 用脚本模拟两个客户端（可选）

VM 里已有 `/tmp/ws_test.py`（双客户端互发测试），也可在容器里跑：

```bash
docker exec realtimehub-chat python /tmp/ws_test.py
```

### 5. 看日志 / 重启 / 停止

```bash
docker logs -f realtimehub-chat   # 实时看请求/WS 日志（Ctrl+C 退出）
docker compose restart chat       # 只重启 chat
docker compose stop               # 停止本项目所有容器
docker compose up -d              # 再启动
```

### 6. 改代码热重载演示（为 Day 4 做准备）

在 VS Code 里改 `chat.py`（比如页面标题），保存后**不用重启容器**——uvicorn 的 `--reload` 会自动重载，刷新浏览器即可看到效果。

### 7. 重新构建镜像（改了 Dockerfile/依赖时）

```bash
cd ~/realtimehub
docker compose build chat     # 需要 .env 里的 BUILD_PROXY + v2rayN 运行
docker compose up -d chat
```

---

## 四、今天的坑与解法（备忘）

| 现象 | 原因 | 解法 |
|---|---|---|
| 构建卡在 `apk add` | 构建容器内没有代理、且没有 DNS | Dockerfile 加 `ARG/ENV` 代理 + `.env` 的 `BUILD_PROXY`；换清华镜像源 |
| 容器里 `DNS: transient error` | 当前网络下 VM 直连/内置 DNS 不可用 | 一切出网走 v2rayN（构建时注入代理后无需容器 DNS） |
| `XREVRANGE chat:1:stream` 读不到 | 真实 key 带 IP 前缀 | `KEYS '*stream*'` 找 key |
| 端口被占用起不来 | 之前的进程没退 | `docker compose ps` 查看，`docker compose restart` / `pkill` |

---

## 五、验收清单（全部打勾才算过）

- [ ] 两个浏览器窗口能互发消息
- [ ] `/moderator` 管理员页可用（能看到所有消息）
- [ ] `redis-cli XREVRANGE <key> + - COUNT 5` 能看到消息和 `e_id`
- [ ] 能口述/画出"浏览器 → WebSocket → chat.py → XADD → Stream → XREAD → 另一个浏览器"
- [ ] 能说出：容器里连 Redis 用服务名 `redis`；Stream key 带客户端 IP 前缀

## 六、明日预告（Day 4）

学 **Python 包/模块/import、FastAPI 应用工厂、APIRouter**，然后抄官方 "Bigger Applications" 示例——为接下来把 `chat.py` 拆成 `app/` 目录做准备。
