# W6 Day 4 学习笔记：1000 并发延迟对比 + 一致性验收

> 口径说明：标题里的"1000 并发"指 1000 个请求总量，实际并发上限为 50（Semaphore）；一致性验收是 200 用户抢 50 库存。

> 记录于 2026-12-06。目标：用真实数字证明"异步下单（闸门 + 入队）比同步下单快多少"，并用并发测试验收"不超卖、不重复"。

## 一、今天完成了什么

| 任务 | 结果 |
|---|---|
| `scripts/bench_seckill.py` | ✅ 1000 用户 ×2 场景，信号量 50 限流，输出 avg / P95 / max / 总耗时 |
| `tests/test_seckill_concurrency.py` | ✅ 200 并发抢 50 库存：50 queued + 150 售罄；消费后订单 50、DB 库存 0、每用户 1 单 |
| 并发问题修复 | ✅ Redis 连接池上限 `max_connections=20` 在并发 50 时直接抛 `Too many connections`——改为可配置 `REDIS_MAX_CONNECTIONS`（默认 50） |
| 测试 | ✅ 全量 **90 passed** |

**提交：** `test: async seckill concurrency and latency benchmark`

## 二、基准方法与真实数字

**环境**：Ubuntu 24.04 VM；MySQL 8 / Redis 7 跑在 Docker 里；`.venv` 里运行脚本直连宿主机映射端口（3307 / 6379）。
**方法**：`asyncio.gather` 一次性发起 1000 个请求，`Semaphore(50)` 限制同时处理 50 个；每条调用用 `perf_counter` 计时（拿到信号量后开始，不含排队等待）。两个场景各用独立的券和用户，库存均为 1000。
**口径说明**：脚本直接调用 service 层（`seckill_sync` / `seckill_async`），不含 HTTP 路由与 JWT 鉴权开销，因此这是"service 延迟"对比；两边口径一致，相对结论有效。

```
.venv/bin/python -m scripts.bench_seckill 1000
```

| 场景 | 逻辑 | avg | P95 | max | 总耗时 | 吞吐（约） |
|---|---|---|---|---|---|---|
| 同步 `seckill_sync` | Lua 闸门 + `UPDATE stock` + `INSERT order` + COMMIT | **396.58 ms** | **527.47 ms** | 591.2 ms | 8.06 s | ~124 单/秒 |
| 异步 `seckill_async` | Lua 闸门 + `XADD` 即返回 queued | **82.80 ms** | **138.62 ms** | 237.9 ms | 1.71 s | ~585 单/秒 |

**Day5 审查修复后复测**（闸门与 XADD 合并为单个 Lua 脚本；同机同参数，不同时段负载略有差异）：

| 场景 | avg | P95 | max | 总耗时 | 吞吐（约） |
|---|---|---|---|---|---|
| 同步 `seckill_sync` | **284.12 ms** | **355.37 ms** | 446.4 ms | 5.81 s | ~172 单/秒 |
| 异步 `seckill_async` | **74.20 ms** | **133.33 ms** | 356.6 ms | 1.55 s | ~645 单/秒 |

**解读：**
- 同步链路每条请求都要排队等一个 MySQL 事务（行锁 + 提交），尾延迟被事务提交拖到几百毫秒；
- 异步链路把"写库"整体移出请求路径，接口只做 1 次券信息读 + 1 次原子 Lua（闸门 + XADD）；
- 两次实测（修复前/后）都显示：**异步延迟约为同步的 1/4，吞吐高 3~5 倍**，绝对值随 VM 负载波动，相对结论稳定。
- 注：异步版事件由运行中的 consumer 容器实时消费，其 MySQL 写入开销**不计入**接口延迟，这正是削峰收益的来源。

## 三、一致性测试（200 并发抢 50 库存）

```
① 闸门层：200 个独立用户并发 seckill_async(stock=50)
   → 恰好 50 个返回 queued（order_id 互不相同），150 个 SoldOut
   → Redis 库存归零
② 消费层：XRANGE 拉出本券全部事件逐条 process_order_event
   → 50 条事件全部为 created/duplicate（幂等安全）
③ 数据库终态：订单 50 行、DB 库存 0、GROUP BY user_id 每用户恰好 1 单
```

**要点**：测试运行时后台 order-consumer 容器也在消费同一个流，两个消费者可能同时处理同一条事件——`process_order_event` 靠"主键幂等 + 乐观锁 + IntegrityError 兜底"保证最终只落 1 单、只扣 1 次库存。这正是测试里允许结果是 `created` 或 `duplicate` 的原因。

## 四、发现并修复的问题：Redis 连接池太小

并发测试第一版直接失败：

```
redis.exceptions.ConnectionError: Too many connections
```

原因：`init_redis_pool()` 里硬编码 `max_connections=20`，而 redis-py 的异步连接池**池满时直接抛错、不排队等待**。50 个并发请求同时要连接，超过 20 就失败。

**修复**：`Settings` 新增 `redis_max_connections: int = 50`（可用环境变量 `REDIS_MAX_CONNECTIONS` 覆盖），连接池改为读配置。生产环境可按并发量继续调大。

这是一个值得记住的教训：**连接池上限要和"允许的并发数"对齐**——限流信号量设 50，池子却只有 20，等于给自己埋了一个必然触发的 500。

## 五、同步版改名

按计划把 W5 的同步实现重命名为 `seckill_sync`（语义不变），`seckill_async` 成为接口实际调用的版本；两个测试文件同步更新引用。这样基准脚本可以同时导入两者做对比，也保留了 W5 的补偿逻辑对照。

## 六、面试一句话

> 同一台机器、1000 个请求、并发 50：同步下单平均 397ms、P95 527ms；改成"Redis 闸门 + Stream 入队即返回"后平均 83ms、P95 139ms，接口延迟降到约 1/5，吞吐提升约 4.7 倍。数据库压力从峰值并发变成消费者的稳定吞吐。
