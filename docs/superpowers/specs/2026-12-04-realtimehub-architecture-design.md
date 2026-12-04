# RealtimeHub 整体架构设计（Spec）

> 版本：v1 · 定稿于 2026-12-04
> 状态：设计已确认；后续按周拆实施计划（每周一个 plan）
> 相关文档（桌面 `Realtimehub/` 目录）：`RealtimeHub-整体框架方案.md`（愿景原型）、`边学边干-学习路线(8周).md`（执行路线）
> 说明：本文档把框架方案"定稿为可执行的架构设计"；与框架文档冲突时**以本 spec 为准**。

---

## 1. 背景与目标

- **项目**：RealtimeHub —— 实时聊天 + 点评社交 + 优惠券秒杀的融合后端（学习 + 简历项目）
- **基座**：`leonh/redis-streams-fastapi-chat`（MIT）二次开发
- **目标**：8 周内按"聊天 → 社交 → 交易"演进，覆盖 WebSocket、Redis 七种结构、缓存三兄弟、Lua 原子性、分布式锁、Stream 消费者组与削峰、Celery、Alembic、pytest、压测与部署
- **成功标准**：每周有可运行增量 + 每日学习文档 + 可实测的性能数字 + 三个必背面试点

## 2. 现状（截至 2026-12-04）

| 周 | 状态 | 关键产出 |
|---|---|---|
| W1 | ✅ 完成 | 单文件 chat.py 拆分为 `app/core` + `app/chat/ws`（connection/stream/endpoint）+ `app/main.py` 入口；行为不变验收 |
| W2 | ✅ 完成 | pydantic-settings 配置；Redis 连接池单例；bcrypt + JWT；注册/登录；user/room/room_member/message 四表迁移；历史分页；同步落库；**14 tests passed**；重启持久化验证 |

运行环境：Ubuntu 24.04 虚拟机（192.168.172.130），Docker Compose（chat + redis + mysql），Windows 经 NAT 直连 9080 访问；VM 出网依赖 Windows v2rayN 代理。

## 3. 架构总览与代码组织（按业务域分包）

四层职责保留（接入层 / 业务域 / 公共服务 / 存储层），**代码按业务域分包**：

```
app/
├── main.py                  # 应用工厂：装配配置/中间件/lifespan/各域路由
├── core/                    # 共享基础设施
│   ├── config.py            # pydantic-settings（.env / 环境变量）
│   ├── security.py          # bcrypt + JWT
│   ├── redis.py             # Redis 连接池单例（lifespan 管理）
│   ├── lock.py              # 分布式锁（W6：SETNX→Lua 安全释放→Redlock）
│   ├── limiter.py           # 令牌桶限流（W7）
│   └── snowflake.py         # 雪花 ID（W5）
├── db/                      # async engine / Session / Base / get_db
├── worker.py                # Celery 应用入口（W4 起）
├── auth/                    # 【域】认证：models/schemas/service/router
├── chat/                    # 【域】聊天：router/models + ws/{connection,stream,endpoint}
├── social/                  # 【域】点评社交：shop/blog/follow/sign（W3 起逐步建立）
├── seckill/                 # 【域】秒杀交易：voucher/order + lua/ + tasks（W5-W6）
└── templates/               # 聊天页（chat.html / moderator_chat.html）
alembic/                     # 迁移（user → 聊天表 → 商铺/社交 → 秒杀）
tests/                       # 按域分目录（auth/ chat/ social/ seckill/）
docker-compose.yml           # app + worker + redis + mysql
```

**三条边界规则：**
1. 域之间不直接 import 对方内部实现——跨域协作走 service 公开函数或事件（Celery / Redis）
2. 依赖单向：域 → `core` / `db`；`core` 永不反向 import 域
3. 每个域的路由在 `main.py` 聚合挂载（`include_router`）

**与框架文档的差异**：框架文档为"分层优先"目录；本 spec 改为"按业务域分包"。理由：域边界清晰、单域功能全链路可在一个目录内读完、面试可讲模块化单体；W1/W2 已按此实施并验收。

## 4. 数据模型与 Redis Key

### 4.1 MySQL（11 张表，按域归属）

| 域 | 表 | 关键字段 | 要点 |
|---|---|---|---|
| auth | `user` | id, phone(唯一), nickname, password_hash, created_at | 手机号登录；bcrypt ✅ 已建 |
| chat | `room` | id, name(唯一), owner_id, created_at | W3 起取代 IP-tenant ✅ 已建 |
| chat | `room_member` | id, room_id, user_id, role, joined_at | 成员校验依据（唯一约束）✅ 已建 |
| chat | `message` | id(BIGINT), room_id(str 过渡), username, content, created_at | 历史分页数据源 ✅ 已建 |
| social | `shop` | id, name, type_id, address, x, y | x/y 供 GEO |
| social | `blog` | id, user_id, shop_id, content, liked_count, created_at | liked_count 冗余 |
| social | `follow` | user_id, follow_id（联合主键） | Set 交集的事实来源 |
| social | `sign` | user_id, year_month（联合主键）, bit_data BIGINT | 月度 Bitmap |
| seckill | `voucher` | id, shop_id, title, price, stock, type | 普通券 + 秒杀券 |
| seckill | `seckill_voucher` | voucher_id(PK), begin_time, end_time | 秒杀时段 |
| seckill | `order` | id(雪花), user_id, voucher_id, order_no, status, created_at | **唯一索引 (user_id, voucher_id)** 兜底一人一单 |

**原则**：MySQL 存事实（用户/房间/消息/点评/订单），Redis 存派生与加速（缓存/排行/签到位图/队列/锁）。

### 4.2 Redis Key（15 类，按域归属）

| 域 | Key | 类型 | 用途 | TTL |
|---|---|---|---|---|
| auth | `login:token:{token}` | String | 登录态（W3 起可选用） | 30min 滑动 |
| chat | `chat:{room}:stream` | Stream | 聊天消息总线（现状为 `{租户}:{房间}:stream`，W3 迁移后换本命名） | MAXLEN 1000 |
| chat | `chat:{room}:users` | Set | 房间在线用户 | 会话期 |
| social | `shop:cache:{id}` | String(JSON) | 详情缓存（空值占位防穿透） | 60s / 3600+rand300 |
| social | `shop:lock:{id}` | String(SETNX) | 重建互斥锁 | 10s |
| social | `blog:liked:{blogId}` | ZSET | 点赞 + 排行（score=时间戳） | 永久 |
| social | `feed:{userId}` | ZSET | 关注收件箱（推模式） | 7 天 |
| social | `follow:{userId}` | Set | 关注列表（SINTER 共同关注） | 永久 |
| social | `sign:{userId}:{yyyyMM}` | Bitmap | 月度签到 | 2 个月 |
| social | `shop:geo:{typeId}` | GEO | 附近商铺 | 永久 |
| seckill | `seckill:stock:{voucherId}` | String | 库存预热 | 活动期 |
| seckill | `seckill:order:{voucherId}` | Set | 已购用户（一人一单快判） | 活动期 |
| seckill | `seckill:lock:{userId}:{voucherId}` | String | 分布式锁 | 10s |
| seckill | `stream.orders` | Stream | 订单消息（消费者组） | MAXLEN 保留 |
| 共享 | `limiter:{userId}:{api}` | String | 令牌桶限流 | 按窗口 |

## 5. 关键流程

### 5.1 聊天消息（已实现；W4 改异步落库）

```
浏览器A ──WS──► chat/ws/endpoint.py 握手（W3：accept 前 JWT + room_member 校验，失败 403）
                ├─► ws_recieve：XADD chat:{room}:stream（实时总线）
                │        └─（W2 同步 INSERT message｜W4 Celery 消费者异步落库）
                └─► ws_send：XREVRANGE 回放 30 条 + XREAD BLOCK 循环 → 推给所有在线连接
浏览器B ◄──WS──┘
```

### 5.2 JWT 链路

```
REST 注册/登录 ──► JWT（sub=user_id，exp 60min）
WS 握手 /ws?token=xxx ──► decode 失败 403 ──► room_member 非成员 403 ──► accept
```

### 5.3 缓存三兄弟（W3）

```
GET /shops/{id}：读 shop:cache:{id}
  ├─ 命中 → 返回
  └─ miss → SET shop:lock:{id} NX EX 10
       ├─ 抢到 → 查 MySQL
       │    ├─ 不存在 → 空值缓存 60s → 404（防穿透）
       │    └─ 存在   → 缓存 TTL=3600+random(0,300)（防雪崩）→ 返回
       └─ 没抢到 → 50ms 重试（防击穿：数据库只被查 1 次）
```

### 5.4 秒杀下单（W5-W6）

```
POST /vouchers/seckill/{id}
  └─ Lua 原子脚本（查库存 → 判重 Set → 扣库存 → SADD 已购）
       ├─ 失败 → 立即返回（库存不足/已购）
       └─ 成功 → XADD stream.orders → 毫秒级返回"排队中"
Celery worker：消费者组 XREADGROUP → 创建订单（唯一索引兜底）→ XACK
```

## 6. 里程碑（12 阶段 → 8 周）

| 周 | 阶段 | 内容 | 状态 |
|---|---|---|---|
| W1 | 1 | 纯重构（core/ws/入口拆分，删 chat.py） | ✅ |
| W2 | 2+3 | 配置/JWT/注册登录/user 表/聊天表/同步落库 | ✅（14 tests） |
| W3 | 4+5 | WS 握手鉴权（403）；缓存三兄弟 | 下一步 |
| W4 | 6+8 | ZSET/Set/Bitmap/GEO 精简；消费者组；聊天异步落库 | |
| W5 | 7+9 | Feed/blog；秒杀基础（雪花 ID/库存预热） | |
| W6 | 10+11+12 | Lua 防超卖；分布式锁演进；秒杀异步削峰 | |
| W7 | 12 收尾 | 压测 + 部署 + README + 实测数字 | |
| W8 | — | 缓冲 + 面试闭环 | |

**每周目录导航**（降低学习摩擦）：W3 动 `app/chat/ws/`、`app/core/{security,lock}`、`app/social/`（新建）；W4 动 `app/social/service/`、`app/chat/tasks.py`、`app/worker.py`；W5 动 `app/social/`、`app/seckill/`、`app/core/snowflake.py`；W6 动 `app/seckill/{service,tasks,lua}`、`app/core/lock.py`；W7 动 `tests/`、`README.md`、部署脚本。

## 7. 质量、运维与面试锚点

- **部署**：本地 VM + compose（app/chat + worker + redis + mysql，全部 healthcheck + restart 策略）；Celery broker/result 复用 Redis；云部署为可选章节（VPS + Nginx 反代 + cloudflared 隧道，非验收门槛）
- **测试**：pytest 单元（security/config/redis 池）+ 接口（httpx ASGI + get_db 替换）+ 并发（秒杀不超卖断言）；每阶段验收写入对应 DayN 文档
- **压测**：聊天 WS 并发用 artillery；秒杀用 locust；简历数字必须实测（W7）
- **面试三锚点**：① 缓存三兄弟=别让请求一起挤到数据库；② Lua 不超卖=四步原子；③ Stream 削峰=接口毫秒返回 + 消费者组 ACK/Pending 保不丢

## 8. 决策记录（ADR-lite）

| # | 决策 | 备选 | 理由 |
|---|---|---|---|
| D1 | 按业务域分包 | 分层优先（框架原案） | 域边界清晰；单域链路集中；W1/W2 已按此实施 |
| D2 | 聊天域两阶段演进 | 一步到位标准房间模型 | W1 要求行为不变；W2 建表；W3 迁移启用 |
| D3 | Celery worker 承载异步任务 | 纯 asyncio 消费者 | 工业标准 + 简历关键词；broker 复用 Redis |
| D4 | 本地 VM 部署优先，云可选 | 直接上云 | 零成本可控；上线问题后置 |
| D5 | 双驱动（运行 aiomysql / 迁移 pymysql） | 统一驱动 | Alembic 不支持 async 驱动 |
| D6 | Redis 连接池进程级单例 | 每次新建（原项目） | 修复泄漏与性能；W2 已实施 |
| D7 | 消息落库先同步后异步 | 直接异步消费者 | W2 先保证不丢；W4 用消费者组升级 |

## 9. 风险与开放问题

1. **网络环境**：VM 无直连外网、容器 DNS 不可用，一切出网依赖 Windows v2rayN（192.168.172.1:10808）；构建需 `.env` 的 `BUILD_PROXY`；代理节点抖动会导致 `git push`/SSH 握手偶发超时（已有重试方案）
2. **单机资源**：app/mysql/redis/worker 同跑一台 VM，W7 压测数字需标注环境（vCPU/内存/同机），简历表述如实
3. **Celery 与消费者组概念重叠**：W4 先在命令行练 `XGROUP/XREADGROUP/XACK/XPENDING`，W6 再接入 Celery——文档中需讲清两者关系（Celery 消费的仍是 Stream）
4. **W3 迁移风险**：room_id 语义从"租户字符串"换成"外键"会动 WS 握手与消息落库，需回归测试 + 兼容期（保持 `/ws` 路径不变）
5. **框架文档过期点**：目录结构（D1）与部署章节已被本 spec 覆盖；其余照旧有效
