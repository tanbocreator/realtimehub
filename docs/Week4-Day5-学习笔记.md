# W4 Day 5 学习笔记：可靠性验收（kill/重启不丢不重）+ W4 收官

> 记录于 2026-12-05。目标：验证异步落库在消费者停机/崩溃两种场景下的可靠性；补上"滞留 Pending 认领"能力；完成 W4 总结。

## 一、今天完成了什么

| 任务 | 结果 |
|---|---|
| **补漏：滞留消息认领** | ✅ `reclaim_pending`（XAUTOCLAIM，min_idle 10s）+ 消费循环每轮调用 |
| 新增测试 | ✅ `test_reclaim_pending_processes_stranded_messages`（先红后绿） |
| 场景 A 验收 | ✅ 停机发 3 条：MySQL 0 行 → 启动后 3 行、distinct e_id=3、XPENDING 0 |
| 场景 B 验收 | ✅ 手动取走不 ACK（Pending=3）→ 启动后认领：stranded=1 行、XPENDING 0 |
| 测试 | ✅ 49 passed |

**提交：** `fix: reclaim stranded pending messages` + Day5 文档

## 二、为什么 `XREADGROUP >` 救不回滞留消息？

`>` 的语义是"**从未投递过**的新消息"。一条消息一旦被投递给某个消费者（进入 Pending），
再读 `>` 就永远拿不到它——哪怕消费者崩溃了。这正是需要显式**认领**的原因：

- `XAUTOCLAIM key group consumer min-idle-time start count`：把空闲超过 min-idle 的 Pending 消息
  改派给指定消费者，并返回消息内容
- 本实现：消费循环每轮先 `reclaim_pending`（min_idle=10s），再 `XREADGROUP >` 读新消息
- **min_idle 的取舍**：太小会抢走其他消费者正在处理的消息（导致重复处理）；太大则恢复变慢。10s 是演示值

> 一句话：**Pending List 保住了消息，XAUTOCLAIM 才能把它们捞回来**——两者合起来才是完整的"至少一次"闭包。

## 三、验收输出（两种故障场景）

**场景 A：消费者停机期间的消息**
```
stop → 发 3 条 "offline msg"
MySQL: offline_rows = 0；XLEN=11；XPENDING = 0（尚未投递）
start → 8 秒后
MySQL: offline_rows = 3，distinct e_id = 3（无重复）；XPENDING = 0
```

**场景 B：已投递未 ACK 的崩溃遗留**
```
stop → 发 1 条 "stranded msg"
手动 XREADGROUP（worker-1）取走不 ACK → XPENDING = 3（含公告）
start → 14 秒后（等 min_idle）
MySQL: stranded_rows = 1；XPENDING = 0
```

## 四、W4 周总结（数据结构 + 消费者组）

| 天 | 主题 | 产出 |
|---|---|---|
| Day1 | ZSET 点赞 | `blog:liked:{id}`（score=时间戳）、幂等、排行；4 个测试 |
| Day2 | Set 关注 | `follow:{uid}`、SINTER 共同关注、自关注拦截；3 个测试 |
| Day3 | 消费者组命令 | XGROUP/XREADGROUP/XACK/XPENDING 实操与 Pending 演示 |
| Day4 | 异步落库 | `app/chat/consumer.py`、`(room_id,e_id)` 唯一索引、移除 WS 同步落库 |
| Day5 | 可靠性 | XAUTOCLAIM 认领、两种故障场景验收；共 49 tests |

**面试金句（"为什么不直接在接口里写库"）**：
> 接口里写库会把数据库的延迟和抖动直接传导到实时消息路径，还会占满连接池、无法削峰。
> 我们用 Redis Stream 做缓冲：WS 只 XADD（微秒级），独立消费者按自己的速度落库；
> 消费者组提供 ACK/Pending 来保证至少一次投递，业务侧再用唯一索引做幂等——**不丢、不重、不阻塞**。

## 五、自测清单

- [ ] `>` 为什么拿不回 Pending 消息？XAUTOCLAIM 做了什么？
- [ ] min_idle 设太小/太大各有什么后果？
- [ ] 场景 A 和场景 B 分别模拟了哪种故障？各自靠什么机制恢复？
- [ ] 为什么公告类事件也要 ACK？
- [ ] 用一句话回答"为什么不直接在接口里写库"。

## 六、下周预告（W5 · 秒杀基础 + Lua）

雪花 ID、优惠券/秒杀券表、库存预热；Lua 原子脚本实现"查库存→判重→扣减→标记"四步不超卖。


---

## 补记（W4 审查后修复，2026-12-05）

独立审查发现 7 项 Important，已按 TDD 一轮修复（每项先红后绿，测试 49 → **58 passed**）：

| # | 问题 | 修复 | 验证 |
|---|---|---|---|
| 1 | 点赞双写无补偿：Redis 成功、DB 失败会永久漂移 | `like`/`unlike` 失败时反向 ZREM / 按原分数 ZADD 补偿后抛出 | 2 个补偿测试 + 10 并发点赞测试（DB=1、ZSET=1） |
| 2 | 组以 `id=0` 创建会重放历史 → 重复聊天记录（已实测） | 组改为 `$` 创建（旧同步时代消息已在 MySQL）；清理已产生的重复行 | 重放测试断言历史不被投递 |
| 3 | MAXLEN=1000 成为持久化上限（停机即丢） | `STREAM_MAX_LEN=100000` + Redis **AOF + 命名卷** | 容量断言测试；compose 验证 |
| 4 | 永久性错误（如超长内容）永不 ACK，Pending 堆积 | `DataError` 视为永久错误：记录日志并 ACK 丢弃 | 超长消息测试 |
| 5 | 多房间 `gather` 一处异常全停 | 每房间 `supervise` 监督循环（异常后退避重启） | 代码审查 + 运行验证 |
| 6 | Redis 重建后 `NOGROUP` 竞态 | 读错误分支识别 NOGROUP → 立即重建组 | 运行日志验证 |
| 7 | 路由/并发测试缺口 | 新增路由鉴权测试 3 个 | 58 passed |

**裁定（保留到后续周）**：like/unlike、follow/unfollow 的严格并发交错一致性留 W6（Lua/按用户锁）；Redis 派生数据（ZSET/Set）自动重建与死信队列、测试独立库、`created_at` 改用发送时间等留 W5/W7 清单。
