# W8 Day 3：不看代码，画出从请求进来到落库的完整链路

> 记录于 2026-12-07。目标：合上代码，能按图讲清四条链路、每层组件和它解决的问题。
> 用法：先自己口述，再看图对照；卡壳点记在文末。

## 一、HTTP 历史消息（读链路）

```mermaid
sequenceDiagram
    participant C as 浏览器
    participant API as FastAPI 路由
    participant Auth as get_current_user
    participant Svc as is_room_member
    participant DB as MySQL

    C->>API: GET /api/v1/chat/rooms/chat:1/messages?limit=20&before_id=...
    API->>Auth: 解析 Bearer JWT（PyJWT）
    Auth-->>API: User
    API->>Svc: 是否房间成员？
    alt 非成员
        API-->>C: 403 not a room member
    else 成员
        API->>DB: SELECT * FROM message WHERE room_id=? AND id<? ORDER BY id DESC LIMIT ?
        DB-->>API: 消息行
        API-->>C: JSON 列表（id/room/username/msg/created_at）
    end
```

| 层 | 组件 | 解决什么 |
|---|---|---|
| 入口 | FastAPI 路由 | 参数校验、依赖注入 |
| 鉴权 | `get_current_user`（auth/deps） | 无 token / 伪造 token → 401 |
| 权限 | `is_room_member` | 非成员不能读房间历史 → 403 |
| 持久化 | SQLAlchemy async + MySQL | 分页查询、游标翻页（before_id） |

## 二、WebSocket 发消息（写链路 + 异步落库）

```mermaid
sequenceDiagram
    participant C as 浏览器
    participant WS as /ws 端点
    participant Auth as authenticate_ws
    participant R as Redis Stream
    participant Cons as chat-consumer
    participant DB as MySQL

    C->>WS: WS 握手 /ws?token=...&room=chat:1
    WS->>Auth: 解码 JWT + 房间成员校验（accept 之前）
    alt token 无效或非成员
        WS-->>C: accept 前 close（握手被拒）
    else 校验通过
        WS-->>C: accept
        WS->>WS: verify_user_for_room（重复 username / 白名单 / Redis）
        alt verify 失败
            WS-->>C: accept 后 close
        else verify 通过
            C->>WS: 发送消息 JSON
            WS->>R: XADD {room}:stream
            R-->>WS: 其他连接读取并广播
            Cons->>R: XREADGROUP message_persist（组从 $ 开始）
            Cons->>DB: INSERT message（e_id 唯一索引）
            Cons->>R: XACK
        end
    end
```

| 层 | 组件 | 解决什么 |
|---|---|---|
| 握手 | `authenticate_ws` | 在 `accept()` 前验 token + 房间成员；失败直接 close（握手被拒） |
| 准入复核 | `verify_user_for_room` | accept 后检查重复 username / 房间白名单 / Redis 可用性；失败则 close |
| 连接与广播 | `ws/connection.py` + `ws/stream.py` | connection 维护上下文/成员；stream 读 Stream 并推送 |
| 消息总线 | Redis Stream `{room}:stream` | 收发解耦、消息保留、多消费者 |
| 异步落库 | `chat-consumer`（组 `message_persist`） | 不阻塞 WS；先 commit 后 ACK |
| 幂等 | `(room_id, e_id)` 唯一索引 | 重复投递不重复插入 |
| 崩溃恢复 | XAUTOCLAIM(min_idle 10s) | 消费者挂了，消息被重新认领 |

## 三、商铺详情（缓存三兄弟）

```mermaid
sequenceDiagram
    participant C as 浏览器
    participant API as /api/v1/shops/{id}
    participant R as Redis
    participant DB as MySQL

    C->>API: GET /api/v1/shops/2
    API->>R: GET shop:cache:2
    alt 命中
        R-->>API: JSON（或空串=不存在）
        API-->>C: 200 / 404
    else 未命中
        API->>R: SET shop:lock:2 <token> NX EX 10
        alt 抢到锁
            API->>DB: SELECT shop WHERE id=2
            API->>R: SET shop:cache:2 <json> EX 3600+rand(300)
            API->>R: Lua 比较 token 后 DEL 锁
            API-->>C: 200
        else 没抢到（其他请求在重建）
            loop 每 50ms 重读缓存，最长 9s
                API->>R: GET shop:cache:2
            end
            alt 等到缓存
                API-->>C: 200
            else 超时降级
                API->>DB: 直接查库（不写缓存）
                API-->>C: 200
            end
        end
    end
```

| 问题 | 现象 | 本项目的解法 |
|---|---|---|
| 穿透 | 不存在的 id 每次都查库 | 空值缓存 `""`，TTL 60s |
| 击穿 | 热点 key 过期瞬间大量回源 | `SET NX EX` 互斥锁，只放一个请求重建；Lua 校验持有者释放 |
| 雪崩 | 大批 key 同时过期 | TTL = 3600 + random(0,300) |
| 锁误删 | A 的锁过期后被 B 拿到，A 直接 DEL 删了 B 的锁 | release 用 Lua 比较 token 再删除 |

## 四、秒杀（Lua 闸门 + Stream 异步下单）

```mermaid
sequenceDiagram
    participant C as 浏览器
    participant API as /api/v1/vouchers/seckill/{id}
    participant R as Redis
    participant OC as order-consumer
    participant DB as MySQL

    C->>API: POST 抢券（Bearer JWT）
    API->>DB: 读 seckill_voucher 时间窗（UTC）
    alt 不在窗口
        API-->>C: 400 not active
    else 在窗口
        API->>R: EVALSHA seckill_order.lua（库存/判重/扣减/标记/XADD 原子）
        alt 库存<=0
            R-->>API: -1
            API-->>C: 410 sold out
        else 已购
            R-->>API: -2
            API-->>C: 409 already purchased
        else 库存 key 缺失
            R-->>API: -3
            API-->>C: 503 unavailable
        else 成功
            R-->>API: 0
            API-->>C: 200 {"status":"queued","order_id":...}
            OC->>R: XREADGROUP order_persist
            OC->>DB: UPDATE voucher SET stock=stock-1 WHERE stock>0 + INSERT order
            OC->>R: XACK（四态都 ACK；意外异常不 ACK）
        end
    end
```

| 层 | 组件 | 解决什么 |
|---|---|---|
| 时间窗 | `seckill_voucher` 表（UTC） | 未开始/已结束 → 400 |
| 原子闸门 | `seckill_order.lua` | 查库存/判重/扣减/标记/XADD 在同一脚本，不超卖、不出现"扣了库存没入队" |
| 防重 | `seckill:order:{vid}` Set + 唯一索引 | 一人一单 |
| 削峰 | Stream `stream.orders` | 接口只入队立即返回，后台按吞吐落库 |
| 落库 | `order-consumer` 四态 | created / duplicate / stock_exhausted / conflict；主键幂等 |
| 恢复 | XAUTOCLAIM + 安全 XTRIM | 消费者崩溃补写；不裁剪未投递事件 |

## 五、组件总表

| 组件 | 职责 | 解决的问题 |
|---|---|---|
| FastAPI / Starlette | 路由、依赖注入、WebSocket | HTTP / WS 入口 |
| Pydantic v2 | 请求/响应模型 | 参数校验与序列化 |
| JWT + bcrypt | 认证 | 无状态鉴权、密码只存哈希 |
| SQLAlchemy 2.0 async + aiomysql | ORM / 会话 | 异步数据库访问 |
| Alembic | 迁移 | 表结构版本化（CI 还跑 `alembic check`） |
| Redis | 缓存 / 锁 / ZSET / Set / Stream | 高性能读写与解耦 |
| Lua | 原子脚本 | 闸门不超卖、锁安全释放 |
| 雪花 ID | 订单主键 | 分布式唯一、趋势递增 |
| 两个 consumer | 异步落库 | 削峰、故障恢复、幂等 |

## 六、自测记录（先口述再看图）

建议顺序：任选一条链路，合上代码讲 2 分钟，再对照图补漏。

整理时标记的易卡壳点：

1. **WS 鉴权时机**：`authenticate_ws`（token + 房间成员）在 `accept()` 之前调用，失败直接 close（握手被拒）；`accept()` 之后 close 的是 `verify_user_for_room` 失败（重复 username / 房间白名单 / Redis 不可用）。不要把这两条路径混为一谈，也不要笼统说"非成员 403"。
2. **缓存等待上限**：等待重建最长 9 秒（接近锁 TTL 10 秒），超时降级查库但**不写缓存**，避免多个降级请求重复重建。
3. **订单四态**：`conflict` 与 `stock_exhausted` 也会 ACK，但会回补/对齐 Redis；只有意外异常不 ACK。
4. **迁移顺序**：`docker compose up` 里 `migrate` 是一次性服务，应用与消费者等 `service_completed_successfully`。
