# W6 Day 2-5：Stream 削峰异步下单 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 秒杀接口 Lua 闸门通过后只 `XADD stream.orders` 并立即返回订单号；独立消费者组读流 → 乐观锁写 MySQL → XACK；1000 并发库存/订单一致；kill 消费者重启后 Pending 补写。

**Architecture:** `service.seckill_async()`（返回 `{"order_id","status":"queued"}`，不写库）；`app/seckill/order_consumer.py`（group `order_persist` / consumer `order-worker-1`，单流 `stream.orders`，主键幂等，XAUTOCLAIM 认领）；compose 新增 `order-consumer` 服务；路由从同步版切到异步版（同步版保留用于对比）。

**Tech Stack:** redis.asyncio 消费者组、SQLAlchemy async、Docker Compose、pytest。

**Spec:** `docs/superpowers/specs/2026-12-04-realtimehub-architecture-design.md`（§5.4 削峰、§6 W6）

## Global Constraints

- 环境同前；中文注释；每 Task commit+文档；推送重试；既有 81 测试（Plan A 完成后）保持全绿（路由相关用例按本计划更新）
- 事件字段固定：`{order_id, user_id, voucher_id}`（均字符串）；流 key `stream.orders`，`MAXLEN ~100000`
- 组创建用 `id="0"`（订单事件按主键幂等，重放安全——与聊天流的 `$` 不同，注释说明）
- XACK 必须在 DB commit 之后；非订单/永久失败事件（库存耗尽、非幂等冲突）记录日志后 ACK，绝不无限重试
- 基准脚本必须限制并发连接（信号量 ≤50，MySQL max_connections 约束）

## Review Focus

- 最终一致：异步返回后，事件必须最终落库；200 并发闸门 → 订单数=成功抢购数、DB 库存不为负、无重复订单 → T3 测试
- 重复事件幂等：同一 order_id 事件重放不产生第二单、不二次扣库存 → T2 测试
- DB 库存耗尽（rowcount=0）：事件必须被 ACK 且不再重试（日志告警），不得污染订单 → T2 测试
- kill 消费者：未 ACK 事件留在 Pending，重启后 XAUTOCLAIM 补写且仅一次 → T4 实操验收
- 组重放安全：组从 0 创建 + 主键幂等组合 → T2 测试（同一事件两次处理 1 行）
- 路由兼容：409/410/400/503 语义在异步版保持不变；成功响应 `status="queued"` → T2 API 测试

---

### Task 1: Stream 生产/消费最小演示（Day2）

**Files:**
- Create: `scripts/stream_demo.py`
- Create: `docs/Week6-Day2-学习笔记.md`

- [ ] **Step 1: 写演示脚本**

```python
"""W6 Day2：最小生产者(XADD) + 消费者组(XREADGROUP) 演示。
用法：.venv/bin/python -m scripts.stream_demo
"""
# 流程：XGROUP CREATE demo:orders g1 0 MKSTREAM → XADD 3 条 → XREADGROUP 读 2 条
# → XPENDING 看到 2 条未确认 → XACK 1 条 → XPENDING 剩 1 → 清理 demo key
# 输出逐步打印，作为文档素材（与 W4 Day3 命令行练习呼应：这里是代码版）
```

- [ ] **Step 2: 运行并记录输出到 `docs/Week6-Day2-学习笔记.md`**（对比"1 万请求直接写库" vs "队列削峰"；List/PubSub/Stream 三者区别表）
- [ ] **Step 3: 提交**

```bash
git add scripts/stream_demo.py docs/Week6-Day2-学习笔记.md
git commit -m "W6 Day 2: stream producer consumer demo

Co-Authored-By: Claude Code <noreply@anthropic.com>"
sync
```

---

### Task 2: 异步下单（service + order_consumer + 路由切换）（Day3）

**Files:**
- Modify: `app/seckill/service.py`（新增 `seckill_async`；同步版重命名 `seckill_sync` 保留）
- Create: `app/seckill/order_consumer.py`
- Modify: `app/seckill/router.py`（切到异步版）
- Modify: `docker-compose.yml`（新增 `order-consumer` 服务）
- Modify: `tests/test_seckill_api.py`（成功路径改为 queued + 手动消费后落库）
- Create: `tests/test_order_consumer.py`、`tests/test_seckill_async.py`
- Create: `docs/Week6-Day3-学习笔记.md`

**Interfaces:**
- `async def seckill_async(voucher_id, user_id, db, redis) -> dict` → `{"order_id": str, "status": "queued"}`；错误类型同同步版（SoldOut/AlreadyBought/NotActive/ServiceUnavailable）
- `async def process_order_event(db, event: dict) -> str` → `"created" | "duplicate" | "stock_exhausted" | "conflict"`
- `ORDER_STREAM="stream.orders"`、`GROUP="order_persist"`、`CONSUMER="order-worker-1"`
- `python -u -m app.seckill.order_consumer` 独立进程入口

- [ ] **Step 1: 服务层测试（红）`tests/test_seckill_async.py`**

```python
# 异步闸门：成功→stream 有事件且返回 queued；重复→AlreadyBought；售罄→SoldOut
# （预置 voucher/预热 Redis；调用 seckill_async；断言 xlen 增加、字段为字符串）
```

- [ ] **Step 2: 消费者核心测试（红）`tests/test_order_consumer.py`**

```python
# process_order_event 四态：
# created              → 订单 1 行 + DB 库存 -1
# duplicate（同 event） → 第二次返回 duplicate，订单仍 1 行、库存只减 1
# stock_exhausted      → DB stock=0 时返回 stock_exhausted，无订单
# conflict（唯一索引）  → 用户已有订单(不同 order_id) → duplicate/conflict，不新增订单
```

- [ ] **Step 3: 实现**

- `seckill_async`：时间窗校验 → `_run_lua` 闸门（0/-1/-2/-3 映射）→ `order_id=next_order_id()` → `redis.xadd(ORDER_STREAM, {...}, maxlen=100_000, approximate=True)` → 返回 queued（不写库、不扣 DB 库存）
- 同步版重命名 `seckill_sync`（W5 语义原样保留，用于 Task 3 延迟对比）
- `order_consumer.process_order_event`：`db.get(Order, oid)` 存在→"duplicate"；乐观锁 `UPDATE voucher stock>0` rowcount=0→rollback，"stock_exhausted"；插入订单（失败 IntegrityError→rollback，若订单已存在→"duplicate"，否则"conflict"）；成功"created"
- `order_consumer` 循环：`ensure_group(... id="0", mkstream)`（BUSYGROUP 容忍 + 注释重放安全原因）→ `XREADGROUP >` → 每条事件 `process_order_event` → **ACK（无论四态，反正 commit 之后）**；`reclaim_pending`（XAUTOCLAIM min_idle 10s）；`NOGROUP` 自愈；外层 `supervise`；日志带 order_id
- 路由 `POST` 改调 `seckill_async`；响应 `200 {"order_id","status":"queued"}`
- compose：`order-consumer` 服务（`image: realtimehub-chat:latest`、`command: ["python","-u","-m","app.seckill.order_consumer"]`、env 同 chat + `SNOWFLAKE_MACHINE_ID=3`、volume、depends_on redis/mysql healthy、restart）

- [ ] **Step 4: 更新 API 测试为异步语义**

成功用例：POST → 200 `status=="queued"`、order_id 为字符串；然后 `process_order_event`（event 从响应构造）→ 断言订单 1 行、DB stock-1。其余 409/410/400/503 断言不变。

- [ ] **Step 5: 绿灯 + 手动端到端 + Day3 文档 + 提交**

```bash
.venv/bin/python -m pytest tests/ -q
docker compose up -d 2>&1 | tail -3
# 容器内 httpx 抢券 → 200 queued；sleep 2 → MySQL 出现订单；consumer 日志
git add app/seckill/service.py app/seckill/order_consumer.py app/seckill/router.py docker-compose.yml tests/test_seckill_api.py tests/test_order_consumer.py tests/test_seckill_async.py docs/Week6-Day3-学习笔记.md
git commit -m "feat: async seckill orders via stream consumer group

Co-Authored-By: Claude Code <noreply@anthropic.com>"
sync
```

---

### Task 3: 1000 并发对比 + 一致性验收（Day4）

**Files:**
- Create: `scripts/bench_seckill.py`
- Create: `tests/test_seckill_concurrency.py`
- Create: `docs/Week6-Day4-学习笔记.md`

- [ ] **Step 1: 基准脚本**（信号量 50 限制连接）

```python
# 准备：1 张券（stock=N 足够大）+ N 个用户（批量插入）
# 同步版：gather(seckill_sync) 记录每条耗时 → avg/P95
# 异步版：gather(seckill_async) 记录每条耗时 → avg/P95（只到"入队"为止）
# 打印：N 并发下 sync vs async 平均/尾延迟对比
```

- [ ] **Step 2: 一致性测试（红/绿按实现）**

```python
# 200 并发抢 stock=50（独立用户）：
#   queued=50、sold=150；Redis 库存 0
# 逐条消费 stream.orders（XRANGE 拉全部事件 → process_order_event）：
#   订单数=50、DB stock=0、无重复（GROUP BY user_id 计数=1）
```

- [ ] **Step 3: 运行 + 把实测数字写入 `docs/Week6-Day4-学习笔记.md`**（必须真实数字）

- [ ] **Step 4: 全量 + 提交**

```bash
git add scripts/bench_seckill.py tests/test_seckill_concurrency.py docs/Week6-Day4-学习笔记.md
git commit -m "test: async seckill concurrency and latency benchmark

Co-Authored-By: Claude Code <noreply@anthropic.com>"
sync
```

---

### Task 4: 可靠性（kill 消费者补写）+ 收官（Day5）

**Files:**
- Create: `docs/Week6-Day5-学习笔记.md`

- [ ] **Step 1: 实操：停消费者 → 下单 → 确认未落库、事件在流中/未 ACK**

```bash
docker stop realtimehub-order-consumer
# 容器内 3 个不同用户各抢 1 次（httpx）→ 均为 queued
docker exec realtimehub-mysql mysql ... "SELECT COUNT(*) FROM \`order\` WHERE ..."
docker exec realtimehub-redis redis-cli XLEN stream.orders
docker exec realtimehub-redis redis-cli XPENDING stream.orders order_persist   # 尚未投递
```

- [ ] **Step 2: 重启消费者 → 订单补上且无重复；XPENDING 清空**

- [ ] **Step 3: `docs/Week6-Day5-学习笔记.md`**：输出记录 + 口述稿"为什么用 Stream 而不是 List 或 Pub/Sub"+ W6 周总结
- [ ] **Step 4: 全量 + 提交 + 推送**

```bash
.venv/bin/python -m pytest tests/ -q
git add docs/Week6-Day5-学习笔记.md
git commit -m "W6 Day 5: reliability verification notes

Co-Authored-By: Claude Code <noreply@anthropic.com>"
for i in 1 2 3 4; do out=$(timeout 60 git push 2>&1); rc=$?; echo "[推送 $i] rc=$rc | $(echo "$out" | tail -1)"; echo "$out" | grep -q "main -> main" && break; sleep 3; done
sync
```
