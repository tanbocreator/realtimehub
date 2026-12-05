# W4 Day 3 学习笔记：消费者组命令行练习（XGROUP / XREADGROUP / XACK / XPENDING）

> 记录于 2026-12-05。目标：在 redis-cli 里亲手验证消费者组的核心语义——组、消费者、Pending List、ACK。练习使用独立 key `w4:demo:stream`（不污染聊天流）。

## 一、今天做了什么

用 `w4:demo:stream` 建组 g1、写 3 条消息、两个消费者分别读取、观察 Pending，再 ACK 一条看变化。

```bash
XGROUP CREATE w4:demo:stream g1 0 MKSTREAM   # 建组：0=从头消费，MKSTREAM=流不存在也创建
XADD w4:demo:stream * msg m1                 # 写 3 条
XREADGROUP GROUP g1 c1 COUNT 2 STREAMS w4:demo:stream >   # c1 读 2 条
XPENDING w4:demo:stream g1                   # Pending：2 条挂在 c1 名下
XREADGROUP GROUP g1 c2 COUNT 2 STREAMS w4:demo:stream >   # c2 读剩下的 1 条
XPENDING w4:demo:stream g1 - + 10            # Pending 详情：ID / 消费者 / 空闲毫秒 / 投递次数
XACK w4:demo:stream g1 1796442221847-0       # 确认 m1
XPENDING w4:demo:stream g1                   # Pending 3 → 2
```

**实际输出（摘录）：**

```
# 未 ACK 时
2
1796442221847-0
1796442221919-0
c1
2
# ACK m1 后
2                       ← 剩余 pending 总数
1796442221919-0
1796442222001-0
c1
1
c2
1
```

## 二、核心概念

- **`>` vs 普通 ID**：`>` 表示"只给我从未投递过的新消息"；用具体 ID（如 `0`）则重读该消费者自己的 **Pending** 消息（补投/重试）。
- **Pending List**：消息被投递给某消费者但未 ACK，就进入其 Pending；记录 **投递次数** 和 **空闲时长**，是"至少一次投递"的实现基础。
- **XACK**：处理成功后确认删除 Pending 项。**先处理成功、再 ACK**——反了就会丢消息。
- **投递次数 > 1** 说明消息被重复投递（消费者崩溃/超时后由 XAUTOCLAIM/XCLAIM 认领），业务侧必须幂等（明天的唯一索引就是这个作用）。
- `XGROUP CREATE` 重复执行会报 **BUSYGROUP**——生产中要捕获它（组已存在属正常）。

## 三、验证记录

```
XGROUP CREATE → OK；3 条消息
c1 读 2 → Pending 2（c1）
c2 读 1 → Pending 详情 3 条（c1×2, c2×1）
XACK m1 → 返回 1；Pending 降为 2
DEL w4:demo:stream → 清理
```

## 四、自测清单

- [ ] `>` 和具体 ID 在 XREADGROUP 里分别是什么语义？
- [ ] Pending List 里存了哪些信息？为什么它是"不丢消息"的关键？
- [ ] 为什么必须先落库成功再 XACK？
- [ ] 重复投递（投递次数 >1）时业务要怎么保证不重复入库？
- [ ] 建组报 BUSYGROUP 意味着什么？应该怎么处理？

## 五、明日预告（Day 4 · 异步落库）

把消费者组用在聊天上：独立进程 `python -m app.chat.consumer` 消费 `chat:{room}:stream` → 写 MySQL → XACK；`message.e_id` 唯一索引保证幂等；删除 WS 里的同步落库。
