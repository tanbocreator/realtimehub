# W5 Day 1 学习笔记：亲眼看到超卖

> 记录于 2026-12-05。目标：建秒杀三表（voucher / seckill_voucher / order）；库存预热脚本；写一个**非原子**下单，用 100 并发亲眼看到超卖。

## 一、今天完成了什么

| 任务 | 结果 |
|---|---|
| 秒杀三表 | ✅ 迁移 `8fe7d778d4dc`：voucher / seckill_voucher / order；order 含 `uq_order_user_voucher` 唯一索引（一人一单兜底）；空库链验证通过 |
| 预热脚本 | ✅ `scripts/seed_seckill.py`：建演示券（stock=100）→ `seckill:stock:{id}=100`，清空已购集合 |
| 非原子演示 | ✅ `scripts/oversell_demo.py`：**初始 10 → 成功 27 → 最终库存 -17（超卖 17 张）** |
| 回归 | ✅ 既有 58 tests 保持全绿 |

**提交：** `feat: seckill tables, stock warmup and oversell demo`

## 二、为什么非原子流程会超卖

演示代码（`scripts/oversell_demo.py`）模拟的是：

```python
stock = int(await redis.get(key) or 0)   # ① 读
await asyncio.sleep(0.001)               # ② 判断（这里有缝隙！）
if stock > 0:
    await redis.decr(key)                # ③ 扣减
```

**每个请求都读到 `stock=10`**，都认为"有货"，然后都去 DECR——100 个并发里 27 个都通过了判断，
库存从 10 被扣 27 次，最终 **-17**。

> 超卖的根因不是"判断写错了"，而是 **读、判断、扣减三步之间不是原子的**——
> 任意两步之间，都可能插进成百上千个其他请求。

## 三、今天的实测输出

```
== 预热演示券 ==
voucher_id=1 stock=100（Redis 库存已预热）

== 非原子演示（100 并发） ==
初始库存=10 并发=100 成功=27 最终库存=-17
=> 发生超卖：卖出的券数超过了库存！
```

## 四、三张表的设计要点

| 表 | 作用 | 关键点 |
|---|---|---|
| `voucher` | 券本体（普通/秒杀共用） | `stock` 是 DB 库存（Redis 预热源） |
| `seckill_voucher` | 秒杀时间窗 | `begin_time/end_time` 控制可抢时间 |
| `order` | 订单 | `id` 用**雪花值**（应用生成）；`(user_id,voucher_id)` 唯一索引 = 一人一单的 DB 兜底 |

## 五、自测清单

- [ ] 非原子流程中，"读/判断/扣"在哪一步之间的缝隙导致超卖？
- [ ] 为什么最终库存能变成负数？（没有下限校验 + 竞态）
- [ ] `order` 表为什么用 `(user_id, voucher_id)` 唯一索引？它和后面的 Lua 判重是什么关系？
- [ ] 演示里我用了 `sleep(0.001)` 放大窗口——如果去掉，还会超卖吗？（概率降低但本质不变）

## 六、明日预告（Day 2 · Lua 原子）

`app/seckill/lua/seckill.lua`：**查库存 → 判断是否已购 → 扣库存 → 加入已购集合** 四步放进一个 Lua 脚本——
Redis 单线程执行脚本期间不会插入其他命令，四步天然原子。同时实现雪花 ID（订单号）。
