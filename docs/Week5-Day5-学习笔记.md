# W5 Day 5 学习笔记：并发验收 + 压测基础 + W5 收官

> 记录于 2026-12-05。目标：并发验收（不超卖 / 一人一单）；artillery 基本配置说明；"不用 Lua 为什么超卖"口述稿。

## 一、今天完成了什么

| 任务 | 结果 |
|---|---|
| 并发不超卖测试 | ✅ 库存 5、20 个用户并发：**恰好 5 成功**，DB/Redis 库存均为 0，不为负 |
| 一人一单测试 | ✅ 同用户 5 并发：**只成功 1 次**（4 次 409），订单数 1 |
| 全量测试 | ✅ **70 passed** |
| 压测说明 | ✅ artillery 基本配置整理（W7 正式压测执行） |

**提交：** `test: seckill concurrency and one-order-per-user`

## 二、并发验收输出

```
tests/test_voucher.py
  test_no_oversell_under_concurrency PASSED    # ok=5, sold=15, DB stock=0, Redis stock=0
  test_one_order_per_user PASSED               # ok=1, dup=4, 订单数=1, stock=9
```

## 三、口述稿："不用 Lua 为什么会超卖？"

> 下单要经过"读库存 → 判断 >0 → 扣减"三步。不用 Lua 时，这三步是三条独立命令，
> 100 个并发请求可能同时读到 `stock=10`，都判断"有货"，然后各自 DECR——
> 第 11 个请求开始就是在卖已经不存在的库存，最终库存变成 **-17**（Day1 实测）。
> 用 Lua 把四步写进一个脚本，Redis 执行脚本期间不会插入其他命令，
> "读-判断-扣-标记"天然原子；库存为 0 后后面的请求只会拿到 -1（售罄）。
> 再叠加 DB 唯一索引和乐观锁，就形成了 Redis 原子 + 数据库兜底的双保险。

## 四、artillery 基本配置（W7 正式压测用）

仓库根目录已有 `artillery_test.yml`（原项目自带，测 WebSocket 的示例）。秒杀压测的最小配置示例：

```yaml
config:
  target: "http://192.168.172.130:9080"
  phases:
    - duration: 10        # 持续 10 秒
      arrivalRate: 50     # 每秒 50 个新请求
scenarios:
  - flow:
      - post:
          url: "/api/v1/vouchers/seckill/{{ voucherId }}"
          headers:
            Authorization: "Bearer {{ token }}"
```

> W5 的正确性已验证（pytest 并发断言）；W7 用 artillery 跑真实压测并记录 QPS / P95，
> 数字必须实测——面试会问怎么测的。

## 五、W5 周总结（秒杀基础 + Lua）

| 天 | 主题 | 产出 |
|---|---|---|
| Day1 | 亲眼看到超卖 | 三表迁移、预热脚本、非原子演示（10 → **-17**） |
| Day2 | Lua + 雪花 | seckill.lua 四步原子（0/-1/-2）、41/10/12 位雪花 ID |
| Day3 | 接上接口 | `POST /vouchers/seckill/{id}`、同步事务写单、409/410/400 |
| Day4 | 乐观锁 + 补偿 | `WHERE stock>0` + rowcount、单点补偿（修掉双重补偿 bug） |
| Day5 | 验收 | 并发不超卖、一人一单；70 tests |

**系统当前能力**：秒杀券可抢、不超卖、一人一单、DB 与 Redis 库存双向兜底。

## 六、自测清单

- [ ] 用 5 句话讲清"不用 Lua 为什么会超卖"？
- [ ] 20 抢 5 的测试里，成功的 5 个请求在 Redis 和 DB 各发生了什么？
- [ ] 同用户 5 并发只成功 1 次，是哪两层机制在起作用？
- [ ] artillery 的 `arrivalRate` 和 `duration` 分别控制什么？

## 七、下周预告（W6 · 分布式锁 + Stream 削峰）

- 锁的误删问题（cli 手动复现）→ `core/lock.py` 两版演进（SET NX EX → Lua 安全释放）；W3 的 shop:lock 升级
- Lua 校验通过后改 `XADD stream.orders`，接口毫秒返回；`order_consumer` 消费者组异步写 MySQL
- 1000 并发对比同步版 vs 异步版响应时间；kill 消费者重启补偿
