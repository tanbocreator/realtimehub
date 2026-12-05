# W4 Day 4 学习笔记：聊天消息异步落库（消费者组实战）

> 记录于 2026-12-05。目标：WS 不再同步写库；独立消费者进程消费 `chat:{room}:stream` → 写 MySQL → XACK；`(room_id, e_id)` 唯一索引保证重复投递幂等。

## 一、今天完成了什么

| 任务 | 结果 |
|---|---|
| `Message.e_id` 列 + 唯一索引 | ✅ 第五迁移 `0045a76caa98`（add_column + uq_message_room_eid） |
| `app/chat/consumer.py` | ✅ `persist_event` / `ensure_group` / `consume_room` / `main` |
| 移除 WS 同步落库 | ✅ `ws_recieve` 只 XADD（实时路径不再等数据库） |
| compose 新服务 | ✅ `chat-consumer`（复用镜像 + volume + 依赖 redis/mysql 健康） |
| 测试 | ✅ 3 个（落库/重复忽略/非 comment 跳过）；全量 **48 passed** |
| 端到端 | ✅ 发消息 3 秒内 MySQL 出现 `e_id` 非空新行；消费者日志 watching 三个房间 |

**提交：** `feat: async message persistence via redis consumer group`

## 二、架构变化：从"接口内写库"到"异步消费"

```
之前（W2）：
  浏览器 ──WS──► ws_recieve ──XADD──► Stream
                    └──（await INSERT + commit）──► MySQL   ← 阻塞消息处理

现在（W4）：
  浏览器 ──WS──► ws_recieve ──XADD──► Stream（立刻返回，实时分发不受 DB 影响）
                                        │
                 chat-consumer 进程（本机 compose 服务）
                   XREADGROUP(message_persist, worker-1) ──► INSERT MySQL ──► XACK
```

**为什么不直接在接口里写库？**
1. 数据库变慢/抖动会直接卡住 WS 消息处理（实时路径被拖垮）
2. 连接池被大量写请求占满，影响所有接口
3. 无法削峰：突发流量（秒杀式场景）会让 MySQL 过载
用 Stream 做缓冲：接口只写 Redis（微秒级），消费者按自己的速度落库——这就是削峰填谷。

## 三、至少一次（at-least-once）与幂等

- 消息被投递但未 ACK → 留在 Pending；消费者崩溃/重启后**重新投递**（可能重复）
- **先落库 commit、再 XACK**：宁可重复一次，也不能丢
- 重复投递由 `(room_id, e_id)` 唯一索引吸收：`IntegrityError` → rollback → 返回 False（幂等忽略）
- 非 comment 事件（公告等）不落库，但**也要 ACK**，否则永远挂在 Pending

## 四、实测记录

```
消费者日志：
  [consumer] watching chat:3:stream
  [consumer] watching chat:2:stream
  [consumer] watching chat:1:stream

发消息 → 3 秒后 MySQL：
  id=11  room=chat:1  alice  "async persist e2e"  e_id=1796442314255-0   ← 消费者写入
  pytest：48 passed（新增 3）
```

> 注意：组以 `id="0"` 创建会**重放历史事件**——旧版同步落库的存量消息会被补一份带 `e_id` 的副本（一次性）。生产可从 `$` 起（最新位置），代价是消费者首次启动前的消息不落库；本项目选 0 保证不丢。

## 五、自测清单

- [ ] 为什么 WS 协程里不要直接写库？换成消费者后哪些指标变好？
- [ ] 先 XACK 后落库会发生什么？为什么顺序不能反？
- [ ] 重复投递怎么被吸收？唯一索引是哪两列？
- [ ] 公告类事件为什么也要 ACK？
- [ ] 组从 0 和从 $ 创建的区别与取舍？

## 六、明日预告（Day 5 · 可靠性验收）

停消费者 → 发 3 条消息 → 确认未落库且 XPENDING 有记录 → 启动消费者 → 消息补上且无重复（唯一索引）；W4 周总结 + "为什么不直接写库"面试答案。
