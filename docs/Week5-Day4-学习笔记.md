# W5 Day 4 学习笔记：乐观锁扣库存 + 订单号（雪花 ID 讲透）

> 记录于 2026-12-05。目标：扣库存 SQL 加乐观锁条件（只允许 `stock>0` 时扣减）；DB 库存不一致时拒绝并补偿 Redis；把雪花 ID 的取舍讲透。

## 一、今天完成了什么

| 任务 | 结果 |
|---|---|
| 乐观锁扣库存 | ✅ `UPDATE voucher SET stock=stock-1 WHERE id=? AND stock>0`；`rowcount==0` → 视为售罄 |
| 补偿路径 | ✅ DB 失败/库存不一致：`INCR` 回库存 + `SREM` 撤已购（统一在外层处理器执行**一次**） |
| 补偿测试 | ✅ 2 个：DB 故障补偿、DB 库存为 0 拒绝并补偿；全量 **68 passed** |
| 修掉一个自造 bug | ✅ 双重补偿（rowcount 分支与 except 各补一次 → 库存 5 变 6），合并为单点补偿 |

**提交：** `feat: optimistic stock update and redis compensation`

## 二、乐观锁 vs 悲观锁

- **悲观锁**：先锁住（`SELECT ... FOR UPDATE` / Redis 锁），再读改——并发高时排队、吞吐低
- **乐观锁**：不加锁，更新时带条件并检查影响行数：

```sql
UPDATE voucher SET stock = stock - 1
WHERE id = ? AND stock > 0;     -- 只有还有库存才扣
```

`rowcount = 0` 说明"我以为有货，实际已经没了"（Redis 与 DB 不一致/被并发扣光）——
此时拒绝请求并补偿 Redis（INCR 回滚 + SREM 撤销标记）。

**为什么 DB 也要防超卖？** Lua 已经保证了 Redis 侧不超卖；乐观锁是**第二道防线**：
防止 Redis 与 DB 数据不一致（如 Redis 重建/预热错误）时把 DB 扣成负数。

## 三、今天发现的 bug：双重补偿

初版把补偿写在了 `rowcount==0` 分支里，而外层 `except SeckillError` 也会补偿——
一次请求补偿两次，库存 5 变成 6。修复：**补偿只在异常出口执行一次**。
（教训：补偿这类"反向操作"一定要确认单点触发，最好用测试断言精确数值。）

## 四、雪花 ID 为什么不用数据库自增（讲透）

| 维度 | 数据库自增 | 雪花 ID |
|---|---|---|
| 唯一性 | 依赖单库单表，分库会冲突 | 应用侧生成，机器号+序列保证全局唯一 |
| 吞吐 | 插入时锁/序列争用 | 无 DB 依赖，纯内存运算 |
| 信息安全 | ID 连续，可被枚举推算订单量 | 高 41 位含时间，低序列仍有间隔可读性有限（真脱敏需再哈希） |
| 排序 | 单调 | 按时间趋势递增，同样适合范围查询/分片 |

订单表 `id` 直接存雪花值（非自增），`order_no` 用同一值的字符串形式。

## 五、验证输出

```
tests/test_seckill_compensation.py
  test_db_failure_compensates_redis PASSED        # 库存 5→(Lua-1)→补偿→5
  test_db_stock_zero_raises_sold_out_and_compensates PASSED  # SoldOut + 补偿一次
全量：68 passed
```

## 六、自测清单

- [ ] 乐观锁的 SQL 条件怎么写？`rowcount` 的意义是什么？
- [ ] Lua 已经防超卖了，为什么 DB 还要乐观锁？
- [ ] 补偿为什么要保证"只执行一次"？双重补偿会造成什么？
- [ ] 雪花 ID 相比自增的四个优势？
- [ ] 如果 Redis 库存和 DB 库存对不上，现在系统会怎么处理？

## 七、明日预告（Day 5 · 并发验收 + 压测基础）

20 个用户抢 5 张库存 → 恰好 5 单、库存不为负；同一用户并发 5 次 → 只成功 1 次；
artillery 基本配置说明；"不用 Lua 为什么超卖"的口述稿。
