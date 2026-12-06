# W6 Day 5 学习笔记：可靠性验证——消费者挂了订单不会丢

> 记录于 2026-12-06。目标：亲手停掉消费者 → 下单 → 重启消费者，验证"消息不丢、订单补写、不重复"。

## 一、今天完成了什么

| 任务 | 结果 |
|---|---|
| 停消费者下单 | ✅ 3 个用户均返回 `200 queued`；DB 订单 0、DB 库存 3、XLEN +3、XPENDING=0 |
| 重启消费者 | ✅ 3 单全部补写（orders=3 / users=3 / 重复 0），DB 库存归零，XPENDING=0 |
| Stream vs List/Pub-Sub | ✅ 面试口述稿见下 |
| 独立审查修复 | ✅ XADD 无补偿、conflict 丢单、MAXLEN 丢单、并发测试 flaky 等（详见第七节） |
| 全量测试 | ✅ **95 passed**（并发测试重复 10 次全部通过） |

**提交：** `W6 Day 5: reliability verification notes`

## 二、实验过程与真实输出

### 第 1 步：停掉消费者，制造"服务中断"

```text
docker stop realtimehub-order-consumer   → 停止成功
队列基线：XLEN=2161，XPENDING=0
```

### 第 2 步：停消费者期间下单（3 个独立用户，stock=3）

```text
POST#1: 200 {"order_id":"404923923092738048","status":"queued"}
POST#2: 200 {"order_id":"404923923130486784","status":"queued"}
POST#3: 200 {"order_id":"404923923155652608","status":"queued"}

---- 未消费检查 ----
MySQL orders=0 users=0        ← 订单还没落库（符合预期）
XLEN stream.orders = 2164     ← 比基线多 3 条（事件都在流里）
XPENDING = 0                  ← 消费者不在，没有消息被投递
DB stock = 3                  ← DB 库存没动
Redis stock = 0               ← 闸门已经扣减（拒绝超卖）
```

**关键理解**：消息"在流里"和消息"被投递"是两回事。XADD 只是往流尾追加；消费者组不工作，
就没有人读走它（Pending 为 0 不代表没有消息，只代表没有"已投递未 ACK"的消息）。

### 第 3 步：重启消费者，验证自动补写

```text
docker start realtimehub-order-consumer

---- 恢复后检查 ----
orders=3 users=3 dup_orders=0   ← 3 单全补上，无重复
db_stock=0                      ← 库存正确扣减 3 次
XLEN = 2164                     ← 流长度不变（消费不删消息）
XPENDING = 0                    ← 全部处理并 ACK

consumer 日志：
order consumer watching stream.orders
order event 1796541386388-0 -> created
order event 1796541386397-0 -> created
order event 1796541386403-0 -> created
```

## 三、为什么能做到"至少一次 + 不重复"

1. **消息持久化在流里**：XADD 后即使没有任何消费者，消息也不会丢（Redis AOF 持久化，compose 已开 `appendonly yes`）；
2. **消费者组游标**：组的 `last-delivered-id` 记录投递进度，重启后 `XREADGROUP >` 从游标继续读；
3. **ACK 才算出队**：处理成功并 commit 后才 XACK；没 ACK 的消息留在 Pending，消费者崩溃时可用 `XAUTOCLAIM` 认领；
4. **幂等兜底**：订单事件以雪花 order_id 为主键，重复投递只会得到 `duplicate`，库存不会多扣。

> 至少一次投递（at-least-once）+ 幂等消费 = 事实上的恰好一次（effectively-once）。
> 前提是"闸门与入队原子化 + 异常路径有库存补偿"——这正是第七节修复的内容。

## 四、面试口述稿：为什么用 Stream，而不是 List 或 Pub/Sub？

**List（LPUSH + BRPOP）**
- 只是"一个会阻塞的队列"：弹出即删除，消费者拿到消息后崩溃 → 消息直接丢失；
- 没有消费者组、ACK、Pending 的概念，多消费者要自己算分片；
- 不能按 ID 回溯历史消息。
- 适合：极简单的后台任务队列，允许丢消息。

**Pub/Sub**
- 纯广播、即发即忘：不持久化，订阅者掉线期间的消息永久丢失；
- 无法做"可靠消费"，不适合订单这种不能丢的场景。
- 适合：实时通知、在线状态广播。

**Stream + 消费者组**
- 消息持久化（可回溯 XRANGE），消费者组分摊消费，ACK/Pending 跟踪未完成消息，XAUTOCLAIM 转移崩溃消费者的消息；
- 代价：要自己管理 ACK、处理重复投递（幂等）、设置 maxlen 防止流无限增长。
- 适合：订单、支付、消息落库等**不能丢、可重复处理**的场景。

**一句话**：List 是"弹出来就没了"的队列，Pub/Sub 是"发出去就不管了"的广播，
Stream 才是"记在本子上、签收才算完"的可靠消息队列。

## 五、W6 周总结（分布式锁 + Stream 削峰）

| Day | 内容 | 产出 |
|---|---|---|
| Day1 | 分布式锁：`SET NX EX` + uuid token + Lua 比较后删除；演示"直接 DEL 会误删别人的锁" | `app/core/lock.py`、`scripts/lock_misdelete_demo.py`、缓存重建接入安全锁 |
| Day2 | Stream 基础：XGROUP CREATE → XADD ×3 → XREADGROUP → XPENDING → XACK | `scripts/stream_demo.py` |
| Day3 | 异步下单：Lua 闸门 → XADD → 立即 queued；order-consumer 四态（created/duplicate/stock_exhausted/conflict）+ 主键幂等 + XAUTOCLAIM + NOGROUP 自愈 | `seckill_async`、`order_consumer.py`、compose 新服务 |
| Day4 | 基准与一致性：1000 并发、信号量 50；同步 avg 396.58ms/P95 527.47ms vs 异步 avg 82.80ms/P95 138.62ms；200 并发抢 50 库存一致性验收；修复 Redis 连接池上限不可配置问题 | `bench_seckill.py`、`test_seckill_concurrency.py` |
| Day5 | 可靠性：停消费者下单 → 重启补写、无重复、XPENDING 归零 | 本文档 |

**核心收获**：
- 锁的安全释放必须"校验持有者"，不能裸 DEL；
- 削峰的本质是把"数据库峰值写入"换成"队列 + 消费者恒定吞吐"；
- 可靠消息 = 持久化 + 消费者组 + ACK + 幂等，四个缺一不可。

## 六、面试一句话

> 秒杀链路用 Redis Lua 做原子闸门，通过后把订单事件 XADD 进 Stream 立即返回 queued；order-consumer 消费者组异步落库，主键幂等 + 乐观锁 + XACK + XAUTOCLAIM 保证消息至少一次投递而不重复下单。实测 1000 并发下接口平均延迟从几百毫秒降到几十毫秒，并且消费者宕机期间订单事件不丢失，重启后自动补写。

## 七、独立审查与修复记录（W6 收尾）

独立审查代理对 `619bf63..HEAD` 做了批判性审查，确认 3 个 Important 问题，已全部修复并补回归测试：

| 编号 | 问题 | 修复 |
|---|---|---|
| I-1 | 闸门成功后 XADD 失败/被取消：Redis 库存泄漏、用户被"已购"锁死、订单永不存在 | 新增 `seckill_order.lua`：库存检查/判重/扣减/标记/XADD 合并为一个原子脚本；`next_order_id()` 提前到闸门前，时钟异常不污染状态；`test_gate_and_enqueue_are_atomic` 禁止客户端直接 XADD |
| I-2 | 消费端对 `conflict` / `stock_exhausted` 直接 ACK：已受理事件被丢弃，Redis 库存不回补 | conflict（用户已有其他订单/ID 冲突）→ INCR 回补并保留已购标记（ID 冲突则撤销标记允许重试）；stock_exhausted → Redis 库存对齐为 0，阻止后续"假成功"；三个回归测试 |
| I-3 | 生产端 `MAXLEN 100000` + 组从 0 创建：积压超限会删掉未投递事件；XAUTOCLAIM 忽略 deleted IDs | 生产端取消 MAXLEN；消费者在 Pending 清空后按组 last-delivered-id 精确 XTRIM；XAUTOCLAIM 的 deleted IDs 记录 ERROR 日志；`test_trim_only_when_no_pending` 覆盖 |
| M-1 | 并发测试与后台消费者抢同一条事件：约 21% 概率误报 `stock_exhausted` | 测试改用独立 stream（`stream.orders.test.*`），断言严格为 50 个 `created`；重复运行 10 次全部通过 |
| M-3 | 幂等只看 order_id：雪花机器号冲突会丢别人的订单 | duplicate 分支校验 user_id/voucher_id 是否一致，不一致按 conflict 完整补偿；主机 `.env` 增加 `SNOWFLAKE_MACHINE_ID=0`（容器分别用 1/2/3） |

修复后复测：全量 **95 passed**；1000 并发基准（修复后）同步 avg 284.12ms / P95 355.37ms，异步 avg 74.20ms / P95 133.33ms。

**已知限制（未在 W6 修复，记录在案）：**
- 没有订单状态查询接口：客户端拿到 queued 后无法确认最终结果（建议后续加 `GET /orders/{id}` 与 202 语义）；
- 毒事件（超出列范围等）会无限重试，暂无死信/最大重试；
- 单消费者名固定 `order-worker-1`，横向扩容需改成唯一 consumer 名；
- Redis 连接池满时 redis-py 立即抛错（>50 并发 Redis 命令会 500），生产需按并发调池或做背压；
- 分布式锁无 TTL 续期，慢回源场景仍是理论风险。
