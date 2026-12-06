# W6 Day 3 学习笔记：异步下单——秒杀闸门 + Stream 削峰

> 记录于 2026-12-06。目标：把 W5 的同步秒杀改造成"闸门入队 → 消费者异步落库"，接口只做轻操作立即返回。

## 一、今天完成了什么

| 任务 | 结果 |
|---|---|
| `seckill_async` 服务 | ✅ Lua 闸门通过后不写库，XADD 到 `stream.orders`，立即返回 `{"status":"queued"}` |
| `order_consumer.py` 消费者 | ✅ 独立进程读取事件 → 乐观锁扣 DB 库存 + 插订单 → XACK |
| 接口切换 | ✅ `/api/v1/vouchers/seckill/{id}` 改用异步版，错误码语义不变（409/410/400/503） |
| compose 编排 | ✅ 新增 `order-consumer` 服务（`SNOWFLAKE_MACHINE_ID=3`，复用镜像 + 代码挂载） |
| 测试 | ✅ 新增/改写 13 个：`test_seckill_async` 4 + `test_order_consumer` 4 + `test_seckill_api` 5；全量 **89 passed** |
| 端到端验证 | ✅ POST 200 queued → 订单落库 created → 重复 POST 409；XPENDING=0 |

**提交：** `feat: async seckill orders via stream consumer group`

## 二、异步下单链路

```
POST /vouchers/seckill/{id}
        │
        ▼
 ① 时间窗校验（DB: SeckillVoucher，UTC）
        │
        ▼
 ② Lua 闸门（Redis 原子：库存-1 + 防重记录）
        │ 库存不足 → 410 / 已买过 → 409 / key 缺失 → 503
        ▼
 ③ 雪花算法生成 order_id → XADD stream.orders
        │
        ▼
 ④ 立即返回 200 {"status":"queued", "order_id": "..."}   ← 到此为止，不碰 MySQL

 ─────────── 异步边界 ───────────

 order-consumer 进程（组 order_persist / 消费者 order-worker-1）
        │
        ▼
 XREADGROUP 读事件 → 幂等检查 → 乐观锁 UPDATE stock>0 + INSERT order
        │
        ▼
 结果四态 → 都 ACK；意外异常不 ACK（留 Pending 重试）
```

## 三、关键设计决策

### 1. 消费者组从 "0" 创建，聊天流从 "$"——为什么不同？

| 流 | 组起点 | 原因 |
|---|---|---|
| `stream.chat.*`（W4） | `$` | 聊天消息只关心"新消息"，历史开场不需要重放 |
| `stream.orders`（今天） | `0` | 订单事件**按主键幂等**，从 0 重放只是多产生 duplicate，不会重复下单——安全性换可靠性 |

### 2. 四态处理结果，全部 ACK

| 结果 | 含义 | 处理 |
|---|---|---|
| `created` | 正常落库 | ACK |
| `duplicate` | 同一 order_id 已存在（重复投递/重放） | ACK，库存不再扣 |
| `stock_exhausted` | DB 实际无货（Redis 与 DB 不一致的兜底） | 回滚 + ACK，防止无限重试 |
| `conflict` | 用户已有其他订单（唯一索引冲突） | 回滚 + ACK |

只有**意外异常**（如 DB 连接断）不 ACK，消息留在 Pending，等重试/认领。

### 3. 幂等三件套

- **先查主键**：`db.get(Order, order_id)` 存在即 `duplicate`；
- **悲观兜底**：`IntegrityError`（并发插入同 order_id / user 唯一索引）→ 回滚后判 duplicate 或 conflict；
- **ACK 后再也不重复副作用**：库存扣减也在同一事务内，重复投递不会多扣。

### 4. 崩溃恢复：XAUTOCLAIM

消费者进程崩溃时，已投递未 ACK 的消息留在 Pending（挂在死掉的消费者名下）。
重启后 `reclaim_pending()` 用 `XAUTOCLAIM min_idle 10s` 把闲置消息认领到自己名下补处理，然后 ACK。

### 5. 其他细节

- `XADD maxlen=100_000 approximate`：流不会无限增长（订单事件常有积压，留 10 万条余量）；
- `NOGROUP` 自愈：Redis 数据被清后，消费者循环里捕获异常并重建组；
- 消费者进程带崩溃自愈 supervisor：`consume_loop` 抛异常 → sleep 3 秒重启。

## 四、测试覆盖（13 个）

| 文件 | 覆盖点 |
|---|---|
| `tests/test_seckill_async.py` | 入队事件字段完整 + Redis 库存已扣；重复用户不入队；售罄不入队；库存 key 缺失 → ServiceUnavailable |
| `tests/test_order_consumer.py` | created / duplicate 幂等（库存只扣一次）/ stock_exhausted / 用户唯一冲突 |
| `tests/test_seckill_api.py` | 200 queued 后手动消费落库、409 重复、410 售罄、400 未开始、503 缺 key |

全量：`pytest tests/ -q` → **89 passed**。

## 五、端到端验证输出

```
POST#1: 200 {"order_id":"404922842820382720","status":"queued"}
GET  : 200                     ← 同一 token 的只读请求正常（排除 token 本身问题）
POST#2: 409 {"detail":"already purchased"}

MySQL: id=404922842820382720, user_id=169, status=created   ← 消费者已异步落库
consumer 日志: order event 1796541128831-0 -> created
XLEN stream.orders = 9, XPENDING = 0                        ← 无积压、无未确认
```

## 六、排障记录（重要经验）

1. **瞬态 401 "invalid token"**：`uvicorn --reload` 会监视 `/code` 目录，而任何在仓库里运行脚本（如 `seed_seckill.py`）都会写 `__pycache__` → 触发重载 → 请求恰好落在 worker 切换窗口 → 401。**不是鉴权 bug**。验证前 sleep 几秒，或对脚本用 `python -B` 避免写字节码。
2. **400 "seckill not active"**：演示券时间窗是按 UTC 生成的，过期后需重跑 `scripts/seed_seckill.py` 刷新窗口（现已支持重跑刷新并将 TTL 设为"到结束时间 + 300 秒"）。

## 七、面试一句话

> 秒杀接口用 Redis Lua 做原子闸门，通过后只把订单事件 XADD 进 Stream 就立即返回 queued；独立消费者组异步落库，乐观锁兜底防超卖，主键幂等 + XACK + XAUTOCLAIM 保证至少一次投递下不重复下单。数据库压力从"峰值并发"变成"消费者吞吐"。
