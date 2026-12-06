# W6 Day 2 学习笔记：削峰——最小生产者 + 消费者组演示

> 记录于 2026-12-06。目标：代码版演示 `XADD` 生产者 + `XREADGROUP` 消费者组；理解"为什么队列能把峰值变成平均"。

## 一、今天完成了什么

| 任务 | 结果 |
|---|---|
| `scripts/stream_demo.py` | ✅ 建组 → 写 3 条 → 消费者读 2 条 → Pending 2 → XACK 一条后 Pending 1 |
| 概念对比 | ✅ 1 万请求直接写库 vs 队列削峰；List / Pub-Sub / Stream 区别 |
| 测试 | 无新增（演示脚本 + 文档）；全量保持 **81 passed** |

**提交：** `W6 Day 2: stream producer consumer demo`

## 二、演示输出

```
[1] XGROUP CREATE g1 on demo:orders:f4ffb60c
[2] XADD 生产者写入 1796540999374-0
[2] XADD 生产者写入 1796540999375-0
[2] XADD 生产者写入 1796540999376-0
[3] 消费者 c1 读 2 条: [(..., [('1796540999374-0', {'order': 'o0'}), ('1796540999375-0', {'order': 'o1'})])]
[4] XPENDING（未 ACK）: {'pending': 2, ..., 'consumers': [{'name': 'c1', 'pending': 2}]}
[5] XACK 1796540999374-0 后 XPENDING: {'pending': 1, ...}
[6] 结论：不 ACK 的消息留在 Pending；ACK 后才算消费完成
```

## 三、为什么要削峰

**1 万个请求突然打进来，如果每个都直接写 MySQL**：
- 连接池瞬间打满 → 所有接口（包括读接口）排队
- InnoDB 写入飙升 → 单请求延迟从 ms 级涨到秒级
- 峰值过后数据库空闲——资源按峰值配置就是浪费

**队列削峰**：接口只做"轻校验 + 入队"（Redis 微秒级），立即返回；
消费者按自己消化得动的速度写库。**峰值被摊平成一段持续的中等负载。**

## 四、List / Pub-Sub / Stream 怎么选

| 方案 | 多消费者 | 消息保留 | ACK/Pending | 适用 |
|---|---|---|---|---|
| List（LPUSH/BRPOP） | 抢着消费，一人一条 | 读走即删 | 无 | 简单任务队列 |
| Pub-Sub | 广播，在线才收到 | 不保留 | 无 | 实时通知（丢了就丢了） |
| **Stream + 消费者组** | 组内负载均衡 | 保留（MAXLEN 裁剪） | ✅ ACK/Pending | 订单/聊天等"不能丢"的场景 |

秒杀订单用 Stream：消费者崩了消息在 Pending，重启后 XAUTOCLAIM 补写——**不丢**；
消费者组还能横向扩容（多 worker 抢同一组）——**可扩展**。

## 五、自测清单

- [ ] "峰值变平均"具体是怎么发生的？接口和消费者的负载各是多少？
- [ ] Stream 的 ACK/Pending 相比 List 的"读走即删"解决了什么问题？
- [ ] Pub-Sub 为什么不能用来传订单？
- [ ] `XGROUP CREATE` 的 `0` 和 `$` 分别是什么语义？（今天用 0 看全量；订单流会用 0——主键幂等使重放安全）

## 六、明日预告（Day 3 · 异步下单）

`seckill_async()`：Lua 闸门通过后只 `XADD stream.orders` 并立即返回订单号；
`order_consumer.py` 消费者组读流 → 乐观锁写 MySQL → XACK；路由切到异步版（同步版保留对比）。
