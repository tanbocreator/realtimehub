# W5 Day 2 学习笔记：Lua 原子脚本 + 雪花 ID

> 记录于 2026-12-05。目标：写 `seckill.lua`（查库存→判重→扣减→标记，四步原子）；实现雪花 ID；用测试证明"库存不会变负"。

## 一、今天完成了什么

| 任务 | 结果 |
|---|---|
| `app/core/snowflake.py` | ✅ 41/10/12 位结构；`next_id()` 线程安全、单调唯一；`next_order_id()` 进程级生成器 |
| `app/seckill/lua/seckill.lua` | ✅ 四步原子脚本，返回 0/-1/-2 |
| 测试 | ✅ 雪花 2 个（1 万 ID 唯一+单调、跨机器不冲突）+ Lua 2 个（语义、并发不超卖）；全量 **62 passed** |

**提交：** `feat: snowflake ids and seckill lua script`

## 二、Lua 脚本为什么能防超卖

```lua
local stock = tonumber(redis.call('GET', KEYS[1]) or '-1')
if stock <= 0 then return -1 end                       -- 售罄
if redis.call('SISMEMBER', KEYS[2], ARGV[1]) == 1 then
  return -2 end                                        -- 已购
redis.call('DECR', KEYS[1])
redis.call('SADD', KEYS[2], ARGV[1])
return 0                                               -- 成功
```

**Redis 是单线程执行命令的**：一个 Lua 脚本从开始到返回期间，不会插入任何其他命令。
所以"读库存→判断→扣减→标记"四步在脚本里是**天然原子**的——
Day1 那个"读和扣之间被插入 27 个请求"的缝隙被封死了。

**返回值协议**：`0=成功 / -1=售罄 / -2=已购`——服务层据此映射业务异常与 HTTP 状态码。

**并发测试的实证**：库存只有 1，两个请求同时 eval，结果必然是 `[0, -1]` 一个成功一个售罄，库存停在 0。

## 三、雪花 ID：为什么订单号不用数据库自增

```
| 41 位毫秒时间戳 | 10 位机器号 | 12 位序列 |
      ~69 年          1024 台      每毫秒 4096 个
```

- **自增 ID 的问题**：依赖单库写入；分库/多实例会冲突；ID 连续可被枚举猜测订单量
- **雪花的优势**：应用侧生成、天然全局唯一；按时间趋势递增，便于分片与范围查询
- 测试保证：1 万个 ID 无重复且单调；不同机器号不会碰撞

## 四、验证输出

```
pytest tests/test_snowflake.py tests/test_seckill_lua.py -v
  test_ids_unique_and_monotonic PASSED
  test_different_machines_do_not_collide PASSED
  test_lua_codes_and_effects PASSED
  test_lua_never_negative_stock PASSED
全量：62 passed
```

## 五、自测清单

- [ ] 为什么 Lua 能保证四步不被打断？Redis 的命令执行模型是什么？
- [ ] 脚本返回值 0/-1/-2 分别对应什么业务含义？
- [ ] 雪花 ID 的三段各多少位？机器号解决什么问题？
- [ ] 数据库自增 ID 做订单号的三个缺点？
- [ ] Day1 的超卖和今天的 Lua 方案，本质差异一句话说清？

## 六、明日预告（Day 3 · 接上接口）

`service.seckill()` + `POST /api/v1/vouchers/seckill/{id}`：Lua 闸门通过后同步事务写订单；
DB 唯一索引兜底一人一单；409 已购 / 410 售罄 / 400 非活动期。
