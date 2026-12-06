# W6 Day 1 学习笔记：分布式锁——锁的误删问题

> 记录于 2026-12-06。目标：复现"A 的锁过期 → B 拿到 → A 迟到释放删掉 B 的锁"；实现 `core/lock.py` 两版释放；升级 W3 缓存互斥锁。

## 一、今天完成了什么

| 任务 | 结果 |
|---|---|
| `app/core/lock.py` | ✅ `acquire_lock`（SET NX EX + uuid）/ `release_lock_naive`（错误版）/ `release_lock`（Lua 比较删除） |
| 误删复现 | ✅ 时间线演示：naive 版把 B 的锁删了；Lua 版保留 |
| 测试 | ✅ 4 个（加锁/二次失败、只释放自己的锁、naive 误删、Lua 保留）；全量 **81 passed** |
| （Task2 待做）缓存升级 | 把 `shop:lock` 的 GET+DEL 换成 `release_lock` |

**提交：** `feat: distributed lock with safe lua release and misdelete demo`

## 二、锁误删是怎么发生的

```
A 加锁（token=a，TTL 10s）→ A 的业务卡了 15s
        └─ 10s 时锁自动过期
B 加锁成功（token=b）→ 正在执行业务
A 终于跑完，执行 DEL 释放——它删的是"现在这把锁"= B 的锁！
C 此时可以立刻加锁 → B 和 C 同时在自己的临界区里 ✗
```

**根因**：释放动作没有校验"锁还是不是我的"。

## 三、两版演进

| 版本 | 释放实现 | 问题 |
|---|---|---|
| 第 1 版 | `DEL key` | 谁都能删；A 迟到会误删 B 的锁 |
| 第 2 版 | Lua：`if GET key == token then DEL key` | 原子比较+删除，只删自己的锁 |

为什么必须是 Lua？**GET 对比 + DEL 两步之间仍有窗口**（对比完、没删时锁过期被别人拿走），
Lua 在 Redis 单线程内一次执行完毕，中间插不进任何命令。

## 四、演示输出（`scripts/lock_misdelete_demo.py`）

```
== 第 1 版：直接 DEL（错误示范） ==
[15:08:45] A 加锁 token=7b079e1e…
[15:08:45] A 的业务超时，锁自动过期（模拟）
[15:08:45] B 加锁成功 token=4af738a3…
[15:08:45] A 迟到释放 → 锁被直接删除，B 的锁没了！❌ 误删

== 第 2 版：Lua 比较 token 再删（正确） ==
[15:08:45] A 加锁 token=35a946bd…
[15:08:45] A 的业务超时，锁自动过期（模拟）
[15:08:45] B 加锁成功 token=b5755047…
[15:08:45] A 迟到释放 → Lua 比较不一致，B 的锁保留 ✅
```

## 五、接口速览

```python
token = await acquire_lock(redis, "shop:lock:1", ttl_seconds=10)   # None = 没抢到
ok = await release_lock(redis, "shop:lock:1", token)               # 只删自己的锁
```

## 六、自测清单

- [ ] 锁误删的完整时序是什么（谁在什么时候删了谁的锁）？
- [ ] 为什么 `GET 对比 + DEL` 两步仍然不安全？
- [ ] Lua 释放脚本为什么能保证原子性？
- [ ] `SET NX EX` 里的 NX 和 EX 各解决什么？
- [ ] 锁的 TTL 太短/太长分别有什么风险？

## 七、明日预告（Day 2 · 削峰）

最小生产者 `XADD` + 消费者组 `XREADGROUP` 的代码版演示；对比"1 万请求直接写库"与"队列削峰"；List / Pub-Sub / Stream 三者区别。
