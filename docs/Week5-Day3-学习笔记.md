# W5 Day 3 学习笔记：接上秒杀接口（Lua 闸门 + 同步订单）

> 记录于 2026-12-05。目标：`service.seckill()` + `POST /api/v1/vouchers/seckill/{id}`；Lua 校验通过后同步写 MySQL 订单；唯一索引兜底一人一单；错误码语义化。

## 一、今天完成了什么

| 任务 | 结果 |
|---|---|
| `app/seckill/service.py` | ✅ `SeckillError` 体系（SoldOut/AlreadyBought/NotActive）+ `seckill()`：时间窗 → Lua → 同步事务（扣库存 + 插订单） |
| `app/seckill/router.py` | ✅ `POST /api/v1/vouchers/seckill/{id}`（需登录）：409 已购 / 410 售罄 / 400 非活动期 |
| API 测试 | ✅ 4 个（成功落单、重复 409、售罄 410、非活动期 400）；全量 **66 passed** |
| 手动验证 | ✅ 首抢 200（雪花订单号 404597847179137024），重复 409 "already purchased" |

**提交：** `feat: sync seckill endpoint with lua gate`

## 二、完整链路

```
POST /api/v1/vouchers/seckill/{id}
  ① 时间窗校验（seckill_voucher.begin/end）
  ② Lua 原子闸门：查库存 → 判重 → DECR → SADD
     返回 0 成功 / -1 售罄 / -2 已购
  ③ 同步事务：扣库存 + INSERT order（id=雪花值，order_no=id）
     唯一索引 (user_id, voucher_id) 兜底一人一单
  ④ 任一步 DB 失败 → 补偿 Redis（INCR 回库存 + SREM 撤已购）→ 抛错
```

## 三、错误码约定

| 场景 | 状态码 | detail |
|---|---|---|
| 抢到 | 200 | `{"order_id","order_no","status":"created"}` |
| 已购买 | 409 | already purchased |
| 售罄 | 410 | sold out |
| 不在活动期 | 400 | seckill not active |

## 四、今天踩的坑：时间窗"看似过期"——时区错位

- 现象：演示券刚建好，接口却报 `400 seckill not active`
- 排查：VM 本地时间 **17:39 (CST)**，MySQL/容器 **09:39 (UTC)**；seed 用宿主机本地时间写入时间窗，服务在容器里用 UTC 比较 → 永远"未开始"
- 修复：**应用内一律用 UTC**（seed / service / 测试统一 `datetime.utcnow()`），历史演示券删除重建
- 教训：跨宿主机/容器/数据库的时间字段，先统一时区再谈业务逻辑

## 五、手动验证输出

```
voucher_id = 18（UTC 时间窗，Redis 库存已预热 100）
首抢: 200 {'order_id': 404597847179137024, 'order_no': '404597847179137024', 'status': 'created'}
重复: 409 {'detail': 'already purchased'}
```

## 六、自测清单

- [ ] 秒杀请求从进入到落库经过了哪四层？哪一层保证了不超卖？
- [ ] 为什么 Lua 通过后还要写数据库订单？不写会怎样？
- [ ] 一人一单有两道保险：Lua 的 SISMEMBER 和 DB 唯一索引——各自兜住什么？
- [ ] 409/410/400 的区别？为什么不用一个笼统的 400？
- [ ] 时间窗比较为什么要统一 UTC？

## 七、明日预告（Day 4 · 乐观锁 + 订单号）

扣库存 SQL 加条件（`UPDATE ... SET stock=stock-1 WHERE id=? AND stock>0`）；rowcount=0 视为售罄并补偿 Redis；
回顾雪花 ID 为什么不用数据库自增（昨天已实现，今天讲透并用并发验证）。
