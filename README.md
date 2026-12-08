# RealtimeHub

![CI](https://github.com/tanbocreator/realtimehub/actions/workflows/ci.yml/badge.svg)

基于 **FastAPI + Redis + MySQL** 的实时社交/秒杀后端：WebSocket 聊天、缓存三兄弟、Redis 常用数据结构、Lua 原子防超卖、Stream 消费者组异步下单与削峰。

## 界面

![登录页](docs/assets/login.png)

注册/登录页：后端校验密码并签发 JWT，前端自动保存并连接 WebSocket，**token 不在界面上显示**；服务端在 `accept()` 之前完成 token 与房间成员校验。

## 架构

```mermaid
flowchart LR
    UI[浏览器 / Swagger] -->|HTTP| API[FastAPI]
    UI <-->|WebSocket| WS[WS 端点]
    API --> CACHE[(Redis: 缓存 / 锁)]
    WS --> STREAM[(Redis Streams)]
    API --> STREAM
    STREAM --> CC[chat-consumer]
    STREAM --> OC[order-consumer]
    API --> DB[(MySQL)]
    CC --> DB
    OC --> DB
```

- **Web 进程**：认证、聊天页、REST API、WebSocket、秒杀闸门。
- **chat-consumer**：聊天消息异步落库（消费者组 `message_persist`）。
- **order-consumer**：秒杀订单异步落库（消费者组 `order_persist`）。
- **migrate**：一次性 Alembic 迁移任务，`docker compose up` 时自动建表。

## 技术栈

Python 3.11 · FastAPI · Starlette WebSocket · SQLAlchemy 2.0 (async) · Alembic · MySQL 8 · Redis 7 · Pydantic v2 · JWT + bcrypt · pytest · Docker Compose · GitHub Actions

## 技术取舍（面试重点）

### 1. 缓存三兄弟（`GET /api/v1/shops/{id}`）

- **Cache Aside**：读缓存 → 未命中查库 → 回写缓存；读路径已实现，更新/删除缓存为后续项（当前没有店铺更新接口）。
- **空值缓存 60s**：防缓存穿透（不存在的 id 每次都打库）。
- **互斥锁重建**：`SET NX EX` 抢锁，只有抢到的请求回源，其余等待后重读；释放用 Lua 校验持有者（防误删别人的锁）。防击穿。
- **随机 TTL（3600 + rand(300)）**：防缓存雪崩（同一时刻大批 key 同时过期）。

### 2. 秒杀：Redis Lua 原子闸门

单个 Lua 脚本内完成：

```text
查库存 → 判断是否已购 → 库存 -1 → 写已购集合 → XADD 订单事件
```

- 脚本在 Redis 内原子执行，不会出现"读-判-写"被并发打断导致的**超卖**；
- 闸门与入队**在同一个脚本内**，不会出现"扣了库存但订单事件没入队"的窗口；
- 数据库侧再用乐观锁 `UPDATE ... WHERE stock > 0` + `(user_id, voucher_id)` 唯一索引兜底；
- 1000 请求、并发 50 的延迟基准；另用 200 用户抢 50 库存做一致性验收：订单 50、库存 0、每用户 1 单。

### 3. 削峰：为什么用 Stream，而不是 List / Pub-Sub

- **List**：弹出即删除，消费者崩溃消息丢失；没有消费者组 / ACK / Pending。
- **Pub/Sub**：即发即忘，订阅者离线期间消息永久丢失，不能做可靠队列。
- **Stream**：持久化 + 消费者组分摊 + ACK/Pending + `XAUTOCLAIM` 崩溃转移 + 按 ID 回溯。

订单事件处理有四态：`created / duplicate / stock_exhausted / conflict`。主键（雪花 ID）幂等，先 commit 后 XACK；异常路径回补 Redis 库存或对齐售罄；生产端不做固定 MAXLEN 裁剪，消费者在 Pending 清空后按最后投递 ID 安全 `XTRIM`。

### 4. 其他

- **雪花 ID**：41 位时间戳 + 10 位机器号 + 12 位序列；机器号由 `SNOWFLAKE_MACHINE_ID` 注入；返回字符串避免 JS 精度丢失。
- **分布式锁**：`SET NX EX` + uuid token + Lua compare-and-delete。
- **为什么不用 Celery**：8 周范围内 Stream 消费者组已覆盖异步落库与削峰，少一个中间件、少一套部署；代价是重试/死信/监控需要自己实现（已记录为后续项）。

## 实测数字

> 测试环境：Ubuntu 24.04 虚拟机；FastAPI 单 uvicorn worker（Docker）；MySQL 8 / Redis 7 同机容器。数字为实测，会随机器负载波动。

| 场景 | 测试条件 | 结果 |
|---|---|---|
| 商铺详情（热缓存） | locust，100 并发 × 30s | **23,328 请求，0 失败，QPS 781，P95 190ms** |
| 秒杀接口（HTTP） | 300 个独立用户各一单，并发 50 | **300/300 成功，avg 342ms，P95 768ms，QPS 138**；订单 300、库存 0、无重复 |
| 同步 vs 异步下单（service 层） | 1000 请求，并发 50 | 同步 avg 284.12ms / P95 355.37ms；异步 avg 74.20ms / P95 133.33ms |

压测过程中还发现并修复了 Redis 连接池上限（默认 50）在 100 并发下导致的 500，现通过 `REDIS_MAX_CONNECTIONS=200` 配置。

### 压测复现（本机）

```bash
# 1. 服务已启动（migrate 会自动建表）
docker compose up -d

# 2. 生成独立压测数据并预热商铺缓存（文件权限 0600）
PYTHONPATH=. .venv/bin/python scripts/loadtest_setup.py

# 3. 商铺详情（热缓存，100 并发 × 30s）
.venv/bin/locust -f scripts/locustfile.py ShopUser --headless \
  -u 100 -r 100 -t 30s --host http://127.0.0.1:9080 \
  --csv /tmp/locust_shop --only-summary

# 4. 秒杀接口（300 个独立用户各一单，并发 50）
.venv/bin/python scripts/loadtest_seckill.py \
  --config /tmp/realtimehub_loadtest.json --base-url http://127.0.0.1:9080
```

- 商铺脚本依赖 `requirements-dev.txt` 里的 locust；`loadtest_setup.py` 会真正 GET 一次商铺详情来预热缓存，应用没起会直接报错。
- 秒杀脚本只统计 200 成功请求的 avg/P95/QPS；出现 409/410/错误时默认退出码 1，避免"全失败也算成功"。
- 重复跑秒杀前需重新执行 `loadtest_setup.py`（生成新券/新用户）；结束后可用 MySQL `order` 表与 `voucher.stock`、Redis `seckill:stock:*` / `XPENDING` 核对一致性。

## 本地启动

```bash
# 1. 配置（.env 不入库）
cp .env.example .env
#    编辑 .env，把 JWT_SECRET 换成随机长字符串

# 2. 一键启动（migrate 服务会自动执行 Alembic 迁移）
docker compose up -d --build
#    修改依赖/Dockerfile 后建议加 --force-recreate，确保两个 consumer 也用新镜像：
#    docker compose up -d --build --force-recreate

# 3. 可选：初始化演示数据
docker compose exec chat python -m scripts.seed_demo      # 演示账号（alice/bob/moderator，密码 secret123）
docker compose exec chat python -m scripts.seed_seckill   # 演示秒杀券
```

- 聊天页：http://localhost:9080/
- Swagger：http://localhost:9080/docs

> 完整操作手册（聊天 / 缓存 / 秒杀 / 压测 / 运维 / 排障）：[`docs/项目启动与操作指南.md`](docs/项目启动与操作指南.md)

## 主要接口

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/api/v1/auth/register` / `login` | 注册 / 登录（bcrypt + JWT） |
| GET | `/api/v1/chat/rooms/{room}/messages` | 历史消息分页（JWT + 成员校验） |
| WS | `/ws` / `/ws/moderator` | 聊天 / 管理员（accept 前鉴权） |
| GET | `/api/v1/shops/{id}` | 商铺详情（缓存三兄弟） |
| POST | `/api/v1/blogs/{id}/like` / `unlike` | 点赞 / 取消（ZSET 排行） |
| GET | `/api/v1/blogs/{id}/likes` | 点赞排行 |
| POST | `/api/v1/follows/{id}` | 关注（Set） |
| GET | `/api/v1/follows/{id}/common` | 共同关注（SINTER） |
| POST | `/api/v1/vouchers/seckill/{id}` | 秒杀（Lua 闸门 + Stream 异步下单） |

## 测试与 CI

```bash
python3.11 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest tests/ -q
# 100 passed
```

GitHub Actions 在每次 push 到 `main` 或提交 PR 时自动运行：Redis/MySQL 服务容器 → `alembic upgrade head` → `alembic check` → 全量 pytest。

## 项目结构

```text
app/
  core/       配置、Redis 池、JWT、雪花 ID、分布式锁
  db/         异步引擎、Session、Alembic 基类
  auth/       注册登录
  chat/       WebSocket、历史消息、异步落库消费者
  social/     商铺缓存、点赞、关注
  seckill/    Lua 闸门、同步/异步下单、订单消费者
alembic/      数据库迁移
scripts/      种子数据、演示、压测
tests/        pytest（100 个）
docs/         每周学习笔记、架构 spec、实施计划
```

## 部署

本项目当前按学习计划取舍**暂未做云部署**，保留 Docker Compose 一键本地运行。若需要 Live URL，可按 [`docs/Week7-Day5-学习笔记.md`](docs/Week7-Day5-学习笔记.md) 的清单部署到支持 Docker 的平台（需自备账号与托管 MySQL/Redis），README 中的压测数字与本地启动方式不受影响。

## 学习文档

- 启动与操作手册：`docs/项目启动与操作指南.md`
- 架构设计：`docs/superpowers/specs/2026-12-04-realtimehub-architecture-design.md`
- 每周笔记：`docs/Week*-Day*-学习笔记.md`
- 实施计划：`docs/superpowers/plans/`
